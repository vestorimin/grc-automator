"""Derive provisional cross-framework postures from verified crosswalks.

"Assess once on a verified pair": when an assessment declares control states in
one framework of a hand-verified crosswalk pair, this engine derives a
*provisional* posture for the counterpart framework's controls — using only
entries marked ``verification: verified``.

Methodology
-----------
- Only verified crosswalk entries contribute; ``candidate`` entries are counted
  as ignored and never derive anything (they are pending SME review).
- Direction awareness: if the assessment's framework is the crosswalk *source*,
  target-side postures are derived ("outbound"); if it is the *target*,
  source-side postures are derived ("inbound"). The relationship describes the
  SOURCE relative to the TARGET.
- Containment-based credit: full credit only when the declared side's scope fully
  contains the derived side's scope — declaring the source with rel in
  {equivalent, superset}, or declaring the target with rel in {equivalent,
  subset}. An ``implemented`` declaration without full containment is capped at
  ``partial``; a ``partial`` declaration is always capped at ``partial``.
  ``planned`` / ``not_implemented`` declarations mirror through unchanged (zero
  weight either way), so the containment rule only ever downgrades evidence.
- ``not_applicable`` declared controls are skipped: applicability does not
  transfer across frameworks.
- Where several verified sources map onto one target control, the highest-credit
  contribution wins; provenance lists every verified contributing source so an
  auditor can see exactly what each derived posture rests on.
- Rollup reuses :func:`gap_analyzer.analyze` and :func:`maturity.overall_maturity`
  on the derived states, so coverage is computed over the *mapped scope* only —
  unmapped target controls are reported as "no mapped evidence", never silently
  zeroed.

Everything this module produces is derived and provisional: it is a review aid,
not a formal assessment of the counterpart framework. Derivation is a web-only
feature; the CLI deliberately does not touch crosswalks.
"""

from datetime import datetime, timezone
from typing import Any

from ..models.control import FrameworkCatalog
from .crosswalk import RELATIONSHIP_LABELS
from .gap_analyzer import STATUS_WEIGHTS, analyze
from .maturity import overall_maturity

# Full-credit relationships by which side of the pair was declared. The
# relationship describes SOURCE relative to TARGET; full credit requires the
# declared side's scope to fully contain the derived side's scope.
FULL_CREDIT_IF_SOURCE_DECLARED = {"equivalent", "superset"}
FULL_CREDIT_IF_TARGET_DECLARED = {"equivalent", "subset"}


def _contribution(
    relationship: str, declared_status: str, declared_is_source: bool
) -> tuple[str, str]:
    """Return ``(derived_status, credit_tier)`` for one verified mapping.

    ``credit_tier`` is ``full`` | ``partial`` | ``none`` — how much of the
    derived control's scope the declaration evidences. Only an ``implemented``
    declaration can ever earn full credit, and only when containment holds.
    """
    if declared_status == "implemented":
        full_rels = (
            FULL_CREDIT_IF_SOURCE_DECLARED if declared_is_source
            else FULL_CREDIT_IF_TARGET_DECLARED
        )
        if relationship in full_rels:
            return "implemented", "full"
        return "partial", "partial"  # overlap is real, but not containment-complete
    if declared_status == "partial":
        return "partial", "partial"
    return declared_status, "none"  # planned / not_implemented mirror; zero weight


def build_derived_postures(
    catalog: FrameworkCatalog,
    states: dict[str, dict],
    crosswalk_files: list[dict[str, Any]],
    catalogs: dict[str, FrameworkCatalog],
) -> dict:
    """Derive provisional postures for every verified pair involving this framework.

    Args mirror :func:`crosswalk.build_crosswalk_report`: the assessment's
    catalog, its declared states (``{control_id: {"status", "evidence"}}``),
    the output of :func:`crosswalk.load_crosswalks`, and every loaded catalog
    keyed by framework. Returns a payload with one ``derivations`` entry per
    crosswalk file that pairs this framework with another and has at least one
    applicable verified mapping — so multiple published crosswalk files stay
    future-proof.
    """
    fw = catalog.framework
    derivations: list[dict] = []
    mapped_declared_ids: set[str] = set()
    verified_used = 0
    candidate_ignored = 0
    na_total = 0

    for file in crosswalk_files:
        if fw == file["source_framework"]:
            declared_is_source, direction = True, "outbound"
            derived_fw = file["target_framework"]
        elif fw == file["target_framework"]:
            declared_is_source, direction = False, "inbound"
            derived_fw = file["source_framework"]
        else:
            continue  # this pair does not involve the assessment's framework

        declared_field = "source" if declared_is_source else "target"
        derived_field = "target" if declared_is_source else "source"
        derived_catalog = catalogs.get(derived_fw)
        if derived_catalog is None:  # pragma: no cover - loader and registry stay in sync
            continue

        contributions: dict[str, list[dict]] = {}  # derived control id -> provenance rows
        skipped_na = 0

        for entry in file["entries"]:
            declared_id = entry[declared_field]
            if declared_id not in states:
                continue
            if entry["verification"] != "verified":
                candidate_ignored += 1  # relevant, but pending SME review — never derives
                continue
            declared_status = states[declared_id]["status"]
            if declared_status == "not_applicable":
                skipped_na += 1  # applicability does not transfer across frameworks
                continue
            derived_id = entry[derived_field]
            control = derived_catalog.get(derived_id)
            if control is None:  # pragma: no cover - loader validates IDs at review time
                continue
            status, tier = _contribution(entry["relationship"], declared_status, declared_is_source)
            contributions.setdefault(derived_id, []).append({
                "control_id": declared_id,
                "framework": fw,
                "framework_name": catalog.name,
                "declared_status": declared_status,
                "relationship": entry["relationship"],
                "relationship_label": RELATIONSHIP_LABELS[entry["relationship"]],
                "credit": tier,
                "derived_status": status,
                "rationale": entry["rationale"],
            })
            mapped_declared_ids.add(declared_id)

        na_total += skipped_na  # counted even when a file derives nothing (all-NA case)
        verified_used += sum(len(rows) for rows in contributions.values())
        if not contributions:
            continue

        derived_states: dict[str, dict] = {}
        derived_rows: list[dict] = []
        for derived_id in sorted(contributions):
            provenance = sorted(
                contributions[derived_id],
                key=lambda p: (-STATUS_WEIGHTS[p["derived_status"]], p["control_id"]),
            )
            winner = provenance[0]
            evidence = (
                f"Derived from {winner['framework_name']} {winner['control_id']} "
                f"({winner['relationship_label'].lower()}, declared "
                f"{winner['declared_status'].replace('_', ' ')})"
            )
            derived_states[derived_id] = {"status": winner["derived_status"], "evidence": evidence}
            derived_rows.append({
                "id": derived_id,
                "title": derived_catalog.get(derived_id).title,
                "status": winner["derived_status"],
                "credit": winner["credit"],
                "evidence": evidence,
                "provenance": provenance,
            })

        gap = analyze(derived_catalog, derived_states)
        maturity = overall_maturity(derived_catalog, derived_states)
        derivations.append({
            "source_framework": file["source_framework"],
            "target_framework": file["target_framework"],
            "direction": direction,
            "derived_framework": derived_fw,
            "derived_framework_name": derived_catalog.name,
            "relationship_labels": RELATIONSHIP_LABELS,
            "derived_states": derived_rows,
            "rollup": {
                "summary": gap["summary"],
                "maturity": maturity,
                "gaps": gap["gaps"],
            },
            "mapped_scope": {
                "target_total": len(derived_catalog.controls),
                "derived": len(derived_rows),
                "no_mapped_evidence": len(derived_catalog.controls) - len(derived_rows),
            },
            "not_applicable_skipped": skipped_na,
        })

    return {
        "framework": fw,
        "framework_name": catalog.name,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "label": "Derived provisional posture",
        "disclaimer": (
            "Derived from declared states via hand-verified crosswalk entries only. "
            "This is a review aid, not a formal assessment of the counterpart framework."
        ),
        "relationship_labels": RELATIONSHIP_LABELS,
        "available_pairs": sorted(
            (f["source_framework"], f["target_framework"]) for f in crosswalk_files
        ),
        "derivations": derivations,
        "summary": {
            "verified_entries_used": verified_used,
            "candidate_entries_ignored": candidate_ignored,
            "not_applicable_skipped": na_total,
            "declared_controls_with_verified_mapping": len(mapped_declared_ids),
            "derived_controls": sum(len(d["derived_states"]) for d in derivations),
        },
    }