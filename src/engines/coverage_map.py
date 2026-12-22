"""Coverage ripple: verified relationships between controls in an assessment.

The view answers "complying with this control also helps with those" using only
links that are structurally verifiable from the catalog data itself:

1. ``standard_cross_reference`` — cross-references sanctioned by the standard.
   ISO/IEC 42001 declares ``related`` pairs (e.g. clause 6.1.2 <-> control 8.2);
   the loader preserves them in ``Control.extra["related"]``.
2. ``structural_parent`` — parent-child links defined by catalog structure.
   NIST GenAI Profile actions operationalise NIST AI RMF subcategories, so
   declaring an action (or its parent subcategory) surfaces the counterpart on
   the other side as candidate coverage.

Deliberately excluded:

- Same-ID cross-framework matching: every observed ID collision across catalogs
  is a coincidental numbering clash (RMiT para 10.1 and CIS safeguard 10.1 cover
  different subjects), so equating them would mislead reviewers.
- Heuristic token-overlap suggestions: those live behind ``/api/map`` and stay
  explicitly labelled as human-review material.
"""

from ..models.control import FrameworkCatalog

# Human-readable basis labels surfaced to the UI.
BASIS_LABELS = {
    "standard_cross_reference": "Standard cross-reference",
    "structural_parent": "Structural parent link",
}


def _link_entry(
    control,
    status: str | None,
    basis: str,
    note: str,
    framework_name: str,
) -> dict:
    return {
        "id": control.id,
        "title": control.title,
        "framework": control.framework,
        "framework_name": framework_name,
        "status": status,  # None when the control is not declared in this assessment
        "basis": basis,
        "note": note,
    }


def build_coverage_map(
    catalog: FrameworkCatalog,
    states: dict[str, dict],
    catalogs: dict[str, FrameworkCatalog],
) -> dict:
    """Compute verified coverage relationships for the declared states.

    Args:
        catalog: the assessment's framework catalog.
        states: ``{control_id: {"status", "evidence"}}`` as declared in this
            assessment (same shape as :func:`gap_analyzer.analyze` input).
        catalogs: every loaded catalog, keyed by framework (needed for the
            cross-framework GenAI <-> RMF structural links).

    Returns a payload with one entry per declared control that has at least one
    verified relationship, plus a small summary for the UI header.
    """
    links: list[dict] = []
    undeclared_related = 0

    for control_id in sorted(states):
        control = catalog.get(control_id)
        if control is None:  # pragma: no cover - state upsert validates IDs
            continue
        related: list[dict] = []

        # 1. Standard-sanctioned cross-references (same framework).
        for rid in control.extra.get("related") or []:
            target = catalog.get(rid)
            if target is None:  # pragma: no cover - YAML verified at build time
                continue
            status = states.get(rid, {}).get("status")
            if status is None:
                undeclared_related += 1
            related.append(_link_entry(
                target,
                status,
                "standard_cross_reference",
                f"{catalog.name} cross-references {control.id} and {target.id}.",
                catalog.name,
            ))

        # 2. Structural parent links (GenAI Profile <-> AI RMF).
        if catalog.framework == "genai-profile":
            rmf = catalogs.get("nist-ai-rmf")
            target = rmf.get(control.parent) if rmf is not None else None
            if target is not None:
                related.append(_link_entry(
                    target,
                    states.get(target.id, {}).get("status"),
                    "structural_parent",
                    "This GenAI Profile action operationalises this AI RMF "
                    "subcategory; declaring it supports coverage of the "
                    "subcategory in an RMF assessment.",
                    rmf.name,
                ))
        elif catalog.framework == "nist-ai-rmf":
            genai = catalogs.get("genai-profile")
            if genai is not None:
                for child in genai.controls:
                    if child.parent != control.id:
                        continue
                    related.append(_link_entry(
                        child,
                        states.get(child.id, {}).get("status"),
                        "structural_parent",
                        "Operationalised by this NIST GenAI Profile action.",
                        genai.name,
                    ))

        if related:
            links.append({
                "control": {
                    "id": control.id,
                    "title": control.title,
                    "status": states[control_id]["status"],
                },
                "related": related,
            })

    total_links = sum(len(entry["related"]) for entry in links)
    return {
        "framework": catalog.framework,
        "framework_name": catalog.name,
        "basis_labels": BASIS_LABELS,
        "links": links,
        "summary": {
            "declared_with_links": len(links),
            "total_links": total_links,
            # Only same-framework cross-references can be "not yet declared";
            # cross-framework structural counterparts are informational.
            "undeclared_related": undeclared_related,
        },
    }