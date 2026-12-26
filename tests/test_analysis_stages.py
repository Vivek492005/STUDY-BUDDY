"""The resume upload wait shows only real progress.

/analyze is one synchronous request, so the browser knows three things:
bytes uploaded, "upload done, server working", and the answer. The old
/resume overlay ticked five named steps on a random 1.5-2.5 s timer, so
it claimed steps the server had not reached. These tests pin the honest
version: three stages driven by static/js/analysis_stages.js, the same
markup on /resume and /try, and a size limit that matches the parser.
"""
import os
import re

import pytest

from studybuddy.parsing import MAX_RESUME_BYTES
from unified_app import create_app

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture()
def client():
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "SECRET_KEY": "test-secret-key",
        "WTF_CSRF_ENABLED": False,
        "RATELIMIT_ENABLED": False,
    })
    return app.test_client()


@pytest.mark.parametrize("path", ["/resume", "/try"])
def test_upload_pages_show_the_three_real_stages(client, path):
    html = client.get(path).get_data(as_text=True)
    stages = re.findall(r'data-stage="(upload|read|done)"', html)
    assert stages == ["upload", "read", "done"], stages
    assert "js/analysis_stages.js" in html
    assert "data-stage-live" in html, "stage changes must reach screen readers"
    # The timed five-step overlay is gone for good.
    assert "loading-step" not in html
    assert "Identifying skills" not in html


def test_resume_wait_is_a_dialog_with_a_way_out(client):
    html = client.get("/resume").get_data(as_text=True)
    m = re.search(r'<div class="sb-wait"[^>]*>', html)
    assert m, "the /resume wait screen must render"
    tag = m.group(0)
    assert 'role="dialog"' in tag and 'aria-modal="true"' in tag
    assert " hidden" in tag, "the wait screen starts hidden"
    assert 'id="sbWaitCancel"' in html


def test_stage_script_never_advances_on_a_timer():
    js = _read("static", "js", "analysis_stages.js")
    # The only timer is the elapsed-seconds counter for step 02.
    assert "setTimeout" not in js
    assert js.count("setInterval(") == 1
    assert "upload.addEventListener('progress'" in js
    assert "upload.addEventListener('load'" in js


def test_size_limit_matches_the_parser_everywhere(client):
    mb = MAX_RESUME_BYTES // (1024 * 1024)
    js = _read("static", "js", "analysis_stages.js")
    assert f"MAX_BYTES: {mb} * 1024 * 1024" in js
    assert f"The limit is {mb} MB" in js
    resume_js = _read("static", "js", "resume_script.js")
    assert f"file.size > {mb} * 1024 * 1024" in resume_js
    assert f"Maximum size is {mb} MB" in resume_js
    try_html = client.get("/try").get_data(as_text=True)
    assert f"up to {mb}&nbsp;MB" in try_html
    assert not re.search(r"up to (?!%d&nbsp;)\d+&nbsp;MB" % mb, try_html)
