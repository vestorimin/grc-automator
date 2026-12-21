"""Generate frameworks/nist_ai_rmf.yaml from the official NIST AI RMF playbook.

Inputs (verified against authoritative sources 2026-12-21/22):
  - playbook.json : official NIST AI RMF Playbook (airc.nist.gov/docs/playbook.json),
                    a list of 72 subcategory entries with verbatim outcome
                    descriptions, suggested actions (markdown string), AI actors, topics.
  - CATEGORY_STATEMENTS below: the 19 category outcome statements, verbatim from
    NIST AI 100-1 body text (public domain).

Output: frameworks/nist_ai_rmf.yaml — public domain text, attributed.

Canonical ID scheme (project decision): abbreviated subcategory IDs (GV-1.1) with
parent category ids (GV-1), so GenAI Profile action parents (GV-1.1-001 -> GV-1.1)
match directly. Full names ("GOVERN 1.1") are kept in each unit's title.
"""

import json
import sys
from pathlib import Path

import yaml

TEMP = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode")
OUT = Path(__file__).resolve().parent.parent / "frameworks" / "nist_ai_rmf.yaml"

# Function metadata: canonical key -> (id, name). Order = RMF order.
FUNCTIONS = [
    ("GV", "GOVERN"),
    ("MP", "MAP"),
    ("MS", "MEASURE"),
    ("MG", "MANAGE"),
]

# Category outcome statements — verbatim from NIST AI 100-1 (public domain).
CATEGORY_STATEMENTS = {
    "GV-1": "Policies, processes, procedures, and practices across the organization related to the mapping, measuring, and managing of AI risks are in place, transparent, and implemented effectively.",
    "GV-2": "Accountability structures are in place so that the appropriate teams and individuals are empowered, responsible, and trained for mapping, measuring, and managing AI risks.",
    "GV-3": "Workforce diversity, equity, inclusion, and accessibility processes are prioritized in the mapping, measuring, and managing of AI risks throughout the lifecycle.",
    "GV-4": "Organizational teams are committed to a culture that considers and communicates AI risk.",
    "GV-5": "Processes are in place for robust engagement with relevant AI actors.",
    "GV-6": "Policies and procedures are in place to address AI risks and benefits arising from third-party software and data and other supply chain issues.",
    "MP-1": "Context is established and understood.",
    "MP-2": "Categorization of the AI system is performed.",
    "MP-3": "AI capabilities, targeted usage, goals, and expected benefits and costs compared with appropriate benchmarks are understood.",
    "MP-4": "Risks and benefits are mapped for all components of the AI system including third-party software and data.",
    "MP-5": "Impacts to individuals, groups, communities, organizations, and society are characterized.",
    "MS-1": "Appropriate methods and metrics are identified and applied.",
    "MS-2": "AI systems are evaluated for trustworthy characteristics.",
    "MS-3": "Mechanisms for tracking identified AI risks over time are in place.",
    "MS-4": "Feedback about efficacy of measurement is gathered and assessed.",
    "MG-1": "AI risks based on assessments and other analytical output from the MAP and MEASURE functions are prioritized, responded to, and managed.",
    "MG-2": "Strategies to maximize AI benefits and minimize negative impacts are planned, prepared, implemented, documented, and informed by input from relevant AI actors.",
    "MG-3": "AI risks and benefits from third-party entities are managed.",
    "MG-4": "Risk treatments, including response and recovery, and communication plans for the identified and measured AI risks are documented and monitored regularly.",
}

# Expected per-category subcategory counts (verified against playbook.json + AI 100-1).
EXPECTED_PER_CATEGORY = {
    "GV-1": 7, "GV-2": 3, "GV-3": 2, "GV-4": 3, "GV-5": 2, "GV-6": 2,
    "MP-1": 6, "MP-2": 3, "MP-3": 5, "MP-4": 2, "MP-5": 2,
    "MS-1": 3, "MS-2": 13, "MS-3": 3, "MS-4": 3,
    "MG-1": 4, "MG-2": 4, "MG-3": 2, "MG-4": 3,
}
EXPECTED_PER_FUNCTION = {"GV": 19, "MP": 18, "MS": 22, "MG": 13}


def fail(msg: str) -> None:
    print(f"GATE FAILED: {msg}", file=sys.stderr)
    raise SystemExit(1)


def canonical_subcat_id(title: str) -> str:
    """'GOVERN 1.1' -> 'GV-1.1' (abbreviated canonical form)."""
    parts = title.split()
    if len(parts) != 2:
        fail(f"unexpected playbook title {title!r}")
    func, num = parts
    prefix = {"GOVERN": "GV", "MAP": "MP", "MEASURE": "MS", "MANAGE": "MG"}.get(func)
    if prefix is None:
        fail(f"unknown function word in title {title!r}")
    return f"{prefix}-{num}"


def parse_actions(markdown: str, title: str) -> list[str]:
    """Parse the playbook's section_actions markdown string into a flat bullet list.

    Handles '* ' and '- ' markers (with or without a space after '-'), nested
    indentation (flattened), and discards lead-in lines such as
    'Organizational AI risk management policies should be designed to:'.
    """
    actions = []
    for line in markdown.split("\n"):
        s = line.strip()
        if not s:
            continue
        if s.startswith("*"):
            actions.append(s[1:].strip())
        elif s.startswith("-"):
            rest = s[1:].strip()
            if rest:  # '-Establish ...' (no space) and '- Establish ...'
                actions.append(rest)
        # any other line is a lead-in / narrative sentence -> skipped
    if not actions:
        fail(f"{title}: section_actions parsed to zero bullets")
    return actions


def main() -> None:
    entries = json.loads((TEMP / "playbook.json").read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        fail("playbook.json top level is not a list")

    # ---- structural gates -------------------------------------------------
    if len(entries) != 72:
        fail(f"expected 72 playbook entries, got {len(entries)}")

    required_keys = {"AI Actors", "Topic", "category", "description", "title", "type"}
    per_category: dict[str, int] = {}
    per_function: dict[str, int] = {"GV": 0, "MP": 0, "MS": 0, "MG": 0}
    total_actions = 0

    for e in entries:
        missing = required_keys - set(e)
        if missing:
            fail(f"playbook entry {e.get('title', '?')!r} missing keys {sorted(missing)}")
        cat = e["category"]  # e.g. 'GOVERN-1'
        prefix, num = cat.split("-")
        word_map = {"GOVERN": "GV", "MAP": "MP", "MEASURE": "MS", "MANAGE": "MG"}
        if prefix not in word_map:
            fail(f"unknown category prefix {prefix!r} in entry {e['title']!r}")
        cid = f"{word_map[prefix]}-{num}"
        sid = canonical_subcat_id(e["title"])
        cid_from_title = sid.rsplit(".", 1)[0]  # 'GV-1.1' -> 'GV-1'
        if cid_from_title != cid:
            fail(f"category/title mismatch for {e['title']!r}: {cid} vs {cid_from_title}")
        if not e["description"].strip():
            fail(f"{e['title']}: empty description")
        per_category[cid] = per_category.get(cid, 0) + 1
        per_function[sid.split("-")[0]] += 1
        total_actions += len(parse_actions(e["section_actions"], e["title"]))

    if per_category != EXPECTED_PER_CATEGORY:
        fail(f"per-category counts mismatch: {per_category}")
    if per_function != EXPECTED_PER_FUNCTION:
        fail(f"per-function counts mismatch: {per_function}")
    if total_actions != 607:
        fail(f"expected 607 parsed action bullets, got {total_actions}")

    # ---- build YAML -------------------------------------------------------
    by_category: dict[str, list[dict]] = {}
    for e in entries:
        sid = canonical_subcat_id(e["title"])
        cid = sid.rsplit(".", 1)[0]  # 'GV-1.1' -> 'GV-1'
        by_category.setdefault(cid, []).append(
            {
                "id": sid,
                "title": e["title"],
                "outcome": e["description"].strip(),
                "actions": parse_actions(e["section_actions"], e["title"]),
                "actors": list(e["AI Actors"]),
                "topics": list(e["Topic"]),
            }
        )

    functions_out = []
    for fid, fname in FUNCTIONS:
        cats = []
        for cid in sorted(
            (c for c in by_category if c.startswith(fid + "-")),
            key=lambda c: int(c.split("-")[1]),
        ):
            prefix_word = {"GV": "GOVERN", "MP": "MAP", "MS": "MEASURE", "MG": "MANAGE"}[fid]
            num = cid.split("-")[1]
            cats.append(
                {
                    "id": cid,
                    "name": f"{prefix_word} {num}",
                    "description": CATEGORY_STATEMENTS[cid],
                    "subcategories": by_category[cid],
                }
            )
        functions_out.append({"id": fid, "name": fname, "categories": cats})

    doc = {
        "framework": "nist-ai-rmf-1.0",
        "name": "NIST AI Risk Management Framework",
        "version": "1.0",
        "publisher": "National Institute of Standards and Technology (NIST)",
        "source_url": "https://www.nist.gov/itl/ai-risk-management-framework",
        "license": "public-domain",
        "verified_date": "2026-12-22",
        "functions": functions_out,
    }

    header = (
        "# =============================================================================\n"
        "# NIST AI Risk Management Framework (AI RMF 1.0) — control catalog\n"
        "# Source: NIST AI 100-1 (January 2023) + official AI RMF Playbook\n"
        "#         (https://airc.nist.gov/docs/playbook.json)\n"
        "# License: Public domain (U.S. Government work). Subcategory outcome statements,\n"
        "#          category statements, and suggested actions reproduced verbatim.\n"
        "# Structure verified 2026-12-22 against playbook.json: 4 functions,\n"
        "#          19 categories, 72 subcategories, 607 suggested-action bullets.\n"
        "# Canonical IDs are abbreviated (GV-1.1) so NIST GenAI Profile action parents\n"
        "#          (GV-1.1-001 -> GV-1.1) match directly; full names kept in titles.\n"
        "# =============================================================================\n"
    )
    body = yaml.dump(doc, sort_keys=False, allow_unicode=True, width=4096)
    OUT.write_text(header + body, encoding="utf-8")
    print(f"wrote {OUT} ({len(body)} chars)")
    print(f"functions={len(functions_out)} categories={sum(len(f['categories']) for f in functions_out)} "
          f"subcategories={sum(len(c['subcategories']) for f in functions_out for c in f['categories'])} "
          f"actions={total_actions}")


if __name__ == "__main__":
    main()