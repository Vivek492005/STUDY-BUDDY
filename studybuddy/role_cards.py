"""Role cards for the career-discovery result page (Phase 2).

One honest source, never pretending to be live openings:
data/role_cards.json — curated role-exploration cards (title, cluster,
skills, description). No company, no salary, no "hiring now" claims.

(Batch D, 2026-12-12: job titles from the old data/jobs.csv used to
pad these lists; that file was fictional US postings and has been
deleted, so curated cards are now the only source.)
"""

from __future__ import annotations

import json
import os
from functools import lru_cache

_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "data")

@lru_cache(maxsize=1)
def _load_curated() -> list[dict]:
    path = os.path.join(_DATA_DIR, "role_cards.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    cards = data.get("cards") if isinstance(data, dict) else None
    if not isinstance(cards, list):
        return []
    out = []
    for c in cards:
        if not isinstance(c, dict) or not c.get("title") or not c.get("cluster"):
            continue
        out.append({
            "title": str(c["title"])[:120],
            "cluster": str(c["cluster"]),
            "skills": [str(s)[:60] for s in (c.get("skills") or [])[:8]
                       if isinstance(s, str)],
            "description": str(c.get("description") or "")[:400],
            "source": "curated",
        })
    return out


def role_cards_for_cluster(cluster_id: str, limit: int = 12) -> list[dict]:
    """Up to `limit` curated role cards for one cluster. Never raises."""
    try:
        cards = [dict(c) for c in _load_curated()
                 if c["cluster"] == cluster_id]
        return cards[:limit]
    except Exception:
        return []


def role_cards_for_clusters(cluster_ids, per_cluster: int = 12) -> dict:
    """{cluster_id: [cards]} for each id. Never raises."""
    try:
        return {cid: role_cards_for_cluster(cid, limit=per_cluster)
                for cid in cluster_ids}
    except Exception:
        return {}


def enrich_cluster(cluster: dict, per_cluster: int = 12) -> dict:
    """Add handoff fields to one assessment result cluster dict:
    roadmap_url / quiz_url (None when no real page exists — never a dead
    link) and role_cards. Returns the same dict (mutated). Never raises."""
    try:
        from studybuddy.career_assessment import CLUSTER_HANDOFFS
        hands = CLUSTER_HANDOFFS.get(cluster.get("id") or {}, {})
        skill = hands.get("roadmap_skill")
        cluster["roadmap_url"] = (f"/learn/roadmaps/{skill}"
                                  if skill else None)
        cluster["roadmap_skill"] = skill
        quiz = hands.get("quiz_skill")
        cluster["quiz_url"] = "/learn/quizzes" if quiz else None
        cluster["quiz_skill"] = quiz
        cluster["role_cards"] = role_cards_for_cluster(
            cluster.get("id") or "", limit=per_cluster)
    except Exception:
        cluster.setdefault("roadmap_url", None)
        cluster.setdefault("quiz_url", None)
        cluster.setdefault("role_cards", [])
    return cluster


def enrich_clusters(clusters, per_cluster: int = 12) -> list[dict]:
    """Enrich every cluster in a result list. Never raises."""
    try:
        return [enrich_cluster(dict(c), per_cluster=per_cluster)
                for c in (clusters or []) if isinstance(c, dict)]
    except Exception:
        return list(clusters or [])
