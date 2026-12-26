"""Service worker scope + static asset versioning (Dec 2026).

The worker used to be registered from /static/sw.js, which capped its
scope at /static/: it never controlled a page, and its offline study
pages pointed at routes that do not exist (/flashcards, /quiz). These
tests pin the fix:

- /sw.js is served from the site root (so scope "/" is allowed);
- every url_for('static') URL carries ?v=<content hash>, which is what
  makes the worker's cache-first strategy safe;
- the route prefixes hard-coded in sw.js and manifest.json are real.
"""

import hashlib
import json
import os
import re
from pathlib import Path

from flask import url_for

from studybuddy import traction as traction_mod
from unified_app import TractionEvent

ROOT = Path(__file__).resolve().parent.parent
SW_JS = ROOT / "static" / "sw.js"
MANIFEST = ROOT / "static" / "manifest.json"

STATIC_REF_RE = re.compile(r'(?:href|src)="(/static/[^"]+)"')


def _get_rules(app):
    return {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods}


def test_sw_served_from_site_root(client):
    resp = client.get("/sw.js")
    assert resp.status_code == 200
    assert resp.mimetype in ("text/javascript", "application/javascript")
    assert "no-cache" in resp.headers.get("Cache-Control", "")
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.data == SW_JS.read_bytes()


def test_static_url_carries_content_hash(app):
    expected = hashlib.md5(
        (ROOT / "static" / "css" / "bento.css").read_bytes(),
        usedforsecurity=False,
    ).hexdigest()[:10]
    with app.test_request_context():
        assert url_for("static", filename="css/bento.css") == (
            f"/static/css/bento.css?v={expected}"
        )


def test_version_follows_content_not_mtime(app, tmp_path):
    """A deploy rewrites mtimes; only a content change may change the URL."""
    app.static_folder = str(tmp_path)
    asset = tmp_path / "a.css"
    asset.write_bytes(b"body{color:red}")
    os.utime(asset, ns=(1_000_000_000, 1_000_000_000))
    with app.test_request_context():
        first = url_for("static", filename="a.css")
        os.utime(asset, ns=(2_000_000_000, 2_000_000_000))
        assert url_for("static", filename="a.css") == first
        asset.write_bytes(b"body{color:blue}")
        os.utime(asset, ns=(3_000_000_000, 3_000_000_000))
        second = url_for("static", filename="a.css")
    assert "?v=" in first and "?v=" in second
    assert second != first


def test_missing_or_escaping_files_get_no_version(app):
    with app.test_request_context():
        assert "v=" not in url_for("static", filename="css/does-not-exist.css")
        assert "v=" not in url_for("static", filename="../unified_app.py")


def test_explicit_version_is_kept(app):
    with app.test_request_context():
        assert url_for("static", filename="css/bento.css", v="pinned").endswith(
            "?v=pinned"
        )


def test_pages_register_root_worker_and_version_assets(client):
    for path in ("/", "/login", "/register"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        html = resp.get_data(as_text=True)
        assert "register(\"/sw.js\", { scope: '/' })" in html, path
        assert "/static/sw.js" not in html, path
        refs = STATIC_REF_RE.findall(html)
        assert refs, path
        unversioned = [r for r in refs if "?v=" not in r]
        assert not unversioned, (path, unversioned)


def test_sw_route_prefixes_are_real(app):
    """The offline study pages and auth pages named in sw.js must exist;
    the original worker cached /flashcards and /quiz, which never did."""
    text = SW_JS.read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("const STUDY_PAGES"))
    prefixes = [p.replace("\\/", "/") for p in re.findall(r"\^((?:\\/[\w-]+)+)", line)]
    assert prefixes == ["/learn/quizzes", "/research/flashcards"]
    rules = _get_rules(app)
    for prefix in prefixes + ["/login", "/logout", "/register"]:
        assert prefix in rules, prefix


def test_manifest_shortcuts_point_at_real_routes(app):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert manifest["scope"] == "/"
    rules = _get_rules(app)
    for shortcut in manifest["shortcuts"]:
        assert shortcut["url"] in rules, shortcut


def test_sw_fetch_is_not_an_anonymous_visit(app, client):
    """The browser fetches /sw.js right after the first page load; that
    must not turn a single-page bounce into a counted visitor."""
    traction_mod.clear_traction_cache()
    client.get("/")  # mints sb_anon, records nothing (bot filter)
    client.get("/sw.js")  # carries the cookie, still records nothing
    with app.app_context():
        assert TractionEvent.query.filter_by(event_type="anon_session").count() == 0
    client.get("/")  # a real second page view does count
    with app.app_context():
        assert TractionEvent.query.filter_by(event_type="anon_session").count() == 1
