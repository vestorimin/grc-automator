"""Validate all crosswalk files: schema, ID resolution, pins, comment honesty.

Dev tool (stdlib + existing deps only). Run from anywhere:

    python scripts/validate_crosswalks.py

Checks, per file in ``crosswalks/``:

1. Schema + ID resolution — every entry's source/target ID exists in its
   framework catalog (the engine silently skips unresolvable counterparts;
   this tool surfaces them instead).
2. Pins that mirror the test suite: A.5.7 stays unmapped everywhere; bnm-rmit
   is used as a source only in the shipped ``bnm_rmit_iso27001.yaml``; no file
   targets bnm-rmit 8.1; the shipped file's first entry remains 8.1 -> A.5.4.
3. Comment honesty — every ID-like token cited in a file's comment blocks
   (exclusion notes etc.) exists in one of that file's two catalogs, so
   exclusion notes can never cite fabricated IDs.
4. Verification-refs invariant — ``candidate`` entries carry no
   ``verified_against`` (an unreviewed pair cannot claim a review record);
   ``verified`` entries carry at least one reference (the UI renders
   "Checked against:" from it, so a verified entry without refs would be
   dishonest). SME review flips an entry to ``verified`` and must add the
   cited references; this tool then keeps passing.

Exits 0 when all checks pass, 1 otherwise.
"""
import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.utils.framework_loader import load_all
from src.engines.crosswalk import load_crosswalks

catalogs = load_all()
files = load_crosswalks()

print(f"catalogs loaded: {len(catalogs)} -> {sorted(catalogs)}")
print(f"crosswalk files loaded: {len(files)}")
print()

problems = []

# --- Per-file schema + ID resolution -----------------------------------------
for f in files:
    sf, tf, entries = f["source_framework"], f["target_framework"], f["entries"]
    sc, tc = catalogs.get(sf), catalogs.get(tf)
    if sc is None:
        problems.append(f"unknown source framework key: {sf}")
    if tc is None:
        problems.append(f"unknown target framework key: {tf}")
    rel_counts = {}
    for e in entries:
        rel_counts[e["relationship"]] = rel_counts.get(e["relationship"], 0) + 1
        if sc is not None and sc.get(e["source"]) is None:
            problems.append(f"UNRESOLVED source {sf}:{e['source']}")
        if tc is not None and tc.get(e["target"]) is None:
            problems.append(f"UNRESOLVED target {tf}:{e['target']}")
    verifs = sorted({e["verification"] for e in entries})
    has_refs = any(e["verified_against"] for e in entries)
    print(
        f"{sf:>12} -> {tf:<14} {len(entries):>3} entries | rel={rel_counts}"
        f" | verif={verifs} | verified_against_present={has_refs}"
    )

print()

# --- Name-aware raw parse (load_crosswalks drops filenames) -------------------
cw_dir = REPO / "crosswalks"
raw = {}
for p in sorted(cw_dir.glob("*.yaml")):
    raw[p.name] = yaml.safe_load(p.read_text(encoding="utf-8"))

print(f"files on disk ({len(raw)}): {sorted(raw)}")
print()

# --- Pin 1: A.5.7 must remain unmapped everywhere -----------------------------
for name, data in raw.items():
    for e in data["entries"]:
        if "A.5.7" in (str(e["source"]), str(e["target"])):
            problems.append(
                f"PIN BREAK: A.5.7 appears in {name}: {e['source']}->{e['target']}"
            )

# --- Pin 2: bnm-rmit as source only in the shipped file; nothing targets ------
#         bnm-rmit 8.1 (keeps the links[0] pin robust regardless of load order)
for name, data in raw.items():
    if data["source_framework"] == "bnm-rmit" and name != "bnm_rmit_iso27001.yaml":
        problems.append(f"PIN BREAK: {name} uses bnm-rmit as source")
    if data["target_framework"] == "bnm-rmit":
        for e in data["entries"]:
            if str(e["target"]) == "8.1":
                problems.append(f"PIN BREAK: {name} targets bnm-rmit 8.1")

# --- Pin 3: shipped bnm_rmit_iso27001.yaml first entry still 8.1 -> A.5.4 ------
shipped = raw.get("bnm_rmit_iso27001.yaml")
if (
    shipped is None
    or not shipped["entries"]
    or str(shipped["entries"][0]["source"]) != "8.1"
    or str(shipped["entries"][0]["target"]) != "A.5.4"
):
    problems.append("PIN BREAK: bnm_rmit_iso27001.yaml first entry is no longer 8.1 -> A.5.4")

# --- Honesty: every ID-like token in comment blocks must exist in one of the
#     file's two catalogs (catches fabricated IDs in exclusion notes) -----------
token_re = re.compile(
    r"\b(?:(?:GV|MP|MS|MG)-\d+\.\d+"
    r"|A\.\d+(?:\.\d+)*(?!\.[0-9a-zA-Z])"
    r"|(?<![A-Za-z-])\d+\.\d+(?:\.\d+)*(?!\.[0-9a-zA-Z]))"
)
for name, data in raw.items():
    sf, tf = data["source_framework"], data["target_framework"]
    known = set()
    for key in (sf, tf):
        cat = catalogs.get(key)
        if cat is not None:
            known |= {c.id for c in cat.controls}
    text = (cw_dir / name).read_text(encoding="utf-8")
    comments = "\n".join(l for l in text.splitlines() if l.lstrip().startswith("#"))
    for tok in sorted(set(token_re.findall(comments))):
        if tok not in known:
            problems.append(
                f"COMMENT HONESTY: {name} cites '{tok}' which exists in neither {sf} nor {tf}"
            )

# --- Verification-refs invariant (durable across SME review flips) ------------
for name, data in raw.items():
    for e in data["entries"]:
        if e.get("verification") == "candidate" and e.get("verified_against"):
            problems.append(
                f"{name}: candidate entry {e['source']}->{e['target']} carries verified_against"
            )
        if e.get("verification") == "verified" and not e.get("verified_against"):
            problems.append(
                f"{name}: verified entry {e['source']}->{e['target']} has no verified_against refs"
            )

print("=" * 70)
if problems:
    print(f"PROBLEMS ({len(problems)}):")
    for p in problems:
        print(f"  - {p}")
    sys.exit(1)
print("ALL CHECKS PASSED")