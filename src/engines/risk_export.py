"""Risk-register export: document assembly (spec: docs/specs/risk-export.md §4).

Pure functions, no DB access — same contract style as risk_register.py. The
renderer lives in risk_report.py; this module only projects stored register
entries into a document dict and reuses risk_register.summarize so the summary
vocabulary is identical everywhere (API, CLI, documents).

Honesty rules (spec §3): the export never mutates anything, never invents
scores or treatments, and records filter provenance in `scope`. Undecided
treatments stay None in rows — labelling them "undecided" is the renderer's job.
"""

from datetime import datetime, timezone

from . import risk_register

DISCLAIMER = (
    "Generated working draft: this document was produced automatically from the "
    "stored risk register. It requires review and approval by the ISMS owner "
    "before use as an audit artifact. Undecided treatments and unscored residual "
    "risks are surfaced as recorded; scoring and treatment decisions remain human acts."
)


def _project_row(entry: dict) -> dict:
    """Pure projection of one `_risk_payload` dict into an export row."""
    residual = entry.get("residual")
    return {
        "id": entry["id"],
        "title": entry["title"],
        "description": entry.get("description"),
        "owner": entry.get("owner"),
        "status": entry.get("status") or "open",
        "inherent_likelihood": entry["inherent_likelihood"],
        "inherent_impact": entry["inherent_impact"],
        "inherent_band": entry["inherent"]["band"],
        # Scored rows project the computed residual; unscored rows fall back to
        # the raw stored halves (a half-set residual from a sync pull is shown
        # as recorded - band stays None because one value cannot be banded).
        "residual_likelihood": residual["likelihood"] if residual else entry.get("residual_likelihood"),
        "residual_impact": residual["impact"] if residual else entry.get("residual_impact"),
        "residual_band": residual["band"] if residual else None,
        "treatment": entry.get("treatment"),  # None = undecided
        "treatment_rationale": entry.get("treatment_rationale"),
        "assessment_id": entry.get("assessment_id"),
        "control_id": entry.get("control_id"),
        "created_at": entry.get("created_at", ""),
    }


def register_document(entries: list[dict], scope_assessment_id: int | None = None) -> dict:
    """Build the export document from register payloads.

    `entries` are `_risk_payload`-shaped dicts; assessment filtering happens in
    the caller (API/CLI) before this call — `scope_assessment_id` only records
    provenance so a filtered document never looks like the whole register.
    """
    return {
        "generated_at": (
            datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        ),
        "scope": {"assessment_id": scope_assessment_id} if scope_assessment_id is not None else None,
        "summary": risk_register.summarize(entries),
        "rows": [_project_row(entry) for entry in entries],
        "disclaimer": DISCLAIMER,
    }