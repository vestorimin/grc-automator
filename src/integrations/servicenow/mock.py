"""Mock ServiceNow Table API simulator (docs/specs/servicenow-sync.md §5).

In-memory stub of `/api/now/table/*` so the sync demo runs fully offline: no
credentials, no cloud, data stays on the LAN. The connector speaks the same
protocol against this mock or a real instance — config decides which.

Demo-only honesty notes (spec §12):
- Any Authorization header value is accepted; the mock exercises the auth
  path, it does not validate real credentials.
- Unknown field names are accepted on PATCH (schema-flexible), mirroring how
  a real instance tolerates extra columns; this mock has no schema validation.
- DELETE is intentionally not implemented: sync never deletes remotely (§8.4).

Run standalone for the live demo:
    python -m src.integrations.servicenow.mock --port 8095
"""

import argparse
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

_TABLE_RE = re.compile(r"^/api/now/table/([^/]+)(?:/([^/]+))?$")


def _now_stamp() -> str:
    """ServiceNow-style timestamp: 'YYYY-MM-DD HH:MM:SS' in GMT."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _number_prefix(table: str) -> str:
    """Derive the `number` prefix from the table name (sn_risk_risk -> RISK)."""
    return table.rsplit("_", 1)[-1].upper()


class TableStore:
    """In-memory `{table: {sys_id: record}}` with per-table number counters."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.tables: dict[str, dict[str, dict]] = {}
        self._counters: dict[str, int] = {}

    def create(self, table: str, fields: dict) -> dict:
        with self._lock:
            records = self.tables.setdefault(table, {})
            self._counters[table] = self._counters.get(table, 0) + 1
            sys_id = uuid.uuid4().hex
            record = dict(fields)
            record["sys_id"] = sys_id
            record["number"] = f"{_number_prefix(table)}{self._counters[table]:07d}"
            stamp = _now_stamp()
            record.setdefault("created_on", stamp)
            record["updated_on"] = stamp
            records[sys_id] = record
            return dict(record)

    def get(self, table: str, sys_id: str) -> dict | None:
        with self._lock:
            record = self.tables.get(table, {}).get(sys_id)
            return dict(record) if record is not None else None

    def list(self, table: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.tables.get(table, {}).values()]

    def update(self, table: str, sys_id: str, fields: dict) -> dict | None:
        with self._lock:
            record = self.tables.get(table, {}).get(sys_id)
            if record is None:
                return None
            record.update(fields)  # partial update; unknown fields accepted (§5)
            record["updated_on"] = _now_stamp()
            return dict(record)

    def reset(self) -> None:
        with self._lock:
            self.tables.clear()
            self._counters.clear()


class MockServiceNowHandler(BaseHTTPRequestHandler):
    """Routes the endpoints the connector uses; everything else is 404."""

    server_version = "MockServiceNow/0.13"

    @property
    def store(self) -> TableStore:
        return self.server.store

    def log_message(self, fmt, *args):  # keep demo/test output clean
        pass

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict | None:
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def _authorized(self) -> bool:
        # Any Authorization value is accepted — demo only (spec §12).
        return bool(self.headers.get("Authorization"))

    def do_GET(self) -> None:
        match = _TABLE_RE.match(urlparse(self.path).path)
        if not match:
            self._send_json(404, {"error": "unknown endpoint"})
            return
        if not self._authorized():
            self._send_json(401, {"error": "missing credentials"})
            return
        table, sys_id = match.group(1), match.group(2)
        if sys_id:
            record = self.store.get(table, sys_id)
            if record is None:
                self._send_json(404, {"error": f"record {sys_id} not found in {table}"})
            else:
                self._send_json(200, {"result": record})
        else:
            self._send_json(200, {"result": self.store.list(table)})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/oauth_token":
            self._handle_oauth_token()
            return
        match = _TABLE_RE.match(path)
        if not match or match.group(2):
            self._send_json(404, {"error": "unknown endpoint"})
            return
        if not self._authorized():
            self._send_json(401, {"error": "missing credentials"})
            return
        fields = self._read_json_body()
        if fields is None:
            self._send_json(400, {"error": "invalid JSON body"})
            return
        self._send_json(201, {"result": self.store.create(match.group(1), fields)})

    def do_PATCH(self) -> None:
        match = _TABLE_RE.match(urlparse(self.path).path)
        if not match or not match.group(2):
            self._send_json(404, {"error": "unknown endpoint"})
            return
        if not self._authorized():
            self._send_json(401, {"error": "missing credentials"})
            return
        fields = self._read_json_body()
        if fields is None:
            self._send_json(400, {"error": "invalid JSON body"})
            return
        record = self.store.update(match.group(1), match.group(2), fields)
        if record is None:
            self._send_json(404, {"error": f"record {match.group(2)} not found in {match.group(1)}"})
        else:
            self._send_json(200, {"result": record})

    def do_DELETE(self) -> None:
        # Intentionally unimplemented (spec §8.4): sync never deletes remotely.
        self._send_json(405, {"error": "delete is not supported by this mock"})

    def _handle_oauth_token(self) -> None:
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        form = parse_qs(raw)
        client_id = (form.get("client_id") or [""])[0]
        client_secret = (form.get("client_secret") or [""])[0]
        if not client_id or not client_secret:
            self._send_json(401, {"error": "client_id and client_secret are required"})
            return
        self._send_json(200, {
            "access_token": uuid.uuid4().hex,
            "token_type": "Bearer",
            "expires_in": 3600,
        })


class MockServiceNow(ThreadingHTTPServer):
    """The mock server object. `start()`/`stop()` (or a `with` block) run it on
    a background thread; port 0 picks an ephemeral port for tests."""

    daemon_threads = True

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        super().__init__((host, port), MockServiceNowHandler)
        self.store = TableStore()
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        host, port = self.server_address[0], self.server_address[1]
        return f"http://{host}:{port}"

    def start(self) -> "MockServiceNow":
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self.shutdown()
        self.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def __enter__(self) -> "MockServiceNow":
        return self.start()

    def __exit__(self, *exc_info) -> None:
        self.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mock ServiceNow Table API simulator (demo only — accepts any credentials)"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8095)
    args = parser.parse_args(argv)

    server = MockServiceNow(args.host, args.port)
    print(f"Mock ServiceNow Table API listening on {server.base_url}")
    print("Endpoints: GET/POST /api/now/table/<table>, GET/PATCH /api/now/table/<table>/<sys_id>, POST /oauth_token")
    print("Any Authorization header is accepted — demo only, no real credentials.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())