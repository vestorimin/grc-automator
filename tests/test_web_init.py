"""Regression tests for lazy web-app initialisation (v0.15.0 smoke finding).

The v0.15.0 demo-scenario smoke test caught a cold-start race: endpoints run in
a thread pool, and the old `if not _state` guard let a second concurrent first
request skip initialisation after "engine" was set but before "catalogs" —
yielding HTTP 500 KeyError('catalogs') on /api/health against a fresh database
(exactly the clean-slate demo path). The fix is double-checked locking with a
completion sentinel ("matrix", the last key written); these tests pin that
behaviour down.

Isolated DB per test; _state cleared so module order cannot leak engines.
"""

import os
import tempfile
import threading
from pathlib import Path

import pytest

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")
_FULL_STATE_KEYS = {"engine", "SessionFactory", "catalogs", "crosswalks", "matrix"}


@pytest.fixture()
def fresh_state():
    """Empty _state + throwaway DB env; both restored afterwards."""
    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_web_init_")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(Path(tmp_dir) / "init_test.db")
    os.environ["GRC_BASALT_HOST"] = "127.0.0.1"
    os.environ["GRC_BASALT_PORT"] = "1"  # never listening -> deterministic probe
    web_app._state.clear()
    try:
        yield web_app
    finally:
        web_app._state.clear()  # never leak this engine to later modules
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_partial_state_is_completed_not_reused(fresh_state):
    """A half-built state (the race's fingerprint) must be finished, not served.

    With the old guard this exact setup produced HTTP 500 KeyError('catalogs')
    on /api/health; the sentinel forces initialisation to run to completion.
    """
    from fastapi.testclient import TestClient

    fresh_state._state["engine"] = object()  # simulate an interrupted init
    client = TestClient(fresh_state.app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "ok"
    assert len(payload["frameworks"]) > 0
    # The request left a fully built state behind.
    assert _FULL_STATE_KEYS <= set(fresh_state._state)


def test_concurrent_first_requests_all_initialise(fresh_state):
    """Many threads racing the very first initialisation all see complete state."""
    web_app = fresh_state
    errors = []
    n_threads = 8
    barrier = threading.Barrier(n_threads)

    def worker():
        try:
            barrier.wait(timeout=10)
            web_app._ensure_initialized()
            assert _FULL_STATE_KEYS <= set(web_app._state)
        except Exception as exc:  # failure path: reported below, not swallowed
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors, f"initialisation raised in worker threads: {errors}"
