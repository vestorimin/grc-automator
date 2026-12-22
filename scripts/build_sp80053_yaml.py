"""Build frameworks/nist_sp800_53.yaml from the official NIST OSCAL catalog.

Source of truth: usnistgov/oscal-content, SP 800-53 Rev 5 OSCAL catalog,
Release 5.2.0 (public domain — U.S. Government work; verbatim text permitted).

Scope decision (verified 2026-12-22 against the OSCAL source and multiple
independent counts): ACTIVE BASE CONTROLS ONLY.
  - 324 top-level base controls in Release 5.2.0
  - minus 24 withdrawn base controls (control prop status=withdrawn)
  - = 300 active base controls catalogued here
  - 872 control enhancements (dotted IDs such as ac-2.1) are excluded by design

Statement rendering rules — derived from the OSCAL structure and verified
against the official Rev 5 print PDF (NIST.SP.800-53r5.pdf):
  * {{ insert: param, X }} placeholders resolve from each control's own
    `params` array (there is no top-level params section in this catalog).
  * labelled parameter      -> [Assignment: organization-defined <label>]
    (prm_* labels already carry the prefix; bare _odp labels get it prepended)
  * select WITH how-many    -> [Selection (<how-many, hyphens->spaces>): c1; c2; ...]
  * select WITHOUT how-many -> [Selection: c1; c2; ...]   (cf. MP-7 print text)
  * selection choices may themselves nest parameter references — resolved
    recursively with a cycle guard (cf. AC-1, RA-3).
  * statement part tree serialized with the published label styles:
    depth 1 = "a.", depth 2 = "1.", depth 3 = "(a)", indented per level.

Provenance note: NIST's own print toolchain introduces minor editorial
differences from the OSCAL source (e.g. capitalisation of some selection
choices, article insertion). This catalog is VERBATIM from the OSCAL source,
which is authoritative and more current than the 2020 print PDF + errata.
"""

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode\sp80053_full.json")
OUT = ROOT / "frameworks" / "nist_sp800_53.yaml"

# The 24 withdrawn base controls in Release 5.2.0 (control prop status=withdrawn).
WITHDRAWN = {
    "ac-13", "ac-15", "at-5", "au-15", "ca-4", "cp-5", "ir-10", "pe-7",
    "pl-3", "pl-5", "pl-6", "ra-4", "sa-6", "sa-7", "sa-12", "sa-13",
    "sa-14", "sa-18", "sa-19", "sc-9", "sc-14", "sc-19", "sc-33", "si-9",
}

INSERT_RE = re.compile(r"\{\{ insert: param, ([A-Za-z0-9._\-]+) \}\}")


def norm_id(cid: str) -> str:
    """Published non-padded uppercase form: ac-1 -> AC-1 (defensive vs 0-padding)."""
    m = re.fullmatch(r"([a-z]+)-0*(\d+)", cid)
    if not m:
        raise ValueError(f"unexpected control id '{cid}'")
    return f"{m.group(1).upper()}-{int(m.group(2))}"


def clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace(" ;", ";").replace(" ,", ",")
    return text


def render_param(pid: str, params: dict, stack: tuple) -> str:
    p = params.get(pid)
    if p is None:
        raise KeyError(f"unknown parameter '{pid}'")
    sel = p.get("select")
    if sel and sel.get("choice"):
        choices = "; ".join(resolve(c, params, stack + (pid,)) for c in sel["choice"])
        how = sel.get("how-many")
        if how:
            return f"[Selection ({how.replace('-', ' ')}): {choices}]"
        return f"[Selection: {choices}]"
    label = p.get("label")
    if label:
        # prm_* labels already carry the "organization-defined ..." prefix;
        # bare _odp labels do not (verified against print PDF, 2026-12-22).
        if label.startswith("organization-defined"):
            return f"[Assignment: {label}]"
        return f"[Assignment: organization-defined {label}]"
    raise ValueError(f"parameter '{pid}' has neither select choices nor a label")


def resolve(text: str, params: dict, stack: tuple = ()) -> str:
    def repl(m):
        pid = m.group(1)
        if pid in stack:
            raise ValueError(f"parameter cycle at '{pid}': {' -> '.join(stack)}")
        return render_param(pid, params, stack + (pid,))

    return INSERT_RE.sub(repl, text)


def serialize_statement(root: dict, params: dict) -> str:
    lines = []

    def walk(part: dict, depth: int):
        prose = clean(resolve(part.get("prose") or "", params))
        if prose:
            if depth == 0:
                lines.append(prose)
            else:
                suffix = part["id"].rsplit("_smt", 1)[-1].lstrip(".")
                seg = suffix.rsplit(".", 1)[-1] if suffix else ""
                label = f"({seg})" if depth == 3 else f"{seg}."
                lines.append("   " * (depth - 1) + f"{label} {prose}")
        for child in part.get("parts") or []:
            walk(child, depth + 1)

    walk(root, 0)
    return "\n".join(lines)


def yq(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def main():
    data = json.loads(SRC.read_text(encoding="utf-8"))
    catalog = data["catalog"]

    families = []
    controls = []
    withdrawn_found = set()
    base_total = 0

    for grp in catalog["groups"]:
        fam_id = grp["id"]
        fam_name = grp.get("title") or fam_id.upper()
        fam_controls = []
        for ctl in grp.get("controls", []):
            cid = ctl["id"]
            if "." in cid:  # enhancement — excluded by design
                continue
            base_total += 1
            if cid in WITHDRAWN:
                withdrawn_found.add(cid)
                continue
            params = {p["id"]: p for p in ctl.get("params", [])}
            smts = [p for p in ctl.get("parts", []) if p.get("id", "").endswith("_smt")]
            assert len(smts) == 1, f"{cid}: expected exactly one statement root"
            statement = serialize_statement(smts[0], params)
            assert statement and "{{ insert" not in statement, f"{cid}: unresolved statement"
            fam_controls.append(
                {
                    "id": norm_id(cid),
                    "title": ctl.get("title") or "",
                    "family": fam_id,
                    "statement": statement,
                }
            )
        families.append({"id": fam_id, "name": fam_name, "count": len(fam_controls)})
        controls.extend(fam_controls)

    # --- verification gates -------------------------------------------------
    assert withdrawn_found == WITHDRAWN, f"withdrawn mismatch: {WITHDRAWN ^ withdrawn_found}"
    assert base_total == 324, f"expected 324 base controls, got {base_total}"
    assert len(controls) == 300, f"expected 300 active controls, got {len(controls)}"
    assert len(families) == 20, f"expected 20 families, got {len(families)}"
    ids = [c["id"] for c in controls]
    assert len(ids) == len(set(ids)), "duplicate control IDs"

    # --- emit YAML (manual construction for literal-block statements) --------
    out = []
    out.append(
        """\
# =============================================================================
# NIST SP 800-53 Rev 5 — security and privacy controls catalog
# Source: official NIST OSCAL catalog (usnistgov/oscal-content), Release 5.2.0.
# U.S. Government work — public domain; statements reproduced VERBATIM from the
#   OSCAL source with parameter placeholders resolved per control.
# Scope: ACTIVE BASE CONTROLS ONLY — 324 base controls minus 24 withdrawn = 300.
#   Control enhancements (dotted IDs, e.g. AC-2.1) are excluded by design.
# Rendering verified against the official Rev 5 print PDF on 2026-12-22; minor
#   editorial differences from the print text exist in NIST's own toolchain
#   (e.g. capitalisation of some selection choices) — OSCAL is authoritative.
# ============================================================================="""
    )
    out.append("framework: nist-sp-800-53-rev5")
    out.append("name: NIST SP 800-53 Rev 5 Security and Privacy Controls")
    out.append("version: '5.2.0'")
    out.append("publisher: NIST")
    out.append("source_url: https://github.com/usnistgov/oscal-content")
    out.append("license: public domain (U.S. Government work; verbatim use permitted)")
    out.append("verified_date: '2026-12-22'")
    out.append("scope:")
    out.append("  status: partial")
    out.append("  label: Active base controls only")
    out.append(
        "  detail: >-"
    )
    out.append(
        "    Covers the 300 active base controls of SP 800-53 Rev 5 (Release 5.2.0 OSCAL,"
    )
    out.append(
        "    324 base controls minus 24 withdrawn). Control enhancements (AC-2(1) etc.)"
    )
    out.append(
        "    and privacy baseline overlays are not catalogued; compliance percentages"
    )
    out.append("    for this framework are Mapped-Scope figures against base controls only.")
    out.append("families:")
    for f in families:
        out.append(f"- id: {f['id']}")
        out.append(f"  name: {yq(f['name'])}")
        out.append(f"  control_count: {f['count']}")
    out.append("controls:")
    for c in controls:
        out.append(f"- id: {yq(c['id'])}")
        out.append(f"  title: {yq(c['title'])}")
        out.append(f"  family: {c['family']}")
        out.append("  statement: |-")
        for ln in c["statement"].split("\n"):
            out.append("    " + ln)

    OUT.write_text("\n".join(out) + "\n", encoding="utf-8")

    # --- round-trip validation ------------------------------------------------
    loaded = yaml.safe_load(OUT.read_text(encoding="utf-8"))
    assert len(loaded["controls"]) == 300
    by_id = {c["id"]: c for c in loaded["controls"]}
    ac1 = by_id["AC-1"]["statement"]
    assert "[Assignment: organization-defined personnel or roles]" in ac1
    assert "(a) Addresses purpose, scope, roles" in ac1
    ac7 = by_id["AC-7"]["statement"]
    assert "[Selection (one or more):" in ac7
    mp7 = by_id["MP-7"]["statement"]
    assert "[Selection: restrict; prohibit]" in mp7
    pe11 = by_id["PE-11"]["statement"]
    assert "[Selection: an orderly shutdown of the system;" in pe11

    print(f"wrote {OUT} — {len(controls)} controls, {len(families)} families")
    for f in families:
        print(f"  {f['id']:>3}  {f['name']:<28} {f['count']}")


if __name__ == "__main__":
    main()