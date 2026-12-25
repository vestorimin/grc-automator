"""ServiceNow Table API client (docs/specs/servicenow-sync.md §3).

stdlib `urllib` only — no new dependencies. Speaks the same protocol against
the built-in mock or a real instance; config decides which. Auth: HTTP basic
or OAuth2 client-credentials (token cached until near expiry, one forced
refresh on 401). Any failure raises `ServiceNowError` carrying status + detail;
unreachable hosts get a hint about the mock.
"""

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request


class ServiceNowError(Exception):
    """Any connector failure: HTTP status (when available) + parsed detail."""

    def __init__(self, message: str, status: int | None = None, detail: str | None = None):
        super().__init__(message)
        self.status = status
        self.detail = detail


class ServiceNowNotConfigured(ServiceNowError):
    """Sync gate failed (disabled or no base_url) — callers answer 409/exit 1."""


SETUP_MESSAGE = (
    "ServiceNow sync is not configured. Enable it with GRC_SN_ENABLED=true plus "
    "GRC_SN_BASE_URL (and GRC_SN_USERNAME/GRC_SN_PASSWORD for basic auth), or set "
    "servicenow.enabled: true and servicenow.base_url in config/settings.yaml, "
    "or run the built-in mock first: python -m src.integrations.servicenow.mock --port 8095"
)


class ServiceNowClient:
    """Minimal Table API client: list / get / create / update records."""

    def __init__(
        self,
        base_url: str,
        auth_mode: str = "basic",
        username: str = "",
        password: str = "",
        token_url: str = "",
        client_id: str = "",
        client_secret: str = "",
        timeout_seconds: int = 10,
    ):
        self.base_url = base_url.rstrip("/")
        self.auth_mode = auth_mode
        self.username = username
        self.password = password
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.timeout_seconds = timeout_seconds
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    @classmethod
    def from_section(cls, section: dict) -> "ServiceNowClient":
        """Build a client from the `servicenow:` config section."""
        return cls(
            base_url=section.get("base_url", "") or "",
            auth_mode=section.get("auth_mode", "basic") or "basic",
            username=section.get("username", "") or "",
            password=section.get("password", "") or "",
            token_url=section.get("token_url", "") or "",
            client_id=section.get("client_id", "") or "",
            client_secret=section.get("client_secret", "") or "",
            timeout_seconds=int(section.get("timeout_seconds", 10) or 10),
        )

    # -- public API ---------------------------------------------------------

    def list_records(self, table: str) -> list[dict]:
        payload = self._request("GET", f"/api/now/table/{table}")
        return payload.get("result", [])

    def get_record(self, table: str, sys_id: str) -> dict | None:
        """One record, or None when it is gone (404). Other failures raise."""
        try:
            payload = self._request("GET", f"/api/now/table/{table}/{sys_id}")
        except ServiceNowError as exc:
            if exc.status == 404:
                return None
            raise
        return payload.get("result")

    def create_record(self, table: str, fields: dict) -> dict:
        payload = self._request("POST", f"/api/now/table/{table}", body=fields)
        return payload.get("result", {})

    def update_record(self, table: str, sys_id: str, fields: dict) -> dict:
        payload = self._request("PATCH", f"/api/now/table/{table}/{sys_id}", body=fields)
        return payload.get("result", {})

    # -- internals ----------------------------------------------------------

    def _auth_header(self) -> str:
        if self.auth_mode == "oauth2":
            return f"Bearer {self._access_token()}"
        token = base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("ascii")
        return f"Basic {token}"

    def _access_token(self, force: bool = False) -> str:
        """OAuth2 client-credentials grant with caching (refresh 60s early)."""
        if not force and self._token and time.monotonic() < self._token_expires_at - 60:
            return self._token
        if not self.token_url:
            raise ServiceNowError("oauth2 auth_mode requires servicenow.token_url to be set")
        form = urllib.parse.urlencode({
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }).encode("utf-8")
        request = urllib.request.Request(
            self.token_url, data=form, method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ServiceNowError(
                f"token request failed (HTTP {exc.code})", status=exc.code, detail=_error_detail(exc)
            ) from exc
        except urllib.error.URLError as exc:
            raise ServiceNowError(f"cannot reach token endpoint {self.token_url} ({exc.reason})") from exc
        self._token = payload.get("access_token", "")
        self._token_expires_at = time.monotonic() + int(payload.get("expires_in", 3600) or 3600)
        if not self._token:
            raise ServiceNowError("token endpoint returned no access_token")
        return self._token

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"

        def once() -> dict:
            request = urllib.request.Request(url, data=data, method=method, headers={**headers, "Authorization": self._auth_header()})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    raw = response.read().decode("utf-8")
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as exc:
                detail = _error_detail(exc)  # read the body exactly once
                raise ServiceNowError(
                    f"HTTP {exc.code} from {method} {path}: {detail}",
                    status=exc.code, detail=detail,
                ) from exc
            except urllib.error.URLError as exc:
                raise ServiceNowError(
                    f"cannot reach ServiceNow at {self.base_url} ({exc.reason}). "
                    "Is the mock running? python -m src.integrations.servicenow.mock --port 8095"
                ) from exc

        try:
            return once()
        except ServiceNowError as exc:
            # One forced token refresh on 401 in oauth mode (server-side revocation).
            if self.auth_mode == "oauth2" and exc.status == 401:
                self._access_token(force=True)
                return once()
            raise


def _error_detail(exc: urllib.error.HTTPError) -> str:
    """Best-effort parse of a ServiceNow-style error body."""
    try:
        raw = exc.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        error = parsed.get("error") if isinstance(parsed, dict) else None
        if isinstance(error, dict):
            return str(error.get("message") or error)
        if error:
            return str(error)
        return raw[:200]
    except Exception:  # unreadable body — status code alone is enough
        return ""


def require_client(settings: dict) -> ServiceNowClient:
    """Gate per spec §4: enabled + non-empty base_url, else NotConfigured."""
    section = settings.get("servicenow") or {}
    if not section.get("enabled") or not (section.get("base_url") or "").strip():
        raise ServiceNowNotConfigured(SETUP_MESSAGE)
    return ServiceNowClient.from_section(section)