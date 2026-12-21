"""Extract plain text from framework source PDFs for structure verification.

Usage:
    python scripts/extract_pdf_structure.py <input.pdf> <output.txt>

Dumps page-delimited text so paragraph numbering / control IDs can be
verified against the authoritative publication before writing framework YAML.
"""
import sys
from pathlib import Path

from pypdf import PdfReader


def dump(pdf_path: str, out_path: str) -> None:
    reader = PdfReader(pdf_path)
    parts = []
    for i, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        parts.append(f"=== PAGE {i} ===\n{text}")
    Path(out_path).write_text("\n".join(parts), encoding="utf-8")
    print(f"{pdf_path}: {len(reader.pages)} pages -> {out_path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: extract_pdf_structure.py <input.pdf> <output.txt>")
    dump(sys.argv[1], sys.argv[2])