"""Phase 1 Batch A (security) regression tests — YC review P0-1/10/11.

P0-1 account pre-hijack: attacker registers victim's email with the
attacker's password (unverified) -> victim signs in with Google ->
the attacker's password must NOT work on the claimed account.
P0-10 LLM consent: no/withdrawn consent blocks the gateway choke point.
P0-11 LLM quota: the main call path (call_gemini_ai) meters per-user
quota and the global daily circuit-breaker.
"""
from unittest.mock import MagicMock

import pytest

import unified_app
from studybuddy import ai_gateway, llm_ledger
from tests.conftest import login, register
from unified_app import LLMConsent, User, call_gemini_ai, create_app, db

ATTACKER_PW = "AttackerPass123"
VICTIM_EMAIL = "victim@example.com"


def _make_app():
    return create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "SECRET_KEY": "test-secret-key",
        "WTF_CSRF_ENABLED": False,
    })


def _mock_google(monkeypatch, userinfo):
    mock_google = MagicMock()
    mock_google.authorize_access_token.return_value = {"access_token": "tok"}
    mock_google.userinfo.return_value = userinfo
    monkeypatch.setattr(unified_app.oauth, "google", mock_google,
                        raising=False)


def _google_env(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")


# ---------------------------------------------------------------------------
# P0-1: pre-hijack chain
# ---------------------------------------------------------------------------

def test_prehijack_attacker_password_revoked_on_google_claim(monkeypatch):
    _google_env(monkeypatch)
    app = _make_app()
    c = app.test_client()
    # Attacker squats the victim's email (unverified by construction).
    register(c, name="Attacker", email=VICTIM_EMAIL, password=ATTACKER_PW)
    with app.app_context():
        squatted = User.query.filter_by(email=VICTIM_EMAIL).one()
        assert squatted.email_verified is False
        assert squatted.check_password(ATTACKER_PW)
        version_before = squatted.session_version or 0
    # Victim signs in with Google (email ownership proven by Google).
    _mock_google(monkeypatch, {
        "sub": "victim-google-sub", "email": VICTIM_EMAIL,
        "email_verified": True, "name": "Victim"})
    r = c.get("/auth/google/callback", follow_redirects=False)
    assert r.status_code == 302 and "/dashboard" in r.headers["Location"]
    with app.app_context():
        user = User.query.filter_by(email=VICTIM_EMAIL).one()
        assert user.google_sub == "victim-google-sub"
        assert user.email_verified is True
        # THE attack assertion: attacker's password is dead.
        assert not user.check_password(ATTACKER_PW)
        assert (user.session_version or 0) > version_before
    # And password login with the attacker's password really fails
    # (fresh client: no victim session/remember cookie in play).
    attacker = app.test_client()
    r = login(attacker, email=VICTIM_EMAIL, password=ATTACKER_PW)
    assert b"Invalid email or password" in r.data
    assert "/dashboard" not in (r.headers.get("Location") or "")


def test_google_link_verified_account_keeps_password(monkeypatch):
    _google_env(monkeypatch)
    app = _make_app()
    c = app.test_client()
    register(c, email=VICTIM_EMAIL, password="LegitPass12345")
    with app.app_context():
        user = User.query.filter_by(email=VICTIM_EMAIL).one()
        user.email_verified = True  # owner proved it via emailed link
        db.session.commit()
    _mock_google(monkeypatch, {
        "sub": "victim-google-sub", "email": VICTIM_EMAIL,
        "email_verified": True, "name": "Victim"})
    c.get("/auth/google/callback")
    with app.app_context():
        user = User.query.filter_by(email=VICTIM_EMAIL).one()
        assert user.google_sub == "victim-google-sub"
        assert user.check_password("LegitPass12345")  # untouched


@pytest.mark.parametrize("verified", [False, None])
def test_google_unverified_email_rejected(monkeypatch, verified):
    _google_env(monkeypatch)
    app = _make_app()
    userinfo = {"sub": "s1", "email": VICTIM_EMAIL, "name": "V"}
    if verified is not None:
        userinfo["email_verified"] = verified
    _mock_google(monkeypatch, userinfo)
    c = app.test_client()
    r = c.get("/auth/google/callback", follow_redirects=False)
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    with app.app_context():
        assert User.query.filter_by(email=VICTIM_EMAIL).first() is None


def test_google_new_account_starts_verified(monkeypatch):
    _google_env(monkeypatch)
    app = _make_app()
    _mock_google(monkeypatch, {
        "sub": "s-new", "email": "new@example.com",
        "email_verified": True, "name": "New"})
    app.test_client().get("/auth/google/callback")
    with app.app_context():
        user = User.query.filter_by(email="new@example.com").one()
        assert user.email_verified is True


def test_register_sends_verification_mail_only_for_new_account(
        client, monkeypatch):
    sent = []
    monkeypatch.setattr(
        "studybuddy.mailer.send_verification_email",
        lambda to, link: sent.append((to, link)) or True)
    register(client, email="fresh@example.com")
    assert len(sent) == 1
    assert sent[0][0] == "fresh@example.com"
    assert "/verify-email/" in sent[0][1]
    # Existing email: identical response, no second mail (enumeration-safe).
    register(client, email="fresh@example.com")
    assert len(sent) == 1


def test_resend_verification_never_flashes_link(client, monkeypatch):
    sent = []
    monkeypatch.setattr(
        "studybuddy.mailer.send_verification_email",
        lambda to, link: sent.append((to, link)) or True)
    register(client, email="resend@example.com")
    login(client, email="resend@example.com")
    sent.clear()
    r = client.post("/resend-verification", follow_redirects=True)
    assert r.status_code == 200
    assert len(sent) == 1 and "/verify-email/" in sent[0][1]
    # The token/link must not appear anywhere in the response.
    assert sent[0][1].encode() not in r.data
    assert b"/verify-email/" not in r.data


# ---------------------------------------------------------------------------
# P0-10: LLM consent enforcement at the gateway choke point
# ---------------------------------------------------------------------------

def _consent(app, user_id):
    with app.app_context():
        db.session.add(LLMConsent(
            user_id=user_id,
            policy_version=unified_app.CONSENT_POLICY_VERSION,
            notice_text=unified_app.CONSENT_NOTICE))
        db.session.commit()


def _user_id(app, email):
    with app.app_context():
        return User.query.filter_by(email=email).one().id


def test_gateway_blocks_without_consent(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    called = []
    monkeypatch.setattr(ai_gateway, "_groq_generate",
                        lambda prompt: called.append(prompt) or "ai text")
    register(client, email="noconsent@example.com")
    uid = _user_id(client.application, "noconsent@example.com")
    with client.application.app_context():
        with pytest.raises(ai_gateway.ConsentRequired):
            ai_gateway.generate("hello", _llm_user_id=uid,
                                _llm_feature="test")
    assert called == []  # provider never reached


def test_gateway_allows_with_consent_and_blocks_after_withdraw(
        client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(ai_gateway, "_groq_generate",
                        lambda prompt: "ai text")
    register(client, email="consent2@example.com")
    login(client, email="consent2@example.com")
    uid = _user_id(client.application, "consent2@example.com")
    _consent(client.application, uid)
    with client.application.app_context():
        assert ai_gateway.generate(
            "unique prompt one", _llm_user_id=uid,
            _llm_feature="test") == "ai text"
    client.post("/consent/llm/withdraw")
    with client.application.app_context():
        with pytest.raises(ai_gateway.ConsentRequired):
            ai_gateway.generate("unique prompt two", _llm_user_id=uid,
                                _llm_feature="test")


# ---------------------------------------------------------------------------
# P0-11: quota threading on the main path + global circuit-breaker
# ---------------------------------------------------------------------------

def test_call_gemini_ai_meters_per_user_quota(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("LLM_DAILY_QUOTA", "1")
    monkeypatch.setattr(ai_gateway, "_groq_generate",
                        lambda prompt: "ai text")
    register(client, email="quota@example.com")
    login(client, email="quota@example.com")
    uid = _user_id(client.application, "quota@example.com")
    _consent(client.application, uid)
    with client.session_transaction():
        pass  # session cookie already set by login
    # Drive call_gemini_ai inside a real request context as the user.
    app = client.application
    with app.test_request_context("/"):
        from flask_login import login_user
        with app.app_context():
            user = db.session.get(User, uid)
        login_user(user)
        assert call_gemini_ai("quota prompt one",
                              feature="jd_match") == "ai text"
        with pytest.raises(unified_app.GeminiError, match="quota"):
            call_gemini_ai("quota prompt two", feature="jd_match")
    with app.app_context():
        assert llm_ledger.actions_used_today(uid) == 1
        row = llm_ledger.LLMUsage.query.filter_by(user_id=uid).one()
        assert row.feature == "jd_match"


def test_global_daily_breaker_blocks_anonymous(client, monkeypatch, caplog):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("LLM_GLOBAL_DAILY_CAP", "1")
    monkeypatch.setattr(ai_gateway, "_groq_generate",
                        lambda prompt: "ai text")
    app = client.application
    with app.test_request_context("/"):
        assert call_gemini_ai("breaker prompt one") == "ai text"
        with pytest.raises(unified_app.GeminiError, match="usage limit"):
            call_gemini_ai("breaker prompt two")
    assert "LLM_GLOBAL_BREAKER" in caplog.text
