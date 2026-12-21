"""Dump a compact per-section view of parsed RMiT clauses for review.

Reads the parser output (temp dir only) and prints clause IDs, S/G type and a
truncated snippet so summaries can be written section by section.
"""
import json
from pathlib import Path

SRC = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode\rmit_clauses.json")
OUT = Path(r"C:\Users\khesv\AppData\Local\Temp\opencode\rmit_overview.txt")


def main() -> None:
    clauses = json.loads(SRC.read_text(encoding="utf-8"))
    lines = []
    cur = None
    for c in clauses:
        if c["section"] != cur:
            cur = c["section"]
            lines.append(f"\n=== Sec {cur}: {c['section_title']} ===")
        snippet = " ".join(c["text"].split())[:110]
        lines.append(f"{c['clause_id']} [{c['type']}] {snippet}")
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {len(clauses)} clauses to {OUT}")


if __name__ == "__main__":
    main()
