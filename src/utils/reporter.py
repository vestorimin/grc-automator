"""Report writing helpers: timestamped stems, JSON and Markdown output."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import resolve_path


def slug(name: str) -> str:
    """ASCII filename-safe slug for report file naming.

    Shared by the CLI export commands, the web download endpoints and the TPSA
    engine so every artifact follows one convention. Non-ASCII characters (e.g.
    vendor names with accents or CJK scripts) collapse to underscores rather
    than being transliterated — an honest degradation, never a fabricated name.
    """
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "report"


def report_stem(prefix: str) -> str:
    """Timestamped filename stem in UTC, e.g. gap_iso27001_20261221_143000.

    UTC keeps filenames unambiguous across machines and timezones; the tool's
    record timestamps are server-UTC too, so a report never claims a local time.
    """
    return f"{prefix}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"


def write_json(payload: Any, out_dir: str | Path, stem: str) -> Path:
    path = resolve_path(out_dir) / f"{stem}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return path


def write_markdown(text: str, out_dir: str | Path, stem: str) -> Path:
    path = resolve_path(out_dir) / f"{stem}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_reports(payload: Any, markdown: str, out_dir: str | Path, stem: str, formats: list[str]) -> list[Path]:
    """Write the requested output formats and return the paths written."""
    written: list[Path] = []
    if "json" in formats:
        written.append(write_json(payload, out_dir, stem))
    if "markdown" in formats or "md" in formats:
        written.append(write_markdown(markdown, out_dir, stem))
    return written