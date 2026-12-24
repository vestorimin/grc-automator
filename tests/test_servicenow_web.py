"""ServiceNow web API tests (docs/specs/servicenow-sync.md §10, §14).

Each test gets a throwaway DB and a fresh lazy web-app init (the
test_risk_register fixture pattern), plus an in-process mock ServiceNow on an
ephemeral port. The committed config ships enabled: false, so the unconfigured
paths (status shape, 409 gate, 400 validation) need no patching; configured
paths monkeypatch src.web.app.load_settings. Honesty invariants (§6, §11) are
asserted through the API: dry-run writes no DB rows and touches nothing remote,
conflicts are surfaced (open_conflicts counter) and only resolved by an explicit
operator choice.
"""

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from src.integrations.servicenow.client import SETUP_MESSAGE, ServiceNowClient
from src.integrations.servicenow.mock import MockServiceNow
from src.models.db import (
    CorrectiveAction,
    RiskEntry,
    ServiceNowMapping,
    ServiceNowSyncEvent,
    ServiceNowSyncRun,
    get_session,
    init_db,
)

TABLES = {"risk": "sn_risk_risk", "action": "task"}

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture()
def api(tmp_path):
    """Throwaway DB + lazy web-app init per test; _state cleared so module
    order cannot leak engines (test_risk_register.py pattern)."""
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    db_path = tmp_path / "sn_web_test.db"
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(db_path)
    os.environ["GRC_BASALT_HOST"] = "127.0.0.1"
    os.environ["GRC_BASALT_PORT"] = "1"
    web_app._state.clear()  # force lazy init against THIS test's DB
    try:
        yield TestClient(web_app.app)
    finally:
        web_app._state.clear()  # never leak this engine to later tests
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@pytest.fixture()
def session(api, tmp_path):
    """Direct DB access for seeding local records (same file the API uses)."""
    engine = create_engine(f"sqlite:///{tmp_path / 'sn_web_test.db'}")
    init_db(engine)  # idempotent; tables exist even before the first request
    sess = get_session(engine)
    yield sess
    sess.close()


@pytest.fixture()
def sn():
    """Fresh mock server per test (ephemeral port, empty store)."""
    with MockServiceNow() as server:
        yield server


def _settings(base_url):
    return {
        "servicenow": {
            "enabled": True, "base_url": base_url, "auth_mode": "basic",
            "username": "demo", "password": "demo", "timeout_seconds": 10,
            "tables": {"risk": "sn_risk_risk", "action": "task"},
        },
    }


def _point_at_mock(monkeypatch, sn):
    """Enable sync against the mock via the module-level load_settings hook."""
    monkeypatch.setattr("src.web.app.load_settings", lambda: _settings(sn.base_url))


def make_risk(session, **overrides):
    fields = {
        "title": "Backup tape left offsite unencrypted",
        "description": None,
        "inherent_likelihood": 4,
        "inherent_impact": 5,
        "residual_likelihood": None,
        "residual_impact": None,
        "owner": None,
        "status": "open",
        "treatment": None,
    }
    fields.update(overrides)
    row = RiskEntry(**fields)
    session.add(row)
    session.commit()
    return row


def make_action(session, risk_id, **overrides):
    fields = {
        "risk_id": risk_id,
        "title": "Encrypt offsite tapes",
        "description": None,
        "owner": None,
        "due_date": None,
        "status": "open",
    }
    fields.update(overrides)
    row = CorrectiveAction(**fields)
    session.add(row)
    session.commit()
    return row


def mock_client(sn):
    return ServiceNowClient(base_url=sn.base_url, auth_mode="basic",
                            username="demo", password="demo")


# -- status endpoint (§10) -----------------------------------------------------


def test_status_unconfigured(api):
    # Committed config ships enabled: false — status reports that plainly and
    # never exposes credentials (§4, §12).
    resp = api.get("/api/servicenow/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is False
    assert body["configured"] is False
    assert body["base_url"] == ""
    assert body["auth_mode"] == "basic"
    assert body["mappings"] == {"risk": 0, "action": 0}
    assert body["last_run"] is None
    assert body["open_conflicts"] == 0


# -- sync endpoint gates (§10) -------------------------------------------------


def test_sync_refuses_when_unconfigured(api):
    resp = api.post("/api/servicenow/sync", json={})
    assert resp.status_code == 409
    assert SETUP_MESSAGE in resp.json()["detail"]


def test_sync_rejects_bad_direction_and_on_conflict(api):
    # Validation precedes the configured gate, so bad values yield 400 even
    # against the shipped (disabled) config — never a silent fallback.
    resp = api.post("/api/servicenow/sync", json={"direction": "sideways"})
    assert resp.status_code == 400
    assert "direction" in resp.json()["detail"]

    resp = api.post("/api/servicenow/sync", json={"on_conflict": "flip-coin"})
    assert resp.status_code == 400
    assert "on_conflict" in resp.json()["detail"]


# -- push through the API (§8.1, §10) ------------------------------------------


def test_push_via_api_creates_remote_and_maps(api, session, sn, monkeypatch):
    _point_at_mock(monkeypatch, sn)
    risk = make_risk(session)

    resp = api.post("/api/servicenow/sync", json={"direction": "push"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["run_id"] is not None
    assert body["summary"]["created"] == 1

    # The remote record really exists, with honesty on the wire (§6.1).
    record = mock_client(sn).list_records(TABLES["risk"])[0]
    assert record["short_description"] == risk.title
    assert record["owner"] == ""          # null stays empty, never fabricated
    assert record["treatment"] == ""      # undecided stays undecided

    # Status reflects the mapping and the persisted run.
    status = api.get("/api/servicenow/status").json()
    assert status["enabled"] is True
    assert status["configured"] is True
    assert status["base_url"] == sn.base_url
    assert status["mappings"]["risk"] == 1
    assert status["last_run"]["status"] == "ok"
    assert status["last_run"]["direction"] == "push"
    assert status["last_run"]["summary"]["created"] == 1
    assert status["open_conflicts"] == 0


def test_dry_run_writes_no_db_rows_and_nothing_remote(api, session, sn, monkeypatch):
    # §8.4/§14: dry-run is plan-only — no run rows, no events, no mappings,
    # no remote writes; the response still carries the planned event vocabulary.
    _point_at_mock(monkeypatch, sn)
    make_risk(session)

    resp = api.post("/api/servicenow/sync",
                    json={"direction": "push", "dry_run": True})
    assert resp.status_code == 200
    body = resp.json()
    assert body["run_id"] is None
    assert body["dry_run"] is True
    assert body["status"] == "ok"
    assert body["summary"]["created"] == 1
    created_events = [e for e in body["events"] if e["action"] == "created"]
    assert created_events and "would create" in created_events[0]["detail"]

    assert session.query(ServiceNowSyncRun).count() == 0
    assert session.query(ServiceNowSyncEvent).count() == 0
    assert session.query(ServiceNowMapping).count() == 0
    assert mock_client(sn).list_records(TABLES["risk"]) == []
    assert api.get("/api/servicenow/status").json()["last_run"] is None


# -- events endpoint (§10) ------------------------------------------------------


def test_events_endpoint_returns_recent_log(api, session, sn, monkeypatch):
    _point_at_mock(monkeypatch, sn)
    risk = make_risk(session)
    run = api.post("/api/servicenow/sync", json={"direction": "push"}).json()

    resp = api.get("/api/servicenow/events", params={"limit": 5})
    assert resp.status_code == 200
    body = resp.json()
    assert body["limit"] == 5
    assert len(body["events"]) == 1
    event = body["events"][0]
    assert event["run_id"] == run["run_id"]
    assert event["entity_type"] == "risk"
    assert event["local_id"] == risk.id
    assert event["action"] == "created"
    assert event["sys_id"]  # present for created events
    assert event["run_started_at"]

    # Limit is clamped to 1..100.
    assert api.get("/api/servicenow/events", params={"limit": 0}).json()["limit"] == 1
    assert api.get("/api/servicenow/events", params={"limit": 500}).json()["limit"] == 100


# -- conflicts through the API (§8.3, §10) --------------------------------------


def test_conflict_surfaced_then_resolved_by_operator_choice(api, session, sn, monkeypatch):
    _point_at_mock(monkeypatch, sn)
    risk = make_risk(session)
    api.post("/api/servicenow/sync", json={"direction": "push"})
    mapping = session.query(ServiceNowMapping).one()

    # Diverge both sides after the baseline was recorded.
    risk.title = "local edit"
    session.commit()
    mock_client(sn).update_record(TABLES["risk"], mapping.sys_id,
                                  {"short_description": "remote edit"})

    resp = api.post("/api/servicenow/sync", json={"direction": "push"})
    body = resp.json()
    assert body["summary"]["conflicts"] == 1
    conflict = next(e for e in body["events"] if e["action"] == "conflict")
    assert "--on-conflict" in conflict["detail"]

    # Surfaced, not auto-resolved: neither side was touched.
    session.refresh(risk)
    assert risk.title == "local edit"
    assert mock_client(sn).get_record(TABLES["risk"], mapping.sys_id)["short_description"] == "remote edit"

    status = api.get("/api/servicenow/status").json()
    assert status["open_conflicts"] == 1

    # Resolution only via an explicit operator choice.
    resp = api.post("/api/servicenow/sync",
                    json={"direction": "push", "on_conflict": "keep-local"})
    body = resp.json()
    assert body["summary"]["resolved_local"] == 1
    assert any(e["action"] == "resolved_local" for e in body["events"])

    session.refresh(risk)
    assert risk.title == "local edit"  # local values won, pushed to remote
    assert mock_client(sn).get_record(TABLES["risk"], mapping.sys_id)["short_description"] == "local edit"

    status = api.get("/api/servicenow/status").json()
    assert status["open_conflicts"] == 0


def test_pull_imports_unmapped_remote_records(api, session, sn, monkeypatch):
    # A record created directly on the remote side is imported as a new local
    # risk on pull; honesty invariants survive the import (§6.2).
    _point_at_mock(monkeypatch, sn)
    client = mock_client(sn)
    client.create_record(TABLES["risk"], {
        "short_description": "Remote-only finding",
        "owner": "",                 # stays None locally — never fabricated
        "treatment": "",             # undecided stays undecided
        "inherent_likelihood": 3,
        "inherent_impact": 4,
    })

    resp = api.post("/api/servicenow/sync", json={"direction": "pull"})
    body = resp.json()
    assert body["summary"]["imported"] == 1

    risk = session.query(RiskEntry).one()
    assert risk.title == "Remote-only finding"
    assert risk.owner is None
    assert risk.treatment is None
    assert risk.inherent_likelihood == 3
    assert risk.inherent_impact == 4

    status = api.get("/api/servicenow/status").json()
    assert status["mappings"]["risk"] == 1
    assert status["last_run"]["direction"] == "pull"