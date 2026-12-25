"""Tests for the PDPA breach-notification module (v0.20.0, spec docs/specs/breach-notification.md).

Covers: engine harm vocabulary + strict date parsing, per-channel state-machine
branches (derived at read time), the significant-scale boundary, document shape
and urgency ordering, the `grc incidents` CLI (table, --json, empty state), and
the web API round-trip with audit entries.

Honesty rules under test: undecided harm stays literal NULL and renders
"assessment not made", never "not required"; the Commissioner window is computed
regardless of harm assessment (s12B(1) has no significant-harm gate); every
numeric deadline is labelled guideline-derived; penalty figures are attributed
to the right sections (s12B(3) vs s5(2), never swapped); an empty list never
means "no breaches have occurred".
"""

import json
import os
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.cli import cli
from src.engines import incidents as inc
from src.models.db import Incident, get_session, init_db

# Same "today" convention as the engine/CLI/API: UTC date, not local date.
TODAY = datetime.now(timezone.utc).date()


# ---------------------------------------------------------------------------
# Engine: harm vocabulary (§3.1)
# ---------------------------------------------------------------------------

def test_validate_harm_accepts_both_values_and_normalises():
    assert inc.validate_harm_assessment("significant_harm") == "significant_harm"
    assert inc.validate_harm_assessment("  NO_SIGNIFICANT_HARM ") == "no_significant_harm"
    assert set(inc.HARM_ASSESSMENTS) == {"significant_harm", "no_significant_harm"}


def test_validate_harm_rejects_unknown_with_full_vocabulary():
    with pytest.raises(ValueError) as exc:
        inc.validate_harm_assessment("catastrophic")
    # The message lists every valid option - the operator can fix it without docs.
    for option in inc.HARM_ASSESSMENTS:
        assert option in str(exc.value)
    assert "catastrophic" in str(exc.value)


def test_validate_harm_none_and_blank_are_undecided_never_defaulted():
    # None = undecided; blank/whitespace normalises to None (form-friendly).
    # Never coerced to an assessment value - the literal-NULL honesty rule.
    assert inc.validate_harm_assessment(None) is None
    assert inc.validate_harm_assessment("") is None
    assert inc.validate_harm_assessment("   ") is None


# ---------------------------------------------------------------------------
# Engine: date parsing (§3.2) — optional, strict ISO, real calendar dates
# ---------------------------------------------------------------------------

def test_parse_date_accepts_iso_and_strips():
    assert inc.parse_date("2025-10-03", "became_aware_on") == date(2025, 10, 3)
    assert inc.parse_date(" 2025-10-03 ", "became_aware_on") == date(2025, 10, 3)


def test_parse_date_none_and_blank_are_not_recorded():
    # Distinct from invalid input: an incident under investigation may
    # legitimately have no awareness date yet (spec §2).
    assert inc.parse_date(None, "occurred_on") is None
    assert inc.parse_date("", "occurred_on") is None
    assert inc.parse_date("   ", "occurred_on") is None


@pytest.mark.parametrize(
    "value", ["2025-1-2", "20/10/2025", "20251003", "yesterday", "2025-10-03T12:00"]
)
def test_parse_date_rejects_non_iso(value):
    with pytest.raises(ValueError, match="ISO format YYYY-MM-DD"):
        inc.parse_date(value, "became_aware_on")


def test_parse_date_rejects_impossible_calendar_date():
    with pytest.raises(ValueError, match="not a real calendar date"):
        inc.parse_date("2025-02-30", "occurred_on")


# ---------------------------------------------------------------------------
# Engine: guideline-derived windows (§3.2/§3.3) — constants + deadline math
# ---------------------------------------------------------------------------

def test_window_constants_are_the_guideline_figures():
    # JPDP DBN v1.0 §6.1 (72h from awareness) and §9.1 (7 days after the
    # initial Commissioner notification). The statute itself sets no numbers.
    assert inc.COMMISSIONER_WINDOW_DAYS == 3
    assert inc.SUBJECT_WINDOW_DAYS == 7
    assert inc.SIGNIFICANT_SCALE_THRESHOLD == 1000


def test_commissioner_deadline_is_aware_plus_three_days():
    # Day-granularity argument (§3.2): 72h from any moment on day D lands on
    # day D+3, so aware + 3 days is exact under either reading of time-of-day.
    aware = date(2025, 10, 3)
    channel = inc.commissioner_channel(aware, None, aware)
    assert channel["state"] == "pending"
    assert channel["due_date"] == "2025-10-06"
    assert channel["days_left"] == 3


def test_subjects_deadline_is_commissioner_plus_seven_days():
    notified_c = date(2025, 10, 4)
    channel = inc.subjects_channel("significant_harm", notified_c, None, notified_c)
    assert channel["state"] == "pending"
    assert channel["due_date"] == "2025-10-11"
    assert channel["days_left"] == 7


# ---------------------------------------------------------------------------
# Engine: Commissioner channel state machine (§3.3)
# ---------------------------------------------------------------------------

def test_commissioner_recorded_act_wins():
    # The notification date is a human act; once recorded the window is moot.
    aware = TODAY - timedelta(days=10)  # would be overdue if unnotified
    channel = inc.commissioner_channel(aware, TODAY, TODAY)
    assert channel["state"] == "notified"
    assert channel["due_date"] is None and channel["days_overdue"] is None


def test_commissioner_unanchored_without_awareness():
    # Nothing recorded to anchor the window to - the document says why.
    channel = inc.commissioner_channel(None, None, TODAY)
    assert channel["state"] == "unanchored"
    assert channel["due_date"] is None and channel["days_left"] is None


def test_commissioner_pending_and_overdue_counts_are_exact():
    pending = inc.commissioner_channel(TODAY - timedelta(days=1), None, TODAY)
    assert pending["state"] == "pending"
    assert pending["due_date"] == (TODAY + timedelta(days=2)).isoformat()
    assert pending["days_left"] == 2 and pending["days_overdue"] is None

    overdue = inc.commissioner_channel(TODAY - timedelta(days=10), None, TODAY)
    assert overdue["state"] == "overdue"
    assert overdue["due_date"] == (TODAY - timedelta(days=7)).isoformat()
    assert overdue["days_overdue"] == 7 and overdue["days_left"] is None


def test_commissioner_window_has_no_harm_gate():
    # s12B(1) contains no significant-harm gate: the function signature has no
    # harm parameter at all - an undecided assessment cannot suppress the window.
    channel = inc.commissioner_channel(TODAY - timedelta(days=5), None, TODAY)
    assert channel["state"] == "overdue"


# ---------------------------------------------------------------------------
# Engine: data-subject channel state machine (§3.3)
# ---------------------------------------------------------------------------

def test_subjects_recorded_act_wins_over_undecided_harm():
    # A recorded notification always wins - even with no harm assessment on file.
    channel = inc.subjects_channel(None, None, TODAY, TODAY)
    assert channel["state"] == "notified"


def test_subjects_undecided_is_never_not_required():
    # NULL harm means the decision has not been made (§6 note 2) - a distinct
    # state from "not required", which only a recorded assessment can produce.
    undecided = inc.subjects_channel(None, None, None, TODAY)
    assert undecided["state"] == "undecided"
    assert undecided["due_date"] is None and undecided["days_left"] is None


def test_subjects_recorded_no_harm_is_not_required():
    channel = inc.subjects_channel("no_significant_harm", None, None, TODAY)
    assert channel["state"] == "not_required"


def test_subjects_await_commissioner_before_initial_notification():
    # §9.1's 7-day window opens only after the initial Commissioner
    # notification - so this is a distinct state, not pending and not overdue.
    channel = inc.subjects_channel("significant_harm", None, None, TODAY)
    assert channel["state"] == "awaiting_commissioner"


def test_subjects_pending_and_overdue_counts_are_exact():
    pending = inc.subjects_channel("significant_harm", TODAY - timedelta(days=2), None, TODAY)
    assert pending["state"] == "pending"
    assert pending["due_date"] == (TODAY + timedelta(days=5)).isoformat()
    assert pending["days_left"] == 5

    overdue = inc.subjects_channel("significant_harm", TODAY - timedelta(days=10), None, TODAY)
    assert overdue["state"] == "overdue"
    assert overdue["days_overdue"] == 3


# ---------------------------------------------------------------------------
# Engine: significant-scale flag (§3.4) — boundary at the recorded count
# ---------------------------------------------------------------------------

def test_significant_scale_fires_only_above_1000_recorded():
    base = {"id": 1, "title": "t"}
    at_threshold = inc.incident_document([dict(base, data_subjects_affected=1000)], today=TODAY)
    above = inc.incident_document([dict(base, data_subjects_affected=1001)], today=TODAY)
    unrecorded = inc.incident_document([dict(base, data_subjects_affected=None)], today=TODAY)

    assert at_threshold["rows"][0]["significant_scale"] is False   # > 1,000, not >=
    assert above["rows"][0]["significant_scale"] is True
    assert unrecorded["rows"][0]["significant_scale"] is False     # never estimated
    assert above["rows"][0]["significant_scale_note"] is not None
    note = above["rows"][0]["significant_scale_note"]
    assert "1,000" in note and "guideline §5.2/§5.3" in note and "guideline-derived" in note


# ---------------------------------------------------------------------------
# Engine: document shape (§3.4) — urgency order, summary, notes
# ---------------------------------------------------------------------------

def _incident(id_, title, **extra):
    base = {"id": id_, "title": title}
    base.update(extra)
    return base


def test_incident_document_empty_states_nothing_recorded():
    doc = inc.incident_document([], today=TODAY)
    assert doc["summary"]["total"] == 0
    assert doc["rows"] == []
    assert doc["summary"]["overdue_notifications"] == 0
    assert doc["summary"]["pending_notifications"] == 0
    assert doc["summary"]["harm_undecided"] == 0
    assert doc["generated_at"].endswith("Z")
    # Six standing notes + one extra when empty (spec §6): the empty-list note.
    assert len(doc["notes"]) == 7
    assert "empty list is not a statement" in doc["notes"][-1]


def test_incident_document_notes_are_six_when_populated():
    doc = inc.incident_document([_incident(1, "x")], today=TODAY)
    assert len(doc["notes"]) == 6  # the empty-list note is not added


def test_incident_document_sorts_by_urgency_then_id():
    rows = [
        _incident(3, "unanchored"),                                        # rest last
        _incident(1, "pending", became_aware_on=(TODAY - timedelta(days=1)).isoformat()),
        _incident(2, "overdue-mild", became_aware_on=(TODAY - timedelta(days=6)).isoformat()),
        _incident(4, "overdue-severe", became_aware_on=(TODAY - timedelta(days=20)).isoformat()),
    ]
    doc = inc.incident_document(rows, today=TODAY)
    # Overdue first (most overdue first), then pending (soonest first), rest last.
    assert [r["title"] for r in doc["rows"]] == [
        "overdue-severe", "overdue-mild", "pending", "unanchored",
    ]


def test_incident_document_summary_counts():
    rows = [
        _incident(1, "overdue", became_aware_on=(TODAY - timedelta(days=10)).isoformat()),
        _incident(2, "pending", became_aware_on=(TODAY - timedelta(days=1)).isoformat()),
        _incident(3, "both-notified", harm_assessment="significant_harm",
                  notified_commissioner_on=TODAY.isoformat(),
                  notified_subjects_on=TODAY.isoformat()),
        _incident(4, "undecided"),  # no dates, no assessment
    ]
    doc = inc.incident_document(rows, today=TODAY)
    assert doc["summary"]["total"] == 4
    assert doc["summary"]["overdue_notifications"] == 1   # row 1 only
    assert doc["summary"]["pending_notifications"] == 1   # row 2 only
    assert doc["summary"]["harm_undecided"] == 3          # rows 1, 2 and 4 (row 3 is assessed)


def test_incident_document_harm_undecided_counts_null_assessments():
    rows = [
        _incident(1, "assessed", harm_assessment="no_significant_harm"),
        _incident(2, "not-assessed"),
        _incident(3, "also-not-assessed"),
    ]
    doc = inc.incident_document(rows, today=TODAY)
    assert doc["summary"]["harm_undecided"] == 2


# ---------------------------------------------------------------------------
# Honesty pins (§6): note wording is part of the contract
# ---------------------------------------------------------------------------

def test_note_one_separates_statute_from_guideline():
    note = inc.incident_document([], today=TODAY)["notes"][0]
    # Statutory standard paraphrased with section IDs...
    assert "as soon as practicable" in note and "s12B(1)" in note
    assert "without unnecessary delay" in note and "s12B(2)" in note
    # ...and the numeric figures explicitly labelled guideline-derived.
    assert "72-hour" in note and "7-day" in note
    assert "guideline-derived" in note and "JPDP DBN Guideline v1.0" in note
    assert "no numeric deadlines" in note


def test_penalty_note_attributes_each_figure_to_its_own_section():
    note = inc.incident_document([], today=TODAY)["notes"][4]
    # s12B(3): RM250,000 / 2 years. s5(2) principles: RM1,000,000 / 3 years.
    # Never swapped - pinned as exact attributions.
    assert "s12B(3)" in note and "RM250,000" in note and "2 years" in note
    assert "s5(2)" in note and "RM1,000,000" in note and "3 years" in note
    # The RM250k figure must not be attributed to s5(2) and vice versa:
    s12b_part = note.split("This is distinct")[0]
    s5_part = note.split("This is distinct")[1]
    assert "RM250,000" in s12b_part and "RM1,000,000" not in s12b_part
    assert "RM1,000,000" in s5_part and "RM250,000" not in s5_part


def test_note_two_undecided_is_not_a_decision():
    note = inc.incident_document([], today=TODAY)["notes"][1]
    assert "never treated as 'no significant harm'" in note
    assert "assessment not made" in note


def test_note_three_commissioner_gate_is_context_not_rule():
    note = inc.incident_document([], today=TODAY)["notes"][2]
    assert "no significant-harm gate" in note or "contains no significant-harm" in note
    assert "§5.1" in note and "context, not a computed rule" in note


def test_note_five_dates_are_recorded_acts_only():
    note = inc.incident_document([], today=TODAY)["notes"][3]
    assert "never guesses when anything happened" in note
    assert "only when recorded" in note


def test_note_six_derived_state_is_not_statutory():
    note = inc.incident_document([], today=TODAY)["notes"][5]
    assert "derived working state, not statutory determinations" in note
    assert "UTC" in note


# ---------------------------------------------------------------------------
# CLI: grc incidents (§4)
# ---------------------------------------------------------------------------

def _invoke(monkeypatch, db_path, args):
    """Invoke the CLI against a throwaway DB (click 8.x CliRunner has no env isolation)."""
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    monkeypatch.setenv("COLUMNS", "1000")  # keep rich from wrapping output lines
    return CliRunner().invoke(cli, args)


def _seed_incidents(monkeypatch, db_path):
    """Three incidents at controlled distances from today (states are exact).

    A: overdue Commissioner window + significant harm awaiting commissioner.
    B: pending Commissioner window + recorded no-significant-harm assessment.
    C: fully unanchored - nothing recorded to compute from.
    """
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    engine = init_db()
    session = get_session(engine)
    try:
        session.add(Incident(
            title="Overdue case", became_aware_on=TODAY - timedelta(days=10),
            harm_assessment="significant_harm", owner=None, notes=None,
        ))
        session.add(Incident(
            title="Pending case", became_aware_on=TODAY - timedelta(days=1),
            harm_assessment="no_significant_harm",
            data_subjects_affected=250, owner=None, notes=None,
        ))
        session.add(Incident(title="Unanchored case", owner=None, notes=None))
        session.commit()
    finally:
        session.close()


def test_incidents_cli_empty_state_is_honest(tmp_path, monkeypatch):
    db_path = tmp_path / "inc.db"
    result = _invoke(monkeypatch, db_path, ["incidents"])
    assert result.exit_code == 0, result.output or result.exception
    # "Nothing recorded", never "no breaches occurred".
    assert "No incidents recorded." in result.output
    assert "empty list is not a statement that no breaches have occurred" in result.output


def test_incidents_cli_table_renders_states_and_overdue_token(tmp_path, monkeypatch):
    db_path = tmp_path / "inc.db"
    _seed_incidents(monkeypatch, db_path)
    result = _invoke(monkeypatch, db_path, ["incidents"])
    assert result.exit_code == 0, result.output or result.exception

    # Summary line: total, per-channel overdue/pending counts, undecided harm.
    assert "Breach notification duties (PDPA s12B): 3 incident(s) recorded" in result.output
    assert "overdue: 1" in result.output      # case A only
    assert "pending: 1" in result.output      # case B only
    assert "harm undecided: 1" in result.output  # case C only

    # Per-channel state tokens (text only - no colour in the CLI).
    assert "OVERDUE by 7d" in result.output   # A: due was 7 days ago
    assert "due in 2d" in result.output       # B: window still open
    assert "unanchored (record awareness)" in result.output  # C
    assert "awaiting commissioner" in result.output          # A subjects channel
    assert "not required (per assessment)" in result.output  # B subjects channel
    assert "assessment not made" in result.output            # C subjects channel

    # Harm labels: NULL renders 'Undecided', never a default.
    assert "Significant harm" in result.output
    assert "No significant harm" in result.output
    assert "Undecided" in result.output

    # Urgency order: overdue first, then pending, unanchored last.
    assert result.output.index("Overdue case") < result.output.index("Pending case")
    assert result.output.index("Pending case") < result.output.index("Unanchored case")

    # The guideline-derived labelling is always present under the table.
    assert "Deadlines are guideline-derived" in result.output
    assert "the statute itself sets no numeric deadlines" in result.output


def test_incidents_cli_significant_scale_marker(tmp_path, monkeypatch):
    db_path = tmp_path / "inc.db"
    _seed_incidents(monkeypatch, db_path)
    # B recorded 250 subjects - below the >1,000 threshold, so no marker.
    result = _invoke(monkeypatch, db_path, ["incidents"])
    assert "(significant scale)" not in result.output

    session = get_session(init_db())
    try:
        entry = session.query(Incident).filter(Incident.title == "Pending case").one()
        entry.data_subjects_affected = 1500
        session.commit()
    finally:
        session.close()
    result = _invoke(monkeypatch, db_path, ["incidents"])
    assert "(significant scale)" in result.output


def test_incidents_cli_json_matches_engine_document(tmp_path, monkeypatch):
    db_path = tmp_path / "inc.db"
    _seed_incidents(monkeypatch, db_path)
    result = _invoke(monkeypatch, db_path, ["incidents", "--json"])
    assert result.exit_code == 0, result.output or result.exception

    doc = json.loads(result.output)
    assert doc["generated_at"].endswith("Z")
    assert set(doc) >= {"generated_at", "summary", "rows", "notes"}
    assert len(doc["notes"]) == 6  # populated document: no empty-list note
    assert doc["summary"]["total"] == 3
    assert doc["summary"]["overdue_notifications"] == 1
    assert doc["summary"]["harm_undecided"] == 1

    overdue = next(r for r in doc["rows"] if r["title"] == "Overdue case")
    assert overdue["commissioner"]["state"] == "overdue"
    assert overdue["commissioner"]["days_overdue"] == 7
    assert overdue["subjects"]["state"] == "awaiting_commissioner"
    unanchored = next(r for r in doc["rows"] if r["title"] == "Unanchored case")
    assert unanchored["commissioner"]["state"] == "unanchored"
    assert unanchored["subjects"]["state"] == "undecided"


# ---------------------------------------------------------------------------
# API (spec §5): isolated DB; _state cleared so module order cannot leak engines
# ---------------------------------------------------------------------------

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture(scope="module")
def incidents_api():
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_incidents_api_")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(Path(tmp_dir) / "incidents_test.db")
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


def test_incident_api_empty_document(incidents_api):
    doc = incidents_api.get("/api/incidents").json()
    assert doc["summary"]["total"] == 0
    assert doc["rows"] == []
    # Empty document carries the extra "not a statement" note (7 total).
    assert len(doc["notes"]) == 7


def test_incident_api_create_round_trip_and_audit(incidents_api):
    payload = {
        "title": "Misconfigured bucket exposed customer records",
        "description": "Publicly readable storage bucket for several hours.",
        "occurred_on": "2025-10-02",
        "became_aware_on": "2025-10-03",
        "harm_assessment": "SIGNIFICANT_HARM",  # engine normalises case on write
        "data_subjects_affected": 1500,
        "owner": "Security Team",
    }
    resp = incidents_api.post("/api/incidents", json=payload)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["harm_assessment"] == "significant_harm"
    assert body["notified_commissioner_on"] is None  # omitted -> null, never guessed

    entries = _audit_entries(incidents_api)
    created = [e for e in entries if e["entity_type"] == "incident" and e["action"] == "created"]
    assert len(created) == 1
    assert "recorded incident 'Misconfigured bucket exposed customer records'" in created[0]["detail"]
    assert "(aware 2025-10-03)" in created[0]["detail"]

    # The document reflects the recorded act and fires the scale flag from the count.
    doc = incidents_api.get("/api/incidents").json()
    row = next(r for r in doc["rows"] if r["title"] == payload["title"])
    assert row["significant_scale"] is True
    assert row["commissioner"]["state"] != "unanchored"  # awareness recorded -> window computed


def test_incident_api_rejects_bad_values_with_400(incidents_api):
    base = {"title": "Validation probe"}
    resp = incidents_api.post("/api/incidents", json=dict(base, harm_assessment="catastrophic"))
    assert resp.status_code == 400
    assert "significant_harm" in resp.json()["detail"]  # vocabulary in the message

    resp = incidents_api.post("/api/incidents", json=dict(base, occurred_on="2025-1-2"))
    assert resp.status_code == 400
    assert "ISO format YYYY-MM-DD" in resp.json()["detail"]

    resp = incidents_api.post("/api/incidents", json={"title": "   "})
    assert resp.status_code == 400
    assert "title is required" in resp.json()["detail"]


def test_incident_api_pydantic_constraints_give_422(incidents_api):
    resp = incidents_api.post("/api/incidents", json={"title": "x" * 301})
    assert resp.status_code == 422

    resp = incidents_api.post("/api/incidents", json={"title": "ok", "data_subjects_affected": -5})
    assert resp.status_code == 422


def test_incident_api_patch_full_replacement_and_noop(incidents_api):
    created = incidents_api.post("/api/incidents", json={
        "title": "Patch probe",
        "became_aware_on": "2025-10-03",
        "harm_assessment": "significant_harm",
        "data_subjects_affected": 1200,
        "owner": "Security Team",
    }).json()

    # Full replacement: omitted optional fields reset to null (obligations precedent).
    patched = incidents_api.patch(f"/api/incidents/{created['id']}", json={
        "title": "Patch probe renamed",
    })
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["harm_assessment"] is None       # reset, not kept
    assert body["became_aware_on"] is None
    assert body["data_subjects_affected"] is None
    assert body["owner"] is None

    entries = _audit_entries(incidents_api)
    updated = [e for e in entries if e["entity_type"] == "incident" and e["action"] == "updated"]
    assert len(updated) == 1
    detail = updated[0]["detail"]
    # The diff renders factually: strings quoted, null as 'unset'.
    assert "title: 'Patch probe' → 'Patch probe renamed'" in detail
    assert "harm_assessment: 'significant_harm' → unset" in detail

    # A no-op PATCH writes no audit entry - the log never claims a change that
    # did not happen.
    before = len(_audit_entries(incidents_api))
    noop = incidents_api.patch(f"/api/incidents/{created['id']}", json={
        "title": "Patch probe renamed",
    })
    assert noop.status_code == 200
    assert len(_audit_entries(incidents_api)) == before


def test_incident_api_patch_validates_before_404(incidents_api):
    # Bad payload on an unknown id: 400 (validation), not 404.
    resp = incidents_api.patch("/api/incidents/999999", json={
        "title": "ghost", "harm_assessment": "catastrophic",
    })
    assert resp.status_code == 400

    # Valid payload on an unknown id: 404.
    resp = incidents_api.patch("/api/incidents/999999", json={"title": "ghost"})
    assert resp.status_code == 404


def test_incident_api_delete_audit_and_second_delete_404(incidents_api):
    created = incidents_api.post("/api/incidents", json={"title": "Delete probe"}).json()

    resp = incidents_api.delete(f"/api/incidents/{created['id']}")
    assert resp.status_code == 204

    entries = _audit_entries(incidents_api)
    deleted = [e for e in entries if e["entity_type"] == "incident" and e["action"] == "deleted"]
    assert len(deleted) == 1
    assert "deleted incident 'Delete probe'" in deleted[0]["detail"]

    resp = incidents_api.delete(f"/api/incidents/{created['id']}")
    assert resp.status_code == 404