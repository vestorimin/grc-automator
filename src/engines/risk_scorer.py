"""Likelihood x impact risk scoring with configurable thresholds.

Bands (from config/settings.yaml): score <= low -> Low; <= medium -> Medium;
<= high -> High; above -> Critical. Default matrix on a 5x5 scale:
Low <= 6, Medium 7-12, High 13-19, Critical >= 20.
"""

from ..utils.config import load_settings

BAND_ORDER = ["Low", "Medium", "High", "Critical"]


class RiskMatrix:
    """Scores a likelihood x impact pair into a risk band."""

    def __init__(self, thresholds: dict | None = None, scales: tuple[list[int], list[int]] | None = None):
        settings = load_settings()["risk_matrix"]
        t = thresholds or settings["thresholds"]
        self.low = int(t["low"])
        self.medium = int(t["medium"])
        self.high = int(t["high"])
        if scales is None:
            scales = (settings["likelihood_scale"], settings["impact_scale"])
        self.likelihood_scale = list(scales[0])
        self.impact_scale = list(scales[1])

    def band(self, score: int) -> str:
        if score <= self.low:
            return "Low"
        if score <= self.medium:
            return "Medium"
        if score <= self.high:
            return "High"
        return "Critical"

    def assess(self, likelihood: int, impact: int) -> dict:
        """Validate inputs against the configured scales and score the pair."""
        if likelihood not in self.likelihood_scale:
            raise ValueError(f"Likelihood must be one of {self.likelihood_scale}, got {likelihood}")
        if impact not in self.impact_scale:
            raise ValueError(f"Impact must be one of {self.impact_scale}, got {impact}")
        score = likelihood * impact
        return {
            "likelihood": likelihood,
            "impact": impact,
            "score": score,
            "band": self.band(score),
        }


def compare(inherent: dict, residual: dict) -> dict:
    """Summarise the effect of controls: band movement and score delta."""
    delta = residual["score"] - inherent["score"]
    move = BAND_ORDER.index(residual["band"]) - BAND_ORDER.index(inherent["band"])
    return {
        "score_delta": delta,
        "band_move": move,  # negative = improved (moved toward Low)
        "improved": move < 0,
        "inherent_band": inherent["band"],
        "residual_band": residual["band"],
    }