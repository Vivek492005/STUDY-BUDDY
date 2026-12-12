"""Funnel instrumentation (Phase 2 Batch D, 2026-12-12).

The YC review's core finding: ~215 anonymous visitors/week, 3 signups,
0 resumes analysed — and no instrumentation to see where the funnel
breaks. This module records four privacy-respecting events:

- ``try_analyse``  — anonymous /try demo analysis completed
- ``analyse``      — signed-in resume analysis completed
- ``signup``       — new account created (password or Google)
- ``login_return`` — successful login by an existing account

Privacy: event name + timestamp + nullable user_id + an optional
short ``ref`` tag (utm_source/ref, sanitised and capped at 64 chars).
NO resume content, NO email/name, NO IP address, NO user agent.

Recording is best-effort: a failure here must never break the user
request. Every public function swallows its own errors (logged).
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta

log = logging.getLogger(__name__)

FUNNEL_EVENTS = ("try_analyse", "analyse", "signup", "login_return")
_REF_RE = re.compile(r"[^A-Za-z0-9._-]")
REF_MAX_LEN = 64


def sanitize_ref(value) -> str | None:
    """Cap + sanitise an utm_source/ref tag; None when empty."""
    if not value or not isinstance(value, str):
        return None
    cleaned = _REF_RE.sub("", value.strip())[:REF_MAX_LEN]
    return cleaned or None


def ref_from_request(request) -> str | None:
    """utm_source/ref from query string, form, or the Referer query.

    The /try demo POSTs to /analyze, so campaign tags live on the
    /try URL and arrive via the Referer header's query string.
    """
    try:
        for source in (request.args, request.form):
            ref = sanitize_ref(source.get("utm_source") or source.get("ref"))
            if ref:
                return ref
        referer = request.referrer or ""
        if "?" in referer:
            from urllib.parse import parse_qs, urlsplit

            qs = parse_qs(urlsplit(referer).query)
            for key in ("utm_source", "ref"):
                if qs.get(key):
                    return sanitize_ref(qs[key][0])
    except Exception:
        pass
    return None


def record_funnel_event(event: str, user_id: int | None = None,
                        ref: str | None = None) -> bool:
    """Append one funnel event. Never raises; False on any failure."""
    if event not in FUNNEL_EVENTS:
        log.warning("funnel: unknown event %r ignored", event)
        return False
    try:
        from unified_app import FunnelEvent, db

        db.session.add(FunnelEvent(
            event_type=event,
            user_id=user_id,
            ref=sanitize_ref(ref),
            created_at=datetime.now(UTC),
        ))
        db.session.commit()
        return True
    except Exception:
        log.exception("record_funnel_event failed (non-fatal)")
        try:
            from unified_app import db

            db.session.rollback()
        except Exception:
            pass
        return False


def funnel_counts(now: datetime | None = None) -> dict:
    """Per-event counts for the last 7 and 30 days (zero-filled)."""
    from sqlalchemy import func

    from unified_app import FunnelEvent, db

    now = now or datetime.now(UTC)
    out: dict = {}
    for label, days in (("last_7_days", 7), ("last_30_days", 30)):
        since = (now - timedelta(days=days)).replace(tzinfo=None)
        rows = (
            db.session.query(FunnelEvent.event_type, func.count(FunnelEvent.id))
            .filter(FunnelEvent.created_at >= since)
            .group_by(FunnelEvent.event_type)
            .all()
        )
        counts = {event: 0 for event in FUNNEL_EVENTS}
        for event_type, n in rows:
            if event_type in counts:
                counts[event_type] = int(n)
        out[label] = counts
    out["generated_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    return out
