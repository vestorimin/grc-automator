"""Web entrypoint tests (src/web/run.py) — bind-safety (QA FIX-1).

The dashboard has no authentication, so the default bind must stay on
loopback and any non-loopback bind must print a prominent warning. Pure
helper assertions plus one run_server smoke test with uvicorn.run mocked —
no server is ever actually started here.
"""

import pytest

from src.utils.config import load_settings
from src.web import run as web_run


class TestLoopbackDetection:
    @pytest.mark.parametrize(
        "host", ["127.0.0.1", "localhost", "::1", "127.5.5.5", "LOCALHOST", " 127.0.0.1 "]
    )
    def test_loopback_hosts(self, host):
        assert web_run._is_loopback(host)

    @pytest.mark.parametrize(
        "host", ["0.0.0.0", "192.168.50.32", "10.0.0.5", "*", "", "localhost.localdomain"]
    )
    def test_non_loopback_hosts(self, host):
        assert not web_run._is_loopback(host)


class TestBindWarning:
    def test_loopback_bind_has_no_warning(self):
        assert web_run._bind_warning("127.0.0.1") is None
        assert web_run._bind_warning("localhost") is None

    def test_non_loopback_warns_about_missing_auth(self):
        warning = web_run._bind_warning("0.0.0.0")
        assert warning is not None
        assert "NO authentication" in warning
        assert "0.0.0.0" in warning  # names the effective bind address
        assert "GRC_WEB_HOST=127.0.0.1" in warning  # how to restrict again


class TestRunServer:
    def _mock_uvicorn(self, monkeypatch):
        started = {}

        def fake_run(app, host, port, reload, **kwargs):
            started["app"] = app
            started["host"] = host
            started["port"] = port

        monkeypatch.setattr(web_run.uvicorn, "run", fake_run)
        monkeypatch.setattr(web_run, "_tls_options", lambda: {})
        return started

    def test_run_server_prints_warning_on_non_loopback(self, monkeypatch, capsys):
        started = self._mock_uvicorn(monkeypatch)
        monkeypatch.setattr(
            web_run, "load_settings", lambda: {"web": {"host": "0.0.0.0", "port": 8090}}
        )
        web_run.run_server()

        out = capsys.readouterr().out
        assert started["host"] == "0.0.0.0"
        assert "NO authentication" in out

    def test_run_server_is_silent_on_loopback(self, monkeypatch, capsys):
        started = self._mock_uvicorn(monkeypatch)
        monkeypatch.setattr(
            web_run, "load_settings", lambda: {"web": {"host": "127.0.0.1", "port": 8090}}
        )
        web_run.run_server()

        out = capsys.readouterr().out
        assert started["host"] == "127.0.0.1"
        assert "WARNING" not in out


class TestCommittedDefaults:
    def test_committed_config_binds_loopback(self, monkeypatch):
        # Guard against regressions of the QA FIX-1 default: untouched config
        # must never expose the register on all interfaces.
        monkeypatch.delenv("GRC_WEB_HOST", raising=False)
        cfg = load_settings()["web"]
        assert web_run._is_loopback(str(cfg["host"]))
