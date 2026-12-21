"""Generate frameworks/cis_controls.yaml from the verified OSCAL extraction.

Input: cis_ids.json — parsed from the official CIS Controls v8 OSCAL catalog
       (CISecurity/CISControls_OSCAL, src/catalogs/xml/cis-controls-v8_OSCAL-1.0.xml).

License note: non-member CIS products are governed by CC BY-NC-ND 4.0. Verbatim
safeguard statements are reproduced unmodified with attribution; any analysis or
description around them is written independently in this project.
"""

import json
from pathlib import Path

import yaml

TEMP = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode")
OUT = Path(__file__).resolve().parent.parent / "frameworks" / "cis_controls.yaml"

HEADER = """# =============================================================================
# CIS Critical Security Controls v8 — control catalog
# Source: Center for Internet Security, official OSCAL catalog
#         (CISecurity/CISControls_OSCAL, cis-controls-v8_OSCAL-1.0.xml)
# License: CC BY-NC-ND 4.0 (non-member CIS products). Safeguard and control
#          statements reproduced VERBATIM and unmodified, with attribution to
#          Center for Internet Security. No derivative modifications applied.
# Structure verified 2026-12-21: 18 controls, 153 safeguards.
# =============================================================================
"""


def main() -> None:
    data = json.loads((TEMP / "cis_ids.json").read_text(encoding="utf-8"))

    controls_out = []
    n_safeguards = 0
    for c in data["controls"]:
        num = c["control_id"].split("-")[1]
        safeguards = []
        for s in c["safeguards"]:
            s_num = s["safeguard_id"].split("-", 1)[1]  # e.g. "cisc-1.1" -> "1.1"
            safeguards.append(
                {
                    "id": s_num,
                    "title": s["title"],
                    "statement": s["statement"],
                    "implementation_groups": [int(g) for g in s["implementation_groups"]],
                    "security_functions": s["security_functions"],
                    "asset_type": s.get("asset_type", ""),
                }
            )
            n_safeguards += 1
        controls_out.append(
            {
                "id": f"CIS Control {num}",
                "name": c["title"],
                "statement": c["statement"],
                "safeguard_count": len(safeguards),
                "safeguards": safeguards,
            }
        )

    assert len(controls_out) == 18 and n_safeguards == 153, (len(controls_out), n_safeguards)

    doc = {
        "framework": "cis-controls-v8",
        "name": "CIS Critical Security Controls",
        # Version per the official OSCAL catalog metadata (<version>8.0</version>)
        "version": "8",
        "publisher": "Center for Internet Security (CIS)",
        "source_url": "https://www.cisecurity.org/controls/",
        "license": "CC-BY-NC-ND-4.0",
        "attribution": "Includes CIS Controls content from Center for Internet Security, used under CC BY-NC-ND 4.0 (non-member license). Verbatim statements unmodified.",
        "verified_date": "2026-12-21",
        "controls": controls_out,
    }

    body = yaml.dump(doc, sort_keys=False, allow_unicode=True, width=4096, default_flow_style=False)
    OUT.write_text(HEADER + body, encoding="utf-8")
    print(f"wrote {OUT}: 18 controls, {n_safeguards} safeguards")


if __name__ == "__main__":
    main()