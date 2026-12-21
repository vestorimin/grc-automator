"""Tests for the TPSA scoring engine."""

import pytest

from src.engines import tpsa

QUESTIONNAIRE = {
    "name": "Test Questionnaire",
    "rating_bands": [
        {"min": 4.5, "label": "Low risk", "action": "approve"},
        {"min": 0.0, "label": "Critical risk", "action": "do not onboard"},
    ],
    "questions": [
        {"id": "T-01", "class": "technical", "text": "Encryption at rest?"},
        {"id": "O-01", "class": "organizational", "text": "Named security owner?"},
        {"id": "C-01", "class": "compliance", "text": "Current certification?"},
    ],
}


def test_weighted_overall_and_rating():
    responses = {"T-01": {"score": 5, "notes": None}, "O-01": {"score": 5, "notes": None}, "C-01": {"score": 5, "notes": None}}
    result = tpsa.score(responses, QUESTIONNAIRE)
    assert result["overall_score"] == 5.0
    assert result["rating"]["label"] == "Low risk"
    assert result["concerns"] == []


def test_low_scores_flagged_as_concerns():
    responses = {
        "T-01": {"score": 1, "notes": "no encryption"},
        "O-01": {"score": 5, "notes": None},
        "C-01": {"score": 5, "notes": None},
    }
    result = tpsa.score(responses, QUESTIONNAIRE)
    assert len(result["concerns"]) == 1
    assert result["concerns"][0]["id"] == "T-01"
    # Overall: 0.4*1 + 0.3*5 + 0.3*5 = 3.4 -> below the 4.5 band.
    assert result["overall_score"] == 3.4
    assert result["rating"]["label"] == "Critical risk"


def test_unknown_question_ids_rejected():
    responses = {"T-01": {"score": 5, "notes": None}, "O-01": {"score": 5, "notes": None}, "C-01": {"score": 5, "notes": None}, "Z-99": {"score": 5, "notes": None}}
    with pytest.raises(ValueError, match="Unknown question IDs"):
        tpsa.score(responses, QUESTIONNAIRE)


def test_missing_answers_rejected():
    responses = {"T-01": {"score": 5, "notes": None}}
    with pytest.raises(ValueError, match="Missing answers"):
        tpsa.score(responses, QUESTIONNAIRE)


def test_score_range_enforced():
    responses = {"T-01": {"score": 6, "notes": None}, "O-01": {"score": 5, "notes": None}, "C-01": {"score": 5, "notes": None}}
    with pytest.raises(ValueError, match="0-5"):
        tpsa.score(responses, QUESTIONNAIRE)


def test_load_answers_shapes(tmp_path):
    plain = tmp_path / "plain.yaml"
    plain.write_text("T-01: 4\nO-01: 3\n", encoding="utf-8")
    answers = tpsa.load_answers(plain)
    assert answers == {"T-01": {"score": 4, "notes": None}, "O-01": {"score": 3, "notes": None}}

    wrapped = tmp_path / "wrapped.yaml"
    wrapped.write_text("responses:\n  T-01:\n    score: 2\n    notes: weak\n", encoding="utf-8")
    answers = tpsa.load_answers(wrapped)
    assert answers["T-01"]["notes"] == "weak"


def test_default_questionnaire_loads():
    questionnaire = tpsa.load_questionnaire()
    assert len(questionnaire["questions"]) == 15
    classes = {q["class"] for q in questionnaire["questions"]}
    assert classes == {"technical", "organizational", "compliance"}