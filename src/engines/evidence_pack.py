"""Evidence pack assembly (v0.18.0) — spec docs/specs/evidence-pack.md.

Pure module: no DB, no I/O beyond the final ZIP write performed by the caller's
data. ``build_files(sections)`` projects a dict of already-built section data into
the file tree described in the spec (§3): manifest.json, README.md, and one JSON
or Markdown file per section. Counts in the manifest are computed from the actual
section data here — never passed in — so they cannot drift from the files beside
them (spec §5).

Honesty rules encoded here (spec §6):
- Empty sections export as empty lists with count 0, never omitted.
- The working-snapshot disclaimer travels in manifest.json and README.md.
- ``not_included`` is explicit so the pack never over-claims coverage.
"""

from __future__ import annotations

import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

PACK_NAME = "grc-evidence-pack"
PACK_VERSION = 1

DISCLAIMER = (
    "This evidence pack was produced automatically from the stored GRC workspace "
    "at generation time. It is a working snapshot, not an approved audit artifact: "
    "review and approval by the ISMS owner are required before use in any audit or "
    "certification context. Nothing in this pack claims audit-readiness."
)

TIMESTAMP_NOTE = (
    "Record timestamps are server UTC stored naive (ISO-8601, no offset); "
    "generated_at fields are UTC with a Z suffix."
)

NOT_INCLUDED = [
    "ServiceNow sync data (demo-only feature with its own event log)",
    "framework catalog texts (shipped with the tool; version recorded in tool_version)",
]


def _slug(name: str) -> str:
    """Same convention as the CLI's export file naming."""
    import re

    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "report"


def _disambiguate(used: set[str], slug: str, row_id: int) -> str:
    """Slug collision → deterministic ``<slug>-<id>`` suffix (spec §3)."""
    if slug not in used:
        used.add(slug)
        return slug
    candidate = f"{slug}-{row_id}"
    while candidate in used:
        row_id += 1
        candidate = f"{slug}-{row_id}"
    used.add(candidate)
    return candidate


def build_files(sections: dict, tool_version: str) -> dict[str, bytes]:
    """Assemble the pack file tree. Returns ``{zip_path_name: utf-8 bytes}``.

    ``sections`` keys (all optional; missing means empty):
      assessments: list of dicts with name/framework/notes/created_at/updated_at/
                  declarations (list)/gap_markdown (str)
      risks_document, actions_document: dict documents from the pure engines
      vendors: list of dicts per §4.3 (score_result may be None + score_note)
      probe_targets, probe_runs: lists of dicts
      audit_entries: list of dicts, id ascending

    ``generated_at`` is stamped by the caller via ``sections["generated_at"]`` so
    engine tests stay deterministic; the CLI supplies a UTC ISO-8601 Z string.
    """
    generated_at = sections.get("generated_at") or datetime.now(
        timezone.utc
    ).isoformat(timespec="seconds").replace("+00:00", "Z")

    # --- Assessments → per-assessment directory -------------------------
    used_slugs: set[str] = set()
    files: dict[str, bytes] = {}
    declaration_count = 0
    for assessment in sections.get("assessments", []):
        slug = _disambiguate(used_slugs, _slug(assessment["name"]), assessment["id"])
        base = f"assessments/{slug}"
        declarations = assessment.get("declarations", [])
        declaration_count += len(declarations)
        files[f"{base}/declarations.json"] = json.dumps(
            {
                "assessment_id": assessment["id"],
                "name": assessment["name"],
                "framework": assessment["framework"],
                "notes": assessment.get("notes"),
                "created_at": assessment.get("created_at"),
                "updated_at": assessment.get("updated_at"),
                "declarations": declarations,
            },
            indent=2,
        ).encode("utf-8")
        files[f"{base}/gap_analysis.md"] = (
            assessment.get("gap_markdown", "").encode("utf-8")
        )

    # --- Single-file sections -------------------------------------------
    # register_document()/action_document() carry their records under "rows".
    risks_document = sections.get("risks_document") or {"rows": [], "summary": {}}
    actions_document = sections.get("actions_document") or {"rows": [], "summary": {}}
    files["risks.json"] = json.dumps(risks_document, indent=2).encode("utf-8")
    files["actions.json"] = json.dumps(actions_document, indent=2).encode("utf-8")

    vendors = sections.get("vendors", [])
    files["tpsa/vendors.json"] = json.dumps({"vendors": vendors}, indent=2).encode("utf-8")

    probe_targets = sections.get("probe_targets", [])
    probe_runs = sections.get("probe_runs", [])
    probe_results = sum(len(run.get("results", [])) for run in probe_runs)
    files["probes/targets.json"] = json.dumps({"targets": probe_targets}, indent=2).encode("utf-8")
    files["probes/runs.json"] = json.dumps(
        {"runs": probe_runs, "ordering_note": "nested results are per-run"}, indent=2
    ).encode("utf-8")

    audit_entries = sections.get("audit_entries", [])
    files["audit/audit_log.json"] = json.dumps(
        {
            "ordering": "id ascending (chronological)",
            "note": "All entries, unclamped. The dashboard API shows newest-first.",
            "entries": audit_entries,
        },
        indent=2,
    ).encode("utf-8")

    # --- Manifest: counts computed from the data above -------------------
    counts = {
        "assessments": len(sections.get("assessments", [])),
        "declarations": declaration_count,
        "risks": len(risks_document.get("rows", [])),
        "actions": len(actions_document.get("rows", [])),
        "vendors": len(vendors),
        "probe_targets": len(probe_targets),
        "probe_runs": len(probe_runs),
        "probe_results": probe_results,
        "audit_entries": len(audit_entries),
    }
    manifest = {
        "pack": PACK_NAME,
        "pack_version": PACK_VERSION,
        "tool_version": tool_version,
        "generated_at": generated_at,
        "scope": {
            "type": "full_snapshot",
            "note": "Entire database at generation time; no filters applied.",
        },
        "timestamp_note": TIMESTAMP_NOTE,
        "counts": counts,
        "not_included": NOT_INCLUDED,
        "disclaimer": DISCLAIMER,
    }
    files["manifest.json"] = json.dumps(manifest, indent=2).encode("utf-8")

    # --- README mirrors the manifest exactly (spec §6.8) -----------------
    readme_lines = [
        "# GRC evidence pack",
        "",
        DISCLAIMER,
        "",
        f"- Tool version: {tool_version}",
        f"- Generated at: {generated_at} (UTC)",
        "- Scope: full snapshot of the database at generation time; no filters applied.",
        "",
        TIMESTAMP_NOTE,
        "",
        "## Contents",
        "",
        "| Section | File(s) | Count |",
        "|---|---|---|",
        f"| Assessments & declarations | assessments/<slug>/declarations.json + gap_analysis.md | {counts['assessments']} assessment(s), {counts['declarations']} declaration(s) |",
        f"| Risk register | risks.json | {counts['risks']} risk(s) |",
        f"| Corrective actions | actions.json | {counts['actions']} action(s) |",
        f"| TPSA vendor assessments | tpsa/vendors.json | {counts['vendors']} vendor(s) |",
        f"| Probe targets | probes/targets.json | {counts['probe_targets']} target(s) |",
        f"| Probe runs & results | probes/runs.json | {counts['probe_runs']} run(s), {counts['probe_results']} result(s) |",
        f"| Audit log | audit/audit_log.json | {counts['audit_entries']} entr{'y' if counts['audit_entries'] == 1 else 'ies'} |",
        "",
        "## Honesty notes",
        "",
        "- `treatment: null` in risks means **undecided** (a human decision not yet made),",
        "  not missing data. Same for owner/notes fields left null.",
        "- Probe statuses are **observations** of declared targets at `observed_at`; they do",
        "  not feed control status automatically, and attaching evidence to a control is an",
        "  explicit logged action.",
        "- Declarations keep `evidence` and `rationale` as distinct stored fields — no",
        "  conflation or synthesis.",
        "- Vendors with an incomplete answer set carry `score_result: null` plus a factual",
        "  note; scores are never partial or invented.",
        "- No actors, owners, or dates are fabricated anywhere in this pack.",
        "",
        "## Not included",
        "",
    ]
    readme_lines += [f"- {item}" for item in NOT_INCLUDED]
    files["README.md"] = ("\n".join(readme_lines) + "\n").encode("utf-8")

    return files


def write_pack(files: dict[str, bytes], out_path: Path) -> None:
    """Write the assembled file tree to ``out_path`` as a DEFLATED ZIP.

    Files are written in sorted path order for deterministic output. Parent
    directories are created if missing (spec §2).
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(files):
            zf.writestr(name, files[name])