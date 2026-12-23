"""Unit tests for the evidence probe suite (spec: docs/specs/evidence-probes.md).

Deterministic and offline by design: every network probe receives a fake
transport, so nothing in this module touches the network. Backup-freshness
tests use temp files with controlled mtimes via ``os.utime``.

Timing note for TLS tests: certificate strings are second-granular while the
probe compares against "now" at call time, so a cert built N days out can read
N-1 or N days left. Assertions therefore use margins away from thresholds,
except where truncation makes the outcome provably stable (e.g. 7.9 days ->
exactly 7 -> fail, the conservative direction the spec mandates).
"""

import datetime as dt
import json
import os

import pytest

from src.engines import probes as P
from src.models.db import (
    Assessment,
    ControlState,
    ProbeResult,
    ProbeTarget,
    get_session,
    init_db,
    make_engine,
)
from src.utils.framework_loader import load_all


# ---------------------------------------------------------------------------
# Fakes — same shape as probes.Transport; injected everywhere.
# ---------------------------------------------------------------------------

def cert_time(offset_days: float) -> str:
    """Build an OpenSSL-style notAfter string ('Mar 23 12:00:00 2027 GMT')."""
    when = dt.datetime.now(dt.timezone.utc).replace(microsecond=0) \
        + dt.timedelta(days=offset_days)
    return when.strftime("%b %d %H:%M:%S %Y") + " GMT"


def full_cert(offset_days: float = 90, issuer_cn: str = "Test CA") -> dict:
    return {
        "subject": ((("commonName", "nas.local"),),),
        "issuer": ((("commonName", issuer_cn),), ("organizationName", "Org"),),
        "notAfter": cert_time(offset_days),
    }


class FakeTransport:
    def __init__(self, cert=None, http=(200, 5.0, "", {}), ports=frozenset()):
        self.cert = cert if cert is not None else {}
        self.http = http
        self.ports = set(ports)
        self.connect_calls: list[tuple[str, int]] = []
        self.http_calls: list[tuple[str, bool]] = []

    def tls_cert(self, host, port=443):
        if isinstance(self.cert, Exception):
            raise self.cert
        return self.cert

    def http_get(self, url, verify_tls=True):
        self.http_calls.append((url, verify_tls))
        return self.http

    def tcp_connect(self, host, port, timeout=None):
        self.connect_calls.append((host, port))
        return (host, port) in self.ports


ALL_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000",
    "Content-Security-Policy": "default-src 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


# ---------------------------------------------------------------------------
# tls_expiry
# ---------------------------------------------------------------------------

def test_tls_expiry_pass_far_out():
    t = FakeTransport(cert=full_cert(90))
    status, value, detail = P._probe_tls_expiry({"url": "https://nas.local"}, {}, t)
    assert status == "pass"
    assert value["days_left"] > 30  # margin away from the warn threshold
    assert value["issuer_cn"] == "Test CA"
    assert "valid until" in detail


def test_tls_expiry_warn_band():
    # 25 days out: truncation may read 24 or 25 — both inside (7, 30].
    t = FakeTransport(cert=full_cert(25))
    status, value, _detail = P._probe_tls_expiry({"url": "https://nas.local"}, {}, t)
    assert status == "warn"
    assert 7 < value["days_left"] <= 30


def test_tls_expiry_fail_at_seven_day_boundary():
    # Exactly 7 days out reads as 6 or 7 after truncation — both <= fail_days.
    t = FakeTransport(cert=full_cert(7))
    status, value, _detail = P._probe_tls_expiry({"url": "https://nas.local"}, {}, t)
    assert status == "fail"
    assert value["days_left"] in (6, 7)


def test_tls_expiry_truncates_toward_zero_conservatively():
    # Spec: a cert expiring in 7.9 days must read as 7 -> fail, never 8 -> warn.
    t = FakeTransport(cert=full_cert(7.9))
    status, value, _detail = P._probe_tls_expiry({"url": "https://nas.local"}, {}, t)
    assert value["days_left"] == 7
    assert status == "fail"


def test_tls_expiry_warn_at_thirty_day_boundary():
    # Exactly 30 days out reads as 29 or 30 — both <= warn_days and > fail_days.
    t = FakeTransport(cert=full_cert(30))
    status, _value, _detail = P._probe_tls_expiry({"url": "https://nas.local"}, {}, t)
    assert status == "warn"


def test_tls_expiry_expired():
    t = FakeTransport(cert=full_cert(-3))
    status, value, detail = P._probe_tls_expiry({"url": "https://nas.local"}, {}, t)
    assert status == "fail"
    assert value["days_left"] < 0
    assert detail.startswith("certificate expired")


def test_tls_expiry_unreachable_is_error_not_crash():
    t = FakeTransport(cert=OSError("connection refused"))
    status, _value, detail = P._probe_tls_expiry({"url": "https://nas.local"}, {}, t)
    assert status == "error"
    assert "certificate not retrievable" in detail


def test_tls_expiry_missing_or_bad_expiry_field():
    status, _v, detail = P._probe_tls_expiry({"url": "https://x"}, {}, FakeTransport(cert={}))
    assert status == "error" and "no expiry field" in detail

    bad = {"notAfter": "not-a-date"}
    status, _v, detail = P._probe_tls_expiry({"url": "https://x"}, {}, FakeTransport(cert=bad))
    assert status == "error" and "unparseable" in detail


def test_tls_expiry_issuer_falls_back_to_organization():
    cert = {"issuer": ((("organizationName", "Fallback Org"),),),
            "notAfter": cert_time(90)}
    _status, value, _detail = P._probe_tls_expiry({"url": "https://x"}, {}, FakeTransport(cert=cert))
    assert value["issuer_cn"] == "Fallback Org"


# ---------------------------------------------------------------------------
# security_headers
# ---------------------------------------------------------------------------

def test_security_headers_all_present_passes():
    t = FakeTransport(http=(200, 5.0, "", ALL_HEADERS))
    status, value, detail = P._probe_security_headers({"url": "http://x"}, {}, t)
    assert status == "pass"
    assert value["score"] == "5/5"
    assert all(value["headers"].values())
    assert "all 5" in detail


def test_security_headers_matching_is_case_insensitive():
    lowered = {k.lower(): v for k, v in ALL_HEADERS.items()}
    t = FakeTransport(http=(200, 5.0, "", lowered))
    status, value, _detail = P._probe_security_headers({"url": "http://x"}, {}, t)
    assert status == "pass" and value["score"] == "5/5"


def test_security_headers_partial_warns_and_names_missing():
    t = FakeTransport(http=(200, 5.0, "", {"X-Frame-Options": "DENY"}))
    status, value, detail = P._probe_security_headers({"url": "http://x"}, {}, t)
    assert status == "warn"
    assert value["score"] == "1/5"
    assert "missing:" in detail
    assert "Strict-Transport-Security" in detail


def test_security_headers_none_present_fails():
    t = FakeTransport(http=(200, 5.0, "", {"Server": "nginx"}))
    status, value, _detail = P._probe_security_headers({"url": "http://x"}, {}, t)
    assert status == "fail" and value["score"] == "0/5"


def test_security_headers_no_response_is_error():
    t = FakeTransport(http=(None, 10.0, "ConnectError: refused", {}))
    status, _value, detail = P._probe_security_headers({"url": "http://x"}, {}, t)
    assert status == "error" and "no response" in detail


def test_security_headers_default_verifies_tls():
    # No verify_tls key -> trust verification is ON (the safe default), and the
    # result says so; no honesty marker in the detail line.
    t = FakeTransport(http=(200, 5.0, "", ALL_HEADERS))
    status, value, detail = P._probe_security_headers({"url": "https://x"}, {}, t)
    assert status == "pass" and value["tls_verified"] is True
    assert "TLS trust not verified" not in detail
    assert t.http_calls == [("https://x", True)]


def test_security_headers_verify_tls_opt_out_is_recorded():
    # Explicit per-target opt-out for self-signed endpoints: headers are still
    # observed, but the result records that certificate trust was NOT verified.
    t = FakeTransport(http=(200, 5.0, "", ALL_HEADERS))
    status, value, detail = P._probe_security_headers(
        {"url": "https://x", "verify_tls": False}, {}, t
    )
    assert status == "pass" and value["tls_verified"] is False
    assert "TLS trust not verified" in detail
    assert t.http_calls == [("https://x", False)]


def test_security_headers_partial_opt_out_keeps_note_on_warn():
    t = FakeTransport(http=(200, 5.0, "", {"X-Frame-Options": "DENY"}))
    _status, value, detail = P._probe_security_headers(
        {"url": "https://x", "verify_tls": False}, {}, t
    )
    assert value["tls_verified"] is False and "TLS trust not verified" in detail


# ---------------------------------------------------------------------------
# http_reachability
# ---------------------------------------------------------------------------

def test_reachability_fast_ok_passes():
    t = FakeTransport(http=(200, 10.0, "", {}))
    status, value, _detail = P._probe_http_reachability({"url": "http://x"}, {}, t)
    assert status == "pass"
    assert value["status"] == 200 and value["latency_ms"] == 10.0


def test_reachability_latency_exactly_at_threshold_passes():
    # Boundary: warn only when latency is strictly greater than slow_latency_ms.
    t = FakeTransport(http=(200, 2000.0, "", {}))
    status, _value, _detail = P._probe_http_reachability({"url": "http://x"}, {}, t)
    assert status == "pass"


def test_reachability_slow_warns():
    t = FakeTransport(http=(200, 3000.0, "", {}))
    status, _value, detail = P._probe_http_reachability({"url": "http://x"}, {}, t)
    assert status == "warn" and "slow" in detail


def test_reachability_server_error_fails():
    t = FakeTransport(http=(503, 10.0, "", {}))
    status, value, detail = P._probe_http_reachability({"url": "http://x"}, {}, t)
    assert status == "fail" and value["status"] == 503 and "server error" in detail


def test_reachability_client_error_warns():
    t = FakeTransport(http=(404, 10.0, "", {}))
    status, _value, detail = P._probe_http_reachability({"url": "http://x"}, {}, t)
    assert status == "warn" and "client error" in detail


def test_reachability_unreachable_fails_as_observation():
    # Transport failure is an observation (the service is down), not a probe error.
    t = FakeTransport(http=(None, 10.0, "ConnectError: refused", {}))
    status, value, detail = P._probe_http_reachability({"url": "http://x"}, {}, t)
    assert status == "fail" and value["status"] is None and "unreachable" in detail


def test_reachability_verify_tls_opt_out_is_recorded():
    t = FakeTransport(http=(200, 10.0, "", {}))
    status, value, detail = P._probe_http_reachability(
        {"url": "https://x", "verify_tls": False}, {}, t
    )
    assert status == "pass" and value["tls_verified"] is False
    assert "TLS trust not verified" in detail
    assert t.http_calls == [("https://x", False)]


def test_reachability_unreachable_note_absent_when_unverifiable():
    # No response at all -> the note would be misleading; unreachable stays bare.
    t = FakeTransport(http=(None, 10.0, "ConnectError: refused", {}))
    _status, _value, detail = P._probe_http_reachability(
        {"url": "https://x", "verify_tls": False}, {}, t
    )
    assert "TLS trust not verified" not in detail


def test_reachability_custom_slow_threshold_respected():
    settings = dict(P.DEFAULT_SETTINGS, slow_latency_ms=50)
    t = FakeTransport(http=(200, 100.0, "", {}))
    status, _value, _detail = P._probe_http_reachability({"url": "http://x"}, settings, t)
    assert status == "warn"


# ---------------------------------------------------------------------------
# port_exposure
# ---------------------------------------------------------------------------

def test_port_exposure_all_match_passes():
    t = FakeTransport(ports={("nas", 8090)})
    cfg = {"host": "nas", "expect_open": [8090], "expect_closed": [3306]}
    status, value, detail = P._probe_port_exposure(cfg, {}, t)
    assert status == "pass"
    assert value["ports"] == {"8090": "open", "3306": "closed"}
    assert value["unexpected"] == [] and value["missing"] == []
    assert "match expectations" in detail


def test_port_exposure_expected_open_but_closed_fails():
    t = FakeTransport(ports=set())
    cfg = {"host": "nas", "expect_open": [8090], "expect_closed": []}
    status, value, detail = P._probe_port_exposure(cfg, {}, t)
    assert status == "fail" and value["missing"] == [8090]
    assert "expected-open port(s) closed" in detail


def test_port_exposure_unexpected_listener_warns_erratum_e1():
    # Spec erratum §16 E1: drift on a must-be-closed port is WARN for human
    # review, not fail. A declared service being down stays FAIL.
    t = FakeTransport(ports={("nas", 22)})
    cfg = {"host": "nas", "expect_open": [], "expect_closed": [22]}
    status, value, detail = P._probe_port_exposure(cfg, {}, t)
    assert status == "warn" and value["unexpected"] == [22]
    assert "unexpected open port(s)" in detail


def test_port_exposure_missing_beats_unexpected():
    # Both deviations at once: fail wins (a declared service is down).
    t = FakeTransport(ports={("nas", 81)})
    cfg = {"host": "nas", "expect_open": [80], "expect_closed": [81]}
    status, value, _detail = P._probe_port_exposure(cfg, {}, t)
    assert status == "fail"
    assert value["missing"] == [80] and value["unexpected"] == [81]


def test_port_exposure_only_connects_to_declared_ports():
    # Ethics boundary: no scanning — the transport sees exactly the declared ports.
    t = FakeTransport(ports={("nas", 80)})
    cfg = {"host": "nas", "expect_open": [80], "expect_closed": [443]}
    P._probe_port_exposure(cfg, {}, t)
    assert sorted(t.connect_calls) == [("nas", 80), ("nas", 443)]


# ---------------------------------------------------------------------------
# backup_freshness (temp files, controlled mtimes — no transport needed)
# ---------------------------------------------------------------------------

def _backup_file(root, name, age_hours: float):
    path = root / name
    path.write_bytes(b"x" * 10)
    os.utime(path, (dt.datetime.now().timestamp() - age_hours * 3600,) * 2)
    return path


def test_backup_missing_path_is_error(tmp_path):
    cfg = {"path": str(tmp_path / "nope"), "max_age_hours": 24}
    status, _value, detail = P._probe_backup_freshness(cfg, {}, None)
    assert status == "error" and "does not exist" in detail


def test_backup_no_matching_files_fails(tmp_path):
    (tmp_path / "readme.txt").write_text("not a backup")
    cfg = {"path": str(tmp_path), "glob": "*.zip", "max_age_hours": 24}
    status, value, detail = P._probe_backup_freshness(cfg, {}, None)
    assert status == "fail" and value["file_count"] == 0
    assert "no files matched" in detail


def test_backup_fresh_passes(tmp_path):
    _backup_file(tmp_path, "latest.zip", age_hours=1)
    cfg = {"path": str(tmp_path), "glob": "*.zip", "max_age_hours": 24}
    status, value, detail = P._probe_backup_freshness(cfg, {}, None)
    assert status == "pass" and value["file_count"] == 1
    assert value["age_hours"] < 1.1


def test_backup_within_warn_band(tmp_path):
    # 30h old vs 24h limit: warn band is (24, 36] with the default 1.5 factor.
    _backup_file(tmp_path, "old.zip", age_hours=30)
    cfg = {"path": str(tmp_path), "glob": "*.zip", "max_age_hours": 24}
    status, _value, detail = P._probe_backup_freshness(cfg, {}, None)
    assert status == "warn" and "over 24 h limit" in detail


def test_backup_far_stale_fails_spec_case(tmp_path):
    # Spec-confirmed: a 50h-old file vs a 24h limit is FAIL, not warn.
    _backup_file(tmp_path, "ancient.zip", age_hours=50)
    cfg = {"path": str(tmp_path), "glob": "*.zip", "max_age_hours": 24}
    status, _value, detail = P._probe_backup_freshness(cfg, {}, None)
    assert status == "fail" and "stale" in detail


def test_backup_warn_factor_setting_respected(tmp_path):
    # 40h old: FAIL with the default factor (limit*1.5 = 36h), WARN with 2.0.
    _backup_file(tmp_path, "mid.zip", age_hours=40)
    cfg = {"path": str(tmp_path), "glob": "*.zip", "max_age_hours": 24}
    assert P._probe_backup_freshness(cfg, {}, None)[0] == "fail"
    settings = dict(P.DEFAULT_SETTINGS, backup_warn_factor=2.0)
    assert P._probe_backup_freshness(cfg, settings, None)[0] == "warn"


def test_backup_glob_filters_and_recurses(tmp_path):
    nested = tmp_path / "sub" / "deep"
    nested.mkdir(parents=True)
    _backup_file(nested, "inner.zip", age_hours=1)     # newest, matches glob
    _backup_file(tmp_path, "stale.zip", age_hours=100)  # would fail if counted
    (tmp_path / "notes.txt").write_text("ignored")      # never matched

    cfg = {"path": str(tmp_path), "glob": "*.zip", "max_age_hours": 24}
    status, value, _detail = P._probe_backup_freshness(cfg, {}, None)
    assert status == "pass"
    assert value["file_count"] == 2  # rglob is recursive; .txt excluded
    assert value["newest_file"].endswith("inner.zip")


# ---------------------------------------------------------------------------
# validate_target
# ---------------------------------------------------------------------------

def test_validate_target_https():
    cleaned = P.validate_target("https", {"url": "https://nas.local:8443/x"})
    assert cleaned == {"url": "https://nas.local:8443/x"}
    # Plain http is allowed too (the seed dashboard runs without TLS).
    P.validate_target("https", {"url": "http://192.168.50.32:8090"})


@pytest.mark.parametrize("bad_url", ["", "nas.local", "ftp://host", "https://"])
def test_validate_target_https_rejects_bad_urls(bad_url):
    with pytest.raises(ValueError):
        P.validate_target("https", {"url": bad_url})


def test_validate_target_https_verify_tls_optional_bool():
    # Absent -> not stored (probe defaults to verified). Explicit bools survive.
    assert P.validate_target("https", {"url": "https://x"}) == {"url": "https://x"}
    cleaned = P.validate_target("https", {"url": "https://x", "verify_tls": False})
    assert cleaned == {"url": "https://x", "verify_tls": False}
    assert P.validate_target("https", {"url": "https://x", "verify_tls": True}) == {
        "url": "https://x", "verify_tls": True,
    }


@pytest.mark.parametrize("bad", ["false", "yes", 0, 1, None])
def test_validate_target_https_rejects_non_bool_verify_tls(bad):
    with pytest.raises(ValueError, match="verify_tls"):
        P.validate_target("https", {"url": "https://x", "verify_tls": bad})


def test_validate_target_host_ports():
    cleaned = P.validate_target("host_ports", {
        "host": "nas", "expect_open": [443, 80], "expect_closed": [22],
    })
    assert cleaned == {"host": "nas", "expect_open": [80, 443], "expect_closed": [22]}


@pytest.mark.parametrize("config", [
    {"host": "", "expect_open": [80]},                    # no host
    {"host": "h"},                                        # no ports at all
    {"host": "h", "expect_open": [0]},                    # out of range
    {"host": "h", "expect_open": [65536]},                # out of range
    {"host": "h", "expect_open": ["ssh"]},                # non-integer entry
    {"host": "h", "expect_open": [80], "expect_closed": [80]},  # overlap
])
def test_validate_target_host_ports_rejects(config):
    with pytest.raises(ValueError):
        P.validate_target("host_ports", config)


def test_validate_target_path(tmp_path):
    cleaned = P.validate_target("path", {
        "path": str(tmp_path), "max_age_hours": 24, "glob": "*.zip",
    })
    assert cleaned == {"path": str(tmp_path), "max_age_hours": 24.0, "glob": "*.zip"}


@pytest.mark.parametrize("config", [
    {"path": ""},                          # no path
    {"path": "/x"},                        # missing max_age_hours
    {"path": "/x", "max_age_hours": "soon"},  # non-numeric
    {"path": "/x", "max_age_hours": 0},    # not positive
    {"path": "/x", "max_age_hours": -5},   # negative
])
def test_validate_target_path_rejects(config):
    with pytest.raises(ValueError):
        P.validate_target("path", config)


def test_validate_target_unknown_kind():
    with pytest.raises(ValueError, match="unknown target kind"):
        P.validate_target("bogus", {})


# ---------------------------------------------------------------------------
# probe_settings — merge mechanism (monkeypatched so repo settings are irrelevant)
# ---------------------------------------------------------------------------

def test_probe_settings_merges_over_defaults(monkeypatch):
    monkeypatch.setattr(P, "load_settings", lambda: {"probes": {"tls_warn_days": 45}})
    merged = P.probe_settings()
    assert merged["tls_warn_days"] == 45          # overridden by settings.yaml
    assert merged["tls_fail_days"] == P.DEFAULT_SETTINGS["tls_fail_days"]
    assert set(P.DEFAULT_SETTINGS) <= set(merged)


def test_probe_settings_tolerates_missing_section(monkeypatch):
    monkeypatch.setattr(P, "load_settings", lambda: {})
    assert P.probe_settings() == P.DEFAULT_SETTINGS


# ---------------------------------------------------------------------------
# Runner + attach — real SQLite session on a temp DB (no network).
# ---------------------------------------------------------------------------

@pytest.fixture()
def session(tmp_path):
    engine = make_engine(tmp_path / "probes_test.db")
    init_db(engine)
    sess = get_session(engine)
    yield sess
    sess.close()


def _add_target(session, name, kind, config, enabled=True):
    target = ProbeTarget(name=name, kind=kind, config=json.dumps(config), enabled=enabled)
    session.add(target)
    session.commit()
    return target


def _fresh_backup_target(session, tmp_path, name="backups"):
    _backup_file(tmp_path, "latest.zip", age_hours=1)
    return _add_target(session, name, "path", {
        "path": str(tmp_path), "glob": "*.zip", "max_age_hours": 24,
    })


def _all_fake_transport():
    """Fake covering every probe a full target set would run."""
    return FakeTransport(
        cert=full_cert(90),
        http=(200, 5.0, "", ALL_HEADERS),
        ports={("fake-host", 80)},
    )


def test_run_suite_runs_all_kinds_and_commits_one_run(session, tmp_path):
    _add_target(session, "web", "https", {"url": "https://fake.local"})
    _add_target(session, "ports", "host_ports",
                {"host": "fake-host", "expect_open": [80], "expect_closed": []})
    _fresh_backup_target(session, tmp_path)

    run = P.run_suite(session, triggered_by="test", transport=_all_fake_transport())

    assert run.triggered_by == "test"
    assert run.finished_at is not None
    results = session.query(ProbeResult).filter(ProbeResult.run_id == run.id).all()
    # https -> 3 probes, host_ports -> 1, path -> 1
    assert len(results) == 5
    assert {r.status for r in results} == {"pass"}
    assert json.loads(run.summary) == {"pass": 5, "warn": 0, "fail": 0, "error": 0}


def test_run_suite_target_filter_and_disabled_skip(session, tmp_path):
    _add_target(session, "alpha", "path",
                {"path": str(tmp_path / "a"), "max_age_hours": 24})
    _fresh_backup_target(session, tmp_path, name="beta")
    _add_target(session, "gamma", "path",
                {"path": str(tmp_path), "max_age_hours": 24}, enabled=False)

    run = P.run_suite(session, triggered_by="test", target_filter="beta",
                      transport=FakeTransport())
    results = session.query(ProbeResult).filter(ProbeResult.run_id == run.id).all()
    assert len(results) == 1
    assert results[0].target_id == session.query(ProbeTarget).filter_by(name="beta").one().id

    # No filter: disabled targets are skipped entirely.
    run2 = P.run_suite(session, triggered_by="test", transport=FakeTransport())
    names = {t.name for t in session.query(ProbeTarget).all()}
    results2 = session.query(ProbeResult).filter(ProbeResult.run_id == run2.id).all()
    assert len(results2) == 2  # alpha + beta; gamma disabled


def test_run_suite_catches_probe_exceptions_into_error(session, tmp_path):
    def raiser(cfg, settings, transport):
        raise RuntimeError("boom")

    registry = {
        "tls_expiry": {"label": "x", "description": "x", "maps_to": [], "run": raiser},
        "security_headers": P.PROBE_REGISTRY["security_headers"],
        "http_reachability": P.PROBE_REGISTRY["http_reachability"],
    }
    _add_target(session, "web", "https", {"url": "https://fake.local"})

    run = P.run_suite(session, triggered_by="test", transport=_all_fake_transport(),
                      registry=registry)
    results = {r.probe_key: r for r in
               session.query(ProbeResult).filter(ProbeResult.run_id == run.id).all()}
    assert results["tls_expiry"].status == "error"
    assert "probe raised" in results["tls_expiry"].detail and "boom" in results["tls_expiry"].detail
    # The suite continued past the exception.
    assert results["security_headers"].status == "pass"
    assert results["http_reachability"].status == "pass"


def test_run_suite_coerces_unknown_status_and_skips_unknown_registry_keys(session, tmp_path):
    def weird(cfg, settings, transport):
        return "bogus", {}, "not a valid status"

    registry = {"tls_expiry": {"label": "x", "description": "x", "maps_to": [], "run": weird}}
    _add_target(session, "web", "https", {"url": "https://fake.local"})

    run = P.run_suite(session, triggered_by="test", transport=_all_fake_transport(),
                      registry=registry)
    results = session.query(ProbeResult).filter(ProbeResult.run_id == run.id).all()
    # Only tls_expiry exists in the injected registry; the other two https probes
    # are skipped (unknown keys), and "bogus" is coerced to error.
    assert len(results) == 1
    assert results[0].status == "error"


def test_run_suite_with_no_targets_still_records_a_run(session):
    run = P.run_suite(session, triggered_by="test", transport=FakeTransport())
    assert json.loads(run.summary) == {"pass": 0, "warn": 0, "fail": 0, "error": 0}
    assert session.query(ProbeResult).count() == 0


# --- attach_evidence --------------------------------------------------------

def _attach_fixture(session, tmp_path):
    """One path target, one run result, plus an empty assessment."""
    _fresh_backup_target(session, tmp_path)
    run = P.run_suite(session, triggered_by="test", transport=FakeTransport())
    result = session.query(ProbeResult).filter(ProbeResult.run_id == run.id).one()

    assessment = Assessment(name="attach-test", framework="iso27001")
    session.add(assessment)
    session.commit()
    return result, assessment


def test_attach_appends_snippet_without_touching_status(session, tmp_path):
    result, assessment = _attach_fixture(session, tmp_path)
    state = ControlState(assessment_id=assessment.id, control_id="A.8.13",
                         status="implemented", evidence=None)
    session.add(state)
    session.commit()

    updated = P.attach_evidence(session, result.id, assessment.id, "A.8.13")

    assert updated.status == "implemented"  # evidence never changes status
    assert updated.evidence.startswith("[probe backup_freshness ")
    assert " UTC] pass — " in updated.evidence
    assert "(value: " in updated.evidence


def test_attach_preserves_existing_evidence(session, tmp_path):
    result, assessment = _attach_fixture(session, tmp_path)
    state = ControlState(assessment_id=assessment.id, control_id="A.8.13",
                         status="partial", evidence="manual review note")
    session.add(state)
    session.commit()

    updated = P.attach_evidence(session, result.id, assessment.id, "A.8.13")
    assert updated.evidence.startswith("manual review note\n")
    assert "[probe backup_freshness " in updated.evidence


def test_attach_refuses_to_fabricate_a_declaration(session, tmp_path):
    # Spec erratum §16 E2: no ControlState row -> refuse, never create one.
    result, assessment = _attach_fixture(session, tmp_path)
    with pytest.raises(ValueError, match="declare a status first"):
        P.attach_evidence(session, result.id, assessment.id, "A.8.13")
    assert session.query(ControlState).count() == 0


def test_attach_unknown_ids_raise(session, tmp_path):
    result, assessment = _attach_fixture(session, tmp_path)
    state = ControlState(assessment_id=assessment.id, control_id="A.8.13",
                         status="implemented")
    session.add(state)
    session.commit()

    with pytest.raises(ValueError, match="not found"):
        P.attach_evidence(session, 99999, assessment.id, "A.8.13")
    with pytest.raises(ValueError, match="not found"):
        P.attach_evidence(session, result.id, 99999, "A.8.13")


# ---------------------------------------------------------------------------
# Mapping gate — spec §11 (LOCKED 2026-12-23) + existence against real catalogs
# ---------------------------------------------------------------------------

LOCKED_MAPPINGS = {
    "tls_expiry": [
        ("iso27001", "A.8.24"), ("iso27001", "A.8.21"),
        ("nist-sp800-53", "SC-8"),
        ("bnm-rmit", "10.22"), ("bnm-rmit", "10.23"),
    ],
    "security_headers": [
        ("iso27001", "A.8.26"), ("iso27001", "A.8.21"),
        ("nist-sp800-53", "CM-6"),
    ],
    "http_reachability": [
        ("iso27001", "A.8.14"), ("iso27001", "A.8.21"),
        ("nist-sp800-53", "SI-4"),
        ("bnm-rmit", "10.30"),
    ],
    "port_exposure": [
        ("iso27001", "A.8.20"), ("iso27001", "A.8.22"),
        ("nist-sp800-53", "SC-7"),
        ("bnm-rmit", "10.54"),
        ("cis-controls", "13.9"),
    ],
    "backup_freshness": [
        ("iso27001", "A.8.13"),
        ("nist-sp800-53", "CP-9"),
        ("bnm-rmit", "10.44"),
        ("cis-controls", "11.1"), ("cis-controls", "11.2"),
    ],
}


def test_probe_mappings_match_locked_spec_table():
    assert set(P.PROBE_REGISTRY) == set(LOCKED_MAPPINGS)
    for key, expected in LOCKED_MAPPINGS.items():
        actual = P.PROBE_REGISTRY[key]["maps_to"]
        assert sorted(actual) == sorted(expected), f"{key} mappings drifted from spec §11"


def test_probe_mappings_exist_in_loaded_catalogs():
    catalogs = load_all()
    for key, meta in P.PROBE_REGISTRY.items():
        for fw, control_id in meta["maps_to"]:
            assert fw in catalogs, f"{key}: unknown framework '{fw}'"
            control = catalogs[fw].get(control_id)
            assert control is not None, f"{key}: {fw}:{control_id} not in catalog"


def test_probe_registry_metadata_shape():
    for key, meta in P.PROBE_REGISTRY.items():
        assert meta["label"] and meta["description"]
        assert callable(meta["run"])
        # Every probe declares at least one mapping (evidence must be actionable).
        assert meta["maps_to"]


def test_kind_probe_coverage():
    # Every registered probe is reachable from exactly one target kind.
    covered = [k for keys in P.KIND_PROBES.values() for k in keys]
    assert sorted(covered) == sorted(P.PROBE_REGISTRY)