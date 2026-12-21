"""Parse BNM RMiT main body into structured clause records.

Source: rmit_text.txt extracted from the official BNM/RH/PD 028-98 PDF.
Output: JSON with {section, clause_id, type (S/G), text} per paragraph.

Note: the output JSON contains verbatim regulatory text and is written to the
temp directory only -- it is NOT committed to the repo. The generated YAML in
frameworks/ contains paraphrased requirements plus factual clause identifiers.
"""
import json
import re
from pathlib import Path

SRC = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode\rmit_text.txt")
OUT = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode\rmit_clauses.json")

# (start_line_1based, section_number, title) -- verified against the PDF text.
SECTIONS = [
    (368, 8, "Governance"),
    (500, 9, "Technology Risk Management"),
    (606, 10, "Technology Operations Management"),
    (1378, 11, "Cybersecurity Management"),
    (1634, 12, "Digital Services"),
    (1778, 13, "Technology Audits"),
    (1821, 14, "External Party Assurance"),
    (1852, 15, "Security Awareness and Education"),
    (1887, 16, "Notification for Technology-Related Applications"),
    (1947, 17, "Consultation and Notification related to Cloud Services and Emerging Technologies"),
    (2031, 18, "Assessment and Gap Analysis"),
]

# Clause header: optional S/G type marker + clause number. The number may be
# followed by whitespace OR end-of-line (e.g. "G 13.4" appears alone on its line).
CLAUSE_RE = re.compile(r"^(?:([SG])\s+)?(\d{1,2}\.\d{1,2})(?:\s|$)")
MARKER_RE = re.compile(r"^([SG])\s*$")

# Running header/footer noise from the PDF extraction (verified to always appear
# on standalone lines, never joined with body text). Skipped during collection.
FOOTER_RES = [
    re.compile(r"^The rest of the page is intentionally left as blank"),
    re.compile(r"^=== PAGE \d+ ===$"),
    re.compile(r"^Risk Management in Technology\s+\d+ of 113"),
    re.compile(r"^Issued on: \d{1,2} \w+ \d{4}$"),
]


def parse(lines):
    clauses = []
    bounds = [(sec[0], sec[1], sec[2]) for sec in SECTIONS]
    # End of main body: first appendix marker after section 18's title line.
    # Note: PDF extraction renders it as "APPENDI CES" (spaced artifact), so
    # compare with all whitespace stripped.
    end_main = None
    for i in range(SECTIONS[-1][0], len(lines)):  # start at the section 18 title line
        norm = re.sub(r"\s+", "", lines[i]).upper()
        if norm.startswith("APPENDICES") or norm.startswith("APPENDIX"):
            end_main = i + 1  # 1-based line of the boundary
            break
    assert end_main, "Could not locate the appendix boundary after section 18"
    bounds.append((end_main or len(lines) + 1, None, "END"))

    for idx, (start, sec_num, title) in enumerate(bounds[:-1]):
        stop = bounds[idx + 1][0]
        pending_type = None
        i = start - 1  # skip the section title line itself
        while i < stop - 1:
            s = lines[i].strip()
            marker = MARKER_RE.match(s)
            if marker:
                pending_type = marker.group(1)
                i += 1
                continue
            m = CLAUSE_RE.match(s)
            if m and sec_num is not None and m.group(2).startswith(f"{sec_num}."):
                ctype = m.group(1) or pending_type
                cid = m.group(2)
                text_parts = [s]
                i += 1
                while i < stop - 1:
                    t = lines[i].strip()
                    if not t:
                        i += 1
                        continue
                    # Only break on a header for THIS section. A continuation line
                    # may start with another clause's number (e.g. "10.50 and
                    # Appendix 10..." inside 17.1) -- that is body text, not a header.
                    m2 = CLAUSE_RE.match(t)
                    if (m2 and m2.group(2).startswith(f"{sec_num}.")) or MARKER_RE.match(t):
                        break
                    if any(r.match(t) for r in FOOTER_RES):
                        i += 1
                        continue
                    text_parts.append(t)
                    i += 1
                text = " ".join(text_parts)
                # Drop the leading "S x.y " / "G x.y " / "x.y " prefix from body text.
                body = re.sub(r"^(?:[SG]\s+)?\d{1,2}\.\d{1,2}\s+", "", text)
                clauses.append({
                    "section": sec_num,
                    "section_title": title,
                    "clause_id": cid,
                    "type": ctype,
                    "text": body.strip(),
                })
                pending_type = None
            else:
                i += 1
    return clauses


def main():
    lines = SRC.read_text(encoding="utf-8").splitlines()
    clauses = parse(lines)
    OUT.write_text(json.dumps(clauses, indent=2, ensure_ascii=False), encoding="utf-8")

    # Verification summary
    from collections import Counter
    per_section = Counter(c["section"] for c in clauses)
    per_type = Counter((c["section"], c["type"]) for c in clauses)
    print(f"Total clauses: {len(clauses)}")
    for start, sec_num, title in SECTIONS:
        s_cnt = per_type.get((sec_num, "S"), 0)
        g_cnt = per_type.get((sec_num, "G"), 0)
        none_cnt = per_type.get((sec_num, None), 0)
        print(f"  Sec {sec_num:>2} {title[:55]:<55} S={s_cnt:>2} G={g_cnt:>2} untyped={none_cnt}")

    # Sanity: clause IDs must be sequential-ish within each section
    for start, sec_num, _ in SECTIONS:
        ids = [int(c["clause_id"].split(".")[1]) for c in clauses if c["section"] == sec_num]
        if not ids:
            print(f"  Section {sec_num}: NO CLAUSES PARSED")
            continue
        dupes = [x for x in set(ids) if ids.count(x) > 1]
        gaps = sorted(set(range(min(ids), max(ids) + 1)) - set(ids)) if ids else []
        print(f"  Section {sec_num}: {min(ids)}..{max(ids)} count={len(ids)} dupes={dupes} missing={gaps}")


if __name__ == "__main__":
    main()