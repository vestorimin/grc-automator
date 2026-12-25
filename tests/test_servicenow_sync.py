"""Sync engine + CLI tests (docs/specs/servicenow-sync.md §8, §9, §14).

The mock runs in-process on an ephemeral port; the DB is throwaway via
GRC_DB_PATH (test_web.py fixture pattern). No network beyond loopback, no
real credentials anywhere. Honesty invariants (§6, §11) are asserted on both
sync directions: nulls stay null, undecided stays undecided, statuses pass
through literally, conflicts are logged and never auto-resolved.
"""

import json

import pytest
from click.testing import CliRunner
from sqlalchemy import create_engine

from src.cli import cli
from src.integrations.servicenow.client import SETUP_MESSAGE, ServiceNowClient
from src.integrations.servicenow.mock import MockServiceNow
from src.integrations.servicenow.sync import run_sync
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


@pytest.fixture()
def sn():
    """Fresh mock server per test (ephemeral port, empty store)."""
    with MockServiceNow() as server:
        yield server


@pytest.fixture()
def client(sn):
    return ServiceNowClient(base_url=sn.base_url, auth_mode="basic",
                            username="demo", password="demo")


@pytest.fixture()
def session(tmp_path, monkeypatch):
    """Throwaway DB; GRC_DB_PATH set so the CLI's init_db() lands here too."""
    db_path = tmp_path / "sync_test.db"
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    engine = init_db(create_engine(f"sqlite:///{db_path}"))
    sess = get_session(engine)
    yield sess
    sess.close()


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


def only_mapping(session):
    return session.query(ServiceNowMapping).one()


def sn_list(client, table):
    return client.list_records(table)


# -- push pass (§8.1) ---------------------------------------------------------


def test_push_creates_remote_record_and_mapping(session, client):
    risk = make_risk(session)
    result = run_sync(client, session, TABLES, direction="push")

    assert result["status"] == "ok"
    assert result["summary"]["created"] == 1
    mapping = only_mapping(session)
    assert mapping.entity_type == "risk"
    assert mapping.local_id == risk.id

    record = client.get_record(TABLES["risk"], mapping.sys_id)
    assert record["short_description"] == risk.title
    # Honesty on the wire (§6.1): nulls stay empty, undecided stays empty.
    assert record["owner"] == ""
    assert record["treatment"] == ""
    assert record["residual_likelihood"] is None  # never zero-filled

    # One run row + one event persisted (dry-run would write neither).
    run_row = session.query(ServiceNowSyncRun).one()
    assert run_row.status == "ok"
    assert run_row.direction == "push"
    assert session.query(ServiceNowSyncEvent).count() == 1


def test_second_push_is_idempotent(session, client):
    make_risk(session)
    run_sync(client, session, TABLES, direction="push")
    result = run_sync(client, session, TABLES, direction="push")

    assert result["summary"]["unchanged"] == 1
    assert result["summary"]["created"] == 0
    assert len(sn_list(client, TABLES["risk"])) == 1  # no duplicate record


def test_local_edit_then_push_updates_remote(session, client):
    risk = make_risk(session)
    run_sync(client, session, TABLES, direction="push")
    mapping = only_mapping(session)

    risk.title = "Edited title"
    risk.owner = "Khesvin"
    session.commit()

    result = run_sync(client, session, TABLES, direction="push")
    assert result["summary"]["updated"] == 1

    record = client.get_record(TABLES["risk"], mapping.sys_id)
    assert record["short_description"] == "Edited title"
    assert record["owner"] == "Khesvin"


def test_action_without_parent_mapping_is_skipped(session, client):
    action = make_action(session, risk_id=999)  # parent never mapped
    result = run_sync(client, session, TABLES, direction="push")

    assert result["summary"]["skipped"] == 1
    event = result["events"][0]
    assert event["action"] == "skipped"
    assert "parentless" in event["detail"]
    assert client.list_records(TABLES["action"]) == []  # never sent parentless


def test_action_pushed_after_parent_risk(session, client):
    risk = make_risk(session)
    action = make_action(session, risk_id=risk.id, owner="Khesvin")
    result = run_sync(client, session, TABLES, direction="both")

    assert result["summary"]["created"] == 2  # risk then action (order matters)
    task = client.list_records(TABLES["action"])[0]
    risk_mapping = session.query(ServiceNowMapping).filter(
        ServiceNowMapping.entity_type == "risk").one()
    assert task["parent_risk"] == risk_mapping.sys_id
    assert task["assigned_to"] == "Khesvin"
    assert task["due_date"] == ""  # no due date invented


# -- conflicts (§8.3) ---------------------------------------------------------


def _diverge_both_sides(session, client):
    """Push a risk, then change it locally AND remotely past the baseline."""
    risk = make_risk(session)
    run_sync(client, session, TABLES, direction="push")
    mapping = only_mapping(session)
    risk.title = "local edit"
    session.commit()
    client.update_record(TABLES["risk"], mapping.sys_id,
                         {"short_description": "remote edit"})
    return risk, mapping


def test_conflict_logged_neither_side_overwritten(session, client):
    risk, mapping = _diverge_both_sides(session, client)
    result = run_sync(client, session, TABLES, direction="push")

    assert result["summary"]["conflicts"] == 1
    conflict_events = [e for e in result["events"] if e["action"] == "conflict"]
    assert conflict_events
    assert "--on-conflict" in conflict_events[0]["detail"]

    # Neither side was touched — the conflict is surfaced, not resolved.
    session.refresh(risk)
    assert risk.title == "local edit"
    assert client.get_record(TABLES["risk"], mapping.sys_id)["short_description"] == "remote edit"

    # Baseline unchanged -> the next run re-reports the same conflict stably.
    result2 = run_sync(client, session, TABLES, direction="push")
    assert result2["summary"]["conflicts"] == 1


def test_conflict_resolution_keep_local(session, client):
    risk, mapping = _diverge_both_sides(session, client)
    result = run_sync(client, session, TABLES, direction="push", on_conflict="keep-local")

    assert result["summary"]["resolved_local"] == 1
    assert client.get_record(TABLES["risk"], mapping.sys_id)["short_description"] == "local edit"
    session.refresh(risk)
    assert risk.title == "local edit"

    # Baseline now equals the local hash -> next push is a no-op.
    result2 = run_sync(client, session, TABLES, direction="push")
    assert result2["summary"]["unchanged"] == 1


def test_conflict_resolution_keep_remote(session, client):
    risk, mapping = _diverge_both_sides(session, client)
    result = run_sync(client, session, TABLES, direction="push", on_conflict="keep-remote")

    assert result["summary"]["resolved_remote"] == 1
    session.refresh(risk)
    assert risk.title == "remote edit"  # remote values applied locally
    assert client.get_record(TABLES["risk"], mapping.sys_id)["short_description"] == "remote edit"


# -- pull pass (§8.2) ---------------------------------------------------------


def test_pull_imports_unmapped_record(session, client):
    client.create_record(TABLES["risk"], {
        "short_description": "Imported from ServiceNow",
        "description": "", "owner": "", "status": "treating",
        "inherent_likelihood": 3, "inherent_impact": 4,
        "residual_likelihood": "", "residual_impact": "",
        "treatment": "", "treatment_rationale": "", "control_id": "",
    })
    result = run_sync(client, session, TABLES, direction="pull")

    assert result["summary"]["imported"] == 1
    risk = session.query(RiskEntry).one()
    assert risk.title == "Imported from ServiceNow"
    assert risk.status == "treating"          # literal pass-through
    assert risk.treatment is None             # "" -> None = undecided, literal
    assert risk.owner is None                 # never fabricated
    assert risk.residual_likelihood is None   # never zero-filled

    mapping = only_mapping(session)
    assert mapping.entity_type == "risk"


def test_pull_orphan_action_skipped_with_reason(session, client):
    client.create_record(TABLES["action"], {
        "short_description": "Orphan task",
        "description": "", "assigned_to": "", "due_date": "",
        "status": "open", "parent_risk": "deadbeef" * 4,  # unmapped parent
    })
    result = run_sync(client, session, TABLES, direction="pull")

    assert result["summary"]["skipped"] == 1
    event = result["events"][0]
    assert event["action"] == "skipped"
    assert "orphan" in event["detail"].lower()
    assert session.query(CorrectiveAction).count() == 0


def test_orphan_action_reimported_once_parent_mapped(session, client):
    """The orphan skip is re-evaluated next run (§6.2): map the parent, pull again."""
    client.create_record(TABLES["action"], {
        "short_description": "Orphan task",
        "description": "", "assigned_to": "", "due_date": "",
        "status": "open", "parent_risk": "deadbeef" * 4,
    })
    run_sync(client, session, TABLES, direction="pull")  # skipped

    risk = make_risk(session)
    mapping = ServiceNowMapping(entity_type="risk", local_id=risk.id,
                                sys_id="deadbeef" * 4, last_synced_hash="x" * 64)
    session.add(mapping)
    session.commit()

    result = run_sync(client, session, TABLES, direction="pull")
    assert result["summary"]["imported"] == 1
    action = session.query(CorrectiveAction).one()
    assert action.risk_id == risk.id


def test_pull_applies_remote_when_local_unchanged(session, client):
    risk = make_risk(session)
    run_sync(client, session, TABLES, direction="both")
    mapping = only_mapping(session)

    client.update_record(TABLES["risk"], mapping.sys_id, {"status": "closed"})
    result = run_sync(client, session, TABLES, direction="pull")

    assert result["summary"]["updated"] == 1
    session.refresh(risk)
    assert risk.status == "closed"


# -- delete semantics (§8.4) ---------------------------------------------------


def test_delete_then_pull_reimports(session, client):
    risk = make_risk(session)
    title = risk.title
    run_sync(client, session, TABLES, direction="push")
    sys_id = only_mapping(session).sys_id

    session.delete(risk)
    session.commit()

    # Push sweep drops the mapping; the remote record stays orphaned.
    result = run_sync(client, session, TABLES, direction="push")
    assert result["summary"]["skipped"] == 1
    assert "orphaned" in result["events"][0]["detail"]
    assert session.query(ServiceNowMapping).count() == 0
    assert len(client.list_records(TABLES["risk"])) == 1  # no delete propagation

    # Pull re-imports it as a fresh local record pointing at the same sys_id.
    result = run_sync(client, session, TABLES, direction="pull")
    assert result["summary"]["imported"] == 1
    new_risk = session.query(RiskEntry).one()
    assert new_risk.title == title
    assert only_mapping(session).sys_id == sys_id


# -- dry run (§8.4) ------------------------------------------------------------


def test_dry_run_writes_nothing(session, client):
    make_risk(session)
    result = run_sync(client, session, TABLES, direction="both", dry_run=True)

    assert result["dry_run"] is True
    assert result["run_id"] is None
    assert result["summary"]["created"] == 1
    # No DB rows at all: no run, no events, no mappings.
    assert session.query(ServiceNowSyncRun).count() == 0
    assert session.query(ServiceNowSyncEvent).count() == 0
    assert session.query(ServiceNowMapping).count() == 0
    # And no remote writes either.
    assert client.list_records(TABLES["risk"]) == []


def test_dry_run_conflict_resolution_not_applied(session, client):
    risk, mapping = _diverge_both_sides(session, client)
    result = run_sync(client, session, TABLES, direction="push",
                      on_conflict="keep-local", dry_run=True)

    assert result["summary"]["conflicts"] == 1
    assert result["summary"]["resolved_local"] == 0
    # Neither side changed.
    session.refresh(risk)
    assert risk.title == "local edit"
    assert client.get_record(TABLES["risk"], mapping.sys_id)["short_description"] == "remote edit"


# -- hard failure (§8.4) -------------------------------------------------------


def test_unreachable_instance_aborts_run_with_error_status(session, sn):
    dead = ServiceNowClient(base_url="http://127.0.0.1:1", auth_mode="basic")
    make_risk(session)
    result = run_sync(dead, session, TABLES, direction="push")

    assert result["status"] == "error"
    assert "error" in result["summary"]
    run_row = session.query(ServiceNowSyncRun).one()
    assert run_row.status == "error"


# -- CLI (§9) ------------------------------------------------------------------


def _cli_settings(base_url):
    return {
        "servicenow": {
            "enabled": True, "base_url": base_url, "auth_mode": "basic",
            "username": "demo", "password": "demo", "timeout_seconds": 10,
            "tables": {"risk": "sn_risk_risk", "action": "task"},
        },
    }


def test_cli_refuses_when_unconfigured(session):
    # Committed config ships enabled: false — the CLI must refuse with setup
    # guidance, never a silent no-op (§4).
    result = CliRunner().invoke(cli, ["sync-servicenow"])
    assert result.exit_code == 1
    assert SETUP_MESSAGE in result.output


def test_cli_env_only_setup_works(session, sn, monkeypatch):
    """QA FIX-2 regression: GRC_SN_* env vars alone — no YAML edit and no
    patched load_settings — must be enough to sync. Mirrors the README recipe
    exactly (enabled via GRC_SN_ENABLED, endpoint + credentials via env)."""
    make_risk(session)
    monkeypatch.setenv("GRC_SN_ENABLED", "true")
    monkeypatch.setenv("GRC_SN_BASE_URL", sn.base_url)
    monkeypatch.setenv("GRC_SN_USERNAME", "demo")
    monkeypatch.setenv("GRC_SN_PASSWORD", "demo")
    result = CliRunner().invoke(cli, ["sync-servicenow"])

    assert result.exit_code == 0, result.output
    assert "created=1" in result.output


def test_cli_dry_run_json_shape(session, sn, monkeypatch):
    make_risk(session)
    monkeypatch.setattr("src.cli.load_settings", lambda: _cli_settings(sn.base_url))
    result = CliRunner().invoke(cli, ["sync-servicenow", "--dry-run", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["dry_run"] is True
    assert payload["run_id"] is None
    assert payload["status"] == "ok"
    assert set(payload["summary"]) >= {"created", "unchanged", "conflicts"}
    assert isinstance(payload["events"], list)


def test_cli_real_run_reports_events(session, sn, monkeypatch):
    make_risk(session)
    monkeypatch.setattr("src.cli.load_settings", lambda: _cli_settings(sn.base_url))
    result = CliRunner().invoke(cli, ["sync-servicenow"])

    assert result.exit_code == 0, result.output
    assert "created=1" in result.output
    assert "Events (1)" in result.output


def test_cli_exits_1_on_hard_failure(session, monkeypatch):
    make_risk(session)
    monkeypatch.setattr("src.cli.load_settings",
                        lambda: _cli_settings("http://127.0.0.1:1"))
    result = CliRunner().invoke(cli, ["sync-servicenow"])

    assert result.exit_code == 1
    assert "sync failed" in result.output