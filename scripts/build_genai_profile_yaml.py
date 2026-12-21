"""Generate frameworks/genai_profile.yaml from NIST AI 600-1 (GenAI Profile).

Inputs (verified against authoritative sources 2026-12-22):
  - nist_ai_600-1.txt : full text of NIST AI 600-1 "Generative AI Profile"
                        (public domain), extracted from the official PDF.
                        The suggested-action table region spans lines 593-2000.
  - playbook.json     : official NIST AI RMF Playbook — supplies verbatim
                        subcategory titles and outcome statements for the 49
                        covered subcategories (public domain).

Output: frameworks/genai_profile.yaml — public domain text, attributed.

Parsing notes (every item verified by census probes against the source text):
  - NFKC normalization resolves 272 ligature artifacts; U+2013/U+2014 dashes
    are normalized to ASCII hyphens before matching canonical risk names.
  - Region: line 593 (first heading "GOVERN 1.1:") -> hard end at line 2000
    ("Appendix A. Primary GAI Considerations"). TOC matches outside the region.
  - One malformed ID in NIST's own PDF: "GV4.3--001" (line 856) is repaired to
    "GV-4.3-001"; GV-4.3 then carries actions 001-003.
  - Risk column wrapping: rows are joined before risk matching; the risk column
    is found by a longest-suffix chain walk over the canonical name set, with
    ';' OR ',' separators (the comma variant is confirmed at line 1876).
  - Source variants mapped to canonical names: "CBRN Information and Capability"
    -> "CBRN Information or Capabilities"; bare "Environmental" ->
    "Environmental Impacts" (NIST's table prints the bare form only; PDF p.41).
  - "Civil Rights violations" appears exactly once in the whole document
    (GV-1.4-002 risk column) but is NOT among the 12 risks defined in sections
    2.1-2.12 — a NIST source inconsistency. Kept as a 13th tag for source
    fidelity; a reviewer checking the PDF sees it printed there.
  - One inline footnote marker ("Winogender Schemas15)") is cleaned to "Schemas)".
  - Actor tasks: one block per subcategory, prefix "AI Actor Tasks:" (48x) or
    "AI Actors:" (1x, GOVERN 3.2); hyphen-aware join ("End-" wrap -> "End-Users").
  - The Obscene risk name ("Obscene, Degrading, and/or Abusive Content") wraps at
    ~10 in-region locations and never appears whole on one line except line 1126;
    joining rows before matching is therefore mandatory.
"""

import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

import yaml

TEMP = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode")
SRC = TEMP / "nist_ai_600-1.txt"
PLAYBOOK = TEMP / "playbook.json"
OUT = Path(__file__).resolve().parent.parent / "frameworks" / "genai_profile.yaml"

REGION_START = 593  # 1-based line of first heading "GOVERN 1.1:"
REGION_END = 2000   # 1-based line of "Appendix A. Primary GAI Considerations"

HEAD_RE = re.compile(r"^(GOVERN|MAP|MEASURE|MANAGE) (\d+)\.(\d+):")
ACTOR_RE = re.compile(r"^AI Actor(s)?( Tasks)?:")
HDR_RE = re.compile(r"^Action ID\s+Suggested Action")
PAGE_RE = re.compile(r"^\d+\s*$")
FOOT_RE = re.compile(r"^\d{1,2}\s+[A-Z]")
ID_RE = re.compile(r"^(GV|MP|MS|MG)-?\d+\.\d+-{1,2}\d+")
APPX_RE = re.compile(r"^Appendix\s+[A-Z]")

FUNC = {"GOVERN": "GV", "MAP": "MP", "MEASURE": "MS", "MANAGE": "MG"}
FUNC_ORDER = ["GV", "MP", "MS", "MG"]
FUNC_NAMES = {"GV": "GOVERN", "MP": "MAP", "MS": "MEASURE", "MG": "MANAGE"}

# Canonical GAI risk names as printed in the table (comma form for Obscene is
# canonical: it appears whole once and wraps at ~10 spots; the slash form appears
# zero times). Plus one source-inconsistency tag, documented above.
CANON = [
    "CBRN Information or Capabilities",
    "Confabulation",
    "Dangerous, Violent, or Hateful Content",
    "Data Privacy",
    "Environmental Impacts",
    "Harmful Bias and Homogenization",
    "Human-AI Configuration",
    "Information Integrity",
    "Information Security",
    "Intellectual Property",
    "Obscene, Degrading, and/or Abusive Content",
    "Value Chain and Component Integration",
    "Civil Rights violations",  # one-off; NOT among sections 2.1-2.12's 12 risks
]
VARIANTS = {
    "CBRN Information and Capability": "CBRN Information or Capabilities",
    "Environmental": "Environmental Impacts",
}
NAMES = sorted(CANON + list(VARIANTS), key=len, reverse=True)

# Expected tallies (verified by dry-run state machine over all 212 rows).
EXPECTED_ACTIONS_PER_FUNC = {"GV": 58, "MP": 39, "MS": 72, "MG": 43}
EXPECTED_RISK_TALLY = {
    "CBRN Information or Capabilities": 31,
    "Civil Rights violations": 1,
    "Confabulation": 18,
    "Dangerous, Violent, or Hateful Content": 31,
    "Data Privacy": 28,
    "Environmental Impacts": 4,
    "Harmful Bias and Homogenization": 57,
    "Human-AI Configuration": 57,
    "Information Integrity": 73,
    "Information Security": 51,
    "Intellectual Property": 28,
    "Obscene, Degrading, and/or Abusive Content": 14,
    "Value Chain and Component Integration": 36,
}


def fail(msg: str) -> None:
    print(f"BUILD FAILED: {msg}")
    sys.exit(1)


def repair_id(tok: str) -> str:
    """Repair NIST's own malformed IDs (e.g. 'GV4.3--001' -> 'GV-4.3-001')."""
    t = tok.replace("--", "-")
    m = re.match(r"^(GV|MP|MS|MG)(\d+\.\d+)-(\d{3})$", t)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return t


def join_lines(buf):
    """Join wrapped lines; no space when the previous line ends with '-'."""
    out = ""
    for j, part in enumerate(buf):
        if j == 0:
            out = part
        elif out.endswith("-"):
            out += part
        else:
            out += " " + part
    return out.strip()


# Targeted inline footnote cleanup: NIST's PDF prints "Winogender Schemas15)"
# where 15 is a footnote marker; strip the marker so the action text reads clean.
CLEANUPS = [("Schemas15)", "Schemas)")]


def split_risk(row_text: str):
    """Chain-walk from the end of a joined row: returns (action, [risks], err)."""
    for bad, good in CLEANUPS:
        row_text = row_text.replace(bad, good)
    s = row_text.rstrip()
    pos = len(s)
    while True:
        head = s[:pos].rstrip()
        matched = None
        for name in NAMES:
            if head.endswith(name):
                matched = name
                break
        if matched is None:
            break
        pos -= len(matched)
        tail = s[:pos].rstrip()
        if tail and tail[-1] in ";,":
            pos = len(tail) - 1
            continue
        break
    action = s[:pos].strip()
    risk_slice = s[pos:].strip()
    # Rebuild the risk list left-to-right against NAMES (names contain commas).
    risks = []
    i = 0
    while i < len(risk_slice):
        while i < len(risk_slice) and risk_slice[i] in ";, ":
            i += 1
        if i >= len(risk_slice):
            break
        found = None
        for name in NAMES:
            if risk_slice.startswith(name, i):
                found = name
                break
        if found is None:
            return action, risks, f"UNPARSED-RISK-SLICE at {i}: {risk_slice[i:i + 40]!r}"
        risks.append(VARIANTS.get(found, found))
        i += len(found)
    return action, risks, None


def parse_actors(raw_lines):
    """Join actor-task lines (hyphen-aware), strip prefix, split on commas."""
    joined = join_lines(raw_lines)
    joined = re.sub(r"^AI Actor(s)?( Tasks)?:\s*", "", joined)
    return [p.strip() for p in joined.split(",") if p.strip()]


# ---------------------------------------------------------------- load inputs
raw = SRC.read_text(encoding="utf-8")
norm = unicodedata.normalize("NFKC", raw).replace("\u2013", "-").replace("\u2014", "-")
lines = norm.split("\n")

# Gate: region boundaries exactly where the census says.
if not HEAD_RE.match(lines[REGION_START - 1].strip()):
    fail(f"line {REGION_START} is not a function heading: {lines[REGION_START - 1]!r}")
if not APPX_RE.match(lines[REGION_END - 1].strip()):
    fail(f"line {REGION_END} is not an Appendix boundary: {lines[REGION_END - 1]!r}")

playbook = json.loads(PLAYBOOK.read_text(encoding="utf-8"))
pb_by_id = {}
for entry in playbook:
    # Playbook title is "GOVERN 1.1"; canonical id is abbreviated "GV-1.1".
    m = re.match(r"^(GOVERN|MAP|MEASURE|MANAGE) (\d+)\.(\d+)$", entry["title"])
    if not m:
        fail(f"playbook title not parseable: {entry['title']!r}")
    sub_id = f"{FUNC[m.group(1)]}-{m.group(2)}.{m.group(3)}"
    pb_by_id[sub_id] = {"title": entry["title"], "outcome": entry["description"]}
if len(pb_by_id) != 72:
    fail(f"playbook has {len(pb_by_id)} subcategories, expected 72")

# ---------------------------------------------------------------- parse region
blocks = []          # dicts: subcat, actor_tasks(raw lines), actions[(id, text, risks)]
cur_block = None
cur_row = None       # dict(id, buf=[lines])
state = "idle"       # idle | heading | table | actor | footskip
actor_buf = []

i = REGION_START - 1
while i < REGION_END:
    ln = lines[i]
    s = ln.strip()
    i += 1

    if APPX_RE.match(s):
        if blocks and actor_buf:
            blocks[-1]["actor_tasks"] = list(actor_buf)
        break
    if not s:
        if cur_row is not None:
            action, risks, err = split_risk(join_lines(cur_row["buf"]))
            if err:
                fail(f"{cur_block['subcat']}/{cur_row['id']}: {err}")
            cur_block["actions"].append((cur_row["id"], action, risks))
            cur_row = None
        continue

    m_head = HEAD_RE.match(s)
    if m_head and state != "actor":
        if cur_row is not None:
            action, risks, err = split_risk(join_lines(cur_row["buf"]))
            if err:
                fail(f"{cur_block['subcat']}/{cur_row['id']}: {err}")
            cur_block["actions"].append((cur_row["id"], action, risks))
            cur_row = None
        if blocks and actor_buf:
            blocks[-1]["actor_tasks"] = list(actor_buf)
            actor_buf = []
        f, a, b = m_head.groups()
        cur_block = {"subcat": f"{FUNC[f]}-{a}.{b}", "actor_tasks": [], "actions": []}
        blocks.append(cur_block)
        state = "heading"
        continue

    if state == "heading":
        if HDR_RE.match(s):
            state = "table"
        continue

    if state == "actor":
        if PAGE_RE.match(ln) or FOOT_RE.match(s) or ID_RE.match(s) or HEAD_RE.match(s) or ACTOR_RE.match(s):
            i -= 1
            state = "idle"
            continue
        actor_buf.append(s)
        continue

    if state == "table":
        if ACTOR_RE.match(s):
            if cur_row is not None:
                action, risks, err = split_risk(join_lines(cur_row["buf"]))
                if err:
                    fail(f"{cur_block['subcat']}/{cur_row['id']}: {err}")
                cur_block["actions"].append((cur_row["id"], action, risks))
                cur_row = None
            actor_buf = [s]
            state = "actor"
            continue
        m_id = ID_RE.match(s)
        if m_id:
            if cur_row is not None:
                action, risks, err = split_risk(join_lines(cur_row["buf"]))
                if err:
                    fail(f"{cur_block['subcat']}/{cur_row['id']}: {err}")
                cur_block["actions"].append((cur_row["id"], action, risks))
            tok = s.split()[0]
            rest = s[len(tok):].strip()
            cur_row = {"id": repair_id(tok), "buf": [rest] if rest else []}
            continue
        if FOOT_RE.match(s):
            state = "footskip"
            continue
        if PAGE_RE.match(ln):
            continue
        cur_row["buf"].append(s)
        continue

    if state == "footskip":
        if not s or PAGE_RE.match(ln) or FOOT_RE.match(s) or ID_RE.match(s) or HEAD_RE.match(s) or ACTOR_RE.match(s):
            i -= 1
            state = "table"
        continue

# Flush a final open row (defensive; the region ends at Appendix A).
if cur_row is not None:
    action, risks, err = split_risk(join_lines(cur_row["buf"]))
    if err:
        fail(f"{cur_block['subcat']}/{cur_row['id']}: {err}")
    cur_block["actions"].append((cur_row["id"], action, risks))

# ---------------------------------------------------------------- gates
if len(blocks) != 49:
    fail(f"parsed {len(blocks)} subcategory blocks, expected 49")

all_ids = [aid for b in blocks for aid, _, _ in b["actions"]]
if len(all_ids) != 212:
    fail(f"parsed {len(all_ids)} actions, expected 212")
if len(all_ids) != len(set(all_ids)):
    dupes = [i for i, n in Counter(all_ids).items() if n > 1]
    fail(f"duplicate action IDs: {dupes}")

fc = Counter(aid.split("-")[0] for aid in all_ids)
if dict(fc) != EXPECTED_ACTIONS_PER_FUNC:
    fail(f"per-function counts {dict(fc)} != {EXPECTED_ACTIONS_PER_FUNC}")

by_subcat = {b["subcat"]: b for b in blocks}
if [a[0] for a in by_subcat["GV-1.1"]["actions"]] != ["GV-1.1-001"]:
    fail("GV-1.1 should have exactly one action GV-1.1-001")
if [a[0] for a in by_subcat["GV-4.3"]["actions"]] != ["GV-4.3-001", "GV-4.3-002", "GV-4.3-003"]:
    fail("GV-4.3 should have actions 001-003 after malformed-ID repair")

# Every action: non-empty text, >=1 risk, all risks canonical (post-mapping).
risk_tally = Counter()
for b in blocks:
    for aid, action, risks in b["actions"]:
        if not action:
            fail(f"{aid}: empty action text")
        if not risks:
            fail(f"{aid}: no risks parsed")
        for r in risks:
            if r not in CANON:
                fail(f"{aid}: non-canonical risk {r!r}")
            risk_tally[r] += 1
if dict(risk_tally) != EXPECTED_RISK_TALLY:
    fail(f"risk tally mismatch:\n  got      {dict(sorted(risk_tally.items()))}\n  expected {dict(sorted(EXPECTED_RISK_TALLY.items()))}")

# Every covered subcategory exists in the playbook with title + outcome.
for b in blocks:
    pb = pb_by_id.get(b["subcat"])
    if pb is None:
        fail(f"{b['subcat']} not found in playbook.json")
    if not pb["title"] or not pb["outcome"]:
        fail(f"{b['subcat']} missing title/outcome in playbook")

# Action numbering is contiguous 001..N within each subcategory.
for b in blocks:
    suffixes = [int(aid.rsplit("-", 1)[1]) for aid, _, _ in b["actions"]]
    if suffixes != list(range(1, len(suffixes) + 1)):
        fail(f"{b['subcat']} action numbering not contiguous: {suffixes}")

# Actor tasks: one non-empty parsed list per block.
for b in blocks:
    actors = parse_actors(b["actor_tasks"])
    if not actors:
        fail(f"{b['subcat']}: no actor tasks parsed")
    b["actors"] = actors

# No leftover inline footnote markers in action text. Footnote artifacts look
# like "Schemas15)" (letter + digits + closing paren, no opening paren); year
# citations like "(2023)" are legitimate and must not be flagged. A census of
# the whole region confirms exactly one such artifact exists (line 1534).
for aid, action, _ in [(aid, action, risks) for b in blocks for aid, action, risks in b["actions"]]:
    if re.search(r"[A-Za-z]\d{1,2}\)", action):
        fail(f"{aid}: leftover footnote marker in action text: {action!r}")

# ---------------------------------------------------------------- build YAML
functions = []
for fid in FUNC_ORDER:
    subs = [b for b in blocks if b["subcat"].startswith(fid + "-")]
    # Stable order by subcategory number, then action order within.
    subs.sort(key=lambda b: tuple(int(p) for p in b["subcat"].split("-")[1].split(".")))
    func_block = {
        "id": fid,
        "name": FUNC_NAMES[fid],
        "subcategories": [],
    }
    for b in subs:
        pb = pb_by_id[b["subcat"]]
        func_block["subcategories"].append({
            "id": b["subcat"],
            "title": pb["title"],
            "outcome": pb["outcome"],
            "actor_tasks": b["actors"],
            "actions": [
                {"id": aid, "text": action, "risks": risks}
                for aid, action, risks in b["actions"]
            ],
        })
    functions.append(func_block)

header = """# =============================================================================
# NIST Generative AI Profile (AI 600-1, July 2024) — suggested-action catalog
# Source: NIST AI 600-1 full text (public domain), action table region lines
#         593-2000; subcategory titles/outcomes from the official AI RMF
#         Playbook (public domain). Structure verified 2026-12-22: 4 functions,
#         49 of 72 RMF subcategories covered, 212 suggested actions.
# Action IDs follow NIST's scheme (GV-1.1-001); the malformed "GV4.3--001" in
#         NIST's own PDF is repaired to GV-4.3-001.
# Risk tags are the 12 GAI risks defined in sections 2.1-2.12, plus one source
#         inconsistency kept for fidelity: "Civil Rights violations" appears
#         exactly once (GV-1.4-002) but is not among the 12 defined risks.
# Source variants normalized: "CBRN Information and Capability" -> canonical;
#         bare "Environmental" -> "Environmental Impacts" (NIST prints the bare
#         form in-table; PDF p.41 confirms).
# =============================================================================
"""

doc = {
    "framework": "nist-genai-profile-1.0",
    "name": "NIST Generative AI Profile (AI RMF Companion)",
    "version": "1.0",
    "publisher": "National Institute of Standards and Technology (NIST)",
    "source_url": "https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence",
    "license": "public-domain",
    "verified_date": "2026-12-22",
    "functions": functions,
}

body = yaml.dump(doc, sort_keys=False, allow_unicode=True, width=4096)
OUT.write_text(header + body, encoding="utf-8")

print(f"Wrote {OUT} ({len(header) + len(body):,} chars)")
print(f"functions: {len(functions)}  subcategories: {len(blocks)}  actions: {len(all_ids)}")
print(f"per-function actions: {dict(fc)}")
print(f"risk tags total: {sum(risk_tally.values())}")
print("ALL GATES PASSED")