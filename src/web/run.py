"""Uvicorn entrypoint for the web dashboard.

Host/port come from the `web:` section of config/settings.yaml and can be
overridden per call (CLI flags) or via GRC_WEB_HOST / GRC_WEB_PORT env vars,
which load_settings() applies automatically. Run from the project root so the
`src` package is importable (the CLI already requires this).

HTTPS is optional: set GRC_TLS_CERT and GRC_TLS_KEY to readable cert/key files
(the Docker deployment mounts them read-only — see docker-compose.yml). When
unset or incomplete, the server logs a warning and stays on plain HTTP rather
than half-starting.
"""

import os
from pathlib import Path

import uvicorn

from ..utils.config import load_settings


_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _is_loopback(host: str) -> bool:
    """True when the bind address stays on this machine (no network exposure)."""
    h = host.strip().lower()
    return h in _LOOPBACK_HOSTS or h.startswith("127.")


def _bind_warning(host: str) -> str | None:
    """Prominent startup warning text for non-loopback binds, else None.

    Pure function (no I/O) so tests can assert the wording; run_server prints
    it before uvicorn starts. The dashboard has no authentication — binding to
    a non-loopback address exposes the whole GRC register to the network.
    """
    if _is_loopback(host):
        return None
    bar = "=" * 72
    return (
        f"{bar}\n"
        f"[web] WARNING: binding to {host} — the dashboard has NO authentication.\n"
        "       Anyone with network reachability can read, modify and delete your\n"
        "       GRC register, and probe targets from it. To restrict access to this\n"
        "       machine set GRC_WEB_HOST=127.0.0.1 (or edit web.host in\n"
        "       config/settings.yaml). If you expose it deliberately (e.g. Docker on\n"
        "       a NAS), serve TLS in front of it and keep the firewall tight.\n"
        f"{bar}"
    )


def _tls_options() -> dict:
    """SSL options from GRC_TLS_CERT / GRC_TLS_KEY env vars, or {} for plain HTTP."""
    cert = os.environ.get("GRC_TLS_CERT", "").strip()
    key = os.environ.get("GRC_TLS_KEY", "").strip()
    if not cert and not key:
        return {}  # TLS not configured — serve plain HTTP (default).
    if not cert or not key:
        print("[tls] GRC_TLS_CERT and GRC_TLS_KEY must both be set; serving plain HTTP.")
        return {}
    for path in (cert, key):
        if not Path(path).is_file():
            print(f"[tls] {path} is not a readable file; serving plain HTTP.")
            return {}
    return {"ssl_certfile": cert, "ssl_keyfile": key}


def run_server(host: str | None = None, port: int | None = None, reload: bool = False) -> None:
    """Start the dashboard server (blocking)."""
    cfg = load_settings()["web"]
    bind_host = host or str(cfg["host"])
    bind_port = int(port or cfg["port"])
    warning = _bind_warning(bind_host)
    if warning:
        print(warning)
    # Import string (not the app object) so --reload can restart the worker.
    uvicorn.run(
        "src.web.app:app",
        host=bind_host,
        port=bind_port,
        reload=reload,
        **_tls_options(),
    )