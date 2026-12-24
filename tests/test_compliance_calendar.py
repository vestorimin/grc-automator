"""Tests for the compliance calendar (v0.19.0, spec docs/specs/compliance-calendar.md).

Covers: engine vocabulary + next-due computation (including day-clamping and
leap-year safety), the `grc calendar` CLI (table, --json, --window filtering,
empty state), and the web API round-trip with audit entries.

Honesty rules under test: cadence/anchor validation rejects bad input with the
full vocabulary in the message; next-due is computed at read time and always
>= today (obligations are never overdue — stated, not hidden); an empty
calendar means "nothing recorded", never "nothing due"; no statutory-deadline
data anywhere.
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
from src.models.db import Obligation, get_session, init_db

# Same "today" convention as the engine/CLI/API: UTC date, not local date.
TODAY = datetime.now(timezone.utc).date()


# ---------------------------------------------------------------------------
# Engine: cadence vocabulary (§3.1)
# ---------------------------------------------------------------------------

def test_validate_cadence_accepts_all_five_and_normalises():
    assert cal.validate_cadence("monthly") == "monthly"
    assert cal.validate_cadence("  ANNUAL ") == "annual"  # strip + lower
    assert set(cal.CADENCES) == {"monthly", "quarterly", "semiannual", "annual", "biennial"}


def test_validate_cadence_rejects_unknown_with_full_vocabulary():
    with pytest.raises(ValueError) as exc:
        cal.validate_cadence("weekly")
    # The message lists every valid option — the operator can fix it without docs.
    for option in cal.CADENCES:
        assert option in str(exc.value)
    assert "weekly" in str(exc.value)


def test_validate_cadence_rejects_null():
    with pytest.raises(ValueError, match="null"):
        cal.validate_cadence(None)


# ---------------------------------------------------------------------------
# Engine: anchor parsing (§3.2) — required, strict ISO, real calendar dates
# ---------------------------------------------------------------------------

def test_parse_anchor_date_accepts_iso():
    assert cal.parse_anchor_date("2025-04-20") == date(2025, 4, 20)
    assert cal.parse_anchor_date(" 2025-04-20 ") == date(2025, 4, 20)


@pytest.mark.parametrize("value", [None, "", "   ", "20/04/2025", "2025-4-20", "20250420"])
def test_parse_anchor_date_rejects_missing_or_malformed(value):
    with pytest.raises(ValueError):
        cal.parse_anchor_date(value)


def test_parse_anchor_date_rejects_impossible_calendar_date():
    with pytest.raises(ValueError, match="not a real calendar date"):
        cal.parse_anchor_date("2025-02-30")


# ---------------------------------------------------------------------------
# Engine: month arithmetic — day-clamping and leap-year safety (§3.2)
# ---------------------------------------------------------------------------

def test_add_months_clamps_day_of_month():
    assert cal._add_months(date(2025, 1, 31), 1) == date(2025, 2, 28)   # non-leap clamp
    assert cal._add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)   # leap-year Feb has 29
    assert cal._add_months(date(2025, 1, 31), 12) == date(2026, 1, 31)  # full year keeps the day


def test_add_months_leap_day_anchor():
    # 29 Feb anchor + 12 months lands on 28 Feb of a non-leap year (clamped).
    assert cal._add_months(date(2024, 2, 29), 12) == date(2025, 2, 28)
    # ... and + 24 months lands on 29 Feb of the next leap year.
    assert cal._add_months(date(2024, 2, 29), 24) == date(2026, 2, 28)  # 2026 is not leap -> clamp
    assert cal._add_months(date(2024, 2, 29), 48) == date(2028, 2, 29)  # 2028 is leap -> kept


def test_next_due_steps_forward_until_today_or_later():
    anchor = date(2025, 1, 31)
    due = cal.next_due(anchor, "monthly", TODAY)
    assert due >= TODAY                      # never in the past (§3.3: never overdue)
    assert (due - TODAY).days <= 31          # monthly cadence lands within one month


def test_next_due_future_anchor_is_its_own_next_due():
    anchor = TODAY + timedelta(days=30)
    assert cal.next_due(anchor, "annual", TODAY) == anchor  # upcoming, nothing skipped


def test_next_due_rejects_unknown_cadence():
    with pytest.raises(ValueError):
        cal.next_due(TODAY, "weekly", TODAY)


# ---------------------------------------------------------------------------
# Engine: document shape (§3.4)
# ---------------------------------------------------------------------------

def _row(id_, cadence, anchor, **extra):
    base = {"id": id_, "title": f"Obligation {id_}", "cadence": cadence,
            "anchor_date": anchor.isoformat()}
    base.update(extra)
    return base


def test_calendar_document_empty_states_nothing_recorded():
    doc = cal.calendar_document([], today=TODAY)
    assert doc["summary"]["total"] == 0
    # All five cadences always present with zero counts — no key is dropped.
    assert set(doc["summary"]["by_cadence"]) == set(cal.CADENCES)
    assert all(count == 0 for count in doc["summary"]["by_cadence"].values())
    assert doc["rows"] == []
    # Overdue is structurally zero and the document says why (§3.3).
    assert doc["summary"]["overdue"] == 0
    assert "never overdue" in doc["summary"]["overdue_note"]
    assert doc["generated_at"].endswith("Z")
    assert "requires review and approval" in doc["disclaimer"]


def test_calendar_document_computes_and_sorts():
    obligations = [
        _row(1, "annual", TODAY - timedelta(days=400)),   # steps forward to near date
        _row(2, "monthly", TODAY + timedelta(days=5)),    # future anchor -> itself
        _row(3, "quarterly", TODAY - timedelta(days=100)),
    ]
    doc = cal.calendar_document(obligations, today=TODAY)
    dues = [r["next_due"] for r in doc["rows"]]
    assert dues == sorted(dues)  # sorted by computed next-due, not insertion order
    for row in doc["rows"]:
        assert date.fromisoformat(row["next_due"]) >= TODAY
        assert row["days_until_due"] == (date.fromisoformat(row["next_due"]) - TODAY).days
        assert row["in_window"] == (row["days_until_due"] <= 30)
    # by_cadence counts every recorded obligation under its normalised cadence.
    assert doc["summary"]["by_cadence"] == {"monthly": 1, "quarterly": 1,
                                            "semiannual": 0, "annual": 1, "biennial": 0}
    assert doc["summary"]["total"] == 3


def test_calendar_document_window_counts():
    obligations = [
        _row(1, "monthly", TODAY + timedelta(days=10)),   # <= 30 and <= 90
        _row(2, "annual", TODAY + timedelta(days=60)),    # <= 90 only
        _row(3, "biennial", TODAY + timedelta(days=400)), # neither
    ]
    doc = cal.calendar_document(obligations, today=TODAY)
    assert doc["summary"]["next_30_days"] == 1
    assert doc["summary"]["next_90_days"] == 2


# ---------------------------------------------------------------------------
# CLI: grc calendar (§4)
# ---------------------------------------------------------------------------

def _invoke(monkeypatch, db_path, args):
    """Invoke the CLI against a throwaway DB (click 8.x CliRunner has no env isolation)."""
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    monkeypatch.setenv("COLUMNS", "1000")  # keep rich from wrapping output lines
    return CliRunner().invoke(cli, args)


def _seed_obligations(monkeypatch, db_path):
    """Create a DB with two obligations at controlled distances from today.

    Future anchors are their own next-due dates, so the distances below are
    exact regardless of when the suite runs.
    """
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    engine = init_db()
    session = get_session(engine)
    try:
        session.add(Obligation(title="Near review", cadence="annual",
                               anchor_date=TODAY + timedelta(days=15)))
        session.add(Obligation(title="Far audit", cadence="monthly",
                               anchor_date=TODAY + timedelta(days=200)))
        session.commit()
    finally:
        session.close()


def test_calendar_cli_table_and_summary(tmp_path, monkeypatch):
    db_path = tmp_path / "cal.db"
    _seed_obligations(monkeypatch, db_path)
    result = _invoke(monkeypatch, db_path, ["calendar"])
    assert result.exit_code == 0, result.output or result.exception
    assert "Obligations: 2 recorded" in result.output
    assert "overdue: 0" in result.output  # stated as structurally zero, never shown as a column
    assert "Near review" in result.output
    # The 200-day obligation falls beyond the default 90-day window.
    assert "Far audit" not in result.output
    assert "1 obligation(s) fall beyond the 90-day window" in result.output


def test_calendar_cli_window_widens_table_but_not_summary(tmp_path, monkeypatch):
    db_path = tmp_path / "cal.db"
    _seed_obligations(monkeypatch, db_path)
    result = _invoke(monkeypatch, db_path, ["calendar", "--window", "300"])
    assert result.exit_code == 0, result.output or result.exception
    assert "Near review" in result.output and "Far audit" in result.output
    # summary.total counts ALL obligations regardless of the window filter.
    assert "Obligations: 2 recorded" in result.output


def test_calendar_cli_json_document(tmp_path, monkeypatch):
    db_path = tmp_path / "cal.db"
    _seed_obligations(monkeypatch, db_path)
    result = _invoke(monkeypatch, db_path, ["calendar", "--json"])
    assert result.exit_code == 0, result.output or result.exception
    doc = json.loads(result.output)
    assert doc["generated_at"].endswith("Z")
    assert set(doc["summary"]["by_cadence"]) == set(cal.CADENCES)
    dues = [r["next_due"] for r in doc["rows"]]
    assert dues == sorted(dues)
    near = next(r for r in doc["rows"] if r["title"] == "Near review")
    assert near["days_until_due"] == 15
    assert near["in_window"] is True


def test_calendar_cli_empty_calendar_is_honest(tmp_path, monkeypatch):
    db_path = tmp_path / "cal.db"
    result = _invoke(monkeypatch, db_path, ["calendar"])
    assert result.exit_code == 0, result.output or result.exception
    # "Nothing recorded", never "nothing due" — and the no-statutory-deadlines note.
    assert "No obligations recorded." in result.output
    assert "never infers statutory deadlines" in result.output


def test_calendar_cli_rejects_non_positive_window(tmp_path, monkeypatch):
    db_path = tmp_path / "cal.db"
    result = _invoke(monkeypatch, db_path, ["calendar", "--window", "0"])
    assert result.exit_code == 2  # click BadParameter
    assert "window" in result.output.lower()


# ---------------------------------------------------------------------------
# API (spec §5): isolated DB; _state cleared so module order cannot leak engines
# ---------------------------------------------------------------------------

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture(scope="module")
def calendar_api():
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_calendar_api_")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(Path(tmp_dir) / "calendar_test.db")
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


def test_calendar_api_empty_document(calendar_api):
    doc = calendar_api.get("/api/calendar").json()
    assert doc["summary"]["total"] == 0
    assert set(doc["summary"]["by_cadence"]) == set(cal.CADENCES)
    assert doc["rows"] == []
    assert doc["summary"]["overdue"] == 0


def test_calendar_api_create_round_trip(calendar_api):
    payload = {
        "title": "Annual policy review",
        "description": "Re-approve the information security policy.",
        "framework": "iso27001",
        "cadence": "ANNUAL",  # engine normalises case on write
        "anchor_date": "2025-04-20",
        "owner": "Security Team",
    }
    resp = calendar_api.post("/api/calendar/obligations", json=payload)
    assert resp.status_code == 201
    created = resp.json()
    assert created["cadence"] == "annual"  # normalised, not stored raw
    assert created["anchor_date"] == "2025-04-20"

    doc = calendar_api.get("/api/calendar").json()
    row = next(r for r in doc["rows"] if r["id"] == created["id"])
    assert date.fromisoformat(row["next_due"]) >= TODAY  # computed at read time, never stored
    assert "next_due" not in created  # derived fields are not persisted or echoed on write

    entries = [e for e in _audit_entries(calendar_api) if e["entity_type"] == "obligation"]
    assert any(e["action"] == "created" and "Annual policy review" in e["detail"]
               for e in entries)


def test_calendar_api_rejects_bad_values_with_vocabulary(calendar_api):
    resp = calendar_api.post("/api/calendar/obligations", json={
        "title": "Bad cadence", "cadence": "weekly", "anchor_date": "2025-01-01"})
    assert resp.status_code == 400
    for option in cal.CADENCES:
        assert option in resp.json()["detail"]

    resp = calendar_api.post("/api/calendar/obligations", json={
        "title": "Bad anchor", "cadence": "annual", "anchor_date": "not-a-date"})
    assert resp.status_code == 400

    resp = calendar_api.post("/api/calendar/obligations", json={
        "title": "   ", "cadence": "annual", "anchor_date": "2025-01-01"})
    assert resp.status_code == 400


def test_calendar_api_patch_full_replacement(calendar_api):
    created = calendar_api.post("/api/calendar/obligations", json={
        "title": "Patch target", "description": "kept?", "framework": "iso27001",
        "cadence": "annual", "anchor_date": "2025-04-20", "owner": "Someone",
        "notes": "kept?"}).json()

    # Full-replacement PATCH (same semantics as risks/actions): omitted optional
    # fields reset to null; required fields must be present on every write.
    resp = calendar_api.patch(f"/api/calendar/obligations/{created['id']}", json={
        "title": "Patch target renamed", "cadence": "quarterly",
        "anchor_date": "2025-10-15"})
    assert resp.status_code == 200
    patched = resp.json()
    assert patched["description"] is None
    assert patched["framework"] is None
    assert patched["owner"] is None
    assert patched["notes"] is None
    assert patched["cadence"] == "quarterly"

    entries = [e for e in _audit_entries(calendar_api)
               if e["entity_type"] == "obligation" and e["action"] == "updated"]
    diffs = "; ".join(e["detail"] for e in entries)
    assert "Patch target renamed" in diffs
    assert "owner: 'Someone' → unset" in diffs  # diff records actual changes only


def test_calendar_api_patch_unchanged_writes_no_audit(calendar_api):
    created = calendar_api.post("/api/calendar/obligations", json={
        "title": "No-op patch", "cadence": "monthly", "anchor_date": "2025-12-01"}).json()
    before = len([e for e in _audit_entries(calendar_api)
                  if e["entity_type"] == "obligation" and e["action"] == "updated"])
    resp = calendar_api.patch(f"/api/calendar/obligations/{created['id']}", json={
        "title": "No-op patch", "cadence": "monthly", "anchor_date": "2025-12-01"})
    assert resp.status_code == 200
    after = len([e for e in _audit_entries(calendar_api)
                 if e["entity_type"] == "obligation" and e["action"] == "updated"])
    assert before == after  # identical values record nothing


def test_calendar_api_validation_runs_before_existence_check(calendar_api):
    # Bad payload on an unknown id is a 400, not a 404 (risks/actions precedent).
    resp = calendar_api.patch("/api/calendar/obligations/999999", json={
        "title": "Ghost", "cadence": "weekly", "anchor_date": "2025-01-01"})
    assert resp.status_code == 400

    resp = calendar_api.patch("/api/calendar/obligations/999999", json={
        "title": "Ghost", "cadence": "annual", "anchor_date": "2025-01-01"})
    assert resp.status_code == 404


def test_calendar_api_delete_is_idempotent_guarded(calendar_api):
    created = calendar_api.post("/api/calendar/obligations", json={
        "title": "Delete me", "cadence": "biennial", "anchor_date": "2025-06-01"}).json()
    resp = calendar_api.delete(f"/api/calendar/obligations/{created['id']}")
    assert resp.status_code == 204
    entries = [e for e in _audit_entries(calendar_api)
               if e["entity_type"] == "obligation" and e["action"] == "deleted"]
    assert any("Delete me" in e["detail"] for e in entries)  # title captured before delete

    resp = calendar_api.delete(f"/api/calendar/obligations/{created['id']}")
    assert resp.status_code == 404


def test_calendar_api_oversized_fields_rejected(calendar_api):
    resp = calendar_api.post("/api/calendar/obligations", json={
        "title": "x" * 301, "cadence": "annual", "anchor_date": "2025-01-01"})
    assert resp.status_code == 422  # Pydantic max_length mirrors column widths

    resp = calendar_api.post("/api/calendar/obligations", json={
        "title": "ok", "framework": "f" * 51, "cadence": "annual",
        "anchor_date": "2025-01-01"})
    assert resp.status_code == 422

    resp = calendar_api.post("/api/calendar/obligations", json={
        "title": "ok", "owner": "o" * 201, "cadence": "annual",
        "anchor_date": "2025-01-01"})
    assert resp.status_code == 422