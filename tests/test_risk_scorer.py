"""Tests for the likelihood x impact risk matrix."""

import pytest

from src.engines.risk_scorer import RiskMatrix, compare


def test_band_boundaries():
    matrix = RiskMatrix()
    assert matrix.band(6) == "Low"
    assert matrix.band(7) == "Medium"
    assert matrix.band(12) == "Medium"
    assert matrix.band(13) == "High"
    assert matrix.band(19) == "High"
    assert matrix.band(20) == "Critical"


def test_assess_validates_scale_values():
    matrix = RiskMatrix()
    with pytest.raises(ValueError):
        matrix.assess(6, 3)
    with pytest.raises(ValueError):
        matrix.assess(3, 0)

    result = matrix.assess(4, 5)
    assert result["score"] == 20
    assert result["band"] == "Critical"


def test_compare_detects_improvement():
    matrix = RiskMatrix()
    inherent = matrix.assess(4, 5)  # 20 Critical
    residual = matrix.assess(2, 3)  # 6 Low
    comparison = compare(inherent, residual)
    assert comparison["improved"] is True
    assert comparison["band_move"] == -3
    assert comparison["score_delta"] == -14


def test_compare_no_change():
    matrix = RiskMatrix()
    same = matrix.assess(3, 4)
    comparison = compare(same, dict(same))
    assert comparison["improved"] is False
    assert comparison["band_move"] == 0