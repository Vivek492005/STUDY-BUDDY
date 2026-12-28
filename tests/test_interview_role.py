"""Interview questions on the resume report use a role the resume points to.

With no job listings (Batch D), /analyze used to fall back to
'Software Engineer' for every resume. The role now comes from the closest
career path, or the report shows general questions under an honest heading.
"""

import io

import pytest

from conftest import make_pdf_bytes
from preparation.interview_questions import (
    DEFAULT_QUESTIONS,
    PATH_TO_ROLE,
    ROLE_QUESTIONS,
    generate_interview_questions,
    pick_interview_role,
)
from recommendation.career_guidance import CAREER_PATHS, suggest_career_paths


def _role_for(skills):
    return pick_interview_role(suggest_career_paths(skills, 1))


@pytest.mark.parametrize("skills, role", [
    (["Python", "SQL", "Pandas", "Statistics", "Data Visualization"], "Data Scientist"),
    (["Python", "TensorFlow", "PyTorch", "Deep Learning"], "Data Scientist"),
    (["AWS", "Docker", "Kubernetes", "Linux"], "DevOps Engineer"),
    (["JavaScript", "HTML", "CSS", "React"], "Frontend Developer"),
    (["JavaScript", "HTML", "Node.js", "SQL"], "Software Engineer"),
])
def test_role_follows_the_closest_career_path(skills, role):
    assert _role_for(skills) == role


@pytest.mark.parametrize("skills", [
    ["Figma", "User Research", "Wireframing"],   # path without a curated set
    ["Network Security", "Penetration Testing", "Firewalls"],
    ["SQL"],                                     # one shared skill is too thin
    ["Cooking"],                                 # no career path at all
    [],
])
def test_no_fitting_role_means_general_questions(skills):
    assert _role_for(skills) is None
    q = generate_interview_questions(None, skills[:5])
    assert q["role"] is None
    assert q["technical"] == DEFAULT_QUESTIONS["technical"]


def test_mapping_only_names_real_paths_and_curated_roles():
    assert set(PATH_TO_ROLE) <= set(CAREER_PATHS)
    assert set(PATH_TO_ROLE.values()) <= set(ROLE_QUESTIONS)


def test_only_the_top_path_counts():
    # A security resume that also lists Python must not borrow the
    # Data Scientist set from a weaker second path.
    paths = [
        {"path": "Cybersecurity", "matched_skills": ["Linux", "Python", "Firewalls"]},
        {"path": "Data Science & Analytics", "matched_skills": ["Python", "SQL"]},
    ]
    assert pick_interview_role(paths) is None


def _analyse(client, lines):
    resp = client.post(
        "/analyze",
        data={"resume": (io.BytesIO(make_pdf_bytes(lines)), "resume.pdf")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200, resp.get_json()
    page = client.get(resp.get_json()["redirect"])
    assert page.status_code == 200
    return page.get_data(as_text=True)


def test_report_names_the_role_and_why(client):
    html = _analyse(client, [
        "Riya Verma", "riya.verma@example.com | +91-9876500000",
        "SUMMARY", "Data analyst who builds dashboards and statistical models.",
        "EXPERIENCE", "Data Analyst Intern, 6 months cleaning data and building reports.",
        "SKILLS", "Python, SQL, Pandas, Statistics, Data Visualization",
    ])
    assert "Interview Questions for Data Scientist" in html
    assert "Chosen from your closest career path, Data Science &amp; Analytics." in html
    assert "bias-variance" in html


def test_report_shows_general_questions_when_no_role_fits(client):
    html = _analyse(client, [
        "Kabir Mehta", "kabir.mehta@example.com | +91-9876511111",
        "SUMMARY", "Product designer focused on research-led interfaces.",
        "EXPERIENCE", "Design Intern, 6 months running user interviews.",
        "SKILLS", "Figma, User Research, Wireframing, Prototyping",
    ])
    assert "Interview Questions for Software Engineer" not in html
    assert "General Interview Questions" in html
    assert "so these are general questions" in html
