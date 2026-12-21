"""Extract NIST CSF 2.0 subcategory outcomes and category descriptions from the
official NIST CSWP 29 PDF text (public domain, US Government work).

Source: csf20_text.txt extracted from https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf
Structure verified against csf_ids.json (6 functions, 22 categories, 106 subcategories).

PDF extraction artifacts handled:
- Spaces inserted inside IDs (e.g. "ID .RA-01", "P R.AT-01") -> char-tolerant regex
- Wrapped bullet lines -> continuation joining until next bullet/page marker
- Replacement chars (\ufffd) from special glyphs -> stripped
"""

import json
import re
from pathlib import Path

TEMP = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode")
TEXT_FILE = TEMP / "csf20_text.txt"
IDS_FILE = TEMP / "csf_ids.json"
OUT_FILE = TEMP / "csf_full.json"


def tolerant_pattern(idstr: str) -> str:
    """Regex matching the ID even when PDF extraction inserted spaces inside it."""
    return r"\s*".join(re.escape(c) for c in idstr)


def clean(text: str) -> str:
    text = text.replace("\ufffd", "")
    text = re.sub(r"\s+", " ", text).strip()
    # Drop trailing page-number artifacts like " 19" left on continuation lines
    return text


def main() -> None:
    lines = TEXT_FILE.read_text(encoding="utf-8").splitlines()
    ids = json.loads(IDS_FILE.read_text(encoding="utf-8"))

    functions = [n for n in ids if n["depth"] == 1]
    categories = [n for n in ids if n["depth"] == 2]
    subcategories = [n for n in ids if n["depth"] == 3]

    # --- Subcategory outcomes ---
    def is_stop(line: str) -> bool:
        s = line.strip()
        if not s:
            return True
        if s.startswith("=== PAGE"):
            return True
        # next bullet with an ID-like token before the colon
        if re.match(r"^\s*[o\u2022\-]?\s*[A-Z]{2}\s*\.", s):
            return True
        return False

    outcomes: dict[str, str] = {}
    for i, line in enumerate(lines):
        # tolerant ID match at a bullet position
        m = re.match(
            r"^\s*[o\u2022\-]?\s*((?:G\s*V|I\s*D|P\s*R|D\s*E|R\s*S|R\s*C)"
            + r"\s*\.\s*[A-Z]{2}\s*-\s*\d{2})\s*:\s*(.*)",
            line,
        )
        if not m:
            continue
        raw_id = re.sub(r"\s+", "", m.group(1))
        text_parts = [m.group(2)]
        j = i + 1
        while j < len(lines) and not is_stop(lines[j]):
            text_parts.append(lines[j])
            j += 1
        outcome = clean(" ".join(text_parts))
        if raw_id in outcomes:
            # keep the longer variant (handles duplicate mentions e.g. TOC vs body)
            if len(outcome) > len(outcomes[raw_id]):
                outcomes[raw_id] = outcome
        else:
            outcomes[raw_id] = outcome

    missing_subs = [s["ref_id"] for s in subcategories if s["ref_id"] not in outcomes]

    # --- Category descriptions ("(ID.XX): description" in the Core section) ---
    cat_desc: dict[str, str] = {}
    for i, line in enumerate(lines):
        m = re.search(
            r"\((" + r"(?:GV|ID|PR|DE|RS|RC)\s*\.\s*[A-Z]{2}" + r")\)\s*:\s*(.*)",
            line,
        )
        if not m:
            continue
        raw_cat = re.sub(r"\s+", "", m.group(1))
        text_parts = [m.group(2)]
        j = i + 1
        while j < len(lines) and not is_stop(lines[j]):
            # stop at the next category header or bullet too
            if re.search(r"\((?:GV|ID|PR|DE|RS|RC)\s*\.\s*[A-Z]{2}\)", lines[j]):
                break
            text_parts.append(lines[j])
            j += 1
        desc = clean(" ".join(text_parts))
        if raw_cat not in cat_desc or len(desc) > len(cat_desc[raw_cat]):
            cat_desc[raw_cat] = desc

    missing_cats = [c["ref_id"] for c in categories if c["ref_id"] not in cat_desc]

    result = {
        "source": "NIST CSWP 29 (CSF 2.0), public domain",
        "functions": [{"ref_id": f["ref_id"], "name": f["name"]} for f in functions],
        "categories": [
            {
                "ref_id": c["ref_id"],
                "name": c["name"],
                "description": cat_desc.get(c["ref_id"], ""),
            }
            for c in categories
        ],
        "subcategories": [
            {
                "ref_id": s["ref_id"],
                "outcome": outcomes.get(s["ref_id"], ""),
            }
            for s in subcategories
        ],
    }

    OUT_FILE.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"subcategories with outcome: {len(outcomes)}/{len(subcategories)}")
    print(f"missing subcategory outcomes: {missing_subs}")
    print(f"categories with description: {len(cat_desc)}/{len(categories)}")
    print(f"missing category descriptions: {missing_cats}")
    # sanity sample
    for ref in ("GV.OC-01", "ID.RA-01", "RC.CO-03"):
        print(ref, "->", outcomes.get(ref, "<MISSING>")[:90])


if __name__ == "__main__":
    main()