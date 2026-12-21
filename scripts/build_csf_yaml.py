"""Generate frameworks/nist_csf.yaml from verified extraction data.

Inputs (verified against official NIST CSWP 29 PDF):
  - csf_ids.json    : 134 nodes (6 functions, 22 categories, 106 subcategories)
  - csf_full.json   : verbatim outcome statements + category descriptions

Output: frameworks/nist_csf.yaml — public domain text, attributed.
"""

import json
from pathlib import Path

import yaml

TEMP = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode")
OUT = Path(__file__).resolve().parent.parent / "frameworks" / "nist_csf.yaml"

HEADER = """# =============================================================================
# NIST Cybersecurity Framework v2.0 — control catalog
# Source: NIST CSWP 29 (February 2024), https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf
# License: Public domain (U.S. Government work). Subcategory outcome statements and
#          category descriptions reproduced verbatim from the publication.
# Structure verified 2026-12-21 against the official PDF: 6 functions,
#          22 categories, 106 subcategories.
# =============================================================================
"""


def main() -> None:
    ids = json.loads((TEMP / "csf_ids.json").read_text(encoding="utf-8"))
    full = json.loads((TEMP / "csf_full.json").read_text(encoding="utf-8"))

    outcomes = {s["ref_id"]: s["outcome"] for s in full["subcategories"]}
    cat_desc = {c["ref_id"]: c["description"] for c in full["categories"]}

    functions_out = []
    for f in [n for n in ids if n["depth"] == 1]:
        cats = []
        for c in [n for n in ids if n["depth"] == 2 and n["ref_id"].startswith(f["ref_id"] + ".")]:
            subs = []
            for s in [
                n for n in ids if n["depth"] == 3 and n["ref_id"].startswith(c["ref_id"] + "-")
            ]:
                outcome = outcomes.get(s["ref_id"], "")
                if not outcome:
                    raise SystemExit(f"missing outcome for {s['ref_id']}")
                subs.append({"id": s["ref_id"], "outcome": outcome})
            desc = cat_desc.get(c["ref_id"], "")
            if not desc:
                raise SystemExit(f"missing description for {c['ref_id']}")
            cats.append(
                {"id": c["ref_id"], "name": c["name"], "description": desc, "subcategories": subs}
            )
        functions_out.append({"id": f["ref_id"], "name": f["name"], "categories": cats})

    doc = {
        "framework": "nist-csf-2.0",
        "name": "NIST Cybersecurity Framework",
        "version": "2.0",
        "publisher": "National Institute of Standards and Technology (NIST)",
        "source_url": "https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf",
        "license": "public-domain",
        "verified_date": "2026-12-21",
        "functions": functions_out,
    }

    n_funcs = len(functions_out)
    n_cats = sum(len(f["categories"]) for f in functions_out)
    n_subs = sum(len(c["subcategories"]) for f in functions_out for c in f["categories"])
    assert (n_funcs, n_cats, n_subs) == (6, 22, 106), (n_funcs, n_cats, n_subs)

    body = yaml.dump(doc, sort_keys=False, allow_unicode=True, width=4096, default_flow_style=False)
    OUT.write_text(HEADER + body, encoding="utf-8")
    print(f"wrote {OUT}: {n_funcs} functions, {n_cats} categories, {n_subs} subcategories")


if __name__ == "__main__":
    main()