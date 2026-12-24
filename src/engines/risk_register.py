"""Risk-register support: status + treatment vocabularies, gap-derived candidates, summary.

ISO/IEC 27001 grounding (paraphrased — see docs/specs/risk-register.md §3):
clause 6.1.2 defines the risk-assessment process and its criteria; clause 6.1.3
requires a treatment plan that identifies options for identified risks and
selects appropriate ones. This module implements the conventional four-option
vocabulary (mitigate, transfer, avoid, accept) and derives *provisional*
candidates from gap analysis.

Honesty rules: candidates never carry fabricated likelihood/impact scores and
are never persisted automatically — scoring and treatment decisions are human
acts. Framework-agnostic by design (gap analysis works for every framework;
ISO assessments are the headline use case, not a restriction).
"""

from ..models.control import FrameworkCatalog
from . import gap_analyzer

TREATMENT_OPTIONS = ("mitigate", "transfer", "avoid", "accept")

# The register's four-status tracking style (docs/specs/corrective-actions.md §3
# references it as the model for the action vocabulary; ServiceNow sync passes
# statuses through literally, so the set must stay stable).
RISK_STATUSES = ("open", "treating", "accepted", "closed")

CANDIDATE_NOTE = (
    "Provisional candidates derived from declared control states in the "
    "assessment's gap analysis — not a formal risk assessment. A risk owner "
    "must review and score each candidate before it enters the register."
)


def validate_treatment(value: str | None) -> str | None:
    """Normalise (strip/lower) and validate a treatment decision; None = undecided."""
    if value is None:
        return None
    normalised = value.strip().lower()
    if normalised not in TREATMENT_OPTIONS:
        raise ValueError(
            f"Treatment must be one of {', '.join(TREATMENT_OPTIONS)} or null, got '{value}'"
        )
    return normalised


def validate_risk_status(value: str | None) -> str:
    """Normalise (strip/lower) and validate a risk status; mirrors validate_treatment."""
    if value is None:
        raise ValueError(f"Status must be one of {', '.join(RISK_STATUSES)}, got null")
    normalised = value.strip().lower()
    if normalised not in RISK_STATUSES:
        raise ValueError(
            f"Status must be one of {', '.join(RISK_STATUSES)}, got '{value}'"
        )
    return normalised


def derive_candidates(catalog: FrameworkCatalog, states: dict[str, dict]) -> list[dict]:
    """Provisional risk candidates, one per gap (severity order). Preview only.

    No likelihood/impact fields are produced — the tool never fabricates scores.
    Every candidate carries `derived: True`; pair it with CANDIDATE_NOTE in any
    rendering so provisional status is never lost.
    """
    report = gap_analyzer.analyze(catalog, states)
    candidates: list[dict] = []
    for gap in report["gaps"]:
        description = f"Derived from assessment gap — control declared '{gap['status']}'."
        if gap.get("evidence"):
            description += f" Evidence on record: {gap['evidence']}"
        candidates.append(
            {
                "control_id": gap["id"],
                "title": f"{gap['id']}: {gap['title']}",
                "description": description,
                "group": gap["group"],
                "gap_status": gap["status"],
                "evidence": gap.get("evidence"),
                "derived": True,
            }
        )
    return candidates


def summarize(entries: list[dict]) -> dict:
    """Aggregate register payloads (API `_risk_payload` shape) into summary counts.

    `undecided` counts risks without a treatment decision — surfaced, never hidden.
    """
    by_inherent_band = {"Low": 0, "Medium": 0, "High": 0, "Critical": 0}
    by_treatment = {option: 0 for option in TREATMENT_OPTIONS}
    by_treatment["undecided"] = 0
    by_status: dict[str, int] = {}
    linked_to_assessment = 0
    residual_unscored = 0

    for entry in entries:
        band = entry["inherent"]["band"]
        by_inherent_band[band] = by_inherent_band.get(band, 0) + 1

        treatment = entry.get("treatment")
        if treatment is None:
            by_treatment["undecided"] += 1
        else:
            by_treatment[treatment] = by_treatment.get(treatment, 0) + 1

        status = entry.get("status") or "open"
        by_status[status] = by_status.get(status, 0) + 1

        if entry.get("assessment_id") is not None:
            linked_to_assessment += 1
        if entry.get("residual") is None:
            residual_unscored += 1

    return {
        "total": len(entries),
        "by_inherent_band": by_inherent_band,
        "by_treatment": by_treatment,
        "by_status": by_status,
        "linked_to_assessment": linked_to_assessment,
        "residual_unscored": residual_unscored,
    }