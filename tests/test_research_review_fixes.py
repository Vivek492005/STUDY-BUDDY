"""Regression tests — 12 Dec 2026 research-suite deep review fixes.

Trending was permanently stale: its refresh lock file was committed to
the repo, so maybe_refresh could never acquire it; the arXiv query also
lacked sortBy=submittedDate, so "trending" served 2018-2019 papers
under "Live / freshest / refreshed daily" copy.
"""
import os
import time

from studybuddy import trending
from studybuddy.live_data import LOCK_STALE_SECONDS, acquire_lock, release_lock


def test_fresh_lock_blocks_second_acquire(tmp_path):
    lock = str(tmp_path / "x.lock")
    assert acquire_lock(lock) is True
    assert acquire_lock(lock) is False
    release_lock(lock)
    assert acquire_lock(lock) is True


def test_stale_lock_is_stolen(tmp_path):
    lock = tmp_path / "x.lock"
    lock.write_text("1695")  # the committed-lock scenario
    old = time.time() - LOCK_STALE_SECONDS - 60
    os.utime(lock, (old, old))
    assert acquire_lock(str(lock)) is True


def test_arxiv_trending_query_sorts_newest_first(monkeypatch):
    seen = {}

    class FakeResp:
        text = ('<?xml version="1.0"?><feed '
                'xmlns="http://www.w3.org/2005/Atom"></feed>')

    def fake_get(url, params=None, retries=3):
        seen.update(params or {})
        return FakeResp()

    monkeypatch.setattr(trending, "_http_get", fake_get)
    assert trending._arxiv_fetch() == []
    assert seen.get("sortBy") == "submittedDate"
    assert seen.get("sortOrder") == "descending"


def test_trending_page_honest_when_stale(client, monkeypatch):
    monkeypatch.setattr(
        trending, "get_freshness",
        lambda: {"label": "Updated 2026-10-14 — may be stale",
                 "stale": True, "last_updated": "2026-10-14"})
    monkeypatch.setattr(trending, "get_trending", lambda limit=30: [])
    resp = client.get("/research/trending")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Live &mdash;" not in body
    assert "freshest" not in body
    assert "stale" in body


def test_cite_format_requires_title(client):
    resp = client.post("/api/cite/format", json={"meta": {}, "style": "apa"})
    assert resp.status_code == 400
    assert "title" in resp.get_json()["error"]


def test_bibtex_export_requires_title(client):
    resp = client.post("/api/cite/bibtex/export", json={"meta": {}})
    assert resp.status_code == 400
    assert "title" in resp.get_json()["error"]


def test_research_hub_no_invented_stats_or_synthetic_copy(client):
    resp = client.get("/research")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "synthetic performance metrics" not in body
    assert "high-end animations" not in body
