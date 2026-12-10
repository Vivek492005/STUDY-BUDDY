"""Shared Flask extension objects — ARC-01 extraction from unified_app.py.

These are the *unbound* extension instances. They are initialised against the
app inside ``create_app`` (``init_app``), exactly as before. Importing them
from here instead of ``unified_app`` lets blueprints and helpers use ``db``,
``limiter``, etc. without importing the monolith.
"""

from authlib.integrations.flask_client import OAuth
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect

db = SQLAlchemy()
# ARC-03: Alembic migrations via Flask-Migrate. Initialized in create_app().
migrate = None  # set to Migrate() once flask-migrate is importable
try:
    from flask_migrate import Migrate as _Migrate

    migrate = _Migrate()
except ImportError:  # pragma: no cover - dev without flask-migrate
    pass

login_manager = LoginManager()
csrf = CSRFProtect()


def _rate_limit_key():
    """SEC-04: key by user id when authenticated, else client IP.

    ProxyFix (x_for=1) runs before this, so remote_addr is the real client
    behind Render's single proxy hop — not one global bucket for everyone.
    """
    try:
        from flask_login import current_user

        if current_user.is_authenticated:
            return f"user:{current_user.get_id()}"
    except Exception:
        pass
    return f"ip:{get_remote_address()}"


def _page_view_exempt_from_defaults():
    """P0-5 (Batch B): safe page views skip the default bucket.

    The old global default (200/day + 60/hour per IP, page views and
    static assets included) throttled a whole hostel NAT during a
    campus launch: a few dozen students behind one egress IP burned
    the hour's allowance just loading pages. Safe-method requests to
    non-API paths (pages + static assets) are therefore exempt from
    the *default* limits; they still count against the generous
    application ceiling below. Writes (POST/PUT/PATCH/DELETE) and
    every /api/ request keep the default bucket, and explicit
    per-route limits (auth 10-20/hour, forgot/reset 5-10/hour, write
    endpoints typically 20-60/hour) are unaffected — they always
    applied on top of the defaults and now become the binding limit,
    as intended.
    """
    try:
        from flask import request

        return request.method in ("GET", "HEAD", "OPTIONS") and not (
            request.path.startswith("/api/")
        )
    except Exception:
        return False


# SEC-04: storage from env (memory:// dev/test; Redis in production via
# RATELIMIT_STORAGE_URI).
#
# P0-5 rate-limit shape (Batch B, 2026-12-10) — keyed by user id when
# authenticated, else client IP (see _rate_limit_key):
#   * default_limits 300/hour + 2000/day: writes and /api/ requests
#     without a stricter explicit limit. (Was 60/hour + 200/day on
#     EVERYTHING, page views included — the hostel-NAT wall.)
#   * page-view GETs exempt from defaults (see helper above).
#   * application_limits 12000/hour: one generous ceiling across all
#     routes per key, page views and static assets included, purely
#     as an anti-scraping/abuse backstop (~3.3 req/s sustained from a
#     single IP/user). A launch blast from a shared NAT stays far
#     under it; a scraper hammering the site does not.
# Explicit per-route @limiter.limit decorators are unchanged.
limiter = Limiter(
    key_func=_rate_limit_key,
    default_limits=["300 per hour", "2000 per day"],
    default_limits_exempt_when=_page_view_exempt_from_defaults,
    application_limits=["12000 per hour"],
    storage_uri=(
        __import__("os").environ.get("RATELIMIT_STORAGE_URI") or "memory://"
    ),
    # #13: emit X-RateLimit-Limit/-Remaining/-Reset so API clients can
    # back off politely instead of discovering the limit via a 429.
    headers_enabled=True,
)
oauth = OAuth()  # social login clients (registered per-app in create_app)

__all__ = [
    "db",
    "migrate",
    "login_manager",
    "csrf",
    "limiter",
    "oauth",
    "_rate_limit_key",
    "_page_view_exempt_from_defaults",
]
