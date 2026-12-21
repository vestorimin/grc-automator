"""Dump parsed RMiT clause text per section into temp-dir files for paraphrasing.

Reads the parser output (temp dir only) and writes one file per section:
  rmit_sec_08.txt ... rmit_sec_18.txt
Each line: <clause_id> [<type>] <full text, whitespace-normalized>.
"""
import json
from pathlib import Path

SRC = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode\rmit_clauses.json")
OUT_DIR = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode")


def main() -> None:
    clauses = json.loads(SRC.read_text(encoding="utf-8"))
    by_section: dict[int, list] = {}
    titles: dict[int, str] = {}
    for c in clauses:
        by_section.setdefault(c["section"], []).append(c)
        titles[c["section"]] = c["section_title"]

    for sec, items in sorted(by_section.items()):
        lines = [f"=== Sec {sec}: {titles[sec]} ({len(items)} clauses) ==="]
        for c in items:
            text = " ".join(c["text"].split())
            lines.append(f"{c['clause_id']} [{c['type']}] {text}")
        out = OUT_DIR / f"rmit_sec_{sec:02d}.txt"
        out.write_text("\n\n".join(lines), encoding="utf-8")
        print(f"sec {sec}: {len(items)} clauses -> {out.name} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
