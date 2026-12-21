"""Uvicorn entrypoint for the web dashboard.

Host/port come from the `web:` section of config/settings.yaml and can be
overridden per call (CLI flags) or via GRC_WEB_HOST / GRC_WEB_PORT env vars,
which load_settings() applies automatically. Run from the project root so the
`src` package is importable (the CLI already requires this).
"""

import uvicorn

from ..utils.config import load_settings


def run_server(host: str | None = None, port: int | None = None, reload: bool = False) -> None:
    """Start the dashboard server (blocking)."""
    cfg = load_settings()["web"]
    bind_host = host or str(cfg["host"])
    bind_port = int(port or cfg["port"])
    # Import string (not the app object) so --reload can restart the worker.
    uvicorn.run("src.web.app:app", host=bind_host, port=bind_port, reload=reload)