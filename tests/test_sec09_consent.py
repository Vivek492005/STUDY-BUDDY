"""Audit Stage 4 (SEC-09): LLM consent re-consent on policy change.

What is covered here (honest scope):
- The version check itself: consent recorded under an old policy
  version does NOT count once the version bumps; re-consenting under
  the new version counts again.
- The surfacing: signed-in users without current consent see a
  "AI consent" prompt in the shared nav; anonymous users never
  do (consent is a per-account record).

What is NOT covered here: gateway enforcement itself — that landed
in Phase 1 Batch A (P0-10, 2026-12-10) and is covered by
tests/test_batch_a_security.py (no/withdrawn consent blocks
ai_gateway.generate before any provider call).
"""

from tests.conftest import login, register


def _authed(client, email="consent@example.com"):
    register(client, email=email)
    login(client, email=email)


def test_missing_consent_shows_nav_prompt(client):
    _authed(client)
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"AI consent" in resp.data
    assert b"/consent/llm" in resp.data


def test_current_consent_hides_nav_prompt(client):
    _authed(client)
    resp = client.post("/consent/llm", data={"agree": "yes"},
                       follow_redirects=False)
    assert resp.status_code == 302
    resp = client.get("/")
    assert b"AI consent" not in resp.data


def test_stale_version_consent_does_not_count(client, monkeypatch):
    _authed(client)
    client.post("/consent/llm", data={"agree": "yes"})
    assert b"AI consent" not in client.get("/").data

    # Policy version bumps: the v1 consent must stop counting.
    monkeypatch.setattr("unified_app.CONSENT_POLICY_VERSION", "v2")
    resp = client.get("/")
    assert b"AI consent" in resp.data

    # Re-consenting under the new version counts again.
    client.post("/consent/llm", data={"agree": "yes"})
    assert b"AI consent" not in client.get("/").data


def test_withdraw_shows_prompt_again(client):
    _authed(client)
    client.post("/consent/llm", data={"agree": "yes"})
    assert b"AI consent" not in client.get("/").data
    resp = client.post("/consent/llm/withdraw", follow_redirects=False)
    assert resp.status_code == 302
    assert b"AI consent" in client.get("/").data


def test_anonymous_users_see_no_prompt(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"AI consent" not in resp.data
