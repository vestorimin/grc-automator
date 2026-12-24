"""Application configuration loading (config/settings.yaml)."""

import os
from pathlib import Path
from typing import Any

import yaml

# src/utils/config.py -> src/utils -> src -> project root
PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config" / "settings.yaml"
FRAMEWORKS_DIR = PROJECT_ROOT / "frameworks"
CROSSWALKS_DIR = PROJECT_ROOT / "crosswalks"

# Environment overrides let deployments (e.g. the Docker image on a NAS) retune
# the app without editing config/settings.yaml. The value type follows the YAML
# default, so ports stay integers when overridden.
_ENV_OVERRIDES = {
    "GRC_DB_PATH": ("database", "path"),
    "GRC_BASALT_HOST": ("basalt_api", "host"),
    "GRC_BASALT_PORT": ("basalt_api", "port"),
    "GRC_WEB_HOST": ("web", "host"),
    "GRC_WEB_PORT": ("web", "port"),
    # ServiceNow demo integration (docs/specs/servicenow-sync.md §4). Secrets
    # come from env vars only; the committed YAML carries empty defaults.
    "GRC_SN_BASE_URL": ("servicenow", "base_url"),
    "GRC_SN_USERNAME": ("servicenow", "username"),
    "GRC_SN_PASSWORD": ("servicenow", "password"),
    "GRC_SN_TOKEN_URL": ("servicenow", "token_url"),
    "GRC_SN_CLIENT_ID": ("servicenow", "client_id"),
    "GRC_SN_CLIENT_SECRET": ("servicenow", "client_secret"),
}


def load_settings(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Load the YAML configuration file, applying GRC_* environment overrides."""
    with path.open(encoding="utf-8") as fh:
        settings = yaml.safe_load(fh)
    for env_name, (section, key) in _ENV_OVERRIDES.items():
        value = os.environ.get(env_name)
        if not value:
            continue
        section_data = settings.setdefault(section, {})
        current = section_data.get(key)
        section_data[key] = int(value) if isinstance(current, int) else value
    return settings


def resolve_path(value: str | Path) -> Path:
    """Resolve a possibly-relative configured path against the project root."""
    p = Path(value)
    return p if p.is_absolute() else PROJECT_ROOT / p