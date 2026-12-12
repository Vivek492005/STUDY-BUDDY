"""Phase 2 Batch D: honesty + instrumentation regression tests.

- Fictional data/jobs.csv deleted; consumers degrade honestly.
- Copy overclaims corrected (text only; founder vetoed UI changes).
- Funnel events recorded (privacy-safe) + admin-only counts endpoint.
- Opportunities: expired listings removed, last_verified stamped.
"""

import io
import json
import os

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as f:
        return f.read()


# ---------- 1. fictional jobs data ----------

def test_jobs_csv_deleted():
    assert not os.path.exists(os.path.join(REPO, "data", "jobs.csv"))


def test_recommendations_honestly_empty():
    from recommendation.job_recommender import get_recommendations
    from recommendation.skill_gap_analysis import analyze_skill_gaps

    assert get_recommendations("Python developer", ["Python"]) == []
    gaps = analyze_skill_gaps(["Python"], [])
    assert gaps["total_gaps"] == 0
    assert "verified openings feed" in gaps["summary"]
    assert "align well" not in gaps["summary"]


def test_role_cards_curated_only():
    from studybuddy.role_cards import role_cards_for_clusters

    cards = role_cards_for_clusters(
        ["swe", "data_ai", "design", "security", "cloud", "pm",
         "marketing", "analytics", "devops", "mobile", "qa_testing",
         "embedded", "game_dev", "data_engineering"])
    total = sum(len(v) for v in cards.values())
    assert total == 70  # curated role_cards.json only, no jobs.csv padding
    for lst in cards.values():
        assert lst
        for card in lst:
            assert card["source"] == "curated"
            assert "company" not in card and "salary" not in card


def test_freshness_no_jobs_dataset():
    from studybuddy.freshness import all_freshness

    assert set(all_freshness()) == {"salary", "opportunities"}


def test_dashboard_empty_state_copy():
    html = _read("templates/dashboard.html")
    assert "No live job listings are shown here" in html
    assert "invented postings" in html


# ---------- 2. copy overclaims ----------

def test_interview_copy_honest():
    html = _read("templates/interview.html")
    assert "real questions" not in html.lower()
    assert "1,455 curated practice questions tagged by company" in html


def test_no_signup_scoped_to_demo():
    for rel in ("templates/base.html", "templates/index.html"):
        html = _read(rel)
        assert "no sign-up needed" not in html
        assert "try the demo with no sign-up" in html


def test_hindi_and_dsa_faq_honest():
    html = _read("templates/index.html")
    assert "interface is available in Hindi as well as English" not in html
    assert "Hindi currently covers the landing page" in html
    assert "built-in workspace" not in html
    assert "no built-in code judge" in html


def test_mentors_illustrative_upfront():
    html = _read("templates/mentors_hub.html")
    assert "Illustrative profile" in html
    assert "not real mentors, and they cannot be booked" in html
    profile = _read("templates/mentor_profile.html")
    assert "illustrative profile — an example only, not a real mentor" in profile


# ---------- 4. opportunities honesty ----------

REMOVED_EXPIRED = {
    "ibps-po-2027", "iitr-spark-2027", "jee-main-2027-s1",
    "amazon-sde-intern-2027", "ongc-scholarship-2026",
    "devpost-31024-meta-vr-start-developer-competition-2026",
    "tcs-hackquest-11", "xat-2027", "snap-2026", "nid-dat-2027",
    "nift-2027", "gates-cambridge-2027",
}


def test_opportunities_expired_removed_and_stamped():
    data = json.loads(_read("data/opportunities.json"))
    opps = data["opportunities"]
    assert len(opps) == 86  # 98 - 12 expired as of 2026-12-12
    ids = {o["id"] for o in opps}
    assert not (ids & REMOVED_EXPIRED)
    for o in opps:
        assert o.get("last_verified") == "2026-12-12"
        assert not o.get("deadline") or o["deadline"] >= "2026-12-12"
    assert data["meta"]["last_verified"] == "2026-12-12"


# ---------- 3. funnel instrumentation ----------

def _register(client, email="funnel@example.com"):
    return client.post("/register?utm_source=whatsapp", data={
        "name": "Funnel Tester", "email": email,
        "password": "Str0ng!Passw0rd", "age_confirm": "on",
    })


def _events(app):
    from unified_app import FunnelEvent
    with app.app_context():
        return [(e.event_type, e.user_id, e.ref)
                for e in FunnelEvent.query.order_by(FunnelEvent.id).all()]


def test_signup_and_login_return_recorded(app, client):
    assert _register(client).status_code in (200, 302)
    # duplicate register must NOT record a second signup
    _register(client)
    resp = client.post("/login", data={
        "email": "funnel@example.com", "password": "Str0ng!Passw0rd"})
    assert resp.status_code in (200, 302)
    events = _events(app)
    assert [e[0] for e in events] == ["signup", "login_return"]
    assert events[0][1] is not None and events[0][2] == "whatsapp"


def test_try_analyse_recorded_from_try_referer(app, client, sample_pdf):
    resp = client.post(
        "/analyze",
        data={"resume": (io.BytesIO(sample_pdf), "resume.pdf")},
        content_type="multipart/form-data",
        headers={"Referer": "http://localhost/try?utm_source=instagram"},
    )
    assert resp.status_code == 200, resp.get_json()
    events = _events(app)
    assert events == [("try_analyse", None, "instagram")]


def test_analyse_recorded_when_signed_in(app, client, sample_pdf):
    _register(client, "analyser@example.com")
    client.post("/login", data={
        "email": "analyser@example.com", "password": "Str0ng!Passw0rd"})
    resp = client.post(
        "/analyze",
        data={"resume": (io.BytesIO(sample_pdf), "resume.pdf")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200, resp.get_json()
    kinds = [e[0] for e in _events(app)]
    assert kinds == ["signup", "login_return", "analyse"]


def test_funnel_record_never_raises(app):
    from studybuddy.funnel import record_funnel_event, sanitize_ref

    with app.app_context():
        assert record_funnel_event("bogus_event") is False
        assert record_funnel_event("signup", user_id=999999) in (True, False)
    assert sanitize_ref("a b/c?d" + "x" * 100) == "abcd" + "x" * 60
    assert sanitize_ref("") is None and sanitize_ref(None) is None


def test_admin_funnel_endpoint(app, client):
    # anonymous -> login redirect / 401
    assert client.get("/api/admin/funnel").status_code in (301, 302, 401)
    _register(client, "plain@example.com")
    client.post("/login", data={
        "email": "plain@example.com", "password": "Str0ng!Passw0rd"})
    # signed-in non-admin -> 403
    assert client.get("/api/admin/funnel").status_code == 403
    # promote to admin -> counts
    from unified_app import User, db
    with app.app_context():
        user = User.query.filter_by(email="plain@example.com").first()
        user.is_admin = True
        db.session.commit()
    resp = client.get("/api/admin/funnel")
    assert resp.status_code == 200
    body = resp.get_json()
    for window in ("last_7_days", "last_30_days"):
        assert set(body[window]) == {
            "try_analyse", "analyse", "signup", "login_return"}
        assert body[window]["signup"] == 1
        assert body[window]["login_return"] == 1
