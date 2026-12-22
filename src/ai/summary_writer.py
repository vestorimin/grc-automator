"""AI executive-summary writer, grounded in verified catalog data.

The engines produce the numbers; this module asks the local Basalt model to
write the executive narrative around them. Grounding rules:

- The prompt contains only real data (engine payloads) — no invented context.
- Control IDs found in the generated text are verified against the catalog and
  returned as ``cited_ids``; anything the model mentions that is not a real
  control ID is never presented as a source.
"""

import re

from ..models.control import FrameworkCatalog
from .client import BasaltClient
from .grc_assistant import mentions_control_id

# Keep the prompt small even for large catalogs: only the most severe gaps.
MAX_GAP_LINES = 25

_HEADING_RE = re.compile(r"^#{1,6}\s")


def strip_leading_headings(text: str) -> str:
    """Remove Markdown heading lines from the start of *text*.

    The renderer already supplies the document title and the section heading
    ("## Executive summary"); a model that echoes its own title (e.g.
    "# Executive Compliance Summary") would duplicate them in the report.
    Only *leading* headings are removed — mid-document subheadings are kept
    as useful structure. Returns the remaining text with surrounding
    whitespace trimmed; empty when the input was headings/blank lines only.
    """
    lines = text.splitlines()
    i = 0
    while i < len(lines) and (not lines[i].strip() or _HEADING_RE.match(lines[i].strip())):
        i += 1
    return "\n".join(lines[i:]).strip()

SUMMARY_SYSTEM_PROMPT = """You are a GRC analyst writing an executive compliance summary \
for a small or medium-sized business that has self-assessed against a security framework.

Rules:
- Use ONLY the assessment data provided. Never invent control IDs, clause numbers, \
titles, deadlines or statistics that are not in the data.
- Cite control IDs (e.g. A.5.1, GV.OC-01) exactly as they appear in the data when \
referring to specific controls.
- Structure: 1) current posture (2-3 sentences), 2) key risks (short bullets citing \
control IDs), 3) remediation priorities (3-5 ordered items, each citing control IDs), \
4) suggested next steps (2-3 bullets).
- Do NOT output any headings or a document title — the report renderer supplies \
the section heading. Output body paragraphs and bullets only.
- Plain business language; no marketing fluff. 250-400 words total."""


def build_data_block(assessment_name: str, gap: dict, maturity: dict) -> str:
    """Compact, faithful representation of the assessment for the prompt."""
    s = gap["summary"]
    lines = [
        f'Assessment: "{assessment_name}"',
        f"Standard: {gap['framework_name']} (key: {gap['framework']})",
        f"Controls in catalog: {s['total_controls']}; declared: {s['declared']}; "
        f"unassessed: {s['unassessed']}",
        f"Coverage: {s['coverage_pct']}% of assessable controls; gaps: {s['gap_count']}",
        "Status breakdown: " + ", ".join(f"{k}={v}" for k, v in s["by_status"].items()),
    ]
    if maturity["level"] is None:
        lines.append("Maturity: not assessed")
    else:
        lines.append(
            f"Maturity: level {maturity['level']} ({maturity['label']}), "
            f"weighted score {maturity['score']}"
        )

    assessed_groups = [g for g in gap["groups"] if g["coverage_pct"] is not None]
    assessed_groups.sort(key=lambda g: g["coverage_pct"])
    if assessed_groups:
        lines.append(
            "Weakest groups: "
            + "; ".join(f"{g['group']} {g['coverage_pct']}%" for g in assessed_groups[:5])
        )

    if gap["gaps"]:
        shown = min(MAX_GAP_LINES, len(gap["gaps"]))
        lines.append(f"Gap controls (top {shown} by severity):")
        for g in gap["gaps"][:MAX_GAP_LINES]:
            lines.append(f"- {g['id']} | {g['title']} | {g['status']} | {g['group']}")
    return "\n".join(lines)


def verified_citations(text: str, catalog: FrameworkCatalog, limit: int = 20) -> list[str]:
    """Catalog control IDs that actually appear in the generated text."""
    cited = [c.id for c in catalog.controls if mentions_control_id(c.id, text)]
    return sorted(cited)[:limit]


def write_executive_summary(
    client: BasaltClient,
    catalog: FrameworkCatalog,
    assessment_name: str,
    gap: dict,
    maturity: dict,
) -> dict:
    """Generate the AI narrative; returns ``{"narrative", "cited_ids"}``."""
    user_prompt = (
        "Assessment data (computed by GRC Automator from declared control states):\n"
        f"{build_data_block(assessment_name, gap, maturity)}\n\n"
        "Write the executive summary now."
    )
    narrative = strip_leading_headings(client.chat(
        [
            {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]
    ))
    if not narrative:
        # Headings-only output carries no usable content; degrade honestly to
        # the deterministic report instead of embedding an empty section.
        raise ValueError("model returned no narrative content")
    return {
        "narrative": narrative,
        "cited_ids": verified_citations(narrative, catalog),
    }