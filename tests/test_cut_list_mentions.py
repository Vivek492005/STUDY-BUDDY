"""CUT list follow-up (founder-approved 2026-12-12): mention cleanup.

After items 2-8 were hidden from nav (test_cut_list_nav.py), the
founder approved removing the remaining mentions of hidden features
from the landing JSON-LD/cards, Learn hub, Tracker header, and the
dashboard/history page. One exception: the LinkedIn grader section
inside the Resume page STAYS. Hide-only freeze continues — direct
URLs of hidden features keep working (covered by the nav test).
"""
from tests.conftest import login, register


def _signed_in(client):
    register(client, email="mentions@example.com")
    login(client, email="mentions@example.com")


def test_landing_has_no_hidden_feature_mentions(client):
    html = client.get("/").get_data(as_text=True)
    for gone in ("Ultimate Lab", "certification guides",
                 "communication coaching", "save versions per role",
                 "91 tools"):
        assert gone not in html, f"{gone!r} still on landing page"


def test_learn_hub_has_no_certification_mentions(client):
    html = client.get("/learn").get_data(as_text=True)
    assert "certification" not in html.lower()
    assert "/learn/certs" not in html
    # Kept tracks still present.
    assert "/learn/roadmaps" in html
    assert "/learn/quizzes" in html


def test_tracker_header_has_no_retrospectives_link(client):
    _signed_in(client)
    html = client.get("/tracker").get_data(as_text=True)
    assert "Rejection retrospectives" not in html
    assert "/retrospectives" not in html


def test_dashboard_has_no_hidden_feature_sections(client):
    _signed_in(client)
    html = client.get("/dashboard").get_data(as_text=True)
    for gone in ("Your momentum", "Rejoin Momentum",
                 "LinkedIn Grading Reports", "Career Assessments",
                 "Cover Letters", "Communication Coach",
                 "certification"):
        assert gone.lower() not in html.lower(), \
            f"{gone!r} still on dashboard"
    # Kept sections stay, including Connected Accounts (a functional
    # setting, explicitly left in place).
    for kept in ("Connected Accounts", "Resume Analysis History",
                 "JD Match Reports", "Application Tracker",
                 "Mock Interviews", "Aptitude Tests"):
        assert kept in html, f"kept section {kept!r} missing"


def test_resume_page_linkedin_grader_section_stays(client):
    """Founder exception: LinkedIn grader inside Resume page stays."""
    _signed_in(client)
    html = client.get("/resume").get_data(as_text=True)
    assert 'id="linkedin-grader"' in html
    assert "LinkedIn grader" in html
