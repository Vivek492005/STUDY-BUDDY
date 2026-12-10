"""Phase 1 Batch B (ops hardening, code-only) regression tests.

P0-5 rate-limit defaults, P0-7 render.yaml, P0-8 traction zero-wall
+ /api/traction tightening, P0-2 login forgot-link/Google mark +
SMTP env docs, P0-4 backup workflow file. Batch A (6e3dd2e) must
not regress — its own suite covers that.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- P0-5
class TestRateLimitShape:
    """Subprocess probe, same rationale as test_phase1_sec04_arc15:
    create_app disables the limiter under TESTING and flask-limiter
    binds header injection to the first app in a process, so the
    production shape (one app, limiter on) needs its own process.
    A dedicated RFC-5737 IP keeps the bucket isolated.
    """

    _PROBE = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
os.environ["OPP_NO_AUTO_REFRESH"] = "1"
from unified_app import create_app
from app.extensions import limiter

app = create_app({"TESTING": True,
                  "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                  "SECRET_KEY": "test-secret-key",
                  "WTF_CSRF_ENABLED": False})
limiter.enabled = True
client = app.test_client()
ip = {"REMOTE_ADDR": "203.0.113.23"}
out = {}
# 75 homepage GETs from one IP: the old 60/hour wall would 429 the
# last 15. Page views are exempt from defaults now (P0-5).
codes = [client.get("/", environ_base=ip).status_code for _ in range(75)]
out["home_codes"] = codes
# Auth POST limit (10/hour) must still bind.
codes = [client.post("/login", data={"email": "nobody@example.com",
                                     "password": "wrong-password"},
                      environ_base=ip).status_code for _ in range(11)]
out["login_codes"] = codes
# /api/traction carries its tightened explicit limit (120/hour).
r = client.get("/api/traction", environ_base=ip)
out["traction_status"] = r.status_code
out["traction_limit"] = r.headers.get("X-RateLimit-Limit")
out["traction_cache"] = r.headers.get("Cache-Control")
print("PROBE_JSON:" + json.dumps(out))
"""

    def _run_probe(self):
        import json
        import os
        import subprocess
        import sys

        result = subprocess.run(
            [sys.executable, "-c", self._PROBE],
            capture_output=True, text=True,
            cwd=os.path.join(os.path.dirname(__file__), ".."),
            timeout=300)
        assert result.returncode == 0, result.stderr[-2000:]
        line = [ln for ln in result.stdout.splitlines()
                if ln.startswith("PROBE_JSON:")]
        assert line, result.stdout[-1000:]
        return json.loads(line[0][len("PROBE_JSON:"):])

    def test_homepage_gets_do_not_hit_old_60_per_hour_wall(self):
        out = self._run_probe()
        assert out["home_codes"] == [200] * 75

    def test_auth_post_limit_still_enforced(self):
        out = self._run_probe()
        assert out["login_codes"][:10] != [429] * 10
        assert out["login_codes"][-1] == 429

    def test_api_traction_tightened_and_cached(self):
        out = self._run_probe()
        assert out["traction_status"] == 200
        assert out["traction_limit"] == "120"
        assert out["traction_cache"] == "public, max-age=60"


def test_page_view_exempt_helper(app):
    from app.extensions import _page_view_exempt_from_defaults

    with app.test_request_context("/", method="GET"):
        assert _page_view_exempt_from_defaults() is True
    with app.test_request_context("/static/css/bento.css", method="GET"):
        assert _page_view_exempt_from_defaults() is True
    with app.test_request_context("/api/traction", method="GET"):
        assert _page_view_exempt_from_defaults() is False
    with app.test_request_context("/login", method="POST"):
        assert _page_view_exempt_from_defaults() is False
    with app.test_request_context("/try", method="POST"):
        assert _page_view_exempt_from_defaults() is False


# ---------------------------------------------------------------- P0-2
def test_login_page_has_forgot_password_link(client):
    html = client.get("/login").get_data(as_text=True)
    assert 'href="/forgot-password"' in html
    assert "Forgot password?" in html


def test_forgot_and_reset_pages_render(client):
    assert client.get("/forgot-password").status_code == 200
    # Invalid token: redirect back to forgot with a flash, never 500.
    resp = client.get("/reset-password/not-a-real-token")
    assert resp.status_code in (200, 302)


def test_google_mark_is_official_g_not_placeholder_text():
    for name in ("login.html", "register.html", "profile.html"):
        html = (ROOT / "templates" / name).read_text(encoding="utf-8")
        # Official four-colour G paths, no fake <text>G</text> mark.
        for colour in ("#FFC107", "#FF3D00", "#4CAF50", "#1976D2"):
            assert colour in html, (name, colour)
        assert "<tspan" not in html, name


def test_env_example_documents_smtp_vars_mailer_reads():
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    mailer = (ROOT / "studybuddy" / "mailer.py").read_text(encoding="utf-8")
    for var in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD",
                "MAIL_FROM", "SMTP_USE_TLS"):
        assert var in mailer  # the names the code actually reads
        assert f"{var}=" in env_example, var
    assert "brevo" in env_example.lower()


# ---------------------------------------------------------------- P0-4
def test_backup_workflow_exists_and_fails_loudly():
    wf = (ROOT / ".github" / "workflows" / "db-backup.yml").read_text(
        encoding="utf-8")
    assert "schedule:" in wf and "cron:" in wf
    assert "secrets.DATABASE_URL" in wf
    assert "secrets.BACKUP_PASSPHRASE" in wf
    assert "::error::" in wf and "exit 1" in wf  # loud, never silent
    assert "pg_dump" in wf and "gpg" in wf and "AES256" in wf
    assert "upload-artifact" in wf and "retention-days: 30" in wf
    # No real connection string may ever live in the workflow.
    assert "postgresql://" not in wf and "postgres://" not in wf
    assert "neon.tech" not in wf


def test_dr_runbook_does_not_claim_unactivated_backup():
    dr = (ROOT / "docs" / "runbooks" / "dr.md").read_text(encoding="utf-8")
    assert "db-backup.yml" in dr
    assert "not yet activated" in dr
    assert "no verified backup" in dr
