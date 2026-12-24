"""Audit trail tests (v0.17.0) — spec docs/specs/audit-trail.md §8.

Every mutating CRUD endpoint writes audit entries in the same session and
transaction as the change it describes; guard failures (400/404/409/422)
write nothing; bulk endpoints log only rows that actually changed. Detail
strings asserted here match src/web/app.py exactly. No actor attribution is
ever recorded (the app has no auth).
"""

import os
import sqlite3
import tempfile
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# Isolated fixture (same pattern as test_risk_register.py): fresh temp DB,
# _state cleared so module order cannot leak engines or cached catalogs.
# ---------------------------------------------------------------------------

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture(scope="module")
def audit_stack():
    """(TestClient, db_path) against an isolated temp database."""
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_audit_api_")
    db_path = str(Path(tmp_dir) / "audit_test.db")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = db_path
    os.environ["GRC_BASALT_HOST"] = "127.0.0.1"
    os.environ["GRC_BASALT_PORT"] = "1"
    web_app._state.clear()  # force lazy init against THIS module's DB
    try:
        yield TestClient(web_app.app), db_path
    finally:
        web_app._state.clear()  # never leak this engine to later modules
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@pytest.fixture()
def api(audit_stack):
    return audit_stack[0]


@pytest.fixture()
def db_path(audit_stack):
    return audit_stack[1]


def _entries(client):
    """Audit entries via the API, newest first (capped by the 100 clamp)."""
    return client.get("/api/audit", params={"limit": 100}).json()["entries"]


def _count(db_path):
    """Exact audit row count straight from SQLite (immune to the API clamp)."""
    con = sqlite3.connect(db_path)
    try:
        return con.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    finally:
        con.close()


def _latest(client):
    entries = _entries(client)
    assert entries, "expected at least one audit entry"
    return entries[0]  # newest first


# ---------------------------------------------------------------------------
# 1. Table + empty envelope (must run FIRST in this module: fresh DB)
# ---------------------------------------------------------------------------

def test_audit_table_exists_and_empty_envelope(api, db_path):
    body = api.get("/api/audit").json()
    assert body == {"limit": 20, "entries": []}

    con = sqlite3.connect(db_path)
    try:
        tables = {row[0] for row in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        con.close()
    assert "audit_log" in tables  # create_all made it on the first request


# ---------------------------------------------------------------------------
# 2. Assessments: create / dup-409 / PATCH diff / delete guard / delete
# ---------------------------------------------------------------------------

def test_assessment_create_logs_entry(api, db_path):
    before = _count(db_path)
    resp = api.post("/api/assessments",
                    json={"name": "Audit baseline", "framework": "iso27001"})
    assert resp.status_code == 201
    aid = resp.json()["id"]

    entry = _latest(api)
    assert set(entry) == {"id", "created_at", "action", "entity_type",
                          "entity_id", "detail"}
    assert entry["action"] == "created"
    assert entry["entity_type"] == "assessment"
    assert entry["entity_id"] == aid
    assert entry["detail"] == "created assessment 'Audit baseline' (iso27001)"
    # Seconds-precision ISO timestamp, no fabricated actor fields anywhere.
    assert len(entry["created_at"]) == 19 and entry["created_at"][10] == "T"
    assert _count(db_path) == before + 1


def test_duplicate_assessment_409_logs_nothing(api, db_path):
    before = _count(db_path)
    resp = api.post("/api/assessments",
                    json={"name": "Audit baseline", "framework": "iso27001"})
    assert resp.status_code == 409
    assert _count(db_path) == before  # guard failure writes nothing


def test_assessment_patch_diff(api, db_path):
    aid = api.post("/api/assessments",
                   json={"name": "Patch subject", "framework": "iso27001"}
                   ).json()["id"]

    # No-op PATCH (identical values) logs nothing — updated_at bookkeeping
    # alone is not a change (spec §6 rule 6).
    before = _count(db_path)
    resp = api.patch(f"/api/assessments/{aid}",
                     json={"name": "Patch subject", "notes": None})
    assert resp.status_code == 200
    assert _count(db_path) == before

    # Real change logs one 'updated' entry with the rendered diff fragments.
    resp = api.patch(f"/api/assessments/{aid}",
                     json={"name": "Patch subject v2", "notes": "renamed"})
    assert resp.status_code == 200
    entry = _latest(api)
    assert entry["action"] == "updated"
    assert entry["entity_type"] == "assessment"
    assert entry["entity_id"] == aid
    assert entry["detail"] == (
        "name: 'Patch subject' → 'Patch subject v2'; notes: unset → 'renamed'"
    )


def test_assessment_delete_guard_and_delete(api, db_path):
    aid = api.post("/api/assessments",
                   json={"name": "Guarded assessment", "framework": "iso27001"}
                   ).json()["id"]
    risk_id = api.post("/api/risks", json={
        "title": "Linked risk for guard test",
        "inherent_likelihood": 3, "inherent_impact": 3,
        "assessment_id": aid, "control_id": "A.5.1",
    }).json()["id"]

    # Linked risk blocks deletion; the blocked attempt writes nothing.
    before = _count(db_path)
    resp = api.delete(f"/api/assessments/{aid}")
    assert resp.status_code == 409
    assert "linked to this assessment" in resp.json()["detail"]
    assert _count(db_path) == before

    # Unlink, then delete: entry captured before the row was gone.
    api.patch(f"/api/risks/{risk_id}", json={
        "title": "Linked risk for guard test",
        "inherent_likelihood": 3, "inherent_impact": 3,
    })
    assert api.delete(f"/api/assessments/{aid}").status_code == 204
    entry = _latest(api)
    assert entry["action"] == "deleted"
    assert entry["entity_type"] == "assessment"
    assert entry["entity_id"] == aid  # deleted row's id kept as reference
    assert entry["detail"] == "deleted assessment 'Guarded assessment' (iso27001)"


# ---------------------------------------------------------------------------
# 3. Control states: bulk diff (only actual changes), delete, unknown-404
# ---------------------------------------------------------------------------

def test_states_bulk_diff_logs_only_changes(api, db_path):
    aid = api.post("/api/assessments",
                   json={"name": "States diff subject", "framework": "iso27001"}
                   ).json()["id"]

    # New declarations -> one 'created' entry each.
    before = _count(db_path)
    resp = api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.1", "status": "implemented", "evidence": "policy doc"},
        {"control_id": "A.6.1", "status": "planned", "evidence": None},
    ])
    assert resp.status_code == 200
    assert _count(db_path) == before + 2
    newest = _entries(api)[:2]  # A.6.1 logged after A.5.1 -> newest first
    assert newest[0]["detail"] == "declared A.6.1 as planned"
    assert newest[1]["detail"] == "declared A.5.1 as implemented"
    assert all(e["action"] == "created" and e["entity_type"] == "control_state"
               for e in newest)

    # Unchanged re-save ("Save all edits" with no edits) logs NOTHING.
    before = _count(db_path)
    resp = api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.1", "status": "implemented", "evidence": "policy doc"},
        {"control_id": "A.6.1", "status": "planned", "evidence": None},
    ])
    assert resp.status_code == 200
    assert _count(db_path) == before

    # Status change -> 'updated' with the old → new fragment.
    before = _count(db_path)
    resp = api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.1", "status": "partial", "evidence": "policy doc"},
    ])
    assert resp.status_code == 200
    entry = _latest(api)
    assert entry["action"] == "updated"
    assert entry["entity_type"] == "control_state"
    assert entry["detail"] == "A.5.1: status implemented → partial"

    # Evidence-only change -> 'evidence updated', no status claim.
    before = _count(db_path)
    resp = api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.1", "status": "partial", "evidence": "policy doc v2"},
    ])
    assert resp.status_code == 200
    entry = _latest(api)
    assert entry["action"] == "updated"
    assert entry["detail"] == "A.5.1: evidence updated"


def test_state_delete_and_unknown_404(api, db_path):
    aid = api.post("/api/assessments",
                   json={"name": "State delete subject", "framework": "iso27001"}
                   ).json()["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.8.13", "status": "implemented", "evidence": None},
    ])

    # Unknown control -> 404, nothing logged.
    before = _count(db_path)
    resp = api.delete(f"/api/assessments/{aid}/states/A.9.9")
    assert resp.status_code == 404
    assert "No state declared for A.9.9" in resp.json()["detail"]
    assert _count(db_path) == before

    # Real delete -> status captured before the row was gone.
    resp = api.delete(f"/api/assessments/{aid}/states/A.8.13")
    assert resp.status_code == 204
    entry = _latest(api)
    assert entry["action"] == "deleted"
    assert entry["entity_type"] == "control_state"
    assert entry["detail"] == "removed declaration of A.8.13 (was implemented)"


# ---------------------------------------------------------------------------
# 4. Risks: create / PATCH diff / delete guard / delete
# ---------------------------------------------------------------------------

def test_risk_crud_audit(api, db_path):
    before = _count(db_path)
    risk_id = api.post("/api/risks", json={
        "title": "Audit trail risk",
        "inherent_likelihood": 4, "inherent_impact": 3,
        "owner": None, "status": "open",
    }).json()["id"]
    assert _count(db_path) == before + 1
    entry = _latest(api)
    assert entry["action"] == "created"
    assert entry["entity_type"] == "risk"
    assert entry["entity_id"] == risk_id
    assert entry["detail"] == "created risk 'Audit trail risk'"

    # Full-replacement PATCH: only the changed field appears in the diff.
    before = _count(db_path)
    resp = api.patch(f"/api/risks/{risk_id}", json={
        "title": "Audit trail risk",
        "inherent_likelihood": 4, "inherent_impact": 3,
        "owner": "Dana", "status": "open",
    })
    assert resp.status_code == 200
    entry = _latest(api)
    assert entry["action"] == "updated"
    assert entry["entity_type"] == "risk"
    assert entry["detail"] == "owner: unset → 'Dana'"

    # Attach an action, then the delete guard blocks with 409 (no entry).
    action_id = api.post(f"/api/risks/{risk_id}/actions", json={
        "title": "Blocker action", "status": "open",
    }).json()["id"]
    before = _count(db_path)
    resp = api.delete(f"/api/risks/{risk_id}")
    assert resp.status_code == 409
    assert "corrective action(s) are attached" in resp.json()["detail"]
    assert _count(db_path) == before

    # Delete the action, then the risk.
    api.delete(f"/api/actions/{action_id}")
    resp = api.delete(f"/api/risks/{risk_id}")
    assert resp.status_code == 204
    entry = _latest(api)
    assert entry["action"] == "deleted"
    assert entry["entity_type"] == "risk"
    assert entry["detail"] == "deleted risk 'Audit trail risk'"


# ---------------------------------------------------------------------------
# 5. Corrective actions: create / PATCH diff / delete
# ---------------------------------------------------------------------------

def test_action_crud_audit(api, db_path):
    risk_id = api.post("/api/risks", json={
        "title": "Action host risk",
        "inherent_likelihood": 2, "inherent_impact": 2,
    }).json()["id"]

    before = _count(db_path)
    action_id = api.post(f"/api/risks/{risk_id}/actions", json={
        "title": "Rotate credentials", "status": "open",
    }).json()["id"]
    assert _count(db_path) == before + 1
    entry = _latest(api)
    assert entry["action"] == "created"
    assert entry["entity_type"] == "corrective_action"
    assert entry["entity_id"] == action_id
    assert entry["detail"] == f"created action 'Rotate credentials' for risk {risk_id}"

    # PATCH: status change renders quoted strings; owner unset → value.
    resp = api.patch(f"/api/actions/{action_id}", json={
        "title": "Rotate credentials",
        "owner": "Priya", "status": "in_progress",
    })
    assert resp.status_code == 200
    entry = _latest(api)
    assert entry["action"] == "updated"
    assert entry["entity_type"] == "corrective_action"
    assert entry["detail"] == "owner: unset → 'Priya'; status: 'open' → 'in_progress'"

    resp = api.delete(f"/api/actions/{action_id}")
    assert resp.status_code == 204
    entry = _latest(api)
    assert entry["action"] == "deleted"
    assert entry["entity_type"] == "corrective_action"
    assert entry["detail"] == (
        f"deleted action 'Rotate credentials' (attached to risk {risk_id})"
    )


# ---------------------------------------------------------------------------
# 6. Vendors: create / delete-with-response-count / score guard writes nothing
# ---------------------------------------------------------------------------

def test_vendor_create_and_delete_with_response_count(api, db_path):
    before = _count(db_path)
    vendor_id = api.post("/api/tpsa/vendors", json={
        "name": "CloudBackup Sdn Bhd", "service": "backup hosting",
        "criticality": "high",
    }).json()["id"]
    assert _count(db_path) == before + 1
    entry = _latest(api)
    assert entry["action"] == "created"
    assert entry["entity_type"] == "vendor"
    assert entry["entity_id"] == vendor_id
    assert entry["detail"] == (
        "created vendor 'CloudBackup Sdn Bhd' (backup hosting, criticality high)"
    )

    # Two answers, then delete: the entry counts responses before cascade.
    resp = api.put(f"/api/tpsa/vendors/{vendor_id}/responses", json=[
        {"question_id": "T-01", "score": 4, "notes": None},
        {"question_id": "O-01", "score": 3, "notes": "follow-up needed"},
    ])
    assert resp.status_code == 200
    resp = api.delete(f"/api/tpsa/vendors/{vendor_id}")
    assert resp.status_code == 204
    entry = _latest(api)
    assert entry["action"] == "deleted"
    assert entry["entity_type"] == "vendor"
    assert entry["detail"] == (
        "deleted vendor 'CloudBackup Sdn Bhd' and its 2 questionnaire response(s)"
    )


def test_vendor_without_service_lists_no_service(api, db_path):
    vendor_id = api.post("/api/tpsa/vendors", json={"name": "Minimal Vendor"}).json()["id"]
    entry = _latest(api)
    assert entry["detail"] == (
        "created vendor 'Minimal Vendor' (no service listed, criticality medium)"
    )
    api.delete(f"/api/tpsa/vendors/{vendor_id}")  # cleanup


def test_tpsa_score_guard_writes_nothing(api, db_path):
    """Scoring is read-only; an incomplete-answer 400 writes no entries."""
    before = _count(db_path)
    vendor_id = api.post("/api/tpsa/vendors",
                         json={"name": "Scoreless Vendor"}).json()["id"]
    assert _count(db_path) == before + 1  # the vendor-create entry landed
    resp = api.post(f"/api/tpsa/vendors/{vendor_id}/score")
    assert resp.status_code == 400
    assert "Missing answers" in resp.json()["detail"]
    assert _count(db_path) == before + 1  # scoring is read-only: nothing added


# ---------------------------------------------------------------------------
# 7. TPSA responses: bulk diff (identical / new / score change / notes-only)
# ---------------------------------------------------------------------------

def test_responses_bulk_diff(api, db_path):
    vendor_id = api.post("/api/tpsa/vendors",
                         json={"name": "Diff Vendor"}).json()["id"]

    # New answers -> one 'created' entry each (vendor-create already landed above).
    before = _count(db_path)
    resp = api.put(f"/api/tpsa/vendors/{vendor_id}/responses", json=[
        {"question_id": "T-01", "score": 4, "notes": None},
        {"question_id": "C-01", "score": 2, "notes": None},
    ])
    assert resp.status_code == 200
    assert _count(db_path) == before + 2  # exactly the two new answers
    newest = _entries(api)[:2]
    assert newest[0]["detail"] == "answered question C-01: score 2"
    assert newest[1]["detail"] == "answered question T-01: score 4"
    assert all(e["action"] == "created" and e["entity_type"] == "vendor_response"
               for e in newest)

    # Identical re-save logs NOTHING.
    before = _count(db_path)
    resp = api.put(f"/api/tpsa/vendors/{vendor_id}/responses", json=[
        {"question_id": "T-01", "score": 4, "notes": None},
        {"question_id": "C-01", "score": 2, "notes": None},
    ])
    assert resp.status_code == 200
    assert _count(db_path) == before

    # Score change -> old → new fragment; notes-only -> 'notes updated'.
    resp = api.put(f"/api/tpsa/vendors/{vendor_id}/responses", json=[
        {"question_id": "T-01", "score": 5, "notes": None},
        {"question_id": "C-01", "score": 2, "notes": "evidence attached"},
    ])
    assert resp.status_code == 200
    # Logged in request order (T-01 first, C-01 last) -> newest-first flips it.
    newest = _entries(api)[:2]
    assert newest[0]["detail"] == "notes updated"  # C-01, logged last
    assert newest[1]["detail"] == "question T-01: score 4 → 5"
    assert all(e["action"] == "updated" and e["entity_type"] == "vendor_response"
               for e in newest)

    api.delete(f"/api/tpsa/vendors/{vendor_id}")  # cleanup


# ---------------------------------------------------------------------------
# 8. Probe targets: create / PUT update diff / invalid config / same config / delete
# ---------------------------------------------------------------------------

def test_probe_target_crud_audit(api, db_path):
    before = _count(db_path)
    target_id = api.post("/api/probes/targets", json={
        "name": "audit-web-target", "kind": "https",
        "config": {"url": "https://x.example.com"},
    }).json()["id"]
    assert _count(db_path) == before + 1
    entry = _latest(api)
    assert entry["action"] == "created"
    assert entry["entity_type"] == "probe_target"
    assert entry["entity_id"] == target_id
    assert entry["detail"] == "declared probe target 'audit-web-target' (https)"

    # Invalid config -> 422, nothing logged.
    before = _count(db_path)
    resp = api.post("/api/probes/targets", json={
        "name": "audit-bad-target", "kind": "https", "config": {},
    })
    assert resp.status_code == 422
    assert _count(db_path) == before

    # Config change via PUT -> 'config updated' fragment; stored config applied.
    resp = api.put(f"/api/probes/targets/{target_id}",
                   json={"config": {"url": "https://y.example.org"}})
    assert resp.status_code == 200
    assert resp.json()["config"] == {"url": "https://y.example.org"}
    entry = _latest(api)
    assert entry["action"] == "updated"
    assert entry["entity_type"] == "probe_target"
    assert entry["detail"] == "config updated"

    # Identical config re-PUT logs NOTHING (semantic dict compare, no noise).
    before = _count(db_path)
    resp = api.put(f"/api/probes/targets/{target_id}",
                   json={"config": {"url": "https://y.example.org"}})
    assert resp.status_code == 200
    assert _count(db_path) == before

    resp = api.delete(f"/api/probes/targets/{target_id}")
    assert resp.status_code == 200
    entry = _latest(api)
    assert entry["action"] == "deleted"
    assert entry["entity_type"] == "probe_target"
    assert entry["detail"] == (
        "removed probe target 'audit-web-target' (https); past results kept as history"
    )


def test_probe_target_same_path_config_update_logs_nothing(api, db_path):
    """path-kind config normalises max_age_hours to float; identical raw config
    must still diff clean (both sides pass through validate_target)."""
    backup_dir = tempfile.mkdtemp(prefix="grc_audit_probe_")
    target_id = api.post("/api/probes/targets", json={
        "name": "audit-path-target", "kind": "path",
        "config": {"path": backup_dir, "glob": "*.bak", "max_age_hours": 24},
    }).json()["id"]

    before = _count(db_path)
    resp = api.put(f"/api/probes/targets/{target_id}", json={
        "config": {"path": backup_dir, "glob": "*.bak", "max_age_hours": 24},
    })
    assert resp.status_code == 200
    assert _count(db_path) == before

    api.delete(f"/api/probes/targets/{target_id}")  # cleanup


# ---------------------------------------------------------------------------
# 9. Attach: success entry (entity_id = state row id) + E2 guard writes nothing
# ---------------------------------------------------------------------------

def test_attach_success_and_guard(api, db_path):
    backup_dir = tempfile.mkdtemp(prefix="grc_audit_attach_")
    (Path(backup_dir) / "snapshot.bak").write_text("payload", encoding="utf-8")

    target_id = api.post("/api/probes/targets", json={
        "name": "audit-attach-target", "kind": "path",
        "config": {"path": backup_dir, "glob": "*.bak", "max_age_hours": 24},
    }).json()["id"]
    run = api.post("/api/probes/run", json={}).json()
    result = next(r for r in run["results"] if r["probe_key"] == "backup_freshness")

    aid = api.post("/api/assessments",
                   json={"name": "Attach evidence target", "framework": "iso27001"}
                   ).json()["id"]

    # E2 guard: no declared state -> 400; the queued audit row is discarded.
    before = _count(db_path)
    resp = api.post(f"/api/probes/results/{result['id']}/attach",
                    json={"assessment_id": aid, "control_id": "A.8.13"})
    assert resp.status_code == 400
    assert "declare a status first" in resp.json()["detail"]
    assert _count(db_path) == before

    # Declare a status, then attach: one entry, entity_id = the state row id.
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.8.13", "status": "implemented", "evidence": "manual note"},
    ])
    before = _count(db_path)
    resp = api.post(f"/api/probes/results/{result['id']}/attach",
                    json={"assessment_id": aid, "control_id": "A.8.13"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["attached"] is True
    assert body["status"] == "implemented"  # attaching never changes status

    entry = _latest(api)
    assert entry["action"] == "attached"
    assert entry["entity_type"] == "control_state"
    assert entry["detail"] == (
        f"attached evidence from probe result {result['id']} "
        f"(backup_freshness) to control A.8.13"
    )
    con = sqlite3.connect(db_path)
    try:
        state_id = con.execute(
            "SELECT id FROM control_states WHERE assessment_id=? AND control_id=?",
            (aid, "A.8.13"),
        ).fetchone()[0]
    finally:
        con.close()
    assert entry["entity_id"] == state_id
    assert _count(db_path) == before + 1  # exactly one entry for the attach

    # Cleanup so later tests see a clean slate.
    api.delete(f"/api/probes/targets/{target_id}")
    api.delete(f"/api/assessments/{aid}")


# ---------------------------------------------------------------------------
# 10. Envelope: limit clamp + newest-first ordering
# ---------------------------------------------------------------------------

def test_envelope_limit_clamp_and_ordering(api, db_path):
    assert _count(db_path) >= 3  # earlier tests in this module left entries

    body = api.get("/api/audit", params={"limit": 0}).json()
    assert body["limit"] == 1 and len(body["entries"]) <= 1

    body = api.get("/api/audit", params={"limit": 999}).json()
    assert body["limit"] == 100

    ids = [e["id"] for e in _entries(api)]
    assert ids == sorted(ids, reverse=True)  # newest first
    assert len(set(ids)) == len(ids)


# ---------------------------------------------------------------------------
# 11. Append-only: no update/delete routes exist
# ---------------------------------------------------------------------------

def test_audit_endpoint_is_append_only(api):
    for method in ("put", "patch", "delete"):
        resp = getattr(api, method)("/api/audit")
        assert resp.status_code == 405
        assert resp.json()["detail"] == "Method Not Allowed"


# ---------------------------------------------------------------------------
# 12. UI wiring: markup + JS functions + CSS badge classes
# ---------------------------------------------------------------------------

def test_audit_ui_wiring(api):
    """Guard against a half-wired Audit tab: markup + JS + CSS (test_web pattern)."""
    page = api.get("/").text
    for marker in ('data-tab="audit"', 'id="tab-audit"', 'audit-disclaimer',
                   'id="audit-hint"', 'id="audit-table"'):
        assert marker in page
    js = api.get("/app.js").text
    for fn in ("loadAudit", "renderAuditEntries", "AUDIT_ENTITY_LABELS"):
        assert fn in js
    # Lazy tab load, same dispatch as the other reference tabs.
    assert 'if (name === "audit") return loadAudit();' in js
    css = api.get("/styles.css").text
    for badge in (".badge.created", ".badge.updated", ".badge.deleted",
                  ".badge.attached"):
        assert badge in css