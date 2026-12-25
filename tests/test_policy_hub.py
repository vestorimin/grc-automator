"""Tests for the policy hub (v0.22.0, spec docs/specs/policy-hub.md).

Covers: calendar.advance_once single-step arithmetic (month clamp, leap-year
safety), engine vocabulary and the review-state derivation gate, the
`grc policies` CLI (table, --json, empty state), the web API round-trip with
audit entries, and the demo-seed policy rows.

Honesty rules under test: unrecorded status is a literal NULL and never
defaults to draft; review state is derived at read time with a SINGLE step
forward from the recorded review date - a missed review stays honestly overdue
(deliberate contrast with the compliance calendar, which is never overdue);
the derivation gate blocks drafts/unrecorded/missing-date/missing-cadence rows;
due == today is not overdue (strict <); the hub never writes control_states;
bad values are rejected with the full vocabulary in the message; an empty
register means "nothing recorded", never "no policies exist".
"""

import json
import os
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.cli import cli
from src.engines import calendar as cal
from src.engines import policies as pol
from src.models.db import ControlState, Policy, get_session, init_db

# Same "today" convention as the engine/CLI/API: UTC date, not local date.
TODAY = datetime.now(timezone.utc).date()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _invoke(monkeypatch, db_path, args):
    """Invoke the CLI against a throwaway DB (click 8.x CliRunner has no env isolation)."""
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    monkeypatch.setenv("COLUMNS", "1000")  # keep rich from wrapping output lines
    return CliRunner().invoke(cli, args)


def _row(policy_id, title, **overrides):
    """A minimal engine-input row dict; overrides set the recorded fields."""
    row = {
        "id": policy_id, "title": title, "description": None, "status": None,
        "owner": None, "control_ref": None, "approved_on": None,
        "last_reviewed_on": None, "review_cadence": None, "notes": None,
    }
    row.update(overrides)
    return row


def _seed_policies(monkeypatch, db_path):
    """Five policies covering every status label and both gate paths.

    Dates are relative to TODAY so derived states are deterministic:
    A overdue (400 days since review + annual -> single step lands ~35 days past),
    B upcoming, C unrecorded, D retired-with-history (gate), E draft-with-history
    (gate). Non-derivable titles sort alphabetically: Draft < Retired < Unrecorded.
    """
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    engine = init_db()
    session = get_session(engine)
    try:
        session.add(Policy(title="Overdue policy", status="approved",
                           last_reviewed_on=TODAY - timedelta(days=400),
                           review_cadence="annual"))
        session.add(Policy(title="Upcoming policy", status="approved",
                           last_reviewed_on=TODAY - timedelta(days=10),
                           review_cadence="annual"))
        session.add(Policy(title="Unrecorded memo"))  # status NULL - nothing recorded
        session.add(Policy(title="Retired charter", status="retired",
                           last_reviewed_on=TODAY - timedelta(days=30),
                           review_cadence="quarterly"))
        session.add(Policy(title="Draft standard", status="draft",
                           last_reviewed_on=TODAY - timedelta(days=30),
                           review_cadence="monthly"))
        session.commit()
    finally:
        session.close()


# ---------------------------------------------------------------------------
# calendar.advance_once (v0.22.0 additive helper, spec policy-hub.md §3.3)
# ---------------------------------------------------------------------------

def test_advance_once_is_a_single_step_with_no_today_comparison():
    # One whole cadence forward from the anchor - even far into the past.
    assert cal.advance_once(date(2020, 1, 15), "annual") == date(2021, 1, 15)
    assert cal.advance_once(date(2025, 4, 20), "annual") == date(2026, 4, 20)


def test_advance_once_cadence_steps():
    anchor = date(2025, 3, 15)
    assert cal.advance_once(anchor, "monthly") == date(2025, 4, 15)
    assert cal.advance_once(anchor, "quarterly") == date(2025, 6, 15)
    assert cal.advance_once(anchor, "semiannual") == date(2025, 9, 15)
    assert cal.advance_once(anchor, "annual") == date(2026, 3, 15)
    assert cal.advance_once(anchor, "biennial") == date(2027, 3, 15)


def test_advance_once_clamps_month_end():
    # 31 Jan + 1 month -> 28/29 Feb of that year (leap-aware clamp).
    assert cal.advance_once(date(2024, 1, 31), "monthly") == date(2024, 2, 29)
    assert cal.advance_once(date(2025, 1, 31), "monthly") == date(2025, 2, 28)


def test_advance_once_leap_day_anchor():
    # 29 Feb + 12 months -> 28 Feb of the next (non-leap) year.
    assert cal.advance_once(date(2024, 2, 29), "annual") == date(2025, 2, 28)
    # 29 Feb + 24 months -> 28 Feb 2026 (also not a leap year).
    assert cal.advance_once(date(2024, 2, 29), "biennial") == date(2026, 2, 28)


def test_advance_once_rejects_unknown_cadence_with_vocabulary():
    with pytest.raises(ValueError) as excinfo:
        cal.advance_once(TODAY, "fortnightly")
    assert "monthly" in str(excinfo.value)  # full vocabulary in the message


# ---------------------------------------------------------------------------
# Engine vocabulary (§2): blank = not recorded; bad values raise loudly
# ---------------------------------------------------------------------------

def test_validate_status_blank_is_unrecorded_never_defaulted():
    assert pol.validate_status(None) is None
    assert pol.validate_status("") is None
    assert pol.validate_status("   ") is None  # blank = unrecorded, never coerced to draft


def test_validate_status_normalises_and_rejects():
    assert pol.validate_status("APPROVED") == "approved"
    assert pol.validate_status(" Draft ") == "draft"
    assert pol.validate_status("retired") == "retired"
    with pytest.raises(ValueError) as excinfo:
        pol.validate_status("catastrophic")
    message = str(excinfo.value)
    for option in ("draft", "approved", "retired"):
        assert option in message  # full vocabulary in the rejection message


def test_parse_optional_date_blank_is_not_recorded():
    assert pol.parse_optional_date(None, "approved_on") is None
    assert pol.parse_optional_date("", "approved_on") is None
    assert pol.parse_optional_date("2025-03-01", "approved_on") == date(2025, 3, 1)


def test_parse_optional_date_rejects_bad_values():
    with pytest.raises(ValueError) as excinfo:
        pol.parse_optional_date("2025-3-1", "last_reviewed_on")
    assert "ISO format YYYY-MM-DD" in str(excinfo.value)
    assert "last_reviewed_on" in str(excinfo.value)  # field named in the message

    with pytest.raises(ValueError):
        pol.parse_optional_date("2025-13-01", "approved_on")  # shape ok, not a real date


def test_validate_cadence_optional_delegates_to_calendar_vocabulary():
    assert pol.validate_cadence_optional(None) is None
    assert pol.validate_cadence_optional("") is None
    assert pol.validate_cadence_optional(" ANNUAL ") == "annual"
    with pytest.raises(ValueError) as excinfo:
        pol.validate_cadence_optional("fortnightly")
    assert "monthly" in str(excinfo.value)  # calendar vocabulary - one source of truth


# ---------------------------------------------------------------------------
# Review-state derivation gate + single-step honesty (§3.3)
# ---------------------------------------------------------------------------

# Fixed reference date so derivations are deterministic (matches demo row 1).
REVIEW_DAY = date(2026, 12, 25)

BLOCKED = {"next_review_due": None, "review_overdue": False, "days_overdue": None}


def test_review_state_derives_single_step_from_recorded_review():
    state = pol.review_state("approved", date(2025, 4, 20), "annual", REVIEW_DAY)
    assert state == {"next_review_due": "2026-04-20",
                     "review_overdue": True,
                     "days_overdue": (REVIEW_DAY - date(2026, 4, 20)).days}


def test_missed_review_stays_overdue_not_stepped_forward():
    # The §6.3 pin verbatim: 2024-01-15 + annual viewed on 2026-12-25 yields due
    # 2025-01-15 and overdue - NOT a stepped-forward 2027 date. next_due would
    # loop to the future and hide the miss; advance_once deliberately does not.
    state = pol.review_state("approved", date(2024, 1, 15), "annual", REVIEW_DAY)
    assert state["next_review_due"] == "2025-01-15"  # ONE step from the anchor
    assert state["review_overdue"] is True
    assert state["days_overdue"] == (REVIEW_DAY - date(2025, 1, 15)).days


def test_due_today_is_not_overdue():
    # Strict <: due == today is still open.
    state = pol.review_state("approved", date(2026, 4, 20), "annual", date(2027, 4, 20))
    assert state["next_review_due"] == "2027-04-20"
    assert state["review_overdue"] is False
    assert state["days_overdue"] is None


def test_upcoming_review_is_not_overdue():
    state = pol.review_state("approved", date(2026, 6, 15), "annual", REVIEW_DAY)
    assert state == {"next_review_due": "2027-06-15",
                     "review_overdue": False,
                     "days_overdue": None}


def test_derivation_gate_blocks_everything_but_approved_with_history():
    # draft: no approval to review against.
    assert pol.review_state("draft", date(2025, 4, 20), "annual", REVIEW_DAY) == BLOCKED
    # unrecorded status: the tool cannot know whether review applies.
    assert pol.review_state(None, date(2025, 4, 20), "annual", REVIEW_DAY) == BLOCKED
    # retired: lifecycle ended; no derived review state.
    assert pol.review_state("retired", date(2025, 4, 20), "annual", REVIEW_DAY) == BLOCKED
    # missing recorded review date or cadence: nothing to compute from.
    assert pol.review_state("approved", None, "annual", REVIEW_DAY) == BLOCKED
    assert pol.review_state("approved", date(2025, 4, 20), None, REVIEW_DAY) == BLOCKED


# ---------------------------------------------------------------------------
# policy_document (§3.4): zero-filled summary, deterministic order, disclaimer
# ---------------------------------------------------------------------------

def test_empty_document_states_nothing_recorded():
    doc = pol.policy_document([], today=REVIEW_DAY)
    assert doc["summary"]["total"] == 0
    assert doc["rows"] == []
    # Zero-filled counts incl. unrecorded - stated, not hidden.
    assert doc["summary"]["by_status"] == {"draft": 0, "approved": 0,
                                           "retired": 0, "unrecorded": 0}
    assert doc["generated_at"].endswith("Z")  # UTC marker on generated_at


def test_summary_counts_unrecorded_separately():
    rows = [
        _row(1, "Approved one", status="approved"),
        _row(2, "No status recorded"),  # NULL stays unrecorded, never draft
    ]
    doc = pol.policy_document(rows, today=REVIEW_DAY)
    assert doc["summary"]["by_status"]["unrecorded"] == 1
    assert doc["summary"]["by_status"]["draft"] == 0  # NOT coerced into draft
    assert doc["rows"][1]["status"] is None


def test_sort_order_overdue_first_then_upcoming_then_alphabetical():
    rows = [
        _row(4, "Zebra standard", status="approved",
             last_reviewed_on="2026-06-15", review_cadence="annual"),  # due 2027-06-15
        _row(3, "Apple policy", status="approved",
             last_reviewed_on="2026-03-15", review_cadence="annual"),  # due 2027-03-15
        _row(5, "aaa memo"),                                           # non-derivable
        _row(2, "Overdue badly", status="approved",
             last_reviewed_on="2020-01-15", review_cadence="annual"),  # due 2021-01-15
        _row(1, "beta note", status="draft"),                          # non-derivable
    ]
    doc = pol.policy_document(rows, today=REVIEW_DAY)
    titles = [r["title"] for r in doc["rows"]]
    # Overdue first (most days overdue), then upcoming by due date, then
    # non-derivable rows alphabetically by title.
    assert titles == ["Overdue badly", "Apple policy", "Zebra standard",
                      "aaa memo", "beta note"]


def test_document_rejects_bad_values_never_silently_projects():
    with pytest.raises(ValueError):
        pol.policy_document([_row(1, "Bad", status="catastrophic")], today=REVIEW_DAY)
    with pytest.raises(ValueError):
        pol.policy_document([_row(2, "Bad date", approved_on="yesterday")],
                            today=REVIEW_DAY)


def test_disclaimer_pins_the_honesty_contract():
    disclaimer = pol.policy_document([], today=REVIEW_DAY)["disclaimer"]
    assert "requires review and approval" in disclaimer
    assert "never inferred" in disclaimer
    # Recording a policy is not a compliance claim.
    assert "does not assert control compliance" in disclaimer


# ---------------------------------------------------------------------------
# CLI: grc policies (§4)
# ---------------------------------------------------------------------------

def test_policies_cli_empty_state_is_honest(tmp_path, monkeypatch):
    db_path = tmp_path / "pol.db"
    result = _invoke(monkeypatch, db_path, ["policies"])
    assert result.exit_code == 0, result.output or result.exception
    # "Nothing recorded", never "no policies exist".
    assert "No policies recorded." in result.output
    assert "never drafts or infers them" in result.output


def test_policies_cli_table_renders_labels_and_review_state(tmp_path, monkeypatch):
    db_path = tmp_path / "pol.db"
    _seed_policies(monkeypatch, db_path)
    result = _invoke(monkeypatch, db_path, ["policies"])
    assert result.exit_code == 0, result.output or result.exception

    # Summary line: total, per-status counts (unrecorded surfaced), overdue count.
    assert "Policies: 5 recorded" in result.output
    assert "approved: 2" in result.output
    assert "draft: 1" in result.output and "retired: 1" in result.output
    assert "unrecorded: 1" in result.output
    assert "review overdue: 1" in result.output  # row A only

    # Status labels: NULL renders 'Unrecorded', never a default.
    assert "Approved" in result.output
    assert "Draft" in result.output
    assert "Retired" in result.output
    assert "Unrecorded" in result.output

    # Review-state tokens (text only - no colour in the CLI).
    assert "OVERDUE by" in result.output   # row A: single step, honestly overdue
    assert "due in" in result.output       # row B: window still open
    assert result.output.count("not derivable") == 3  # rows C/D/E gate-blocked

    # Computed columns are labelled as computed in the header.
    assert "Next review due (computed)" in result.output
    assert "Review state (computed)" in result.output

    # Order: overdue first, then upcoming, then non-derivable alphabetically.
    assert result.output.index("Overdue policy") < result.output.index("Upcoming policy")
    assert result.output.index("Upcoming policy") < result.output.index("Draft standard")
    assert result.output.index("Draft standard") < result.output.index("Retired charter")
    assert result.output.index("Retired charter") < result.output.index("Unrecorded memo")

    # The single-step labelling is always present under the table.
    assert "one step forward" in result.output
    assert "a missed review stays overdue" in result.output


def test_policies_cli_json_matches_engine_document(tmp_path, monkeypatch):
    db_path = tmp_path / "pol.db"
    _seed_policies(monkeypatch, db_path)
    result = _invoke(monkeypatch, db_path, ["policies", "--json"])
    assert result.exit_code == 0, result.output or result.exception

    doc = json.loads(result.output)
    assert doc["summary"]["total"] == 5
    assert doc["summary"]["by_status"] == {"draft": 1, "approved": 2,
                                           "retired": 1, "unrecorded": 1}
    assert doc["summary"]["review_overdue"] == 1
    assert doc["generated_at"].endswith("Z")
    assert doc["disclaimer"]  # non-empty honesty disclaimer on every document

    by_title = {r["title"]: r for r in doc["rows"]}
    overdue = by_title["Overdue policy"]
    assert overdue["review_overdue"] is True
    # Single step from the recorded review date - not looped to the future.
    expected_due = cal.advance_once(TODAY - timedelta(days=400), "annual")
    assert overdue["next_review_due"] == expected_due.isoformat()
    assert overdue["days_overdue"] == (TODAY - expected_due).days

    upcoming = by_title["Upcoming policy"]
    assert upcoming["review_overdue"] is False
    assert upcoming["next_review_due"] == cal.advance_once(
        TODAY - timedelta(days=10), "annual").isoformat()

    # Gate-blocked rows carry no derived values at all (None, not estimated).
    for title in ("Unrecorded memo", "Retired charter", "Draft standard"):
        row = by_title[title]
        assert row["next_review_due"] is None
        assert row["review_overdue"] is False
        assert row["days_overdue"] is None

    # Unrecorded status stays literal null in the document.
    assert by_title["Unrecorded memo"]["status"] is None


# ---------------------------------------------------------------------------
# Web API round-trip + audit entries (entity_type 'policy' pinned here)
# ---------------------------------------------------------------------------

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture(scope="module")
def policies_api():
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_policies_api_")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(Path(tmp_dir) / "policies_test.db")
    os.environ["GRC_BASALT_HOST"] = "127.0.0.1"
    os.environ["GRC_BASALT_PORT"] = "1"
    web_app._state.clear()  # force lazy init against THIS module's DB
    try:
        yield TestClient(web_app.app)
    finally:
        web_app._state.clear()  # never leak this engine to later modules
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _audit_entries(client):
    resp = client.get("/api/audit", params={"limit": 100})
    assert resp.status_code == 200
    return resp.json()["entries"]


def test_policy_api_empty_document(policies_api):
    doc = policies_api.get("/api/policies").json()
    assert doc["summary"]["total"] == 0
    assert doc["rows"] == []
    assert doc["summary"]["by_status"]["unrecorded"] == 0
    assert doc["disclaimer"]


def test_policy_api_create_round_trip_and_audit(policies_api):
    payload = {
        "title": "Information security policy",
        "description": "Top-level ISMS policy.",
        "status": "APPROVED",  # engine normalises case on write
        "owner": "Security Team",
        "control_ref": "A.5.1",  # free-text pointer, not catalog-validated
        "approved_on": "2025-03-01",
        "last_reviewed_on": "2025-04-20",
        "review_cadence": "annual",
    }
    resp = policies_api.post("/api/policies", json=payload)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "approved"
    assert body["control_ref"] == "A.5.1"

    entries = _audit_entries(policies_api)
    created = [e for e in entries if e["entity_type"] == "policy" and e["action"] == "created"]
    assert len(created) == 1
    assert "recorded policy 'Information security policy'" in created[0]["detail"]
    assert "(status approved)" in created[0]["detail"]

    # A policy recorded without status: the audit detail carries no status claim.
    resp = policies_api.post("/api/policies", json={"title": "Unrecorded memo"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["status"] is None
    entries = _audit_entries(policies_api)
    created = [e for e in entries if e["entity_type"] == "policy" and e["action"] == "created"]
    unrecorded = next(e for e in created if "Unrecorded memo" in e["detail"])
    assert "(status" not in unrecorded["detail"]  # nothing claimed that was not recorded

    # The document reflects the recorded act with derived review state.
    doc = policies_api.get("/api/policies").json()
    row = next(r for r in doc["rows"] if r["title"] == payload["title"])
    assert row["next_review_due"] is not None  # approved + history + cadence -> derivable


def test_policy_api_blank_status_persists_as_literal_null(policies_api):
    """The §6 pin: blank/omitted status lands as NULL in the DB, never 'draft'."""
    resp = policies_api.post("/api/policies", json={"title": "Blank status probe", "status": ""})
    assert resp.status_code == 201, resp.text
    assert resp.json()["status"] is None

    # Direct DB read: the stored value is literal NULL.
    session = get_session(init_db())
    try:
        row = session.query(Policy).filter(Policy.title == "Blank status probe").one()
        assert row.status is None  # NOT 'draft' - unrecorded stays unrecorded
    finally:
        session.close()


def test_policy_api_rejects_bad_values_with_400(policies_api):
    base = {"title": "Validation probe"}
    resp = policies_api.post("/api/policies", json=dict(base, status="catastrophic"))
    assert resp.status_code == 400
    assert "draft" in resp.json()["detail"]  # vocabulary in the message

    resp = policies_api.post("/api/policies",
                             json=dict(base, last_reviewed_on="2025-1-2"))
    assert resp.status_code == 400
    assert "ISO format YYYY-MM-DD" in resp.json()["detail"]

    resp = policies_api.post("/api/policies", json=dict(base, review_cadence="fortnightly"))
    assert resp.status_code == 400
    assert "monthly" in resp.json()["detail"]  # calendar vocabulary

    resp = policies_api.post("/api/policies", json={"title": "   "})
    assert resp.status_code == 400
    assert "title is required" in resp.json()["detail"]


def test_policy_api_pydantic_constraints_give_422(policies_api):
    resp = policies_api.post("/api/policies", json={"title": "x" * 301})
    assert resp.status_code == 422

    resp = policies_api.post("/api/policies",
                             json={"title": "ok", "control_ref": "x" * 51})
    assert resp.status_code == 422

    resp = policies_api.post("/api/policies",
                             json={"title": "ok", "owner": "x" * 201})
    assert resp.status_code == 422


def test_policy_api_patch_full_replacement_and_noop(policies_api):
    created = policies_api.post("/api/policies", json={
        "title": "Patch probe",
        "status": "approved",
        "owner": "Security Team",
        "control_ref": "A.5.1",
        "approved_on": "2025-03-01",
        "last_reviewed_on": "2025-04-20",
        "review_cadence": "annual",
    }).json()

    # Full replacement: omitted optional fields reset to null (obligations precedent).
    patched = policies_api.patch(f"/api/policies/{created['id']}", json={
        "title": "Patch probe renamed",
    })
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["status"] is None          # reset to unrecorded, not kept
    assert body["owner"] is None
    assert body["control_ref"] is None
    assert body["approved_on"] is None
    assert body["last_reviewed_on"] is None
    assert body["review_cadence"] is None

    entries = _audit_entries(policies_api)
    updated = [e for e in entries if e["entity_type"] == "policy" and e["action"] == "updated"]
    assert len(updated) == 1
    detail = updated[0]["detail"]
    # The diff renders factually: strings quoted, null as 'unset', dates as-is.
    assert "title: 'Patch probe' → 'Patch probe renamed'" in detail
    assert "status: 'approved' → unset" in detail

    # A no-op PATCH writes no audit entry - the log never claims a change that
    # did not happen.
    before = len(_audit_entries(policies_api))
    noop = policies_api.patch(f"/api/policies/{created['id']}", json={
        "title": "Patch probe renamed",
    })
    assert noop.status_code == 200
    assert len(_audit_entries(policies_api)) == before


def test_policy_api_patch_validates_before_404(policies_api):
    # Bad payload on an unknown id: 400 (validation), not 404.
    resp = policies_api.patch("/api/policies/999999", json={
        "title": "ghost", "status": "catastrophic",
    })
    assert resp.status_code == 400

    # Valid payload on an unknown id: 404.
    resp = policies_api.patch("/api/policies/999999", json={"title": "ghost"})
    assert resp.status_code == 404


def test_policy_api_delete_audit_and_second_delete_404(policies_api):
    created = policies_api.post("/api/policies", json={"title": "Delete probe"}).json()

    resp = policies_api.delete(f"/api/policies/{created['id']}")
    assert resp.status_code == 204

    entries = _audit_entries(policies_api)
    deleted = [e for e in entries if e["entity_type"] == "policy" and e["action"] == "deleted"]
    assert len(deleted) == 1
    assert "deleted policy 'Delete probe'" in deleted[0]["detail"]

    resp = policies_api.delete(f"/api/policies/{created['id']}")
    assert resp.status_code == 404


def test_policy_hub_never_writes_control_states(policies_api):
    """§6 pin: the hub records documents only - assessments stay authoritative.

    Every API operation in this module touched policies; control_states must
    still be empty (no assessment was ever created here).
    """
    session = get_session(init_db())
    try:
        assert session.query(ControlState).count() == 0
    finally:
        session.close()