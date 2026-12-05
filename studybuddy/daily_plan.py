"""Adaptive Daily Plan engine — "Today's Plan" (Phase 1 + Phase 2).

Pure logic: no Flask, no database, no network, no LLM. It turns a
per-topic mastery snapshot into a deterministic daily plan (same inputs
-> same plan), a readiness summary, and a diagnostic spec. The routes in
studybuddy/plan_routes.py own all persistence (DailyPlan / TopicMastery
rows, session plans for guests) and translate the engine's topic keys
into real bank data.

Honesty rules (non-negotiable, mirror the Lab's):
- Blocks carry COUNTS (problems / questions), never minutes. The
  "I have X minutes" input maps to a block count through TIME_TO_BLOCKS,
  a fixed table that is shown to the user, not hidden.
- Mastery unknown is "not assessed", never 0%. Unknown topics are
  scheduled as a short ASSESSMENT slice, not drilled as if weak.
- Readiness is always reported WITH its coverage basis ("based on N of
  M topics attempted"), never as a bare percentage.
- Every block carries a one-line reason naming the factor that picked
  it, so the "why" is never invented copy.
- Topics are eligible only when their prerequisites show at least one
  attempt. Blocked topics are listed (top 2 by weight) with the reason,
  never silently dropped.
"""

from __future__ import annotations

from datetime import date
from typing import Any

# --- Time budget: minutes the user says they have -> block count. -------
# Disclosed to the user on the plan page; the engine never invents a
# per-block minute figure.
TIME_TO_BLOCKS = {15: 1, 30: 2, 60: 4}
TIME_TABLE_NOTE = "15 minutes → 1 block · 30 minutes → 2 blocks · 60 minutes → 4 blocks"
DEFAULT_MINUTES = 60
MAX_BLOCKS = 6
MIN_BLOCKS = 1

# --- Scoring weights (static, stored in code, per the design doc). -------
# score = 0.35*weight + 0.30*weakness + 0.20*forgetting + 0.15*coverage
_W_WEIGHT = 0.35
_W_WEAKNESS = 0.30
_W_FORGETTING = 0.20
_W_COVERAGE = 0.15

# Category weight per goal role. Roles not listed fall back to "sde".
ROLE_WEIGHTS: dict[str, dict[str, float]] = {
    "sde": {"dsa": 0.90, "quiz": 0.75, "aptitude": 0.80,
            "interview": 0.85, "review": 0.60},
    "backend-dev": {"dsa": 0.90, "quiz": 0.75, "aptitude": 0.80,
                    "interview": 0.85, "review": 0.60},
    "frontend-dev": {"dsa": 0.70, "quiz": 0.85, "aptitude": 0.75,
                     "interview": 0.85, "review": 0.60},
    "data-analyst": {"dsa": 0.55, "quiz": 0.80, "aptitude": 0.90,
                     "interview": 0.85, "review": 0.60},
    "data-scientist": {"dsa": 0.70, "quiz": 0.85, "aptitude": 0.85,
                       "interview": 0.85, "review": 0.60},
    "ml-engineer": {"dsa": 0.70, "quiz": 0.90, "aptitude": 0.80,
                    "interview": 0.85, "review": 0.60},
    "devops-engineer": {"dsa": 0.60, "quiz": 0.85, "aptitude": 0.80,
                        "interview": 0.80, "review": 0.60},
    "qa-automation": {"dsa": 0.65, "quiz": 0.85, "aptitude": 0.80,
                      "interview": 0.80, "review": 0.60},
}

# Per-topic overrides on top of the category weight.
TOPIC_WEIGHT_OVERRIDES: dict[str, float] = {
    "dsa:arrays": 0.95,
    "dsa:dynamic-programming": 0.92,
    "dsa:dfs-bfs": 0.90,
    "quiz:python": 0.85,
    "quiz:sql": 0.85,
    "quiz:dsa": 0.90,
    "aptitude:quantitative": 0.85,
}

# --- Topic catalog --------------------------------------------------------
# DSA pattern names mirror studybuddy/dsa_practice._PATTERNS exactly
# (tests/test_daily_plan.py asserts the names match, so a bank rename
# breaks loudly instead of drifting silently). The second element is
# the /dsa?topic= filter value; "" means the pattern has no classic-bank
# topic and links to the A2Z sheet instead.
DSA_PATTERNS: list[tuple[str, str]] = [
    ("Sliding Window", "sliding-window"),
    ("Two Pointers", "two-pointers"),
    ("Binary Search", "searching"),
    ("DFS / BFS", "dfs"),
    ("Dynamic Programming", "dynamic programming"),
    ("Greedy", "greedy"),
    ("Heap", "heaps"),
    ("Stack / Queue", "stacks"),
    ("Hashing", "hash maps"),
    ("Linked List", "linked lists"),
    ("Recursion / Backtracking", "recursion"),
    ("Sorting", "sorting"),
    ("Bit Manipulation", ""),  # A2Z step only; no classic-bank topic
    ("Graphs Advanced", "dijkstra"),
]

# Quiz skill ids mirror studybuddy/skill_quizzes.quiz_skills() (asserted
# in tests). Aptitude categories mirror studybuddy/aptitude_test.
# Interview categories mirror data/interview_questions.json.
QUIZ_SKILLS: list[str] = [
    "agentic-ai", "computer-vision", "cpp", "data-analysis", "dsa",
    "generative-ai", "git-github", "html-css", "java", "javascript",
    "linux", "machine-learning", "mlops", "nlp", "nodejs", "python",
    "react", "reinforcement-learning", "sql", "statistics",
    "system-design", "typescript",
]
APTITUDE_CATEGORIES: list[str] = ["quantitative", "logical", "verbal"]
INTERVIEW_CATEGORIES: list[str] = [
    "dsa", "technical", "behavioral", "system_design", "hr", "puzzles",
]

# Prerequisites, DSA only in Phase 1+2: a topic is eligible only once
# its prerequisite shows at least one attempt. Everything else is a
# root and always eligible, so a brand-new user can always start.
DSA_PREREQUISITES: dict[str, list[str]] = {
    "dsa:dynamic-programming": ["dsa:recursion-backtracking"],
    "dsa:graphs-advanced": ["dsa:dfs-bfs"],
    "dsa:heap": ["dsa:sorting"],
    "dsa:binary-search": ["dsa:sorting"],
}

# Learning order, used ONLY as a tie-break when scores are equal (a
# brand-new user has identical scores everywhere, so without this the
# plan would start with whatever sorts first alphabetically — "Bit
# Manipulation"). DSA order follows the A2Z sheet's progression;
# quiz order puts the core placement skills first.
DSA_ORDER: list[str] = [
    "Sorting", "Hashing", "Two Pointers", "Sliding Window",
    "Stack / Queue", "Linked List", "Recursion / Backtracking",
    "Binary Search", "Heap", "Greedy", "Bit Manipulation",
    "DFS / BFS", "Graphs Advanced", "Dynamic Programming",
]
QUIZ_ORDER: list[str] = [
    "python", "dsa", "sql", "java", "javascript", "cpp",
    "data-analysis", "machine-learning", "git-github", "html-css",
    "linux", "statistics", "system-design", "typescript", "react",
    "nodejs", "nlp", "computer-vision", "generative-ai", "agentic-ai",
    "mlops", "reinforcement-learning",
]
APTITUDE_ORDER: list[str] = ["quantitative", "logical", "verbal"]
INTERVIEW_ORDER: list[str] = [
    "behavioral", "technical", "dsa", "hr", "system_design", "puzzles",
]

# Slice sizes: (practice count, assessment count, unit).
CATEGORY_SLICES: dict[str, tuple[int, int, str]] = {
    "dsa": (5, 3, "problems"),
    "quiz": (10, 5, "questions"),
    "aptitude": (10, 5, "questions"),
    "interview": (5, 3, "questions"),
    "review": (10, 10, "questions"),
}


def slugify_pattern(name: str) -> str:
    """'DFS / BFS' -> 'dfs-bfs' (matches the dsa topic-key scheme)."""
    out = []
    for ch in name.lower():
        if ch.isalnum():
            out.append(ch)
        elif out and out[-1] != "-":
            out.append("-")
    return "".join(out).strip("-")


def _humanize(skill: str) -> str:
    return skill.replace("-", " ").replace("_", " ").title()


def _topic_url(category: str, key: str, pattern_topic: str = "") -> str:
    if category == "dsa":
        if pattern_topic:
            return f"/dsa?topic={pattern_topic}"
        return "/dsa/a2z"
    if category == "quiz":
        return "/learn/quizzes"
    if category == "aptitude":
        return "/aptitude"
    if category == "interview":
        return "/interview"
    return "/learn/quizzes/mistakes"


def build_catalog(role: str = "sde") -> list[dict[str, Any]]:
    """The full topic universe the plan can schedule, for a goal role.

    Each topic: key, category, label, weight, prereqs, url, slice sizes.
    Deterministic; role only changes weights.
    """
    weights = ROLE_WEIGHTS.get(role or "sde", ROLE_WEIGHTS["sde"])
    catalog: list[dict[str, Any]] = []
    for name, topic_filter in DSA_PATTERNS:
        slug = slugify_pattern(name)
        key = f"dsa:{slug}"
        catalog.append({
            "key": key, "category": "dsa", "label": name,
            "weight": TOPIC_WEIGHT_OVERRIDES.get(key, weights["dsa"]),
            "prereqs": DSA_PREREQUISITES.get(key, []),
            "url": _topic_url("dsa", key, topic_filter),
            "order": DSA_ORDER.index(name),
        })
    for skill in QUIZ_SKILLS:
        key = f"quiz:{skill}"
        catalog.append({
            "key": key, "category": "quiz", "label": _humanize(skill),
            "weight": TOPIC_WEIGHT_OVERRIDES.get(key, weights["quiz"]),
            "prereqs": [],
            "url": _topic_url("quiz", key),
            "order": 100 + QUIZ_ORDER.index(skill),
        })
    for category in APTITUDE_CATEGORIES:
        key = f"aptitude:{category}"
        catalog.append({
            "key": key, "category": "aptitude",
            "label": f"Aptitude — {_humanize(category)}",
            "weight": TOPIC_WEIGHT_OVERRIDES.get(key, weights["aptitude"]),
            "prereqs": [],
            "url": _topic_url("aptitude", key),
            "order": 200 + APTITUDE_ORDER.index(category),
        })
    for category in INTERVIEW_CATEGORIES:
        key = f"interview:{category}"
        catalog.append({
            "key": key, "category": "interview",
            "label": f"Interview — {_humanize(category)}",
            "weight": TOPIC_WEIGHT_OVERRIDES.get(key, weights["interview"]),
            "prereqs": [],
            "url": _topic_url("interview", key),
            "order": 300 + INTERVIEW_ORDER.index(category),
        })
    return catalog


def mastery_value(mastery: dict[str, Any] | None) -> float | None:
    """Mastery 0..1 from a snapshot, or None when not assessed."""
    if not mastery:
        return None
    attempts = int(mastery.get("attempts") or 0)
    if attempts <= 0:
        return None
    correct = int(mastery.get("correct") or 0)
    value = correct / attempts
    return max(0.0, min(1.0, value))


def _days_since(last: date | None, today: date) -> int | None:
    if last is None:
        return None
    try:
        return max(0, (today - last).days)
    except (TypeError, AttributeError):
        return None


def validate_minutes(value: Any) -> int:
    """Coerce a time budget to 15/30/60; anything else -> default."""
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return DEFAULT_MINUTES
    return minutes if minutes in TIME_TO_BLOCKS else DEFAULT_MINUTES


def score_topic(
    topic: dict[str, Any],
    mastery: dict[str, Any] | None,
    *,
    today: date,
    target_date: date | None = None,
    role: str = "sde",
) -> dict[str, Any]:
    """Score one topic. Returns {score, factor, reason, kind}.

    kind is "assess" when the topic is unassessed (short slice, first
    check) and "practice" otherwise.
    """
    weight = float(topic["weight"])
    attempts = int((mastery or {}).get("attempts") or 0)
    value = mastery_value(mastery)
    if value is None:
        weakness = 0.5
        kind = "assess"
    else:
        weakness = 1.0 - value
        kind = "practice"
    last = (mastery or {}).get("last_practised")
    days = _days_since(last, today) if isinstance(last, date) else None
    forgetting = 0.0
    if days is not None:
        forgetting = min(days / 30.0, 1.0)
        if target_date is not None:
            days_left = (target_date - today).days
            if 0 <= days_left <= 30:
                forgetting = min(forgetting * 1.5, 1.0)
    coverage = 1.0 if attempts == 0 else 0.0
    parts = {
        "weight": _W_WEIGHT * weight,
        "weakness": _W_WEAKNESS * weakness,
        "forgetting": _W_FORGETTING * forgetting,
        "coverage": _W_COVERAGE * coverage,
    }
    factor = max(parts, key=lambda k: (parts[k], k))
    label = topic["label"]
    if factor == "weakness" and value is not None:
        reason = f"Weakest so far — {round(value * 100)}% correct in {label}"
    elif factor == "weakness":
        reason = f"Not assessed yet — first check of {label}"
    elif factor == "forgetting" and days is not None:
        reason = f"Not practised in {days} day{'s' if days != 1 else ''} — {label}"
    elif factor == "coverage":
        reason = f"New area — no attempts yet in {label}"
    else:
        reason = f"Counts heavily for {role} placements — {label}"
    return {
        "score": round(sum(parts.values()), 3),
        "factor": factor,
        "reason": reason,
        "kind": kind,
    }


def _prereqs_met(topic: dict[str, Any],
                 mastery_by_key: dict[str, dict[str, Any]]) -> bool:
    for prereq in topic.get("prereqs", []):
        snap = mastery_by_key.get(prereq) or {}
        if int(snap.get("attempts") or 0) <= 0:
            return False
    return True


def _weakest_assessed(mastery_by_key: dict[str, dict[str, Any]],
                      catalog: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The assessed topic with the lowest mastery, or None."""
    worst = None
    worst_value = None
    for topic in catalog:
        value = mastery_value(mastery_by_key.get(topic["key"]))
        if value is None:
            continue
        if worst_value is None or value < worst_value:
            worst, worst_value = topic, value
    if worst is None or worst_value is None or worst_value >= 0.6:
        return None
    return {"topic": worst, "mastery": worst_value}


def readiness_summary(
    mastery_by_key: dict[str, dict[str, Any]],
    *,
    role: str = "sde",
) -> dict[str, Any]:
    """Readiness WITH its coverage basis — never a bare percentage."""
    catalog = build_catalog(role)
    total = len(catalog)
    assessed = 0
    values: list[float] = []
    for topic in catalog:
        snap = mastery_by_key.get(topic["key"]) or {}
        if int(snap.get("attempts") or 0) > 0:
            assessed += 1
            value = mastery_value(snap)
            if value is not None:
                values.append(value)
    avg = round(sum(values) / len(values), 3) if values else None
    ratio = assessed / total if total else 0.0
    if assessed == 0:
        label = "Not assessed yet"
    elif ratio < 0.25:
        label = "Getting started"
    elif ratio >= 0.85 and avg is not None and avg >= 0.7:
        label = "Ready"
    elif ratio >= 0.6 and avg is not None and avg >= 0.7:
        label = "Almost ready"
    else:
        label = "Building momentum"
    return {
        "label": label,
        "assessed": assessed,
        "total": total,
        "avg_mastery": avg,
        "basis": f"based on {assessed} of {total} topics attempted",
    }


def build_plan(
    mastery_by_key: dict[str, dict[str, Any]],
    *,
    minutes: int = DEFAULT_MINUTES,
    target_date: date | None = None,
    today: date | None = None,
    role: str = "sde",
) -> dict[str, Any]:
    """Build today's plan. Deterministic for the same inputs.

    mastery_by_key: {topic_key: {attempts, correct, last_practised, source}}.
    Returns {blocks, blocked, readiness, minutes, time_table, role,
    generated_on}. Blocks are at most MAX_BLOCKS, at least MIN_BLOCKS
    when any topic is eligible.
    """
    today = today or date.today()
    minutes = validate_minutes(minutes)
    count = TIME_TO_BLOCKS[minutes]
    catalog = build_catalog(role)
    eligible: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for topic in catalog:
        if _prereqs_met(topic, mastery_by_key):
            eligible.append(topic)
        else:
            blocked.append(topic)
    scored = []
    for topic in eligible:
        result = score_topic(topic, mastery_by_key.get(topic["key"]),
                             today=today, target_date=target_date, role=role)
        scored.append((topic, result))
    scored.sort(key=lambda tr: (-tr[1]["score"], tr[0]["order"], tr[0]["key"]))
    # Greedy pick with category mixing: never two blocks of the same
    # category back-to-back while another category is still available.
    blocks: list[dict[str, Any]] = []
    deferred: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for index, (topic, result) in enumerate(scored):
        if len(blocks) >= count:
            break
        later_other_category = any(
            t["category"] != topic["category"]
            for t, _ in scored[index + 1:])
        if (blocks and topic["category"] == blocks[-1]["category"]
                and later_other_category):
            deferred.append((topic, result))
            continue
        blocks.append(_make_block(len(blocks), topic, result))
    for topic, result in deferred:
        if len(blocks) >= count:
            break
        blocks.append(_make_block(len(blocks), topic, result))
    # Review add-on: a weak assessed topic gets a Mistake-Book drill,
    # inside the MAX_BLOCKS cap. (FSRS due-card revision arrives in
    # Phase 3; this is the Phase 1+2 review shape.)
    weak = _weakest_assessed(mastery_by_key, catalog)
    if weak is not None and len(blocks) < MAX_BLOCKS:
        topic = weak["topic"]
        practice_n, _, unit = CATEGORY_SLICES["review"]
        blocks.append({
            "id": len(blocks),
            "kind": "review",
            "category": "review",
            "topic_key": f"review:{topic['key']}",
            "topic_label": f"Review — {topic['label']}",
            "slice_count": practice_n,
            "slice_unit": unit,
            "reason": (f"Weakest assessed area — "
                       f"{round(weak['mastery'] * 100)}% correct in "
                       f"{topic['label']}"),
            "factor": "weakness",
            "url": "/learn/quizzes/mistakes",
            "done": False,
        })
    blocked_note = []
    labels = {t["key"]: t["label"] for t in catalog}
    for topic in sorted(blocked, key=lambda t: -t["weight"])[:2]:
        missing = [labels.get(p, p) for p in topic.get("prereqs", [])]
        blocked_note.append({
            "topic_key": topic["key"],
            "topic_label": topic["label"],
            "reason": ("Needs an attempt first in "
                       + ", ".join(missing) if missing else ""),
        })
    return {
        "blocks": blocks,
        "blocked": blocked_note,
        "readiness": readiness_summary(mastery_by_key, role=role),
        "minutes": minutes,
        "time_table": dict(TIME_TO_BLOCKS),
        "time_table_note": TIME_TABLE_NOTE,
        "role": role,
        "generated_on": today.isoformat(),
    }


def _make_block(index: int, topic: dict[str, Any],
                result: dict[str, Any]) -> dict[str, Any]:
    practice_n, assess_n, unit = CATEGORY_SLICES[topic["category"]]
    count = assess_n if result["kind"] == "assess" else practice_n
    return {
        "id": index,
        "kind": result["kind"],
        "category": topic["category"],
        "topic_key": topic["key"],
        "topic_label": topic["label"],
        "slice_count": count,
        "slice_unit": unit,
        "reason": result["reason"],
        "factor": result["factor"],
        "url": topic["url"],
        "done": False,
    }


def diagnostic_spec(
    mastery_by_key: dict[str, dict[str, Any]],
    *,
    seed: str = "",
    role: str = "sde",
) -> dict[str, Any]:
    """Which slices the diagnostic draws — deterministic, seed-stable.

    Total 14 questions: 5 quiz + 5 aptitude + 2 DSA + 2 interview.
    Unassessed skills/categories come first, then the weakest; ties break
    by key so the same inputs always yield the same spec. ``seed`` is
    accepted for the caller's question sampling (a fresh set per day);
    the spec itself does not depend on it.
    """
    catalog = build_catalog(role)
    by_category: dict[str, list[dict[str, Any]]] = {}
    for topic in catalog:
        by_category.setdefault(topic["category"], []).append(topic)

    def _ranked(category: str) -> list[dict[str, Any]]:
        topics = by_category.get(category, [])
        def _key(topic: dict[str, Any]) -> tuple[int, float, int, str]:
            snap = mastery_by_key.get(topic["key"]) or {}
            attempts = int(snap.get("attempts") or 0)
            value = mastery_value(snap)
            return (0 if attempts == 0 else 1,
                    value if value is not None else 0.5,
                    topic["order"],
                    topic["key"])
        return sorted(topics, key=_key)

    def _split(total: int, n: int) -> list[int]:
        base, extra = divmod(total, n)
        return [base + (1 if i < extra else 0) for i in range(n)]

    quiz = _ranked("quiz")[:3]
    quiz_spec = [{"skill": t["key"].split(":", 1)[1], "count": c}
                 for t, c in zip(quiz, _split(5, len(quiz)), strict=True)]
    apt = _ranked("aptitude")[:3]
    apt_spec = [{"category": t["key"].split(":", 1)[1], "count": c}
                for t, c in zip(apt, _split(5, len(apt)), strict=True)]
    dsa = [t for t in _ranked("dsa")
           if _prereqs_met(t, mastery_by_key)][:2]
    dsa_spec = [{"pattern": t["label"], "pattern_key": t["key"], "count": 1}
                for t in dsa]
    interview = _ranked("interview")[:2]
    iv_spec = [{"category": t["key"].split(":", 1)[1], "count": 1}
               for t in interview]
    # The spec is seed-stable by construction (ranked picks, key
    # tie-breaks). The seed is used downstream when sampling the actual
    # questions, so the same user retakes a fresh set each day.
    total = (sum(s["count"] for s in quiz_spec)
             + sum(s["count"] for s in apt_spec)
             + sum(s["count"] for s in dsa_spec)
             + sum(s["count"] for s in iv_spec))
    return {
        "quiz": quiz_spec,
        "aptitude": apt_spec,
        "dsa": dsa_spec,
        "interview": iv_spec,
        "total": total,
    }


def next_block(plan: dict[str, Any]) -> dict[str, Any] | None:
    """First unfinished block of a plan payload, or None."""
    for block in plan.get("blocks", []):
        if not block.get("done"):
            return block
    return None
