"""Generate frameworks/iso27001.yaml from verified IDs/titles + original descriptions.

Input: iso_ids.json — 93 Annex A reference control id/name pairs verified against
       authoritative sources on 2026-12-21 (A.5.1 .. A.8.34).

License note: ISO/IEC 27001:2022 is copyrighted. Control IDs and titles are used
as factual identifiers (standard practice for compliance mapping tools); no
verbatim standard text is reproduced. All descriptions in iso_descriptions.py
are original practitioner-written summaries. The 'category' field is a project
annotation, not part of the standard.
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from iso_descriptions import DESCRIPTIONS, THEMES  # noqa: E402

import yaml

TEMP = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode")
OUT = Path(__file__).resolve().parent.parent / "frameworks" / "iso27001.yaml"

HEADER = """# =============================================================================
# ISO/IEC 27001:2022 — Annex A reference control catalog
# Control IDs and titles are factual identifiers verified against authoritative
#   sources on 2026-12-21 (93 controls: A.5 x37, A.6 x8, A.7 x14, A.8 x34).
# ISO/IEC 27001:2022 is copyrighted: NO verbatim standard text is reproduced.
#   All descriptions are original practitioner-written summaries by this project.
# The 'category' field (policy/process/technical/physical) is a project
#   annotation for filtering, not part of the standard.
# =============================================================================
"""


def main() -> None:
    data = json.loads((TEMP / "iso_ids.json").read_text(encoding="utf-8"))
    ref = [x for x in data if x["section"] == "reference_controls"]
    assert len(ref) == 93, len(ref)

    ids = {x["ref_id"] for x in ref}
    missing = ids - set(DESCRIPTIONS)
    extra = set(DESCRIPTIONS) - ids
    assert not missing and not extra, (sorted(missing), sorted(extra))

    theme_counts = Counter(x["ref_id"].split(".")[1] for x in ref)
    expected = {"5": 37, "6": 8, "7": 14, "8": 34}
    assert dict(theme_counts) == expected, dict(theme_counts)

    controls_out = []
    for x in ref:
        theme_key = x["ref_id"].split(".")[1]
        controls_out.append(
            {
                "id": x["ref_id"],
                "title": x["name"],
                "theme": f"A.{theme_key}",
                "category": x["category"],
                "description": DESCRIPTIONS[x["ref_id"]],
            }
        )

    themes_out = [
        {
            "id": k,
            "name": v["name"],
            "description": v["description"],
            "control_count": expected[k.split(".")[1]],
        }
        for k, v in THEMES.items()
    ]

    doc = {
        "framework": "iso-27001-2022",
        "name": "ISO/IEC 27001:2022 Annex A Reference Controls",
        "version": "2022",
        "publisher": "ISO/IEC",
        "source_url": "https://www.iso.org/standard/27001",
        "license": "proprietary (IDs/titles used as factual identifiers; descriptions are original work)",
        "verified_date": "2026-12-21",
        "themes": themes_out,
        "controls": controls_out,
    }

    body = yaml.dump(doc, sort_keys=False, allow_unicode=True, width=4096, default_flow_style=False)
    OUT.write_text(HEADER + body, encoding="utf-8")
    print(f"wrote {OUT}: 93 controls across 4 themes (A.5 x37, A.6 x8, A.7 x14, A.8 x34)")


if __name__ == "__main__":
    main()