"""Tests for the cross-framework mapping engine."""

from src.engines import mapper
from src.utils.framework_loader import load_all


def test_find_control_locates_across_catalogs():
    catalogs = load_all()
    found = mapper.find_control(catalogs, "A.5.1")
    assert found is not None
    key, control = found
    assert key == "iso27001"
    assert control.id == "A.5.1"

    assert mapper.find_control(catalogs, "NOPE-1") is None


def test_suggestions_exclude_source_framework():
    catalogs = load_all()
    _key, control = mapper.find_control(catalogs, "A.8.5")  # Secure authentication technologies
    suggestions = mapper.suggest_mappings(control, catalogs, top_k=5)
    assert suggestions, "expected at least one cross-framework suggestion"
    assert all(s["framework"] != "iso27001" for s in suggestions)
    # Scores descending and within (0, 1].
    scores = [s["score"] for s in suggestions]
    assert scores == sorted(scores, reverse=True)
    assert all(0 < score <= 1 for score in scores)


def test_suggestions_deterministic():
    catalogs = load_all()
    _key, control = mapper.find_control(catalogs, "A.5.15")
    first = mapper.suggest_mappings(control, catalogs, top_k=3)
    second = mapper.suggest_mappings(control, catalogs, top_k=3)
    assert first == second