"""Quiz bank expansions: AI-era skills (2026-10-24) + CS-core (2026-12-12).

Guards the merged bank: 1,130 questions / 26 skills, AI-era skills at
30 each, CS-core subjects (operating-systems, dbms, computer-networks,
oop, sql) at 100 each, unique ids, no duplicate question text, and
every row answerable (4 options, valid index, explanation present).
"""

import re
from collections import Counter

from studybuddy.skill_quizzes import _load as load_quiz_bank
from studybuddy.skill_quizzes import skill_label

AI_SKILLS = ["nlp", "generative-ai", "agentic-ai",
             "computer-vision", "mlops", "reinforcement-learning"]
CS_CORE_SKILLS = ["operating-systems", "dbms", "computer-networks",
                  "oop", "sql"]


def test_quiz_bank_counts():
    bank = load_quiz_bank()
    counts = Counter(q["skill"] for q in bank)
    assert len(bank) == 1130
    assert len(counts) == 26
    for skill in AI_SKILLS:
        assert counts[skill] == 30
    for skill in CS_CORE_SKILLS:
        assert counts[skill] == 100


def test_quiz_ids_unique_and_rows_answerable():
    bank = load_quiz_bank()
    ids = [q["id"] for q in bank]
    assert len(ids) == len(set(ids))
    for q in bank:
        assert len(q["options"]) == 4
        assert len(set(q["options"])) == 4
        assert 0 <= q["answer"] <= 3
        assert q["difficulty"] in ("easy", "medium", "hard")
        assert q["explanation"]
        assert q["topic"]


def test_quiz_no_duplicate_question_text():
    bank = load_quiz_bank()
    norm = [re.sub(r"[^a-z0-9 ]", "", q["question"].lower()).strip()
            for q in bank]
    assert len(norm) == len(set(norm))


def test_cs_core_skill_labels():
    assert skill_label("dbms") == "DBMS"
    assert skill_label("oop") == "OOP"
    assert skill_label("operating-systems") == "Operating Systems"
    assert skill_label("computer-networks") == "Computer Networks"
    assert skill_label("sql") == "SQL"
