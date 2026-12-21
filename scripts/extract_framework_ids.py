"""Extract control ID + title pairs from ciso-assistant reference YAMLs.

Verification-only utility: dumps every object that carries a ref_id and name
from the downloaded reference libraries so we can confirm exact IDs/titles
before writing our own framework YAML files.

Usage:
    python scripts/extract_framework_ids.py <reference.yaml> <output.json>
"""
import json
import sys
from pathlib import Path

import yaml


def extract(path: str) -> list[dict]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    rows: list[dict] = []
    objects = data.get("objects") or {}
    for section, entries in objects.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            ref_id = entry.get("ref_id")
            name = entry.get("name")
            if ref_id and name:
                rows.append({
                    "section": section,
                    "ref_id": str(ref_id),
                    "name": str(name),
                    "category": entry.get("category"),
                })
    return rows


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: extract_framework_ids.py <reference.yaml> <output.json>")
    rows = extract(sys.argv[1])
    Path(sys.argv[2]).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"{sys.argv[1]}: {len(rows)} id/name pairs -> {sys.argv[2]}")