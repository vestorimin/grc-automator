"""Mock ServiceNow simulator + Table API client tests (docs/specs/servicenow-sync.md §5, §14).

The mock runs in-process on an ephemeral port; the client speaks the same
protocol against it that it would against a real instance. No network beyond
loopback, no real credentials anywhere.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

import pytest

from src.integrations.servicenow.client import (
    SETUP_MESSAGE,
    ServiceNowClient,
    ServiceNowError,
    ServiceNowNotConfigured,
    require_client,
)
from src.integrations.servicenow.mock import MockServiceNow
from src.utils.config import load_settings


@pytest.fixture()
def sn():
    """Fresh mock server per test (ephemeral port, empty store)."""
    with MockServiceNow() as server:
        yield server


def make_client(base_url: str, **overrides) -> ServiceNowClient:
    defaults = dict(base_url=base_url, auth_mode="basic", username="demo", password="demo")
    defaults.update(overrides)
    return ServiceNowClient(**defaults)


class TestMockCrud:
    def test_create_get_list_roundtrip(self, sn):
        client = make_client(sn.base_url)
        created = client.create_record("sn_risk_risk", {"short_description": "Test risk"})
        assert created["sys_id"]
        assert created["number"] == "RISK0000001"
        assert created["created_on"] == created["updated_on"]

        fetched = client.get_record("sn_risk_risk", created["sys_id"])
        assert fetched["short_description"] == "Test risk"

        listed = client.list_records("sn_risk_risk")
        assert len(listed) == 1
        assert listed[0]["sys_id"] == created["sys_id"]

    def test_patch_updates_fields_and_stamp(self, sn):
        client = make_client(sn.base_url)
        created = client.create_record("task", {"short_description": "Original"})
        updated = client.update_record("task", created["sys_id"], {"status": "in_progress"})
        assert updated["status"] == "in_progress"
        assert updated["short_description"] == "Original"  # partial update keeps other fields
        assert updated["updated_on"] >= created["updated_on"]

    def test_numbering_counters_per_table(self, sn):
        client = make_client(sn.base_url)
        first = client.create_record("sn_risk_risk", {"short_description": "A"})
        second = client.create_record("sn_risk_risk", {"short_description": "B"})
        task = client.create_record("task", {"short_description": "T"})
        assert (first["number"], second["number"]) == ("RISK0000001", "RISK0000002")
        assert task["number"] == "TASK0000001"

    def test_patch_unknown_record_raises_404(self, sn):
        client = make_client(sn.base_url)
        with pytest.raises(ServiceNowError) as excinfo:
            client.update_record("sn_risk_risk", "deadbeef", {"status": "closed"})
        assert excinfo.value.status == 404

    def test_get_record_returns_none_on_404(self, sn):
        client = make_client(sn.base_url)
        assert client.get_record("sn_risk_risk", "deadbeef") is None

    def test_delete_is_not_supported(self, sn):
        client = make_client(sn.base_url)
        created = client.create_record("task", {"short_description": "T"})
        with pytest.raises(ServiceNowError) as excinfo:
            client._request("DELETE", f"/api/now/table/task/{created['sys_id']}")
        assert excinfo.value.status == 405

    def test_unknown_endpoint_is_404(self, sn):
        client = make_client(sn.base_url)
        with pytest.raises(ServiceNowError) as excinfo:
            client._request("GET", "/api/now/unknown")
        assert excinfo.value.status == 404


class TestMockAuth:
    def test_missing_authorization_is_401(self, sn):
        # Raw request without any Authorization header (client always sends one).
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(f"{sn.base_url}/api/now/table/task", timeout=5)
        assert excinfo.value.code == 401
        body = json.loads(excinfo.value.read().decode("utf-8"))
        assert body["error"] == "missing credentials"

    def test_any_authorization_value_is_accepted(self, sn):
        # Demo-only: the mock exercises the auth path, not real credentials (§12).
        client = make_client(sn.base_url, username="anything", password="goes")
        assert client.list_records("task") == []

    def test_oauth_token_grant(self, sn):
        form = urllib.parse.urlencode({"client_id": "demo", "client_secret": "s3cret"}).encode()
        request = urllib.request.Request(
            f"{sn.base_url}/oauth_token", data=form, method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
        assert payload["token_type"] == "Bearer"
        assert payload["expires_in"] == 3600
        assert payload["access_token"]

    def test_oauth_token_requires_both_fields(self, sn):
        form = urllib.parse.urlencode({"client_id": "demo"}).encode()
        request = urllib.request.Request(
            f"{sn.base_url}/oauth_token", data=form, method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(request, timeout=5)
        assert excinfo.value.code == 401


class TestClientAuthModes:
    def test_oauth2_client_credentials_flow(self, sn):
        client = make_client(
            sn.base_url,
            auth_mode="oauth2",
            token_url=f"{sn.base_url}/oauth_token",
            client_id="demo",
            client_secret="s3cret",
        )
        created = client.create_record("task", {"short_description": "OAuth demo"})
        assert created["short_description"] == "OAuth demo"
        # Token is cached: a second call reuses it without refetching.
        assert client.list_records("task")

    def test_oauth2_without_token_url_raises(self):
        client = make_client("http://127.0.0.1:1", auth_mode="oauth2")
        with pytest.raises(ServiceNowError) as excinfo:
            client.list_records("task")
        assert "token_url" in str(excinfo.value)

    def test_unreachable_host_mentions_the_mock(self):
        # Port 1 is never listening (same trick as test_web.py's Basalt probe).
        client = make_client("http://127.0.0.1:1")
        with pytest.raises(ServiceNowError) as excinfo:
            client.list_records("task")
        assert "cannot reach ServiceNow" in str(excinfo.value)
        assert "mock" in str(excinfo.value)

    def test_error_detail_is_parsed(self, sn):
        client = make_client(sn.base_url)
        with pytest.raises(ServiceNowError) as excinfo:
            client.update_record("task", "deadbeef", {"status": "closed"})
        assert excinfo.value.status == 404
        assert "not found" in (excinfo.value.detail or "")


class TestConfigGate:
    def test_committed_config_has_no_secrets_and_is_disabled(self):
        settings = load_settings()
        section = settings["servicenow"]
        assert section["enabled"] is False
        assert section["base_url"] == ""
        assert section["password"] == ""
        assert section["client_secret"] == ""
        assert section["tables"]["risk"] == "sn_risk_risk"
        assert section["tables"]["action"] == "task"

    def test_env_overrides_apply(self, monkeypatch):
        monkeypatch.setenv("GRC_SN_BASE_URL", "http://127.0.0.1:8095")
        monkeypatch.setenv("GRC_SN_PASSWORD", "from-env")
        settings = load_settings()
        assert settings["servicenow"]["base_url"] == "http://127.0.0.1:8095"
        assert settings["servicenow"]["password"] == "from-env"

    def test_env_override_enables_integration(self, monkeypatch):
        # QA FIX-2: GRC_SN_ENABLED turns the gate on without editing YAML;
        # bool overrides coerce from truthy/falsy words, not raw strings.
        monkeypatch.setenv("GRC_SN_ENABLED", "true")
        settings = load_settings()
        assert settings["servicenow"]["enabled"] is True

    def test_env_override_bool_rejects_garbage(self, monkeypatch):
        # A typo'd flag must fail loudly rather than silently disable sync.
        monkeypatch.setenv("GRC_SN_ENABLED", "banana")
        with pytest.raises(ValueError) as excinfo:
            load_settings()
        assert "boolean" in str(excinfo.value)

    def test_env_override_int_still_coerces(self, monkeypatch):
        # Regression guard: the bool branch must not swallow int overrides
        # (bool is a subclass of int, so order matters).
        monkeypatch.setenv("GRC_WEB_PORT", "9999")
        settings = load_settings()
        assert settings["web"]["port"] == 9999

    def test_require_client_refuses_when_disabled(self):
        with pytest.raises(ServiceNowNotConfigured) as excinfo:
            require_client({"servicenow": {"enabled": False, "base_url": ""}})
        assert excinfo.value.detail is None or SETUP_MESSAGE in str(excinfo.value)

    def test_require_client_refuses_without_base_url(self):
        with pytest.raises(ServiceNowNotConfigured):
            require_client({"servicenow": {"enabled": True, "base_url": ""}})

    def test_require_client_builds_when_configured(self):
        client = require_client({
            "servicenow": {"enabled": True, "base_url": "http://127.0.0.1:8095", "auth_mode": "basic"}
        })
        assert client.base_url == "http://127.0.0.1:8095"