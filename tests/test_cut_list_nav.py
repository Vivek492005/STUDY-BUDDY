"""CUT list (founder-approved 2026-12-12, items 2-8): nav hiding.

Ultimate Lab, Mentors/peer mocks, Momentum, Opportunity radar,
Portfolio builder, Rejection retrospectives/career health, and the
one-shot graders (cover letter, LinkedIn grader, certifications,
career assessment, salary explorer, GitHub/LeetCode cards, benchmark
contribute, standalone communication coach, resume-versions UI) are
hidden from navigation only. Routes/code/data stay live — a
reversible freeze, not a deletion. Research (item 1) is excluded
from this batch and its nav links stay exactly as they were.
"""
import re

from tests.conftest import login, register

# Labels that must no longer appear in the top nav / sidebar.
HIDDEN_LABELS = [
    "Ultimate Lab",
    "Mentors",
    "Peer mock interviews",
    "Momentum",
    "Opportunity radar",
    "Portfolio builder",
    "Rejection retrospectives",
    "Career health review",
    "Communication coach",
    "Certifications",
    "Career discovery",
    "Salary explorer",
]

# Hrefs that must no longer appear in the top nav / sidebar.
HIDDEN_HREFS = [
    "/ultimate/lab",
    "/mentors",
    "/peer",
    "/momentum",
    "/opportunities",
    "/portfolio",
    "/retrospectives",
    "/review",
    "/coach",
    "/learn/certs",
    "/assessment",
    "/salary",
]

# The kept 6 (Resume, Aptitude, Mock Interview + STAR, DSA,
# Learn, Tracker) plus Research, which stays untouched.
KEPT_HREFS = [
    "/resume",
    "/aptitude",
    "/interview",
    "/star",
    "/dsa",
    "/learn",
    "/learn/roadmaps",
    "/learn/quizzes",
    "/tracker",
    "/research",
]

# Direct URLs of hidden features must keep working (freeze).
HIDDEN_ROUTES = [
    "/ultimate/lab",
    "/mentors",
    "/peer",
    "/momentum",
    "/opportunities",
    "/portfolio",
    "/retrospectives",
    "/review",
    "/coach",
    "/learn/certs",
    "/assessment",
    "/salary",
]


def _nav_html(html):
    """Extract the top-nav header + app sidebar, not page content.

    Landing/dashboard body copy still advertises some hidden
    features (founder decision pending); this batch is nav only,
    so assertions must be scoped to the nav surfaces.
    """
    parts = []
    m = re.search(r'<header class="b-nav".*?</header>', html, re.S)
    if m:
        parts.append(m.group(0))
    m = re.search(r'<aside class="sb-side".*?</aside>', html, re.S)
    if m:
        parts.append(m.group(0))
    assert parts, "no nav surface found in page"
    return "\n".join(parts)


def _signed_in(client):
    register(client, email="cutlist@example.com")
    login(client, email="cutlist@example.com")


def test_hidden_items_absent_from_top_nav(client):
    html = client.get("/").get_data(as_text=True)
    nav = _nav_html(html)
    for label in HIDDEN_LABELS:
        assert label not in nav, f"{label!r} still in top nav"
    for href in HIDDEN_HREFS:
        assert f'href="{href}"' not in nav, f"{href} still in top nav"


def test_kept_six_and_research_present_in_top_nav(client):
    html = client.get("/").get_data(as_text=True)
    nav = _nav_html(html)
    for href in KEPT_HREFS:
        assert f'href="{href}"' in nav, f"kept {href} missing from nav"
    # Research dropdown untouched (item 1 excluded from this batch).
    for label in ("Research hub", "Document library",
                  "Literature reviews", "Flashcards"):
        assert label in nav, f"research link {label!r} removed"


def test_hidden_items_absent_from_sidebar(client):
    _signed_in(client)
    # /dsa renders both the top nav and the signed-in sidebar.
    html = client.get("/dsa").get_data(as_text=True)
    nav = _nav_html(html)
    assert 'href="/opportunities"' not in nav
    assert 'href="/portfolio"' not in nav
    assert ">Opportunities<" not in nav
    assert ">Portfolio<" not in nav
    # Sidebar essentials stay.
    for href in ("/dashboard", "/resume", "/interview", "/dsa",
                 "/research", "/learn", "/profile"):
        assert f'href="{href}"' in nav, f"sidebar {href} missing"


def test_hidden_routes_still_live_for_signed_in_user(client):
    """Freeze, not delete: direct URLs must not 404."""
    _signed_in(client)
    for path in HIDDEN_ROUTES:
        resp = client.get(path)
        assert resp.status_code != 404, f"{path} 404s — freeze broken"
        assert resp.status_code < 500, f"{path} -> {resp.status_code}"
