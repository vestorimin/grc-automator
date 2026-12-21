"""Application configuration loading (config/settings.yaml)."""

from pathlib import Path
from typing import Any

import yaml

# src/utils/config.py -> src/utils -> src -> project root
PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config" / "settings.yaml"
FRAMEWORKS_DIR = PROJECT_ROOT / "frameworks"


def load_settings(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Load the YAML configuration file."""
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def resolve_path(value: str | Path) -> Path:
    """Resolve a possibly-relative configured path against the project root."""
    p = Path(value)
    return p if p.is_absolute() else PROJECT_ROOT / p