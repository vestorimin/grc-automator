"""Refresh the README screenshots against a live GRC Automator instance.

Headless Edge driven over the Chrome DevTools Protocol with a stdlib
WebSocket client — zero dependencies, no browser-automation packages.
Captures 1440x900 viewport shots of every tab, including interaction-driven
views (SoA panel, derived risk candidates, treatment-to-action banner).

The treatment-link capture submits one ephemeral risk through the real form
flow so the suggestion banner is genuine, then deletes it again; nothing
else is written to the server. Derived views stay preview-only and are never
scored by the tool.

--blank captures the clean-slate shot set (dashboard and assessments empty
states) and refuses to run against an instance that has any assessments —
the blank visuals must come from a genuinely empty workspace, never a
populated one with rows hidden.

--mobile captures a 390x844 pass (dashboard, compliance, risk, unified) into
-mobile.png names against the same populated workspace, so desktop shots are
never overwritten.

Usage:
    python scripts/capture_screenshots.py
    python scripts/capture_screenshots.py --base https://host:8090 --out shots/
    python scripts/capture_screenshots.py --blank --base http://localhost:8092
"""
import argparse
import base64
import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
DEFAULT_BASE = "https://192.168.50.32:8090"
# Self-signed cert on the demo NAS instance; verification is skipped for it only.
CTX = ssl._create_unverified_context()

TEMP_RISK_TITLE = "Backup media leaving site without encryption"


def api(base, path):
    with urllib.request.urlopen(base + path, context=CTX, timeout=15) as r:
        return json.loads(r.read())


class WS:
    """Minimal RFC 6455 client: masked text frames out, fragmented reads in."""

    def __init__(self, ws_url):
        u = urllib.parse.urlsplit(ws_url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("handshake closed")
            buf += chunk
        if b" 101 " not in buf.split(b"\r\n")[0]:
            raise RuntimeError("handshake failed: " + buf[:120].decode(errors="replace"))
        self.sock.settimeout(60)

    def _readn(self, n):
        out = b""
        while len(out) < n:
            chunk = self.sock.recv(min(65536, n - len(out)))
            if not chunk:
                raise RuntimeError("connection closed")
            out += chunk
        return out

    def send_frame(self, opcode, payload=b""):
        if isinstance(payload, str):
            payload = payload.encode()
        mask = os.urandom(4)
        head = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            head.append(0x80 | n)
        elif n < 65536:
            head.append(0x80 | 126)
            head += struct.pack(">H", n)
        else:
            head.append(0x80 | 127)
            head += struct.pack(">Q", n)
        head += mask
        self.sock.sendall(bytes(head) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def recv_msg(self):
        data = b""
        while True:
            b0, b1 = self._readn(2)
            fin, opcode = b0 & 0x80, b0 & 0x0F
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._readn(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._readn(8))[0]
            payload = self._readn(n)
            if opcode == 9:  # ping -> pong
                self.send_frame(0xA, payload)
                continue
            if opcode == 8:
                raise RuntimeError("server closed the session")
            data += payload
            if fin:
                return data.decode()


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.n = 0

    def call(self, method, params=None):
        self.n += 1
        mid = self.n
        self.ws.send_frame(0x1, json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv_msg())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def evaluate(self, expr):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        return r.get("result", {}).get("value")

    def wait_true(self, expr, timeout=20.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.evaluate(f"Boolean({expr})"):
                return True
            time.sleep(0.3)
        raise RuntimeError(f"readiness timeout: {expr}")


def launch(edge, port, width=1440, height=900, mobile=False):
    """Start headless Edge and connect a CDP session pinned to the given viewport."""
    profile = tempfile.mkdtemp(prefix="grc-shot-")
    proc = subprocess.Popen(
        [
            edge, "--headless=new", f"--remote-debugging-port={port}",
            "--ignore-certificate-errors", f"--window-size={width},{height}",
            "--force-device-scale-factor=1", "--hide-scrollbars",
            "--no-first-run", "--no-default-browser-check", "--disable-gpu",
            f"--user-data-dir={profile}", "about:blank",
        ],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 20
    while True:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
                json.loads(r.read())
            break
        except Exception:
            if time.time() > deadline:
                raise SystemExit("Edge debugging endpoint never came up")
            time.sleep(0.5)

    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
        targets = json.loads(r.read())
    page = next(t for t in targets if t.get("type") == "page")
    cdp = CDP(WS(page["webSocketDebuggerUrl"]))
    cdp.call("Page.enable")
    cdp.call("Runtime.enable")
    # Force an exact viewport regardless of window chrome.
    cdp.call("Page.setDeviceMetricsOverride", {
        "width": width, "height": height, "deviceScaleFactor": 1, "mobile": mobile,
    })
    return proc, profile, cdp


def shutdown(proc, profile):
    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    shutil.rmtree(profile, ignore_errors=True)


BOOT_READY = (
    "document.readyState === 'complete' && "
    "(document.querySelector('#version-chip') || {textContent: ''}).textContent.startsWith('v')"
)


def navigate(cdp, base, hash_url):
    cdp.call("Page.navigate", {"url": "about:blank"})
    time.sleep(0.3)
    cdp.call("Page.navigate", {"url": base + "/" + hash_url})
    cdp.wait_true(BOOT_READY)


def capture(cdp, path):
    data = cdp.call("Page.captureScreenshot", {"format": "png"})["data"]
    with open(path, "wb") as f:
        f.write(base64.b64decode(data))
    return os.path.getsize(path)


def cleanup_temp_risk(base):
    """Delete the ephemeral treatment-link demo risk, if it was created."""
    try:
        for r in api(base, "/api/risks"):
            if r.get("title") == TEMP_RISK_TITLE:
                req = urllib.request.Request(f"{base}/api/risks/{r['id']}", method="DELETE")
                with urllib.request.urlopen(req, context=CTX, timeout=15):
                    pass
                print(f"cleanup: deleted temp risk #{r['id']}")
                return
    except Exception as exc:
        print(f"WARNING: cleanup failed ({exc}) — remove '{TEMP_RISK_TITLE}' manually")


def pick_iso_assessment(base):
    """First assessment whose framework is ISO/IEC 27001 (demo instances vary)."""
    for a in api(base, "/api/assessments"):
        if "27001" in (a.get("framework") or "") or "27001" in (a.get("framework_name") or ""):
            return a["id"]
    return None


def pick_candidate_assessment(base):
    """Assessment with derivable risk candidates; prefer ISO 27001 when present."""
    fallback = None
    for a in api(base, "/api/assessments"):
        payload = api(base, f"/api/assessments/{a['id']}/risk-candidates")
        if not payload.get("candidates"):
            continue
        if "27001" in (a.get("framework") or "") or "27001" in (a.get("framework_name") or ""):
            return a["id"]
        if fallback is None:
            fallback = a["id"]
    return fallback


def blank_shots():
    """Clean-slate shot set for a zero-assessment instance.

    Each shot waits for its honest empty state to be visible before capture,
    so the image always shows the real day-one UI — never a half-loaded view.
    """
    return [
        ("dashboard-blank.png", "#dashboard",
         "!document.querySelector('#donut-empty').hidden && "
         "!document.querySelector('#bars-empty').hidden",
         [], None, 1.5, 0.3),
        ("assessments-blank.png", "#assessments",
         "document.querySelector('#assessment-table td[colspan=\"5\"]')",
         [], None, 1.0, 0.3),
    ]


def main():
    ap = argparse.ArgumentParser(description="Refresh README screenshots from a live instance.")
    ap.add_argument("--base", default=DEFAULT_BASE, help="instance URL (default: demo NAS)")
    ap.add_argument("--edge", default=DEFAULT_EDGE, help="Edge executable path")
    ap.add_argument("--port", type=int, default=9333, help="CDP debugging port")
    ap.add_argument("--out", default=str(REPO / "docs" / "screenshots"), help="output directory")
    ap.add_argument("--blank", action="store_true",
                    help="capture the clean-slate shots; requires a zero-assessment instance")
    ap.add_argument("--mobile", action="store_true",
                    help="capture the 390x844 mobile pass (populated mode, same workspace)")
    args = ap.parse_args()

    if args.mobile:
        # Mobile pass runs against the same seeded workspace as the desktop shots;
        # -mobile.png names mean desktop shots are never overwritten.
        print(f"mobile pass: 4 shots at 390x844 against {args.base}")
        shots = [
            ("dashboard-mobile.png", "#dashboard", None, [], None, 2.5, 0.3),
            ("compliance-mobile.png", "#compliance",
             "!document.querySelector('#compliance-empty').hidden || document.querySelector('#compliance-cards .fw-card')",
             [], None, 1.5, 0.3),
            ("risk-mobile.png", "#risk", None, [], None, 2.5, 0.3),
            ("unified-mobile.png", "#unified",
             "document.querySelector('#uni-count').textContent.includes('frameworks')", [], None, 1.5, 0.3),
        ]
    elif args.blank:
        existing = api(args.base, "/api/assessments")
        if existing:
            raise SystemExit(
                f"--blank expects a genuinely empty workspace, but {args.base} has "
                f"{len(existing)} assessments — point --base at a fresh database"
            )
        shots = blank_shots()
        print(f"blank mode: {len(shots)} shots against an empty instance at {args.base}")
    else:
        iso_id = pick_iso_assessment(args.base)
        if iso_id is None:
            raise SystemExit("no ISO/IEC 27001 assessment on the instance")
        cand_id = pick_candidate_assessment(args.base)
        if cand_id is None:
            raise SystemExit("no assessment yields risk candidates")
        print(f"ISO 27001 assessment: {iso_id}; candidates from: {cand_id}")
        # name, hash-url, ready-before, steps, ready-after, settle-before, settle-after
        shots = [
            ("dashboard.png", "#dashboard", None, [], None, 2.5, 0.3),
            ("assessments.png", "#assessments", None, [], None, 2.0, 0.3),
            ("frameworks.png", "#frameworks", None, [], None, 2.0, 0.3),
            ("risk.png", "#risk", None, [], None, 2.5, 0.3),
            # Work-group ledger tabs: the KPI row is only filled once the loader
            # has rendered (it ships empty in index.html), so these markers mean
            # "loaded" — honest whether rows exist or the empty state shows.
            ("calendar.png", "#calendar",
             "document.querySelector('#calendar-kpis .kpi')", [], None, 1.0, 0.3),
            ("policies.png", "#policies",
             "document.querySelector('#policy-kpis .kpi')", [], None, 1.0, 0.3),
            ("incidents.png", "#incidents",
             "document.querySelector('#incident-kpis .kpi')", [], None, 1.0, 0.3),
            # Cross-cutting analysis tabs: ready markers are loader-rendered, so
            # they mean "loaded" whether rows exist or an empty state shows
            # (docs/specs/mobile-forms-screenshots.md §4).
            ("compliance.png", "#compliance",
             "!document.querySelector('#compliance-empty').hidden || document.querySelector('#compliance-cards .fw-card')",
             [], None, 2.0, 0.3),
            ("unified.png", "#unified",
             "document.querySelector('#uni-count').textContent.includes('frameworks')", [], None, 1.5, 0.3),
            ("connections.png", "#connections",
             "document.querySelector('#conn-count').textContent.includes('frameworks')", [], None, 2.0, 0.3),
            ("evidence.png", "#evidence",
             "document.querySelector('#ev-target-table tbody tr')", [], None, 1.5, 0.3),
            ("audit.png", "#audit",
             "document.querySelector('#audit-hint').textContent !== ''", [], None, 1.0, 0.3),
            ("tpsa.png", "#tpsa", None, [], None, 2.0, 0.3),
            ("chat.png", "#chat", None, [], None, 2.0, 0.3),
            ("servicenow.png", "#servicenow",
             "document.querySelector('#sn-config-chip') && !document.querySelector('#sn-config-chip').textContent.includes('checking')",
             [], None, 1.0, 0.3),
            ("assessment-detail.png", f"#assessment/{iso_id}",
             "!document.querySelector('#assessment-detail').hidden", [], None, 0.8, 0.3),
            ("soa.png", f"#assessment/{iso_id}",
             "!document.querySelector('#soa-panel').hidden",
             ["(() => { const el = document.querySelector('#soa-panel');"
              "window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 64 }); })()"],
             None, 0.8, 0.5),
            ("risk-candidates.png", "#risk", None,
             [f"(() => {{ const s = document.querySelector('#candidate-assessment'); s.value = '{cand_id}'; document.querySelector('#derive-candidates').click(); }})()",
              "(() => { const el = document.querySelector('#candidate-assessment').closest('.panel');"
              "window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 64 }); })()"],
             "!document.querySelector('#candidate-table').hidden", 1.2, 0.8),
            ("actions.png", "#risk", None,
             ["document.querySelector('#actions-panel').scrollIntoView({block: 'start'})"], None, 1.2, 0.5),
            ("treatment-link.png", "#risk", None,
              ["(() => {"
               "document.querySelector('#risk-title').value = " + json.dumps(TEMP_RISK_TITLE) + ";"
               "document.querySelector('#risk-ih').value = '3';"
               "document.querySelector('#risk-iim').value = '4';"
               "document.querySelector('#risk-treatment').value = 'mitigate';"
               "document.querySelector('#risk-form').requestSubmit();"
               "})()"],
              "!document.querySelector('#mitigate-suggest').hidden", 1.0, 4.5),
        ]

    os.makedirs(args.out, exist_ok=True)
    vw, vh, mob = (390, 844, True) if args.mobile else (1440, 900, False)
    proc, profile, cdp = launch(args.edge, args.port, vw, vh, mob)
    try:
        for name, hash_url, ready_before, steps, ready_after, settle_before, settle_after in shots:
            navigate(cdp, args.base, hash_url)
            time.sleep(settle_before)
            if ready_before:
                cdp.wait_true(ready_before)
            for step in steps:
                cdp.evaluate(step)
            if ready_after:
                cdp.wait_true(ready_after)
            time.sleep(settle_after)
            size = capture(cdp, os.path.join(args.out, name))
            print(f"captured {name} ({size} bytes)")
    finally:
        if not args.blank:  # only populated mode submits the ephemeral risk
            cleanup_temp_risk(args.base)
        shutdown(proc, profile)


if __name__ == "__main__":
    main()