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
    # GRC_SN_ENABLED makes the env-only setup path work without editing YAML.
    "GRC_SN_ENABLED": ("servicenow", "enabled"),
    "GRC_SN_BASE_URL": ("servicenow", "base_url"),
    "GRC_SN_USERNAME": ("servicenow", "username"),
    "GRC_SN_PASSWORD": ("servicenow", "password"),
    "GRC_SN_TOKEN_URL": ("servicenow", "token_url"),
    "GRC_SN_CLIENT_ID": ("servicenow", "client_id"),
    "GRC_SN_CLIENT_SECRET": ("servicenow", "client_secret"),
}


_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}


def _coerce_override(env_name: str, value: str, current: Any) -> Any:
    """Coerce an env-var string to the YAML default's type.

    Bool is checked before int (bool subclasses int). Booleans accept the usual
    truthy/falsy words; anything else raises rather than silently guessing —
    a typo'd GRC_SN_ENABLED should fail loudly, not disable the integration.
    """
    if isinstance(current, bool):
        lowered = value.strip().lower()
        if lowered in _TRUE_VALUES:
            return True
        if lowered in _FALSE_VALUES:
            return False
        raise ValueError(
            f"{env_name}={value!r} is not a boolean; use true/false "
            "(also accepted: 1/0, yes/no, on/off)"
        )
    if isinstance(current, int):
        return int(value)
    return value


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
        section_data[key] = _coerce_override(env_name, value, current)
    return settings


def resolve_path(value: str | Path) -> Path:
    """Resolve a possibly-relative configured path against the project root."""
    p = Path(value)
    return p if p.is_absolute() else PROJECT_ROOT / p