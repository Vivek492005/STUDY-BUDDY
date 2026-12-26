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
    """Extract the top-nav header, not page content.

    Landing/dashboard body copy still advertises some hidden
    features (founder decision pending); this batch is nav only,
    so assertions must be scoped to the nav surface. Since the
    one-shell change (Dec 2026) the top nav is the only one: the
    signed-in sidebar (_app_sidebar.html) was removed.
    """
    m = re.search(r'<header class="b-nav".*?</header>', html, re.S)
    assert m, "no nav surface found in page"
    return m.group(0)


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


SIGNED_IN_APP_PAGES = ("/dashboard", "/dsa", "/dsa/a2z", "/dsa/tracker",
                       "/interview", "/research")


def test_signed_in_app_pages_use_the_one_top_nav(client):
    """One shell: the pages that had the sidebar now render only the
    shared top nav, and it still reaches everything the sidebar did."""
    _signed_in(client)
    for path in SIGNED_IN_APP_PAGES:
        html = client.get(path).get_data(as_text=True)
        assert 'class="sb-side"' not in html, f"{path} still has the sidebar"
        assert html.count('<header class="b-nav"') == 1, path
        nav = _nav_html(html)
        assert 'href="/opportunities"' not in nav, path
        assert 'href="/portfolio"' not in nav, path
        assert ">Opportunities<" not in nav, path
        assert ">Portfolio<" not in nav, path
        # Everything the sidebar linked to (Profile via the user's name).
        for href in ("/dashboard", "/resume", "/interview", "/dsa",
                     "/research", "/learn", "/profile"):
            assert f'href="{href}"' in nav, f"{path}: {href} missing from nav"


def test_dashboard_link_marked_current_on_dashboard(client):
    _signed_in(client)
    nav = _nav_html(client.get("/dashboard").get_data(as_text=True))
    assert re.search(r'<a href="/dashboard" class="b-active" aria-current="page">', nav)
    nav = _nav_html(client.get("/dsa").get_data(as_text=True))
    assert 'aria-current="page"' not in nav


def test_research_hub_keeps_site_nav_and_section_tabs(client):
    """The hub used to swap the site nav for its own bar (section links
    only), stranding phone users; now both are present."""
    _signed_in(client)
    html = client.get("/research").get_data(as_text=True)
    assert 'id="research-nav"' not in html
    nav = _nav_html(html)
    assert 'href="/learn"' in nav and 'href="/dsa"' in nav
    tabs = re.search(r'<nav class="sb-subnav".*?</nav>', html, re.S)
    assert tabs, "section tabs missing"
    for section in ("home", "constructor", "deconstructor", "study"):
        assert f'data-section="{section}"' in tabs.group(0), section
    assert 'id="btn-cta"' in tabs.group(0)


def test_hidden_routes_still_live_for_signed_in_user(client):
    """Freeze, not delete: direct URLs must not 404."""
    _signed_in(client)
    for path in HIDDEN_ROUTES:
        resp = client.get(path)
        assert resp.status_code != 404, f"{path} 404s — freeze broken"
        assert resp.status_code < 500, f"{path} -> {resp.status_code}"
