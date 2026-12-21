"""Generate frameworks/bnm_rmit.yaml from verified clause metadata + original paraphrases.

Input: rmit_clauses.json (temp dir) — factual clause metadata only: section,
       section_title, clause_id, type (S/G). The verbatim 'text' field is NEVER
       read into the repo output.
Paraphrases: scripts/rmit_summaries.py — original practitioner-written summaries.

License note: BNM policy documents are Crown copyright. Clause identifiers and
paragraph types are factual data; all requirement statements in this YAML are
original paraphrases, not verbatim reproductions.
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rmit_summaries import (  # noqa: E402
    SUMMARIES, SECTION_TITLES, SECTION_COUNTS, G_CLAUSES, validate,
)

import yaml

TEMP = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode")
OUT = Path(__file__).resolve().parent.parent / "frameworks" / "bnm_rmit.yaml"

HEADER = """# =============================================================================
# Bank Negara Malaysia — Risk Management in Technology (RMiT)
# Source document: BNM/RH/PD 028-98, issued 25 September 2026; effective date
#   28 November 2025 per paragraph 4.1 of the policy document (both dates are
#   as stated in the official PDF). Scope: main body sections 8 to 18.
# BNM policy documents are Crown copyright: NO verbatim clause text is
#   reproduced. Clause IDs and S/G paragraph types are factual identifiers;
#   all requirement statements below are original practitioner-written
#   paraphrases produced for this project.
# Type legend:
#   S = mandatory requirement ("must" / "shall")
#   G = guidance or encouraged practice ("should" / "may")
# Structure verified 2026-12-21 against the official PDF: 121 clauses across
#   11 sections (S=111, G=10).
# =============================================================================
"""


def main() -> None:
    clauses = json.loads((TEMP / "rmit_clauses.json").read_text(encoding="utf-8"))

    # Gate 1: summaries cross-checked against parser output (IDs, types, counts).
    clause_ids = [c["clause_id"] for c in clauses]
    types = {c["clause_id"]: c["type"] for c in clauses}
    problems = validate(clause_ids, types)
    assert not problems, problems

    # Gate 2: hard structural assertions (independent of rmit_summaries constants).
    assert len(clauses) == 121, len(clauses)
    assert sum(SECTION_COUNTS.values()) == 121
    g_actual = {c["clause_id"] for c in clauses if c["type"] == "G"}
    assert g_actual == G_CLAUSES, (sorted(g_actual), sorted(G_CLAUSES))

    # Gate 3: section titles from the parser must match verified titles.
    for sec_num, title in SECTION_TITLES.items():
        parsed = {c["section_title"] for c in clauses if c["section"] == sec_num}
        assert parsed == {title}, (sec_num, parsed, title)

    # Gate 4: per-section counts.
    per_section = Counter(c["section"] for c in clauses)
    assert dict(per_section) == SECTION_COUNTS, dict(per_section)

    sections_out = [
        {
            "id": sec_num,
            "title": title,
            "clause_count": SECTION_COUNTS[sec_num],
            "mandatory_count": sum(
                1 for c in clauses if c["section"] == sec_num and c["type"] == "S"
            ),
            "guidance_count": sum(
                1 for c in clauses if c["section"] == sec_num and c["type"] == "G"
            ),
        }
        for sec_num, title in sorted(SECTION_TITLES.items())
    ]

    # Repo output carries factual metadata + paraphrase ONLY. The verbatim
    # 'text' field is deliberately not copied.
    clauses_out = [
        {
            "id": c["clause_id"],
            "section": c["section"],
            "type": c["type"],
            "requirement": SUMMARIES[c["clause_id"]],
        }
        for c in clauses
    ]

    doc = {
        "framework": "bnm-rmit",
        "name": "Risk Management in Technology (RMiT)",
        "document_reference": "BNM/RH/PD 028-98",
        "version": "BNM/RH/PD 028-98",
        "publisher": "Bank Negara Malaysia",
        "source_url": "https://www.bnm.gov.my",
        "issued_date": "2026-09-25",
        "effective_date": "2025-11-28",
        "license": (
            "Crown copyright (BNM): clause IDs and types are factual identifiers; "
            "requirement statements are original paraphrases"
        ),
        "verified_date": "2026-12-21",
        "type_legend": {
            "S": "mandatory requirement ('must' / 'shall')",
            "G": "guidance or encouraged practice ('should' / 'may')",
        },
        "sections": sections_out,
        "clauses": clauses_out,
    }

    body = yaml.dump(doc, sort_keys=False, allow_unicode=True, width=120, default_flow_style=False)
    OUT.write_text(HEADER + body, encoding="utf-8")

    # Reload check.
    reloaded = yaml.safe_load(OUT.read_text(encoding="utf-8"))
    assert len(reloaded["clauses"]) == 121
    assert len(reloaded["sections"]) == 11
    g_count = sum(1 for c in reloaded["clauses"] if c["type"] == "G")
    assert g_count == 10, g_count

    print(f"wrote {OUT}: 121 clauses across 11 sections (S=111, G=10)")


if __name__ == "__main__":
    main()