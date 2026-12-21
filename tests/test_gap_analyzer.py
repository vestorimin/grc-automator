"""Tests for the gap analysis engine."""

import pytest

from src.engines import gap_analyzer
from src.utils.framework_loader import load_framework


def test_parse_simple_statuses(tmp_path):
    path = tmp_path / "states.yaml"
    path.write_text(
        "controls:\n"
        "  A.5.1: implemented\n"
        "  A.5.9:\n"
        "    status: partial\n"
        "    evidence: some policy\n",
        encoding="utf-8",
    )
    states = gap_analyzer.parse_input_file(path)
    assert states["A.5.1"]["status"] == "implemented"
    assert states["A.5.9"]["evidence"] == "some policy"


def test_invalid_status_rejected(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("controls:\n  A.5.1: done\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid statuses"):
        gap_analyzer.parse_input_file(path)


def test_coverage_math_and_gap_ordering():
    catalog = load_framework("iso27001")
    states = {
        "A.5.1": {"status": "implemented", "evidence": None},
        "A.5.2": {"status": "partial", "evidence": None},
        "A.5.3": {"status": "not_implemented", "evidence": None},
    }
    report = gap_analyzer.analyze(catalog, states)
    summary = report["summary"]

    assert summary["total_controls"] == 93
    assert summary["assessable"] == 3
    assert summary["coverage_pct"] == 50.0  # (1.0 + 0.5) / 3
    assert summary["unassessed"] == 90
    assert summary["gap_count"] == 2
    # Gaps ordered by severity: not_implemented before partial.
    assert [g["id"] for g in report["gaps"]] == ["A.5.3", "A.5.2"]


def test_not_applicable_excluded_from_denominator():
    catalog = load_framework("iso27001")
    states = {"A.5.1": {"status": "not_applicable", "evidence": None}}
    report = gap_analyzer.analyze(catalog, states)
    assert report["summary"]["assessable"] == 0
    assert report["summary"]["coverage_pct"] == 0.0
    assert report["summary"]["gap_count"] == 0


def test_unknown_ids_reported_not_fatal():
    catalog = load_framework("iso27001")
    states = {"A.5.1": {"status": "implemented", "evidence": None}, "X.9.9": {"status": "implemented", "evidence": None}}
    report = gap_analyzer.analyze(catalog, states)
    assert report["unknown_control_ids"] == ["X.9.9"]