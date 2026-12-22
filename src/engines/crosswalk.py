"""Curated cross-framework crosswalk: hand-verified control mappings.

Unlike :mod:`coverage_map` (which derives links from catalog data alone), this
engine reads curated mapping files from ``crosswalks/`` — YAML documents pairing
a source control in one framework with a target control in another, each carrying
an original rationale and an explicit verification status:

- ``verification: candidate``  — proposed pairing drafted from catalog texts,
  not yet SME-verified. Surfaced in the UI with a "candidate" badge.
- ``verification: verified``   — checked against the cited authoritative
  references; safe to present as an authoritative mapping.

The report answers, for each declared control: "the same evidence also addresses
these requirements in other frameworks", in both directions (declared control as
source -> outbound counterpart; declared control as target -> inbound counterpart).
"""

from pathlib import Path
from typing import Any

import yaml

from ..models.control import FrameworkCatalog
from ..utils.config import CROSSWALKS_DIR

# Relationship vocabulary: describes the SOURCE relative to the TARGET.
RELATIONSHIP_LABELS = {
    "equivalent": "Equivalent scope",
    "superset": "Source covers more",
    "subset": "Source covers less",
    "partial": "Partial overlap",
}
VALID_RELATIONSHIPS = set(RELATIONSHIP_LABELS)

VALID_VERIFICATION = {"candidate", "verified"}

_REQUIRED_ENTRY_FIELDS = ("source", "target", "relationship", "rationale", "verification")


class CrosswalkError(ValueError):
    """Raised when a crosswalk file fails schema validation."""


def load_crosswalks(directory: Path = CROSSWALKS_DIR) -> list[dict[str, Any]]:
    """Load and validate every ``*.yaml`` file in the crosswalks directory.

    Returns one dict per file with keys ``source_framework``, ``target_framework``
    and ``entries`` (list of validated entry dicts). Raises :class:`CrosswalkError`
    with file/entry context on any schema violation — bad data must never ship.
    """
    if not directory.is_dir():
        return []

    files: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.yaml")):
        with path.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        if not isinstance(data, dict):
            raise CrosswalkError(f"{path.name}: top level must be a mapping")

        source_framework = data.get("source_framework")
        target_framework = data.get("target_framework")
        entries = data.get("entries")
        if not source_framework or not target_framework:
            raise CrosswalkError(f"{path.name}: source_framework and target_framework are required")
        if not isinstance(entries, list) or not entries:
            raise CrosswalkError(f"{path.name}: entries must be a non-empty list")

        clean_entries: list[dict[str, Any]] = []
        for i, entry in enumerate(entries):
            where = f"{path.name} entry #{i + 1}"
            if not isinstance(entry, dict):
                raise CrosswalkError(f"{where}: must be a mapping")
            missing = [f for f in _REQUIRED_ENTRY_FIELDS if not entry.get(f)]
            if missing:
                raise CrosswalkError(f"{where}: missing field(s): {', '.join(missing)}")
            relationship = entry["relationship"]
            if relationship not in VALID_RELATIONSHIPS:
                raise CrosswalkError(
                    f"{where}: relationship '{relationship}' not in "
                    f"{sorted(VALID_RELATIONSHIPS)}"
                )
            verification = entry["verification"]
            if verification not in VALID_VERIFICATION:
                raise CrosswalkError(
                    f"{where}: verification '{verification}' not in {sorted(VALID_VERIFICATION)}"
                )
            references = entry.get("verified_against") or []
            if isinstance(references, str):
                references = [references]
            if not isinstance(references, list) or not all(isinstance(r, str) for r in references):
                raise CrosswalkError(f"{where}: verified_against must be a list of strings")
            clean_entries.append({
                "source": str(entry["source"]),
                "target": str(entry["target"]),
                "relationship": relationship,
                "rationale": str(entry["rationale"]).strip(),
                "verified_against": references,
                "verification": verification,
            })

        files.append({
            "source_framework": source_framework,
            "target_framework": target_framework,
            "entries": clean_entries,
        })
    return files


def _counterpart(control_id: str, framework: str, catalogs: dict[str, FrameworkCatalog]) -> dict | None:
    catalog = catalogs.get(framework)
    if catalog is None:
        return None
    control = catalog.get(control_id)
    if control is None:
        return None
    return {
        "id": control.id,
        "title": control.title,
        "framework": framework,
        "framework_name": catalog.name,
    }


def build_crosswalk_report(
    catalog: FrameworkCatalog,
    states: dict[str, dict],
    crosswalk_files: list[dict[str, Any]],
    catalogs: dict[str, FrameworkCatalog],
) -> dict:
    """Compute curated cross-framework matches for the declared states.

    Args:
        catalog: the assessment's framework catalog.
        states: ``{control_id: {"status", "evidence"}}`` as declared in this
            assessment (same shape as :func:`gap_analyzer.analyze` input).
        crosswalk_files: output of :func:`load_crosswalks`.
        catalogs: every loaded catalog, keyed by framework (needed to resolve
            counterpart titles/names on the other side of each pair).

    Returns a payload with one entry per declared control that has at least one
    curated mapping, plus summary counts split by verification status.
    """
    fw = catalog.framework
    matches: list[dict] = []
    verified_links = 0
    candidate_links = 0

    for control_id in sorted(states):
        links: list[dict] = []
        for file in crosswalk_files:
            # Outbound: declared control is the source side of a pair.
            if file["source_framework"] == fw:
                for entry in file["entries"]:
                    if entry["source"] != control_id:
                        continue
                    counterpart = _counterpart(entry["target"], file["target_framework"], catalogs)
                    if counterpart is None:  # pragma: no cover - loader validates IDs at review time
                        continue
                    links.append({**counterpart, **entry, "direction": "outbound"})
            # Inbound: declared control is the target side of a pair.
            if file["target_framework"] == fw:
                for entry in file["entries"]:
                    if entry["target"] != control_id:
                        continue
                    counterpart = _counterpart(entry["source"], file["source_framework"], catalogs)
                    if counterpart is None:  # pragma: no cover - loader validates IDs at review time
                        continue
                    links.append({**counterpart, **entry, "direction": "inbound"})

        for link in links:
            if link["verification"] == "verified":
                verified_links += 1
            else:
                candidate_links += 1

        control = catalog.get(control_id)
        if control is None:
            continue  # stale state row for an ID no longer in the catalog
        if links:
            matches.append({
                "control": {
                    "id": control_id,
                    "title": control.title,
                    "status": states[control_id]["status"],
                },
                "links": links,
            })

    return {
        "framework": fw,
        "framework_name": catalog.name,
        "relationship_labels": RELATIONSHIP_LABELS,
        "available_pairs": sorted(
            (f["source_framework"], f["target_framework"]) for f in crosswalk_files
        ),
        "matches": matches,
        "summary": {
            "declared_with_matches": len(matches),
            "total_links": verified_links + candidate_links,
            "verified_links": verified_links,
            "candidate_links": candidate_links,
        },
    }