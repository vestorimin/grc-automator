"""Deterministic infrastructure evidence probes (v0.5.0).

Design contract (docs/specs/evidence-probes.md):

1. **Evidence, not assessment.** Probe results never change a control's status.
   ``attach_evidence`` appends a traceable snippet to a control's evidence field
   as an explicit, logged action — the human decides what observations mean.
2. **Deterministic and offline-friendly.** Stdlib ``ssl``/``socket`` plus the
   existing ``httpx`` dependency; no new runtime packages. Every network probe
   takes an injectable transport (default :class:`Transport`, tests pass fakes),
   so the test suite never touches the network.
3. **Declared targets only.** ``port_exposure`` connects exclusively to ports
   the target owner declared in ``expect_open``/``expect_closed``. There is no
   range scanning and no host discovery — this observes declared infrastructure;
   it is not a scanner.

Statuses are ``pass | warn | fail | error``. ``error`` means the probe itself
could not run (bad config, unreachable transport); it never crashes the suite.
Thresholds live in ``config/settings.yaml`` under ``probes:``.
"""

import json
import os
import socket
import ssl
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from ..models.db import (
    Assessment,
    ControlState,
    ProbeResult,
    ProbeRun,
    ProbeTarget,
    utcnow_naive,
)
from ..utils.config import load_settings

VALID_STATUSES = ("pass", "warn", "fail", "error")

# Target kinds -> which probes apply. Kept next to the registry so the CLI/API
# can validate a target's kind without importing probe internals.
KIND_PROBES = {
    "https": ("tls_expiry", "security_headers", "http_reachability"),
    "host_ports": ("port_exposure",),
    "path": ("backup_freshness",),
}

DEFAULT_SETTINGS = {
    "timeout_seconds": 10,
    "tls_warn_days": 30,
    "tls_fail_days": 7,
    "expected_headers": [
        "Strict-Transport-Security",
        "Content-Security-Policy",
        "X-Content-Type-Options",
        "X-Frame-Options",
        "Referrer-Policy",
    ],
    "slow_latency_ms": 2000,
    "backup_warn_factor": 1.5,
}


def probe_settings() -> dict:
    """The ``probes:`` section of settings, merged over safe defaults."""
    section = load_settings().get("probes") or {}
    merged = dict(DEFAULT_SETTINGS)
    merged.update({k: v for k, v in section.items() if v is not None})
    return merged


# ---------------------------------------------------------------------------
# Transport hooks — the only place real network I/O happens. Tests inject fakes.
# ---------------------------------------------------------------------------

class Transport:
    """Real transport: stdlib ssl/socket plus httpx. Swap for fakes in tests."""

    def __init__(self, timeout_seconds: float = 10.0):
        self.timeout = float(timeout_seconds)

    def tls_cert(self, host: str, port: int) -> dict:
        """Peer certificate fields (OpenSSL dict shape), verification OFF.

        This is an expiry probe, not a trust probe: the result says so in its
        detail line. ``getpeercert()`` returns an empty dict when verification
        is disabled, so the DER form is decoded instead (see _decode_peer_cert).
        """
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with socket.create_connection((host, port), timeout=self.timeout) as sock:
            with context.wrap_socket(sock, server_hostname=host) as tls:
                der = tls.getpeercert(binary_form=True)
        if not der:
            raise ValueError("server presented no certificate")
        return _decode_peer_cert(der)

    def http_get(self, url: str, verify_tls: bool = True) -> tuple[int | None, float, str, dict]:
        """GET ``url`` -> (status code or None, latency ms, error message, headers).

        Transport-level failures (timeout, DNS, refused) come back as
        ``(None, elapsed_ms, message, {})`` — callers decide whether that is a
        probe observation (reachability: fail) or a probe failure (error).

        ``verify_tls=False`` skips certificate *trust* verification for
        self-signed endpoints declared with ``"verify_tls": false``. It is an
        explicit per-target opt-out, never global; probes record the skipped
        trust check in their result so the observation stays honest.
        """
        started = datetime.now(timezone.utc)
        try:
            with httpx.Client(
                timeout=self.timeout, follow_redirects=False, verify=verify_tls
            ) as client:
                response = client.get(url)
            latency_ms = (datetime.now(timezone.utc) - started).total_seconds() * 1000
            return response.status_code, latency_ms, "", dict(response.headers)
        except httpx.HTTPError as exc:
            latency_ms = (datetime.now(timezone.utc) - started).total_seconds() * 1000
            return None, latency_ms, f"{type(exc).__name__}: {exc}", {}

    def tcp_connect(self, host: str, port: int) -> bool:
        """True if a TCP connection to host:port succeeds within the timeout."""
        try:
            with socket.create_connection((host, port), timeout=self.timeout):
                return True
        except OSError:
            return False


def _decode_peer_cert(der: bytes) -> dict:
    """Decode DER certificate bytes into OpenSSL's field dict (stdlib only).

    Python <= 3.12: ``ssl._ssl._test_decode_cert`` accepts DER bytes directly.
    Python 3.13+: it expects a path to a PEM file (bytes raise ValueError from
    the filesystem layer), so convert via the public ``DER_cert_to_PEM_cert``
    and pass a temp file. The NAS container runs 3.12; dev machines may run
    newer — both paths are exercised by the unit tests' fake transports.
    """
    decode = ssl._ssl._test_decode_cert  # private but stable across 3.12/3.13
    try:
        return decode(der)
    except ValueError:
        pem = ssl.DER_cert_to_PEM_cert(der)
        tmp = Path(os.environ.get("TEMP", "/tmp")) / "grc_probe_cert.pem"
        tmp.write_text(pem, encoding="ascii")
        try:
            return decode(str(tmp))
        finally:
            tmp.unlink(missing_ok=True)


def _parse_cert_time(value: str) -> datetime:
    """Parse an OpenSSL certificate time ('Feb 22 08:37:03 2027 GMT') -> naive UTC."""
    seconds = ssl.cert_time_to_seconds(value)  # public API; handles padded days
    return datetime.fromtimestamp(seconds, tz=timezone.utc).replace(tzinfo=None)


def _issuer_cn(issuer) -> str:
    """Common name from an OpenSSL issuer tuple; falls back to organisation."""
    if not issuer:
        return ""
    for rdn in issuer:
        for key, value in rdn:
            if key == "commonName":
                return value
    for rdn in issuer:
        for key, value in rdn:
            if key == "organizationName":
                return value
    return ""


# ---------------------------------------------------------------------------
# Probe implementations — pure functions: (target config, settings, transport)
# -> (status, value payload, detail one-liner). No DB access here.
# ---------------------------------------------------------------------------

def _probe_tls_expiry(cfg: dict, settings: dict, transport) -> tuple[str, dict, str]:
    parsed = urlparse(cfg["url"])
    host = parsed.hostname or ""
    port = parsed.port or 443
    try:
        cert = transport.tls_cert(host, port)
    except Exception as exc:  # unreachable / no TLS / bad handshake -> error state
        return "error", {"host": host, "port": port}, f"certificate not retrievable: {exc}"

    not_after_raw = cert.get("notAfter") or ""
    if not not_after_raw:
        return "error", {"host": host, "port": port}, "peer certificate has no expiry field"
    try:
        not_after = _parse_cert_time(not_after_raw)
    except Exception as exc:
        return "error", {"host": host, "port": port}, f"unparseable expiry {not_after_raw!r}: {exc}"

    now = utcnow_naive()
    # Truncate toward zero: future dates round *down* remaining days (a cert
    # expiring in 7.9 days reads as 7 -> fail, the conservative direction);
    # expired certs report whole elapsed days without overstating.
    days_left = int((not_after - now).total_seconds() / 86400)
    warn_days = int(settings.get("tls_warn_days", 30))
    fail_days = int(settings.get("tls_fail_days", 7))
    value = {
        "not_after": not_after.isoformat(),
        "days_left": days_left,
        "issuer_cn": _issuer_cn(cert.get("issuer")),
    }
    if not_after <= now:
        return "fail", value, f"certificate expired {-days_left} day(s) ago ({not_after:%Y-%m-%d})"
    if days_left <= fail_days:
        return "fail", value, f"certificate expires in {days_left} day(s) ({not_after:%Y-%m-%d})"
    if days_left <= warn_days:
        return "warn", value, f"certificate expires in {days_left} day(s) ({not_after:%Y-%m-%d})"
    return "pass", value, f"certificate valid until {not_after:%Y-%m-%d} ({days_left} days)"


def _probe_security_headers(cfg: dict, settings: dict, transport) -> tuple[str, dict, str]:
    verify = bool(cfg.get("verify_tls", True))
    status, _latency, err, headers = transport.http_get(cfg["url"], verify_tls=verify)
    if status is None:
        return "error", {"url": cfg["url"]}, f"no response to inspect headers: {err}"

    expected = settings.get("expected_headers") or DEFAULT_SETTINGS["expected_headers"]
    header_keys = {k.lower() for k in headers}
    present = {name: name.lower() in header_keys for name in expected}
    score = sum(present.values())
    total = len(expected)
    value = {"headers": present, "score": f"{score}/{total}", "status": status,
             "tls_verified": verify}
    # Honesty marker: when trust verification was opted out (self-signed target),
    # the header observation stands but the certificate chain was not validated.
    note = "" if verify else " (TLS trust not verified)"
    if score == total:
        return "pass", value, f"all {total} expected security headers present{note}"
    if score == 0:
        return "fail", value, f"none of the {total} expected security headers present{note}"
    missing = ", ".join(name for name, ok in present.items() if not ok)
    return "warn", value, f"{score}/{total} expected headers present; missing: {missing}{note}"


def _probe_http_reachability(cfg: dict, settings: dict, transport) -> tuple[str, dict, str]:
    verify = bool(cfg.get("verify_tls", True))
    status, latency_ms, err, _headers = transport.http_get(cfg["url"], verify_tls=verify)
    slow_ms = float(settings.get("slow_latency_ms", 2000))
    value = {"status": status, "latency_ms": round(latency_ms, 1), "tls_verified": verify}
    note = "" if verify else " (TLS trust not verified)"
    if status is None:
        return "fail", value, f"unreachable: {err}"
    if status >= 500:
        return "fail", value, f"server error HTTP {status} ({latency_ms:.0f} ms){note}"
    if status >= 400:
        return "warn", value, f"client error HTTP {status} ({latency_ms:.0f} ms){note}"
    if latency_ms > slow_ms:
        return "warn", value, f"HTTP {status} but slow: {latency_ms:.0f} ms (> {slow_ms:.0f} ms){note}"
    return "pass", value, f"HTTP {status} in {latency_ms:.0f} ms{note}"


def _probe_port_exposure(cfg: dict, settings: dict, transport) -> tuple[str, dict, str]:
    host = cfg["host"]
    expect_open = [int(p) for p in cfg.get("expect_open") or []]
    expect_closed = [int(p) for p in cfg.get("expect_closed") or []]
    observed: dict[str, str] = {}
    unexpected: list[int] = []
    missing: list[int] = []
    for port in sorted(expect_open + expect_closed):
        is_open = transport.tcp_connect(host, port)
        observed[str(port)] = "open" if is_open else "closed"
        if port in expect_open and not is_open:
            missing.append(port)
        elif port in expect_closed and is_open:
            unexpected.append(port)
    value = {"host": host, "ports": observed, "unexpected": unexpected, "missing": missing}
    if missing:
        return "fail", value, f"expected-open port(s) closed: {', '.join(map(str, missing))}"
    if unexpected:
        # Spec §3 lists "unexpected open" under warn AND "unexpected listener on
        # a must-be-closed port" under fail — contradictory. Resolved as WARN
        # (spec erratum, §16): drift against the declared posture is for human
        # review; the declaration may simply be stale. Expected-open ports that
        # are closed remain *fail* (a declared service is down).
        return "warn", value, f"unexpected open port(s): {', '.join(map(str, unexpected))}"
    return "pass", value, f"all {len(observed)} declared port(s) match expectations"


def _probe_backup_freshness(cfg: dict, settings: dict, transport=None) -> tuple[str, dict, str]:
    root = Path(cfg["path"])
    pattern = cfg.get("glob") or "*"
    max_age_hours = float(cfg["max_age_hours"])
    warn_factor = float(settings.get("backup_warn_factor", 1.5))

    if not root.exists():
        return "error", {"path": str(root)}, f"path does not exist: {root}"

    now = utcnow_naive()
    newest: Path | None = None
    newest_mtime: datetime | None = None
    file_count = 0
    for candidate in root.rglob(pattern):
        if not candidate.is_file():
            continue
        file_count += 1
        # st_mtime is epoch seconds; convert via UTC then drop tzinfo so the age
        # compares correctly against utcnow_naive() regardless of local timezone.
        mtime = datetime.fromtimestamp(
            candidate.stat().st_mtime, tz=timezone.utc
        ).replace(tzinfo=None, microsecond=0)
        if newest_mtime is None or mtime > newest_mtime:
            newest, newest_mtime = candidate, mtime

    if newest is None or newest_mtime is None:
        return "fail", {"path": str(root), "newest_file": None, "age_hours": None, "file_count": 0}, \
            f"no files matched '{pattern}' under {root}"

    age_hours = (now - newest_mtime).total_seconds() / 3600
    value = {
        "path": str(root),
        "newest_file": str(newest),
        "age_hours": round(age_hours, 2),
        "file_count": file_count,
    }
    if age_hours <= max_age_hours:
        return "pass", value, f"newest backup {age_hours:.1f} h old (limit {max_age_hours:g} h)"
    if age_hours <= max_age_hours * warn_factor:
        return "warn", value, f"backup {age_hours:.1f} h old — over {max_age_hours:g} h limit"
    return "fail", value, f"backup stale: {age_hours:.1f} h old (> {max_age_hours * warn_factor:g} h)"


# ---------------------------------------------------------------------------
# Registry — mappings LOCKED 2026-12-23 (spec §11); existence gate in tests.
# ---------------------------------------------------------------------------

PROBE_REGISTRY: dict[str, dict] = {
    "tls_expiry": {
        "label": "TLS certificate expiry",
        "description": "Peer certificate notAfter via stdlib ssl. Expiry probe only — "
                       "certificate verification stays off, so this is not a trust check.",
        "maps_to": [
            ("iso27001", "A.8.24"),   # Use of cryptography
            ("iso27001", "A.8.21"),   # Security of network services
            ("nist-sp800-53", "SC-8"),  # Transmission confidentiality and integrity
            ("bnm-rmit", "10.22"),    # Cryptographic protocols
            ("bnm-rmit", "10.23"),    # Certificates issued by a CA
        ],
        "run": _probe_tls_expiry,
    },
    "security_headers": {
        "label": "HTTP security headers",
        "description": "Presence of expected security headers on the fetched response. "
                       "Self-signed targets need 'verify_tls': false; results record "
                       "whether certificate trust was verified.",
        "maps_to": [
            ("iso27001", "A.8.26"),   # Application security software
            ("iso27001", "A.8.21"),   # Security of network services
            ("nist-sp800-53", "CM-6"),  # Configuration settings — headers are server config
        ],
        "run": _probe_security_headers,
    },
    "http_reachability": {
        "label": "HTTP reachability",
        "description": "GET status code and latency. Unavailability surfaces as a monitored "
                       "anomaly (detective evidence), not a preventive control. Self-signed "
                       "targets need 'verify_tls': false; results record whether certificate "
                       "trust was verified.",
        "maps_to": [
            ("iso27001", "A.8.14"),   # Availability of information processing facilities
            ("iso27001", "A.8.21"),   # Security of network services
            ("nist-sp800-53", "SI-4"),  # System monitoring — detective-control evidence
            ("bnm-rmit", "10.30"),    # Real-time monitoring of key services
        ],
        "run": _probe_http_reachability,
    },
    "port_exposure": {
        "label": "Declared port exposure",
        "description": "TCP connect to declared ports only — no scanning, no host discovery. "
                       "Observes the declared posture; it is not a scanner.",
        "maps_to": [
            ("iso27001", "A.8.20"),   # Networks security
            ("iso27001", "A.8.22"),   # Segregation of networks
            ("nist-sp800-53", "SC-7"),  # Boundary protection
            ("bnm-rmit", "10.54"),    # Default deny-all access control policy
            ("cis-controls", "13.9"), # Deploy port-level access control
        ],
        "run": _probe_port_exposure,
    },
    "backup_freshness": {
        "label": "Backup freshness",
        "description": "Newest file mtime under a path (recursive, optional glob) vs the "
                       "target's max_age_hours.",
        "maps_to": [
            ("iso27001", "A.8.13"),   # Information backup
            ("nist-sp800-53", "CP-9"),  # System backup
            ("bnm-rmit", "10.44"),    # Robust backup strategy
            ("cis-controls", "11.1"), # Establish and maintain a data backup process
            ("cis-controls", "11.2"), # Protect backups from deletion/alteration
        ],
        "run": _probe_backup_freshness,
    },
}


# ---------------------------------------------------------------------------
# Target config validation (add/update time — never at probe-run time)
# ---------------------------------------------------------------------------

def validate_target(kind: str, config: dict) -> dict:
    """Validate a target's kind+config; return a cleaned config dict.

    Raises ValueError with a human-readable message on bad input. The API maps
    that to 422; the CLI maps it to a click error.
    """
    if kind not in KIND_PROBES:
        raise ValueError(f"unknown target kind '{kind}' (allowed: {', '.join(KIND_PROBES)})")

    config = dict(config or {})
    if kind == "https":
        url = str(config.get("url") or "").strip()
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("https target requires a 'url' like http://host:port or https://host")
        cleaned = {"url": url}
        # Optional per-target opt-out of certificate *trust* verification, for
        # self-signed endpoints (e.g. an internal dashboard). Absent -> verified
        # (the safe default); results record whichever mode ran. Only meaningful
        # for https URLs; harmless (ignored) on plain http.
        if "verify_tls" in config:
            verify = config["verify_tls"]
            if not isinstance(verify, bool):
                raise ValueError("'verify_tls' must be true or false")
            cleaned["verify_tls"] = verify
        return cleaned

    if kind == "host_ports":
        host = str(config.get("host") or "").strip()
        if not host:
            raise ValueError("host_ports target requires a 'host'")
        expect_open = _port_list(config.get("expect_open"), "expect_open")
        expect_closed = _port_list(config.get("expect_closed"), "expect_closed")
        overlap = sorted(set(expect_open) & set(expect_closed))
        if overlap:
            raise ValueError(f"ports cannot be in both expectation lists: {overlap}")
        if not expect_open and not expect_closed:
            raise ValueError("host_ports target needs at least one port in expect_open or expect_closed")
        return {"host": host, "expect_open": expect_open, "expect_closed": expect_closed}

    # kind == "path"
    path = str(config.get("path") or "").strip()
    if not path:
        raise ValueError("path target requires a 'path'")
    try:
        max_age_hours = float(config.get("max_age_hours"))
    except (TypeError, ValueError):
        raise ValueError("path target requires a numeric 'max_age_hours'") from None
    if max_age_hours <= 0:
        raise ValueError("'max_age_hours' must be positive")
    cleaned = {"path": path, "max_age_hours": max_age_hours}
    glob = config.get("glob")
    if glob not in (None, ""):
        cleaned["glob"] = str(glob)
    return cleaned


def _port_list(value, field: str) -> list[int]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"'{field}' must be a list of ports")
    ports = []
    for item in value:
        try:
            port = int(item)
        except (TypeError, ValueError):
            raise ValueError(f"'{field}' entries must be integers, got {item!r}") from None
        if not 1 <= port <= 65535:
            raise ValueError(f"'{field}' ports must be 1-65535, got {port}")
        ports.append(port)
    return sorted(set(ports))


# ---------------------------------------------------------------------------
# Runner — one run = one ProbeRun row + N ProbeResult rows, committed atomically.
# ---------------------------------------------------------------------------

def run_suite(
    session,
    triggered_by: str = "cli",
    target_filter: str | None = None,
    transport=None,
    settings: dict | None = None,
    registry: dict | None = None,
) -> ProbeRun:
    """Run applicable probes over enabled targets (name order); commit one run.

    Every probe exception is caught into an ``error`` result — the suite never
    crashes mid-run. ``transport``/``settings``/``registry`` are injection points
    for tests; production uses the real defaults.
    """
    registry = registry if registry is not None else PROBE_REGISTRY
    settings = settings if settings is not None else probe_settings()
    if transport is None:
        transport = Transport(timeout_seconds=float(settings.get("timeout_seconds", 10)))

    query = session.query(ProbeTarget).filter(ProbeTarget.enabled.is_(True))
    if target_filter:
        query = query.filter(ProbeTarget.name == target_filter)
    targets = query.order_by(ProbeTarget.name).all()

    run = ProbeRun(triggered_by=triggered_by, summary="{}")
    session.add(run)
    session.flush()  # assign run.id before attaching results

    counts = {status: 0 for status in VALID_STATUSES}
    for target in targets:
        config = json.loads(target.config)
        for probe_key in KIND_PROBES[target.kind]:
            meta = registry.get(probe_key)
            if meta is None:
                continue  # registry subset (tests); unknown keys are skipped
            try:
                status, value, detail = meta["run"](config, settings, transport)
            except Exception as exc:  # probe-level failure -> error result, suite continues
                status, value, detail = "error", {}, f"probe raised: {type(exc).__name__}: {exc}"
            if status not in VALID_STATUSES:
                status = "error"
            counts[status] += 1
            session.add(
                ProbeResult(
                    run_id=run.id,
                    target_id=target.id,
                    probe_key=probe_key,
                    status=status,
                    value=json.dumps(value),
                    detail=detail,
                    observed_at=utcnow_naive(),
                )
            )

    run.finished_at = utcnow_naive()
    run.summary = json.dumps(counts)
    session.commit()
    return run


def attach_evidence(session, result_id: int, assessment_id: int, control_id: str) -> ControlState:
    """Append a probe observation snippet to a control's evidence field.

    Explicit action only; the control's status is never touched. If no
    ControlState row exists for this control in the assessment, attaching is
    REFUSED (spec erratum, §16): every stored status carries an assessment
    judgement, and gap analysis rejects unknown statuses — so creating a row
    here would fabricate a declaration. Declare a status first; evidence then
    enriches it. The snippet records probe key, timestamp, status, detail and
    value so the note stays traceable to its observation.
    """
    result = session.get(ProbeResult, result_id)
    if result is None:
        raise ValueError(f"probe result {result_id} not found")
    assessment = session.get(Assessment, assessment_id)
    if assessment is None:
        raise ValueError(f"assessment {assessment_id} not found")

    state = session.query(ControlState).filter(
        ControlState.assessment_id == assessment_id,
        ControlState.control_id == control_id,
    ).one_or_none()
    if state is None:
        raise ValueError(
            f"{control_id} has no declared state in assessment '{assessment.name}' — "
            "declare a status first; attaching evidence never fabricates a declaration"
        )

    observed = result.observed_at.strftime("%Y-%m-%d %H:%M UTC")
    snippet = (
        f"[probe {result.probe_key} {observed}] {result.status} — {result.detail} "
        f"(value: {result.value})"
    )
    state.evidence = f"{state.evidence}\n{snippet}" if state.evidence else snippet
    session.commit()
    return state