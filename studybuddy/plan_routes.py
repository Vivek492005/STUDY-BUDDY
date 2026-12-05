"""Adaptive Daily Plan blueprint (Phase 1 + Phase 2).

Endpoints (registered by register_plan_bp):
  GET  /plan                          -> Today's Plan page (guests welcome)
  POST /api/plan/replan               -> rebuild today's plan for a budget
  POST /api/plan/block/<int:index>/done -> mark a block done (+XP if signed in)
  GET  /api/plan/diagnostic          -> 14-question diagnostic set (public payloads)
  POST /api/plan/diagnostic/submit   -> grade + write diagnostic baselines
  GET  /api/plan/readiness           -> readiness + next block (login required)
  POST /api/plan/preferences         -> save target date / daily minutes (login)

Monolith-split pattern (ultimate_routes precedent): a real Flask
blueprint that MUST NOT import unified_app at top level. Models are
imported lazily inside functions. The engine (studybuddy/daily_plan)
is pure logic — this module owns persistence, bank sampling, and the
guest session plan.

Guests (D3): the plan page never hard-blocks. A guest gets a
session-only plan (same engine, same blocks) with a sign-in nudge to
save progress and streaks. Diagnostic results for guests live in the
session; for signed-in users they become TopicMastery rows.

Honesty: blocks carry counts, never minutes; readiness always ships
with its coverage basis; diagnostic DSA/interview items are
self-reported and flagged as such on the mastery row.
"""

from __future__ import annotations

import random
from datetime import date, datetime

from flask import Blueprint, jsonify, render_template, request, session
from flask_login import current_user

from studybuddy import daily_plan as engine
from studybuddy.traction import IST

plan_bp = Blueprint("plan", __name__)

_SESSION_PLAN_KEY = "plan_today"
_SESSION_MASTERY_KEY = "plan_mastery"
_SESSION_DIAGNOSTIC_KEY = "plan_diagnostic"

# Diagnostic composition: 5 quiz + 5 aptitude + 2 DSA + 2 interview.
_DIAGNOSTIC_TOTAL = 14


def _today_ist() -> date:
    return datetime.now(IST).date()


def _models():
    """Lazy: unified_app must be fully loaded before its models are read."""
    import unified_app as ua

    return ua


def _deny_anonymous():
    """401 JSON for anonymous API callers (SEC-01 pattern)."""
    if not current_user.is_authenticated:
        return jsonify({"ok": False, "error": "Login required."}), 401
    return None


def _json_body() -> dict:
    try:
        data = request.get_json(silent=True) or {}
    except Exception:
        data = {}
    return data if isinstance(data, dict) else {}


def _role_or_default(value: str | None) -> str:
    from studybuddy.learning_roadmaps import list_roles

    valid = {r["id"] for r in list_roles()}
    return value if value in valid else "sde"


# ---------------------------------------------------------------------------
# Mastery snapshot: practice data computed live + diagnostic baseline.
# ---------------------------------------------------------------------------

def _dsa_mastery(user_id: int) -> dict[str, dict]:
    """Per-pattern {attempts, correct, last_practised} from DSAProgress.

    A problem counts toward every pattern its topics match — the same
    overlap rule as dsa_practice.pattern_mastery, so the two never
    disagree about which pattern a problem belongs to.
    """
    ua = _models()
    from studybuddy import dsa_practice

    problems: dict[str, dict] = {}
    for prob in dsa_practice._load():
        problems[str(prob["id"])] = prob
    for entry in dsa_practice._load_a2z():
        problems.setdefault(entry["id"], dsa_practice._a2z_public(entry))
    per_pattern: dict[str, dict] = {}
    rows = ua.DSAProgress.query.filter_by(user_id=user_id).all()
    for row in rows:
        prob = problems.get(str(row.problem_id))
        if not prob:
            continue
        topics = " ".join(prob.get("topics", [])).lower()
        last = row.updated_at.date() if row.updated_at else None
        for name, keywords in dsa_practice._PATTERNS:
            if not any(kw in topics for kw in keywords):
                continue
            key = f"dsa:{engine.slugify_pattern(name)}"
            slot = per_pattern.setdefault(
                key, {"attempts": 0, "correct": 0, "last_practised": None})
            slot["attempts"] += 1
            if row.status == "solved":
                slot["correct"] += 1
            if last is not None and (slot["last_practised"] is None
                                     or last > slot["last_practised"]):
                slot["last_practised"] = last
    return per_pattern


def _quiz_mastery(user_id: int) -> dict[str, dict]:
    ua = _models()
    per_skill: dict[str, dict] = {}
    rows = ua.QuizAttempt.query.filter(
        ua.QuizAttempt.user_id == user_id,
        ua.QuizAttempt.submitted_at.isnot(None)).all()
    for row in rows:
        summary = row.summary_json or {}
        total = int(summary.get("total") or 0)
        if total <= 0:
            continue
        key = f"quiz:{row.skill}"
        slot = per_skill.setdefault(
            key, {"attempts": 0, "correct": 0, "last_practised": None})
        slot["attempts"] += total
        slot["correct"] += int(summary.get("score") or 0)
        last = row.submitted_at.date() if row.submitted_at else None
        if last is not None and (slot["last_practised"] is None
                                 or last > slot["last_practised"]):
            slot["last_practised"] = last
    return per_skill


def _aptitude_mastery(user_id: int) -> dict[str, dict]:
    ua = _models()
    per_category: dict[str, dict] = {}
    rows = ua.AptitudeAttempt.query.filter(
        ua.AptitudeAttempt.user_id == user_id,
        ua.AptitudeAttempt.submitted_at.isnot(None)).all()
    for row in rows:
        summary = row.summary_json or {}
        total = int(summary.get("total") or 0)
        if total <= 0:
            continue
        key = f"aptitude:{row.category}"
        slot = per_category.setdefault(
            key, {"attempts": 0, "correct": 0, "last_practised": None})
        slot["attempts"] += total
        slot["correct"] += int(summary.get("score") or 0)
        last = row.submitted_at.date() if row.submitted_at else None
        if last is not None and (slot["last_practised"] is None
                                 or last > slot["last_practised"]):
            slot["last_practised"] = last
    return per_category


def _interview_mastery(user_id: int) -> dict[str, dict]:
    """Per-category mastery from mock sessions.

    total_score is the rubric mean (0-100) over the session's scored
    answers, so correct is reconstructed as mean * answers, clamped.
    """
    ua = _models()
    per_category: dict[str, dict] = {}
    rows = ua.InterviewSession.query.filter_by(user_id=user_id).all()
    for row in rows:
        if row.total_score is None:
            continue
        answers = row.answers_json or []
        if not answers:
            continue
        key = f"interview:{row.category}"
        slot = per_category.setdefault(
            key, {"attempts": 0, "correct": 0, "last_practised": None})
        count = len(answers)
        slot["attempts"] += count
        slot["correct"] += max(
            0, min(count, round(float(row.total_score) * count / 100.0)))
        last = row.created_at.date() if row.created_at else None
        if last is not None and (slot["last_practised"] is None
                                 or last > slot["last_practised"]):
            slot["last_practised"] = last
    return per_category


def _mastery_snapshot(user_id: int | None) -> dict[str, dict]:
    """{topic_key: {attempts, correct, last_practised, source}}.

    Practice data (computed live from attempt tables) wins over the
    diagnostic baseline for the same topic; the baseline fills the
    gaps. Guests get only their session diagnostic baseline.
    """
    snap: dict[str, dict] = {}
    if user_id is None:
        for key, value in (session.get(_SESSION_MASTERY_KEY) or {}).items():
            snap[key] = _session_mastery_to_snapshot(value)
        return snap
    ua = _models()
    for row in ua.TopicMastery.query.filter_by(user_id=user_id).all():
        snap[row.topic_key] = {
            "attempts": row.attempts,
            "correct": row.correct,
            "last_practised": (row.last_practised.date()
                               if row.last_practised else None),
            "source": row.source,
            "self_reported": bool(row.self_reported),
        }
    for source in (_dsa_mastery(user_id), _quiz_mastery(user_id),
                   _aptitude_mastery(user_id), _interview_mastery(user_id)):
        for key, value in source.items():
            snap[key] = dict(value, source="practice", self_reported=False)
    return snap


def _session_mastery_to_snapshot(value: dict) -> dict:
    last = value.get("last_practised")
    parsed = None
    if isinstance(last, str):
        try:
            parsed = date.fromisoformat(last)
        except ValueError:
            parsed = None
    return {
        "attempts": int(value.get("attempts") or 0),
        "correct": int(value.get("correct") or 0),
        "last_practised": parsed,
        "source": value.get("source", "diagnostic"),
        "self_reported": bool(value.get("self_reported", False)),
    }


def _snapshot_to_session(snap: dict[str, dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for key, value in snap.items():
        last = value.get("last_practised")
        out[key] = {
            "attempts": int(value.get("attempts") or 0),
            "correct": int(value.get("correct") or 0),
            "last_practised": last.isoformat() if isinstance(last, date) else None,
            "source": value.get("source", "diagnostic"),
            "self_reported": bool(value.get("self_reported", False)),
        }
    return out


# ---------------------------------------------------------------------------
# Plan build / load (DB for signed-in users, session for guests).
# ---------------------------------------------------------------------------

def _carry_done(old_blocks: list[dict], new_blocks: list[dict]) -> None:
    """Keep done flags across a rebuild, matched by topic_key."""
    done_by_key = {b.get("topic_key"): bool(b.get("done"))
                   for b in old_blocks or []}
    for block in new_blocks:
        if done_by_key.get(block.get("topic_key")):
            block["done"] = True


def _get_or_build_plan(user_id: int | None, minutes: int, role: str,
                       today: date) -> dict:
    snap = _mastery_snapshot(user_id)
    target = None
    if user_id is not None:
        ua = _models()
        user = ua.db.session.get(ua.User, user_id)
        if user is not None:
            target = user.target_date
    if user_id is None:
        stored = session.get(_SESSION_PLAN_KEY) or {}
        if (stored.get("generated_on") == today.isoformat()
                and stored.get("minutes") == minutes
                and stored.get("role") == role
                and stored.get("blocks")):
            return stored
        plan = engine.build_plan(snap, minutes=minutes, target_date=target,
                                 today=today, role=role)
        _carry_done(stored.get("blocks", []), plan["blocks"])
        session[_SESSION_PLAN_KEY] = plan
        return plan
    ua = _models()
    row = ua.DailyPlan.query.filter_by(
        user_id=user_id, plan_date=today).first()
    if (row is not None and row.payload
            and row.payload.get("minutes") == minutes
            and row.payload.get("role") == role):
        return row.payload
    plan = engine.build_plan(snap, minutes=minutes, target_date=target,
                             today=today, role=role)
    if row is not None:
        _carry_done(row.payload.get("blocks", []), plan["blocks"])
        row.payload = plan
        row.status = ("completed" if plan["blocks"]
                      and all(b.get("done") for b in plan["blocks"])
                      else "active")
    else:
        row = ua.DailyPlan(user_id=user_id, plan_date=today,
                           status="active", payload=plan)
        ua.db.session.add(row)
    ua.db.session.commit()
    return plan


def _save_plan(user_id: int | None, plan: dict, today: date) -> None:
    if user_id is None:
        session[_SESSION_PLAN_KEY] = plan
        return
    ua = _models()
    row = ua.DailyPlan.query.filter_by(
        user_id=user_id, plan_date=today).first()
    if row is None:
        return
    row.payload = plan
    row.status = ("completed" if plan.get("blocks")
                  and all(b.get("done") for b in plan["blocks"])
                  else "active")
    ua.db.session.commit()


# ---------------------------------------------------------------------------
# Diagnostic sampling (existing banks only — no new content).
# ---------------------------------------------------------------------------

def _diagnostic_seed(user_id: int | None, today: date) -> str:
    who = str(user_id) if user_id is not None else "guest"
    return f"{who}:{today.isoformat()}"


def _sample_diagnostic(spec: dict, seed: str) -> list[dict]:
    """Public question payloads (no answers, no explanations)."""
    from studybuddy import aptitude_test
    from studybuddy import dsa_practice
    from studybuddy.interview_kit import _load_bank as _load_interview_bank
    from studybuddy.skill_quizzes import build_quiz, public_question

    rng = random.Random(seed)
    questions: list[dict] = []
    for item in spec["quiz"]:
        picked = build_quiz(item["skill"], n=item["count"],
                            seed=rng.randrange(1 << 30))
        for q in picked:
            pub = public_question(q)
            pub["kind"] = "quiz"
            pub["topic_key"] = f"quiz:{item['skill']}"
            questions.append(pub)
    apt_pool = aptitude_test.all_questions()
    for item in spec["aptitude"]:
        pool = [q for q in apt_pool if q.get("category") == item["category"]]
        for q in rng.sample(pool, min(item["count"], len(pool))):
            questions.append({
                "id": q["id"], "kind": "aptitude",
                "topic_key": f"aptitude:{item['category']}",
                "category": q.get("category"),
                "subcategory": q.get("subcategory"),
                "difficulty": q.get("difficulty"),
                "question": q.get("statement"),
                "options": list(q.get("options", [])),
            })
    classic = dsa_practice._load()
    pattern_keywords = dict(dsa_practice._PATTERNS)
    for item in spec["dsa"]:
        keywords = pattern_keywords.get(item["pattern"])
        if not keywords:
            continue
        pool = [p for p in classic
                if any(kw in " ".join(p.get("topics", [])).lower()
                       for kw in keywords)]
        if not pool:
            continue
        prob = rng.choice(pool)
        questions.append({
            "id": prob["id"], "kind": "dsa",
            "topic_key": item["pattern_key"],
            "title": prob.get("title"),
            "question": prob.get("statement"),
            "difficulty": prob.get("difficulty"),
            "options": [],
        })
    bank = _load_interview_bank()
    for item in spec["interview"]:
        pool = [(f"iv-{i}", q) for i, q in enumerate(bank)
                if q.get("category") == item["category"]]
        if not pool:
            continue
        qid, q = rng.choice(pool)
        questions.append({
            "id": qid, "kind": "interview",
            "topic_key": f"interview:{item['category']}",
            "question": q.get("question"),
            "difficulty": q.get("difficulty"),
            "options": [],
        })
    return questions


def _diagnostic_taken(user_id: int | None) -> bool:
    if user_id is None:
        return bool((session.get(_SESSION_MASTERY_KEY) or {}))
    ua = _models()
    return (ua.TopicMastery.query.filter_by(
        user_id=user_id, source="diagnostic").first() is not None)


# ---------------------------------------------------------------------------
# Routes.
# ---------------------------------------------------------------------------

@plan_bp.route("/plan", methods=["GET"])
def plan_page():
    from studybuddy.learning_roadmaps import list_roles

    today = _today_ist()
    user_id = current_user.id if current_user.is_authenticated else None
    minutes = engine.validate_minutes(request.args.get("minutes"))
    if user_id is not None:
        ua = _models()
        user = ua.db.session.get(ua.User, user_id)
        if user is not None and user.daily_minutes:
            minutes = engine.validate_minutes(
                request.args.get("minutes") or user.daily_minutes)
    role = _role_or_default(request.args.get("role"))
    plan = _get_or_build_plan(user_id, minutes, role, today)
    target_date = None
    daily_minutes = None
    if user_id is not None:
        ua = _models()
        user = ua.db.session.get(ua.User, user_id)
        if user is not None:
            target_date = user.target_date
            daily_minutes = user.daily_minutes
    return render_template(
        "plan.html",
        plan=plan,
        minutes=minutes,
        role=role,
        roles=[{"id": r["id"], "title": r.get("title") or r["id"]}
               for r in list_roles()],
        target_date=target_date,
        daily_minutes=daily_minutes,
        diagnostic_taken=_diagnostic_taken(user_id),
        is_guest=user_id is None,
    )


@plan_bp.route("/api/plan/replan", methods=["POST"])
def plan_replan():
    today = _today_ist()
    user_id = current_user.id if current_user.is_authenticated else None
    body = _json_body()
    minutes = engine.validate_minutes(body.get("minutes"))
    role = _role_or_default(body.get("role"))
    # Replan always rebuilds (never serves a stale stored plan).
    snap = _mastery_snapshot(user_id)
    target = None
    if user_id is not None:
        ua = _models()
        user = ua.db.session.get(ua.User, user_id)
        if user is not None:
            target = user.target_date
    old = None
    if user_id is None:
        old = (session.get(_SESSION_PLAN_KEY) or {}).get("blocks", [])
    else:
        ua = _models()
        row = ua.DailyPlan.query.filter_by(
            user_id=user_id, plan_date=today).first()
        old = (row.payload or {}).get("blocks", []) if row else []
    plan = engine.build_plan(snap, minutes=minutes, target_date=target,
                             today=today, role=role)
    _carry_done(old, plan["blocks"])
    if user_id is None:
        session[_SESSION_PLAN_KEY] = plan
    else:
        ua = _models()
        row = ua.DailyPlan.query.filter_by(
            user_id=user_id, plan_date=today).first()
        if row is None:
            row = ua.DailyPlan(user_id=user_id, plan_date=today,
                               status="active", payload=plan)
            ua.db.session.add(row)
        else:
            row.payload = plan
            row.status = ("completed" if plan["blocks"]
                          and all(b.get("done") for b in plan["blocks"])
                          else "active")
        ua.db.session.commit()
    return jsonify({"ok": True, "plan": plan})


@plan_bp.route("/api/plan/block/<int:index>/done", methods=["POST"])
def plan_block_done(index: int):
    today = _today_ist()
    user_id = current_user.id if current_user.is_authenticated else None
    body = _json_body()
    minutes = engine.validate_minutes(body.get("minutes"))
    role = _role_or_default(body.get("role"))
    plan = _get_or_build_plan(user_id, minutes, role, today)
    blocks = plan.get("blocks", [])
    if index < 0 or index >= len(blocks):
        return jsonify({"ok": False, "error": "Unknown plan block."}), 404
    block = blocks[index]
    if block.get("done"):
        return jsonify({"ok": True, "block": block, "duplicate": True,
                        "xp": 0})
    block["done"] = True
    _save_plan(user_id, plan, today)
    xp = 0
    duplicate = False
    if user_id is not None:
        from studybuddy.momentum import (CAREER_XP_ACTIONS,
                                         career_xp_hook)

        hook = career_xp_hook(user_id, "plan_block_done",
                              ref_id=f"plan:{today.isoformat()}:{index}")
        duplicate = bool(hook.get("duplicate"))
        if hook.get("ok") and not duplicate:
            xp = int(CAREER_XP_ACTIONS["plan_block_done"][1])
    return jsonify({"ok": True, "block": block, "duplicate": duplicate,
                    "xp": xp})


@plan_bp.route("/api/plan/diagnostic", methods=["GET"])
def plan_diagnostic():
    today = _today_ist()
    user_id = current_user.id if current_user.is_authenticated else None
    snap = _mastery_snapshot(user_id)
    spec = engine.diagnostic_spec(snap, seed=_diagnostic_seed(user_id, today))
    questions = _sample_diagnostic(spec, _diagnostic_seed(user_id, today))
    if len(questions) < _DIAGNOSTIC_TOTAL:
        # A thin bank must never silently shrink the diagnostic: fail
        # loudly (500s are never hidden) with a plain message.
        return jsonify({"ok": False,
                        "error": "Diagnostic questions unavailable — "
                                 "please try again later."}), 503
    session[_SESSION_DIAGNOSTIC_KEY] = {
        "questions": questions,
        "date": today.isoformat(),
    }
    return jsonify({"ok": True, "questions": questions,
                    "total": len(questions),
                    "note": "DSA and interview items are self-reported — "
                            "answer honestly; practice data replaces this "
                            "baseline as you work."})


@plan_bp.route("/api/plan/diagnostic/submit", methods=["POST"])
def plan_diagnostic_submit():
    from studybuddy import aptitude_test
    from studybuddy.skill_quizzes import get_question, grade_quiz

    today = _today_ist()
    user_id = current_user.id if current_user.is_authenticated else None
    stored = session.get(_SESSION_DIAGNOSTIC_KEY) or {}
    if stored.get("date") != today.isoformat() or not stored.get("questions"):
        return jsonify({"ok": False,
                        "error": "Start the diagnostic first — "
                                 "it expires at the end of the day."}), 400
    body = _json_body()
    answers = body.get("answers") or {}
    self_report = body.get("self_report") or {}
    if not isinstance(answers, dict) or not isinstance(self_report, dict):
        return jsonify({"ok": False, "error": "Bad submission."}), 400
    questions = stored["questions"]
    aggregates: dict[str, dict] = {}
    self_reported_keys: set[str] = set()

    def _add(topic_key: str, correct: bool, self_reported: bool = False):
        slot = aggregates.setdefault(topic_key, {"attempts": 0, "correct": 0})
        slot["attempts"] += 1
        if correct:
            slot["correct"] += 1
        if self_reported:
            self_reported_keys.add(topic_key)

    quiz_questions = []
    quiz_answers = {}
    for q in questions:
        if q.get("kind") != "quiz":
            continue
        full = get_question(q["id"])
        if full is None:
            continue
        quiz_questions.append(full)
        if q["id"] in answers:
            quiz_answers[q["id"]] = answers[q["id"]]
    if quiz_questions:
        _results, summary = grade_quiz(quiz_questions, quiz_answers)
        for result in _results:
            _add(f"quiz:{result['skill']}", bool(result["correct"]))
    for q in questions:
        if q.get("kind") != "aptitude":
            continue
        chosen = answers.get(q["id"])
        result = aptitude_test.check_answer(q["id"], chosen)
        _add(q["topic_key"], bool(result and result.get("correct")))
    for q in questions:
        if q.get("kind") not in ("dsa", "interview"):
            continue
        value = str(self_report.get(q["id"]) or "").strip().lower()
        # Self-report mapping (labelled on the mastery row): "solved" /
        # "ready" = can do it; anything else = cannot yet. Attempted and
        # not-yet both score 0 — the distinction is kept in the payload
        # the user saw, not in the mastery number.
        _add(q["topic_key"], value in ("solved", "ready"), True)
    if not aggregates:
        return jsonify({"ok": False,
                        "error": "No answers received."}), 400
    now = datetime.now(IST)
    if user_id is None:
        stored_mastery = session.get(_SESSION_MASTERY_KEY) or {}
        for key, agg in aggregates.items():
            stored_mastery[key] = {
                "attempts": agg["attempts"],
                "correct": agg["correct"],
                "last_practised": today.isoformat(),
                "source": "diagnostic",
                "self_reported": key in self_reported_keys,
            }
        session[_SESSION_MASTERY_KEY] = stored_mastery
        session.pop(_SESSION_DIAGNOSTIC_KEY, None)
        return jsonify({"ok": True, "guest": True,
                        "topics": _public_aggregates(aggregates)})
    ua = _models()
    for key, agg in aggregates.items():
        row = ua.TopicMastery.query.filter_by(
            user_id=user_id, topic_key=key, source="diagnostic").first()
        mastery = (agg["correct"] / agg["attempts"]
                   if agg["attempts"] else None)
        if row is None:
            row = ua.TopicMastery(
                user_id=user_id, topic_key=key, source="diagnostic")
            ua.db.session.add(row)
        row.attempts = agg["attempts"]
        row.correct = agg["correct"]
        row.last_practised = now
        row.mastery = mastery
        row.self_reported = key in self_reported_keys
    ua.db.session.commit()
    session.pop(_SESSION_DIAGNOSTIC_KEY, None)
    xp = 0
    from studybuddy.momentum import CAREER_XP_ACTIONS, career_xp_hook

    hook = career_xp_hook(user_id, "diagnostic_complete",
                          ref_id=f"diagnostic:{today.isoformat()}")
    if hook.get("ok") and not hook.get("duplicate"):
        xp = int(CAREER_XP_ACTIONS["diagnostic_complete"][1])
    return jsonify({"ok": True, "xp": xp,
                    "topics": _public_aggregates(aggregates)})


def _public_aggregates(aggregates: dict[str, dict]) -> list[dict]:
    out = []
    for key in sorted(aggregates):
        agg = aggregates[key]
        out.append({
            "topic_key": key,
            "attempts": agg["attempts"],
            "correct": agg["correct"],
            "mastery": (round(agg["correct"] / agg["attempts"], 3)
                        if agg["attempts"] else None),
        })
    return out


@plan_bp.route("/api/plan/readiness", methods=["GET"])
def plan_readiness():
    denied = _deny_anonymous()
    if denied:
        return denied
    today = _today_ist()
    user_id = current_user.id
    snap = _mastery_snapshot(user_id)
    ua = _models()
    user = ua.db.session.get(ua.User, user_id)
    minutes = engine.validate_minutes(
        user.daily_minutes if user is not None else None)
    plan = _get_or_build_plan(user_id, minutes, "sde", today)
    return jsonify({
        "ok": True,
        "readiness": engine.readiness_summary(snap, role="sde"),
        "next_block": engine.next_block(plan),
        "plan_url": "/plan",
    })


@plan_bp.route("/api/plan/preferences", methods=["POST"])
def plan_preferences():
    denied = _deny_anonymous()
    if denied:
        return denied
    body = _json_body()
    target_raw = (body.get("target_date") or "").strip()
    minutes_raw = body.get("daily_minutes")
    target = None
    if target_raw:
        try:
            target = date.fromisoformat(target_raw)
        except ValueError:
            return jsonify({"ok": False,
                            "error": "Use a YYYY-MM-DD date."}), 400
        if target < _today_ist():
            return jsonify({"ok": False,
                            "error": "Pick a future date."}), 400
    minutes = None
    if minutes_raw not in (None, ""):
        try:
            minutes_int = int(minutes_raw)
        except (TypeError, ValueError):
            return jsonify({"ok": False,
                            "error": "Daily minutes must be 15, 30 or 60."}), 400
        if minutes_int not in engine.TIME_TO_BLOCKS:
            return jsonify({"ok": False,
                            "error": "Daily minutes must be 15, 30 or 60."}), 400
        minutes = minutes_int
    ua = _models()
    user = ua.db.session.get(ua.User, current_user.id)
    if user is None:
        return jsonify({"ok": False, "error": "Login required."}), 401
    user.target_date = target
    user.daily_minutes = minutes
    ua.db.session.commit()
    return jsonify({"ok": True,
                    "target_date": target.isoformat() if target else None,
                    "daily_minutes": minutes})


def register_plan_bp(app, limiter=None):
    """Register the blueprint + per-user rate limits (ultimate pattern)."""
    app.register_blueprint(plan_bp)
    if limiter is not None:
        for endpoint, limit in (
                ("plan.plan_replan", "30 per hour"),
                ("plan.plan_block_done", "60 per hour"),
                ("plan.plan_diagnostic", "10 per hour"),
                ("plan.plan_diagnostic_submit", "10 per hour"),
                ("plan.plan_readiness", "60 per hour"),
                ("plan.plan_preferences", "30 per hour")):
            view = app.view_functions.get(endpoint)
            if view is not None:
                app.view_functions[endpoint] = limiter.limit(limit)(view)
