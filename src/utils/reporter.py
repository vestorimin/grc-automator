"""Report writing helpers: timestamped stems, JSON and Markdown output."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import resolve_path


def report_stem(prefix: str) -> str:
    """Timestamped filename stem, e.g. gap_iso27001_20261221_143000."""
    return f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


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