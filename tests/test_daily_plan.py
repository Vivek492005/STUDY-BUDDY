"""Adaptive Daily Plan (Phase 1+2) — engine determinism + route behaviour.

Honesty pins: blocks carry counts, never minutes; untouched topics are
"not assessed", never 0%; readiness always ships with its coverage
basis; the diagnostic draws only from the existing banks (no new
content) and never leaks answers to the client.
"""

from datetime import date

from studybuddy import daily_plan as engine
from tests.conftest import login, register

TODAY = date(2026, 12, 5)


# ---------------------------------------------------------------------------
# Engine: catalog cross-checks against the real banks (no drift allowed).
# ---------------------------------------------------------------------------

def test_catalog_size_and_dsa_patterns_match_bank():
    from studybuddy import dsa_practice

    catalog = engine.build_catalog()
    assert len(catalog) == 45
    dsa_keys = {t["key"] for t in catalog if t["category"] == "dsa"}
    expected = {f"dsa:{engine.slugify_pattern(name)}"
                for name, _kws in dsa_practice._PATTERNS}
    assert dsa_keys == expected


def test_catalog_quiz_skills_match_bank():
    from studybuddy.skill_quizzes import quiz_skills

    catalog = engine.build_catalog()
    quiz_keys = {t["key"] for t in catalog if t["category"] == "quiz"}
    assert quiz_keys == {f"quiz:{skill}" for skill, _n in quiz_skills()}


def test_catalog_aptitude_categories_match_bank():
    from studybuddy.aptitude_test import categories

    catalog = engine.build_catalog()
    apt_keys = {t["key"] for t in catalog
                if t["category"] == "aptitude"}
    assert apt_keys == {f"aptitude:{cat}" for cat, _n in categories()}


def test_catalog_interview_categories_subset_of_bank():
    from studybuddy.interview_kit import _load_bank

    bank_categories = {q.get("category") for q in _load_bank()}
    catalog = engine.build_catalog()
    iv_keys = {t["key"] for t in catalog
               if t["category"] == "interview"}
    assert iv_keys <= {f"interview:{cat}" for cat in bank_categories}
    assert len(iv_keys) == 6


def test_every_catalog_topic_has_url_and_label():
    for topic in engine.build_catalog():
        assert topic["key"] and topic["label"] and topic["url"]
        assert topic["category"] in {"dsa", "quiz", "aptitude", "interview"}


# ---------------------------------------------------------------------------
# Engine: determinism, time table, mixing, reasons.
# ---------------------------------------------------------------------------

def test_fresh_plan_deterministic_and_starts_with_sorting():
    plan = engine.build_plan({}, minutes=60, today=TODAY)
    assert engine.build_plan({}, minutes=60, today=TODAY) == plan
    assert len(plan["blocks"]) == 4
    assert plan["blocks"][0]["topic_key"] == "dsa:sorting"
    categories = {b["category"] for b in plan["blocks"]}
    assert len(categories) >= 3  # mixed categories, not one silo
    for block in plan["blocks"]:
        assert block["slice_count"] >= 1
        assert block["slice_unit"] in ("problems", "questions")
        assert block["reason"]  # one-line reason, always present
        assert block["url"].startswith("/")


def test_time_table_disclosed_and_fixed():
    assert engine.TIME_TO_BLOCKS == {15: 1, 30: 2, 60: 4}
    for minutes, count in engine.TIME_TO_BLOCKS.items():
        plan = engine.build_plan({}, minutes=minutes, today=TODAY)
        assert len(plan["blocks"]) == count


def test_unknown_minutes_default_to_sixty():
    assert engine.validate_minutes("banana") == 60
    assert engine.validate_minutes(45) == 60
    assert engine.validate_minutes(None) == 60
    assert engine.validate_minutes(30) == 30


def test_fresh_readiness_is_not_assessed_never_zero():
    summary = engine.readiness_summary({}, role="sde")
    assert summary["label"] == "Not assessed yet"
    assert summary["assessed"] == 0
    assert summary["avg_mastery"] is None
    assert summary["basis"] == "based on 0 of 45 topics attempted"
    assert "0%" not in summary["basis"]


def test_weak_topic_drives_plan_and_readiness_has_basis():
    mastery = {
        "dsa:sorting": {"attempts": 10, "correct": 2,
                        "last_practised": date(2026, 11, 20),
                        "source": "practice"},
        "quiz:python": {"attempts": 8, "correct": 7,
                        "last_practised": date(2026, 12, 4),
                        "source": "practice"},
    }
    plan = engine.build_plan(mastery, minutes=60, today=TODAY)
    keys = [b["topic_key"] for b in plan["blocks"]]
    assert "dsa:sorting" in keys  # weakest assessed area is practised
    review = [b for b in plan["blocks"] if b["category"] == "review"]
    assert review and review[0]["topic_key"] == "review:dsa:sorting"
    readiness = plan["readiness"]
    assert readiness["assessed"] == 2
    assert readiness["basis"] == "based on 2 of 45 topics attempted"
    assert readiness["label"] == "Getting started"


def test_readiness_bands():
    catalog = engine.build_catalog()
    low = {"quiz:python": {"attempts": 5, "correct": 1,
                           "last_practised": TODAY, "source": "practice"}}
    assert engine.readiness_summary(low)["label"] == "Getting started"
    # ratio 12/45, avg 0.7: assessed but neither "almost" nor "ready".
    mid = {t["key"]: {"attempts": 10, "correct": 7,
                      "last_practised": TODAY, "source": "practice"}
           for t in catalog[:12]}
    assert engine.readiness_summary(mid)["label"] == "Building momentum"
    # ratio 30/45, avg 0.9: past the 0.6 bar, short of the 0.85 bar.
    almost = {t["key"]: {"attempts": 10, "correct": 9,
                         "last_practised": TODAY, "source": "practice"}
              for t in catalog[:30]}
    assert engine.readiness_summary(almost)["label"] == "Almost ready"
    # ratio 39/45, avg 0.9: past the 0.85 bar.
    strong = {t["key"]: {"attempts": 10, "correct": 9,
                         "last_practised": TODAY, "source": "practice"}
              for t in catalog[:39]}
    assert engine.readiness_summary(strong)["label"] == "Ready"


def test_prerequisite_blocking_dynamic_programming():
    # DP needs an attempt in Recursion / Backtracking first.
    mastery = {
        "dsa:sorting": {"attempts": 5, "correct": 5,
                        "last_practised": TODAY, "source": "practice"},
    }
    plan = engine.build_plan(mastery, minutes=60, today=TODAY)
    blocked_keys = {b["topic_key"] for b in plan["blocked"]}
    assert "dsa:dynamic-programming" in blocked_keys
    assert all(b["topic_key"] != "dsa:dynamic-programming"
               for b in plan["blocks"])
    mastery["dsa:recursion-backtracking"] = {
        "attempts": 3, "correct": 2, "last_practised": TODAY,
        "source": "practice"}
    plan2 = engine.build_plan(mastery, minutes=60, today=TODAY)
    assert "dsa:dynamic-programming" not in {
        b["topic_key"] for b in plan2["blocked"]}


def test_next_block_skips_done():
    plan = engine.build_plan({}, minutes=60, today=TODAY)
    assert engine.next_block(plan)["id"] == 0
    plan["blocks"][0]["done"] = True
    assert engine.next_block(plan)["id"] == 1
    for block in plan["blocks"]:
        block["done"] = True
    assert engine.next_block(plan) is None


# ---------------------------------------------------------------------------
# Diagnostic spec: 14 questions, deterministic, bank-only.
# ---------------------------------------------------------------------------

def test_diagnostic_spec_counts_and_determinism():
    spec = engine.diagnostic_spec({}, seed="u1:2026-12-05")
    assert spec["total"] == 14
    assert sum(item["count"] for item in spec["quiz"]) == 5
    assert sum(item["count"] for item in spec["aptitude"]) == 5
    assert sum(item["count"] for item in spec["dsa"]) == 2
    assert sum(item["count"] for item in spec["interview"]) == 2
    assert engine.diagnostic_spec({}, seed="u1:2026-12-05") == spec
    # The spec is seed-stable by construction; the seed only varies the
    # sampled questions downstream, never the spec itself.
    assert engine.diagnostic_spec({}, seed="u2:2026-12-05") == spec


def test_diagnostic_spec_prefers_weakest_areas():
    # Every quiz skill assessed; python is the weakest by far, so it is
    # sampled first. (Unassessed skills always rank ahead of assessed
    # ones, so the fresh-user case is covered by the counts test.)
    from studybuddy.skill_quizzes import quiz_skills

    mastery = {f"quiz:{skill}": {"attempts": 10, "correct": 9,
                                  "last_practised": TODAY,
                                  "source": "practice"}
               for skill, _n in quiz_skills()}
    mastery["quiz:python"] = {"attempts": 10, "correct": 1,
                              "last_practised": TODAY, "source": "practice"}
    spec = engine.diagnostic_spec(mastery, seed="u1:2026-12-05")
    skills = [item["skill"] for item in spec["quiz"]]
    assert skills[0] == "python"  # weakest quiz skill sampled first


# ---------------------------------------------------------------------------
# Routes.
# ---------------------------------------------------------------------------

def test_plan_page_guest_renders_with_session_plan(client):
    response = client.get("/plan")
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert "Today's Plan" in text
    assert "Sign in" in text  # guest nudge, never a hard block
    assert "Sorting" in text  # fresh plan's first block is server-rendered


def test_plan_page_logged_in_creates_daily_plan_row(client, app):
    register(client)
    login(client)
    response = client.get("/plan?minutes=30")
    assert response.status_code == 200
    assert "Today's Plan" in response.get_data(as_text=True)
    from unified_app import DailyPlan

    with app.app_context():
        assert DailyPlan.query.count() == 1


def test_plan_widget_on_homepage_only_when_logged_in(client):
    # Guests never see the widget; a broken widget must never 500 the
    # homepage for signed-in users.
    response = client.get("/")
    assert response.status_code == 200
    assert "plan-widget-section" not in response.get_data(as_text=True)
    register(client)
    login(client)
    response = client.get("/")
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert "plan-widget-section" in text
    assert "Open today's plan" in text


def test_replan_guest_respects_time_table(client):
    for minutes, blocks in ((15, 1), (30, 2), (60, 4)):
        response = client.post("/api/plan/replan",
                               json={"minutes": minutes, "role": "sde"})
        assert response.status_code == 200
        plan = response.get_json()["plan"]
        assert len(plan["blocks"]) == blocks
        assert plan["minutes"] == minutes


def test_block_done_guest_and_unknown_block(client):
    client.post("/api/plan/replan", json={"minutes": 60, "role": "sde"})
    response = client.post("/api/plan/block/0/done",
                           json={"minutes": 60, "role": "sde"})
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] and data["block"]["done"] is True
    assert data["xp"] == 0  # guests earn no XP
    assert client.post("/api/plan/block/99/done",
                       json={"minutes": 60, "role": "sde"}).status_code == 404


def test_block_done_logged_in_awards_xp_once(client, app):
    from unified_app import XPLedger

    register(client)
    login(client)
    client.get("/plan?minutes=60")
    response = client.post("/api/plan/block/0/done",
                           json={"minutes": 60, "role": "sde"})
    data = response.get_json()
    assert data["ok"] and data["xp"] == 10
    with app.app_context():
        rows = XPLedger.query.filter_by(event_type="plan_block_done").all()
    assert len(rows) == 1 and rows[0].xp == 10
    again = client.post("/api/plan/block/0/done",
                        json={"minutes": 60, "role": "sde"})
    assert again.get_json()["duplicate"] is True
    with app.app_context():
        assert XPLedger.query.filter_by(
            event_type="plan_block_done").count() == 1


def _answer_all_correctly(client, questions):
    """Build a fully-correct submission from the live banks."""
    from studybuddy import aptitude_test
    from studybuddy.skill_quizzes import get_question

    answers = {}
    self_report = {}
    for q in questions:
        if q["kind"] == "quiz":
            full = get_question(q["id"])
            answers[q["id"]] = int(full["answer"])
        elif q["kind"] == "aptitude":
            full = aptitude_test.get_question(q["id"])
            answers[q["id"]] = int(full["answer"])
        elif q["kind"] == "dsa":
            self_report[q["id"]] = "solved"
        elif q["kind"] == "interview":
            self_report[q["id"]] = "ready"
    return {"answers": answers, "self_report": self_report}


def test_diagnostic_flow_no_answers_leaked_and_baseline_written(client, app):
    register(client)
    login(client)
    got = client.get("/api/plan/diagnostic")
    assert got.status_code == 200
    payload = got.get_json()
    questions = payload["questions"]
    assert len(questions) == 14
    kinds = {q["kind"] for q in questions}
    assert kinds == {"quiz", "aptitude", "dsa", "interview"}
    # Nothing in the payload can grade itself client-side.
    for q in questions:
        assert "answer" not in q and "correct" not in q
        assert "explanation" not in q
    submitted = client.post("/api/plan/diagnostic/submit",
                            json=_answer_all_correctly(client, questions))
    assert submitted.status_code == 200
    data = submitted.get_json()
    assert data["ok"] and data["xp"] == 15
    assert len(data["topics"]) >= 4
    from unified_app import TopicMastery

    with app.app_context():
        rows = TopicMastery.query.filter_by(source="diagnostic").all()
        assert len(rows) == len(data["topics"])
        assert all(row.mastery == 1.0 for row in rows)
        dsa_rows = [r for r in rows if r.topic_key.startswith("dsa:")]
        assert dsa_rows and all(r.self_reported for r in dsa_rows)
    # The plan now uses the baseline: readiness is assessed.
    readiness = client.get("/api/plan/readiness").get_json()
    assert readiness["readiness"]["assessed"] == len(rows)


def test_diagnostic_submit_without_start_is_rejected(client):
    response = client.post("/api/plan/diagnostic/submit",
                           json={"answers": {}, "self_report": {}})
    assert response.status_code == 400


def test_diagnostic_guest_uses_session_not_db(client, app):
    got = client.get("/api/plan/diagnostic")
    questions = got.get_json()["questions"]
    submitted = client.post(
        "/api/plan/diagnostic/submit",
        json=_answer_all_correctly(client, questions))
    assert submitted.status_code == 200
    assert submitted.get_json()["guest"] is True
    from unified_app import TopicMastery

    with app.app_context():
        assert TopicMastery.query.count() == 0
    page = client.get("/plan")
    assert "Not assessed yet" not in page.get_data(as_text=True)


def test_readiness_requires_login(client):
    assert client.get("/api/plan/readiness").status_code == 401


def test_readiness_logged_in(client):
    register(client)
    login(client)
    response = client.get("/api/plan/readiness")
    assert response.status_code == 200
    data = response.get_json()
    assert data["readiness"]["basis"].startswith("based on")
    assert data["next_block"] is not None
    assert data["plan_url"] == "/plan"


def test_preferences_validation_and_save(client, app):
    assert client.post("/api/plan/preferences",
                       json={"daily_minutes": 30}).status_code == 401
    register(client)
    login(client)
    assert client.post("/api/plan/preferences",
                       json={"daily_minutes": 45}).status_code == 400
    assert client.post("/api/plan/preferences",
                       json={"target_date": "2020-01-01"}).status_code == 400
    assert client.post("/api/plan/preferences",
                       json={"target_date": "not-a-date"}).status_code == 400
    ok = client.post("/api/plan/preferences",
                     json={"target_date": "2027-03-01",
                           "daily_minutes": 30})
    assert ok.status_code == 200
    assert ok.get_json() == {"ok": True, "target_date": "2027-03-01",
                             "daily_minutes": 30}
    from unified_app import User

    with app.app_context():
        user = User.query.filter_by(email="aarav@example.com").first()
        assert str(user.target_date) == "2027-03-01"
        assert user.daily_minutes == 30


def test_preferences_clears_fields(client, app):
    register(client)
    login(client)
    client.post("/api/plan/preferences",
                json={"target_date": "2027-03-01", "daily_minutes": 30})
    cleared = client.post("/api/plan/preferences",
                          json={"target_date": "", "daily_minutes": ""})
    assert cleared.status_code == 200
    from unified_app import User

    with app.app_context():
        user = User.query.filter_by(email="aarav@example.com").first()
        assert user.target_date is None and user.daily_minutes is None
