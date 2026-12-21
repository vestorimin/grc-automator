"""Extract control + safeguard ID/title pairs from the official CIS Controls v8 OSCAL catalog.

Source: CISecurity/CISControls_OSCAL -> src/catalogs/xml/cis-controls-v8_OSCAL-1.0.xml

Catalog structure (verified by inspection):
  <control id="cisc-N">            -> one of 18 controls (title, _stmt, _gdn parts)
    <control id="cisc-N.M">        -> a safeguard; has <prop name="label" value="CIS Safeguard N.M"/>,
                                     implementation-group props, security-function props, _stmt part

Verification-only utility: dumps ids/titles/metadata so we can confirm exact identifiers
before writing our own framework YAML (descriptions are written by us, not copied).

Usage:
    python scripts/extract_cis_oscal.py <oscal_catalog.xml> <output.json>
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

CONTROL_RE = re.compile(r"^cisc-(\d+)$")
SAFEGUARD_RE = re.compile(r"^cisc-(\d+)\.(\d+)$")


def local_tag(el) -> str:
    return el.tag.rsplit("}", 1)[-1]


def child_text(el, tag: str) -> str:
    for child in el:
        if local_tag(child) == tag and child.text:
            return child.text.strip()
    return ""


def prop_values(el, name: str) -> list[str]:
    """All values of <prop name=...> children (repeats allowed)."""
    out = []
    for child in el:
        if local_tag(child) == "prop" and child.get("name") == name:
            v = (child.get("value") or "").strip()
            if v:
                out.append(v)
    return out


def stmt_text(el, cid: str) -> str:
    """Text of the statement part, joined paragraphs.

    Primary lookup is by part id (<cid>_stmt). The official catalog contains one
    typo (cisc-2.2's statement part is mislabelled cisc-1.2_stmt), so fall back
    to matching a part named "statement".
    """
    for want in (f"{cid}_stmt", None):
        for child in el:
            if local_tag(child) != "part":
                continue
            if want is not None:
                if child.get("id") == want:
                    paras = [p.text.strip() for p in child.iter() if local_tag(p) == "p" and p.text]
                    return " ".join(paras)
            elif child.get("name") == "statement":
                paras = [p.text.strip() for p in child.iter() if local_tag(p) == "p" and p.text]
                return " ".join(paras)
    return ""


def parse_control(el: dict) -> dict:
    cid = el.get("id", "")
    control = {
        "control_id": cid,
        "title": child_text(el, "title"),
        "statement": stmt_text(el, cid),
        "safeguards": [],
    }
    for child in el:
        if local_tag(child) != "control":
            continue
        sid = child.get("id", "")
        labels = prop_values(child, "label")
        # A safeguard sub-control carries a "CIS Safeguard N.M" label.
        if not any(l.startswith("CIS Safeguard") for l in labels):
            continue
        control["safeguards"].append({
            "safeguard_id": sid,
            "label": next((l for l in labels if l.startswith("CIS Safeguard")), ""),
            "title": child_text(child, "title"),
            "statement": stmt_text(child, sid),
            "implementation_groups": prop_values(child, "implementation-group"),
            "security_functions": prop_values(child, "security-function"),
            "asset_type": (prop_values(child, "asset-type") or [""])[0],
        })
    return control


def main(xml_path: str, out_path: str) -> None:
    root = ET.parse(xml_path).getroot()

    meta_title = ""
    for el in root.iter():
        if local_tag(el) == "metadata":
            meta_title = child_text(el, "title")
            break

    controls = []
    for el in root.iter():
        if local_tag(el) != "control":
            continue
        cid = el.get("id", "")
        if CONTROL_RE.match(cid):  # top-level control only; safeguards are nested
            controls.append(parse_control(el))

    Path(out_path).write_text(
        json.dumps({"catalog_title": meta_title, "controls": controls}, indent=1),
        encoding="utf-8",
    )
    total_sg = sum(len(c["safeguards"]) for c in controls)
    print(f"{xml_path}")
    print(f"  catalog title : {meta_title}")
    print(f"  controls      : {len(controls)}")
    print(f"  safeguards    : {total_sg}")
    for c in controls:
        print(f"    {c['control_id']}: {c['title']} ({len(c['safeguards'])} safeguards)")
    print(f"  -> {out_path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: extract_cis_oscal.py <oscal_catalog.xml> <output.json>")
    main(sys.argv[1], sys.argv[2])