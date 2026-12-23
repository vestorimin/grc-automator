"""Statement of Applicability (SoA) generation for ISO/IEC 27001 assessments.

Clause grounding (paraphrased, not quoted — the standard text is copyrighted):
ISO/IEC 27001 clause 6.1.3(d) requires a SoA that, for every Annex A control
identified as necessary by risk treatment, states whether the control is
applied, gives the justification for including or excluding it, and records
implementation status. The standard separates *applicability* from
*implementation status*; our declared-status vocabulary encodes exactly that
distinction, so the mapping in DECISION_MAP below is lossless.

Honesty constraints (spec: docs/specs/soa-generator.md):
- A control with no declared state is reported as a PENDING decision — never
  silently included or excluded.
- Justification (the SoA rationale field) is distinct from evidence and is the
  only text carried into SoA rows; evidence stays out of the document.
- The document is always labelled a generated working draft requiring review
  and approval by the ISMS owner before use as a certification artifact.

Pure functions: no DB access, no I/O — callers pass catalog + states dict.
"""

from datetime import datetime, timezone

from ..models.control import FrameworkCatalog

# SoA is defined for ISO/IEC 27001 only; generating one for another standard
# and calling it an SoA would misrepresent the artifact (spec §5.1).
SOA_FRAMEWORK = "iso27001"

DISCLAIMER = (
    "Generated working draft: this document was produced automatically from "
    "declared control states. It requires review and approval by the ISMS owner "
    "before use as a certification artifact. Pending decisions and missing "
    "justifications must be resolved first."
)

# Declared status -> (applied decision, implementation status label).
# None implementation status means the row carries no implementation claim
# (excluded or pending rows make no statement about implementation).
DECISION_MAP: dict[str, tuple[str, str | None]] = {
    "implemented": ("yes", "implemented"),
    "partial": ("yes", "partial"),
    "planned": ("yes", "planned"),
    "not_implemented": ("yes", "not implemented"),
    "not_applicable": ("no", None),
}

APPLIED_YES = "yes"
APPLIED_NO = "no"
APPLIED_PENDING = "pending"


def build_soa(catalog: FrameworkCatalog, states: dict[str, dict]) -> dict:
    """Assemble the SoA document body from a catalog and declared states.

    One row per catalog control, in catalog order. Declared states for IDs
    absent from the catalog are ignored (the API validates known IDs on write;
    the catalog defines the row set). Raises ValueError for non-ISO catalogs.
    """
    if catalog.framework != SOA_FRAMEWORK:
        raise ValueError(
            f"SoA generation applies to {SOA_FRAMEWORK} assessments only "
            f"(clause 6.1.3(d) artifact); this assessment uses '{catalog.framework}'."
        )

    rows: list[dict] = []
    by_status: dict[str, int] = {}
    applied = excluded = pending = justification_missing = 0

    for control in catalog.controls:
        state = states.get(control.id)
        if state is None:
            applied_decision, impl_status = APPLIED_PENDING, None
            justification = None
        else:
            status = state["status"]
            by_status[status] = by_status.get(status, 0) + 1
            applied_decision, impl_status = DECISION_MAP[status]
            justification = (state.get("rationale") or "").strip() or None

        recorded = justification is not None
        if applied_decision == APPLIED_YES:
            applied += 1
            if not recorded:
                justification_missing += 1
        elif applied_decision == APPLIED_NO:
            excluded += 1
        else:
            pending += 1

        rows.append(
            {
                "control_id": control.id,
                "title": control.title,
                "theme": control.parent,
                "theme_name": (control.extra.get("parent_label") or ""),
                "applied": applied_decision,
                "implementation_status": impl_status,
                "justification": justification,
                "justification_recorded": recorded,
            }
        )

    scope_note = None
    if catalog.scope_status == "partial":
        scope_note = {
            "status": catalog.scope_status,
            "label": catalog.scope_label,
            "detail": catalog.scope_detail,
        }

    return {
        "framework": catalog.framework,
        "framework_name": catalog.name,
        "framework_version": catalog.version,
        "scope_note": scope_note,
        "rows": rows,
        "summary": {
            "total_controls": len(catalog.controls),
            "applied": applied,
            "excluded": excluded,
            "pending_decision": pending,
            "justification_missing": justification_missing,
            "by_status": by_status,
        },
        "disclaimer": DISCLAIMER,
    }


def soa_document(assessment, catalog: FrameworkCatalog, states: dict[str, dict]) -> dict:
    """SoA document with assessment identity and generation stamp.

    `assessment` is duck-typed (any object with .id and .name — the ORM model
    or a test stub); this keeps the engine free of DB imports.
    """
    doc = build_soa(catalog, states)
    doc["assessment"] = {"id": assessment.id, "name": assessment.name}
    doc["generated_at"] = (
        datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    )
    return doc