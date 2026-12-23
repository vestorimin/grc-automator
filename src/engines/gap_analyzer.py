"""Gap analysis: compare declared control states against a framework catalog.

Methodology
-----------
- Valid statuses: implemented, partial, planned, not_implemented, not_applicable.
- Coverage weights: implemented = 1.0, partial = 0.5, everything else = 0.0.
- Coverage % is computed over *assessable* controls (states that are not
  not_applicable). Controls with no declared state are reported separately as
  "unassessed" and excluded from the coverage denominator — an organisation
  should not be rewarded for silence, nor punished without evidence either.
- Gaps are controls whose declared status is partial, planned or
  not_implemented.

Input file (YAML or JSON), either shape is accepted:

    controls:
      A.5.1: implemented
      A.5.2:
        status: partial
        evidence: "Documented but not yet rolled out to branch offices"
        rationale: "Risk treatment requires the control; rollout in progress"

`rationale` is optional and feeds the Statement of Applicability (SoA) — it is
the justification for the applicability decision, distinct from `evidence`.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from ..models.control import FrameworkCatalog
from ..utils.reporter import report_stem, write_reports

STATUS_WEIGHTS = {
    "implemented": 1.0,
    "partial": 0.5,
    "planned": 0.0,
    "not_implemented": 0.0,
}
VALID_STATUSES = set(STATUS_WEIGHTS) | {"not_applicable"}
GAP_STATUSES = ("not_implemented", "planned", "partial")  # severity order


def parse_input_file(path: str | Path) -> dict[str, dict]:
    """Read a YAML/JSON control-state file into {control_id: {status, evidence, rationale}}."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text) if path.suffix.lower() in (".yaml", ".yml") else json.loads(text)

    raw = data.get("controls", data) if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping of control ID -> status")

    states: dict[str, dict] = {}
    for control_id, value in raw.items():
        if isinstance(value, str):
            states[str(control_id)] = {"status": value, "evidence": None, "rationale": None}
        elif isinstance(value, dict) and "status" in value:
            states[str(control_id)] = {
                "status": value["status"],
                "evidence": value.get("evidence"),
                "rationale": value.get("rationale"),
            }
        else:
            raise ValueError(f"{path}: invalid entry for '{control_id}' (expected status string or {{status, evidence, rationale}})")

    invalid = {cid: s["status"] for cid, s in states.items() if s["status"] not in VALID_STATUSES}
    if invalid:
        raise ValueError(
            f"Invalid statuses (allowed: {', '.join(sorted(VALID_STATUSES))}): {invalid}"
        )
    return states


def analyze(catalog: FrameworkCatalog, states: dict[str, dict]) -> dict:
    """Produce the gap-analysis report payload for one framework."""
    known_ids = {c.id for c in catalog.controls}
    unknown = sorted(set(states) - known_ids)

    by_status = {s: 0 for s in VALID_STATUSES}
    weighted_sum = 0.0
    assessable = 0
    gaps: list[dict] = []

    for control in catalog.controls:
        state = states.get(control.id)
        if state is None:
            continue
        status = state["status"]
        by_status[status] += 1
        if status != "not_applicable":
            assessable += 1
            weighted_sum += STATUS_WEIGHTS[status]
        if status in GAP_STATUSES:
            gaps.append(
                {
                    "id": control.id,
                    "title": control.title,
                    "group": control.extra.get("parent_label") or control.parent or "",
                    "status": status,
                    "evidence": state.get("evidence"),
                }
            )

    gaps.sort(key=lambda g: (GAP_STATUSES.index(g["status"]), g["id"]))
    unassessed = len(catalog.controls) - len(states)
    coverage_pct = round(100.0 * weighted_sum / assessable, 1) if assessable else 0.0

    # Per-group coverage (ISO theme / CSF category / RMiT section / CIS control).
    group_stats: dict[str, dict] = {}
    for control in catalog.controls:
        label = control.extra.get("parent_label") or control.parent or "(ungrouped)"
        stats = group_stats.setdefault(label, {"total": 0, "assessed": 0, "weighted": 0.0})
        stats["total"] += 1
        state = states.get(control.id)
        if state and state["status"] != "not_applicable":
            stats["assessed"] += 1
            stats["weighted"] += STATUS_WEIGHTS[state["status"]]

    groups = [
        {
            "group": label,
            "total": s["total"],
            "assessed": s["assessed"],
            "coverage_pct": round(100.0 * s["weighted"] / s["assessed"], 1) if s["assessed"] else None,
        }
        for label, s in sorted(group_stats.items())
    ]

    return {
        "framework": catalog.framework,
        "framework_name": catalog.name,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": {
            "total_controls": len(catalog.controls),
            "declared": len(states),
            "unassessed": unassessed,
            "by_status": by_status,
            "assessable": assessable,
            "coverage_pct": coverage_pct,
            "gap_count": len(gaps),
        },
        "unknown_control_ids": unknown,
        "gaps": gaps,
        "groups": groups,
    }


def render_markdown(report: dict) -> str:
    """Render the report payload as a Markdown document."""
    s = report["summary"]
    lines = [
        f"# Gap Analysis — {report['framework_name']}",
        "",
        f"- Framework key: `{report['framework']}`",
        f"- Generated: {report['generated_at']}",
        f"- Controls in catalog: {s['total_controls']} (declared: {s['declared']}, unassessed: {s['unassessed']})",
        f"- Coverage: **{s['coverage_pct']}%** of assessable controls",
        f"- Gaps: {s['gap_count']}",
        "",
        "## Status breakdown",
        "",
        "| Status | Count |",
        "|--------|-------|",
    ]
    for status, count in s["by_status"].items():
        lines.append(f"| {status} | {count} |")

    if report["unknown_control_ids"]:
        lines += ["", "## Warnings", "", "Unknown control IDs in the input (ignored):"]
        lines += [f"- `{cid}`" for cid in report["unknown_control_ids"]]

    lines += ["", "## Coverage by group", "", "| Group | Total | Assessed | Coverage % |", "|-------|-------|----------|------------|"]
    for g in report["groups"]:
        cov = f"{g['coverage_pct']}%" if g["coverage_pct"] is not None else "n/a"
        lines.append(f"| {g['group']} | {g['total']} | {g['assessed']} | {cov} |")

    if report["gaps"]:
        lines += ["", "## Gaps", "", "| ID | Title | Group | Status | Evidence |", "|----|-------|-------|--------|----------|"]
        for gap in report["gaps"]:
            evidence = (gap["evidence"] or "").replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {gap['id']} | {gap['title']} | {gap['group']} | {gap['status']} | {evidence} |")

    lines.append("")
    return "\n".join(lines)


def run(catalog: FrameworkCatalog, input_path: str | Path, out_dir: str, formats: list[str]) -> tuple[dict, list[Path]]:
    """Analyze and write reports; returns (report payload, written paths)."""
    states = parse_input_file(input_path)
    report = analyze(catalog, states)
    stem = report_stem(f"gap_{catalog.framework}")
    paths = write_reports(report, render_markdown(report), out_dir, stem, formats)
    return report, paths