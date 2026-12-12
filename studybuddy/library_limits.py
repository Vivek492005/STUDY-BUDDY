"""Per-user research library storage cap.

Founder-approved 2026-12-12: 50 documents + 5,000,000 total stored
characters (~5 MB of extracted text) per user, whichever hits first.
A normal paper is 50-80k characters, so this allows roughly 60-100
papers while bounding a full 50-student cohort to about half of the
0.5 GB Neon free tier.

Char usage is summed from StudyDoc.char_count (already stored per doc
at creation), so the check is one aggregate query and never loads
chunk JSON. No schema change needed.

Both limits are env-overridable (LIBRARY_MAX_DOCS / LIBRARY_MAX_CHARS),
following the llm_ledger env pattern; invalid values fall back to the
defaults.
"""

import os

from sqlalchemy import func

from app.extensions import db

DEFAULT_LIBRARY_MAX_DOCS = 50
DEFAULT_LIBRARY_MAX_CHARS = 5_000_000


def _env_positive_int(name, default):
    try:
        value = int(os.getenv(name, "") or default)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def library_max_docs():
    return _env_positive_int("LIBRARY_MAX_DOCS", DEFAULT_LIBRARY_MAX_DOCS)


def library_max_chars():
    return _env_positive_int("LIBRARY_MAX_CHARS", DEFAULT_LIBRARY_MAX_CHARS)


def library_usage(study_doc_model, user_id):
    """Return (doc_count, total_chars) for a user's library."""
    count, chars = db.session.query(
        func.count(study_doc_model.id),
        func.coalesce(func.sum(study_doc_model.char_count), 0),
    ).filter(study_doc_model.user_id == user_id).one()
    return int(count or 0), int(chars or 0)


def library_limit_error(study_doc_model, user_id, incoming_chars=0):
    """Return an honest error message if adding a doc would breach
    the cap, else None. incoming_chars is the new doc's char count
    (0 when unknown yet, e.g. a pre-upload doc-count check)."""
    max_docs = library_max_docs()
    max_chars = library_max_chars()
    count, chars = library_usage(study_doc_model, user_id)
    if count >= max_docs or chars + max(0, incoming_chars) > max_chars:
        return (
            f"Library limit reached ({max_docs} documents / "
            f"{max_chars:,} characters). Delete an old document to "
            "add a new one."
        )
    return None
