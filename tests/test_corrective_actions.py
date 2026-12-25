"""Tests for corrective-action tracking (v0.9.0).

Covers: the engine (src/engines/corrective_actions.py), the three renderers
(src/engines/action_report.py), the API endpoints, and the `actions` /
`action-export` CLI commands. Spec: docs/specs/corrective-actions.md (§10 test plan).

Honesty rules under test: overdue is computed at read time from two recorded
fields (due_date, status) and never stored - completed/cancelled actions are
never flagged however old their due date; owners/due dates/completion are
recorded human acts the tool tracks, never infers; PATCH full-replacement makes
clearing owner/due_date a supported honest operation; missing fields get empty
cells in CSV and explicit parenthesised markers in PDF/DOCX; exports are
read-only projections that invent nothing.
"""

import csv
import io
import json
import os
import re
import tempfile
import zipfile
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.cli import cli
from src.engines import action_report, corrective_actions
from src.models.db import Assessment, CorrectiveAction, RiskEntry, init_db


# ---------------------------------------------------------------------------
# Engine (spec §5): pure functions, `_action_payload`-shaped inputs
# ---------------------------------------------------------------------------

def _payload(**overrides):
    """An `_action_payload`-shaped dict — the only input shape the engine accepts."""
    base = {
        "id": 1,
        "risk_id": 10,
        "risk_title": "Baseline risk",
        "title": "Baseline action",
        "description": None,
        "owner": None,
        "due_date": None,
        "status": "open",
        "overdue": False,
        "source_assessment_id": None,
        "source_control_id": None,
        "created_at": "2026-12-23T00:00:00",
    }
    base.update(overrides)
    return base


def test_status_validation_normalises_and_rejects():
    assert corrective_actions.validate_action_status("  OPEN ") == "open"
    assert corrective_actions.validate_action_status("In_Progress") == "in_progress"

    with pytest.raises(ValueError) as excinfo:
        corrective_actions.validate_action_status("done")
    # The error must list the full vocabulary, not just reject.
    assert "open, in_progress, completed, cancelled" in str(excinfo.value)

    with pytest.raises(ValueError):
        corrective_actions.validate_action_status(None)


def test_due_date_parsing_is_strict_iso():
    assert corrective_actions.parse_due_date("2026-12-23") == date(2026, 12, 23)
    assert corrective_actions.parse_due_date(None) is None
    assert corrective_actions.parse_due_date("   ") is None  # blank = no due date set

    for bad in ("23-12-2026", "2026/12/23", "tomorrow", "20261223"):
        with pytest.raises(ValueError):
            corrective_actions.parse_due_date(bad)

    # Shape-valid but not a real calendar date: never silently stored as NULL.
    with pytest.raises(ValueError):
        corrective_actions.parse_due_date("2026-02-30")


def test_overdue_matrix():
    """Spec §3.3: past due date AND active status; nothing else flags overdue."""
    today = date(2026, 12, 23)
    past = date(2026, 12, 22)
    future = date(2026, 12, 24)

    assert corrective_actions.is_overdue(past, "open", today) is True
    assert corrective_actions.is_overdue(past, "in_progress", today) is True
    # Completed/cancelled are never overdue however old the due date.
    assert corrective_actions.is_overdue(past, "completed", today) is False
    assert corrective_actions.is_overdue(past, "cancelled", today) is False
    assert corrective_actions.is_overdue(None, "open", today) is False
    assert corrective_actions.is_overdue(future, "open", today) is False
    # Due today is not yet overdue (strictly past).
    assert corrective_actions.is_overdue(today, "open", today) is False


def test_summarize_zero_fills_and_counts():
    empty = corrective_actions.summarize([])
    assert empty["total"] == 0
    assert empty["by_status"] == {option: 0 for option in corrective_actions.ACTION_STATUSES}
    assert empty["overdue"] == 0
    assert empty["without_due_date"] == 0

    past = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    actions = [
        _payload(status="open", due_date=None),            # open, no due date
        _payload(id=2, status="in_progress", due_date=past),   # overdue
        _payload(id=3, status="completed", due_date=past),     # never overdue
        _payload(id=4, status="cancelled"),                     # neither
    ]
    summary = corrective_actions.summarize(actions)
    assert summary["total"] == 4
    assert summary["by_status"] == {"open": 1, "in_progress": 1, "completed": 1, "cancelled": 1}
    assert summary["overdue"] == 1
    # Both undated rows are surfaced regardless of status (id=1 open, id=4
    # cancelled) - "never hidden" has no status exemption.
    assert summary["without_due_date"] == 2


def test_document_shape_and_scope_provenance():
    doc = corrective_actions.action_document([])
    assert set(doc) == {"generated_at", "scope", "summary", "rows", "disclaimer"}
    assert doc["generated_at"].endswith("Z")
    assert doc["scope"] is None  # whole set: no filter provenance recorded
    assert doc["summary"]["total"] == 0
    assert doc["rows"] == []
    assert doc["disclaimer"] == corrective_actions.DISCLAIMER
    assert "working draft" in doc["disclaimer"]

    # A filtered document must never look like the whole set.
    filtered = corrective_actions.action_document([_payload()], scope_assessment_id=7)
    assert filtered["scope"] == {"assessment_id": 7}


# ---------------------------------------------------------------------------
# Renderers (spec §6): CSV strictly tabular, PDF/DOCX with honest markers
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def action_doc():
    """Three rows covering every honesty case the renderers must surface."""
    past = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    actions = [
        # Complete row: everything recorded, past due + open -> overdue.
        _payload(id=1, title="Roll out MFA on treasury desk",
                 description="Enable MFA for all treasury staff accounts.",
                 owner="Khesvin", due_date=past, status="open", overdue=True),
        # Honesty trio: nothing recorded beyond the title; completed -> never overdue.
        _payload(id=2, title="Legacy backup window review", status="completed", overdue=False),
        # Partial row: description recorded, no owner/due date.
        _payload(id=3, title="Document risk acceptance criteria",
                 description="Write down the acceptance thresholds.",
                 status="in_progress", overdue=False),
    ]
    return corrective_actions.action_document(actions)


def test_render_csv_header_and_cell_rules(action_doc):
    text = action_report.render_csv(action_doc)
    reader = csv.DictReader(io.StringIO(text))
    assert reader.fieldnames == action_report.CSV_COLUMNS
    rows = {int(r["id"]): r for r in reader}
    assert len(rows) == 3

    complete = rows[1]
    assert complete["owner"] == "Khesvin"
    # due_date cell holds a real ISO calendar date (yesterday -> past due + open).
    # Equality against the same UTC-based yesterday the fixture used: robust across
    # year boundaries, unlike comparing against created_at's year.
    assert date.fromisoformat(complete["due_date"]) == datetime.now(timezone.utc).date() - timedelta(days=1)
    assert complete["overdue"] == "true"  # literal true/false, never a marker

    bare = rows[2]
    # Genuinely missing values are empty cells — never a placeholder like "n/a".
    assert bare["description"] == ""
    assert bare["owner"] == ""
    assert bare["due_date"] == ""
    assert bare["source_assessment_id"] == ""
    assert bare["source_control_id"] == ""
    assert bare["overdue"] == "false"

    # Round-trip: the CSV parses back to exactly the recorded rows.
    assert [r["title"] for r in csv.DictReader(io.StringIO(text))] == [
        "Roll out MFA on treasury desk",
        "Legacy backup window review",
        "Document risk acceptance criteria",
    ]


def test_render_pdf_magic_pagination_and_marker_helpers(action_doc):
    data = action_report.render_pdf(action_doc)
    assert data.startswith(b"%PDF")

    # Pagination regression guard: many rows cannot fit one A4 page; plain cell()
    # does not auto-break, so the renderer must break explicitly (SoA pattern).
    many = corrective_actions.action_document([
        _payload(id=i, title=f"Row {i}", description="x" * 120) for i in range(40)
    ])
    pages = len(re.findall(rb"/Type\s*/Page(?![s])", action_report.render_pdf(many)))
    assert pages >= 2, f"expected multi-page PDF, got {pages} page(s)"

    rows = {r["id"]: r for r in action_doc["rows"]}

    # Audit text survives the sub-cell path in full (multi_cell wraps, never clips).
    long_desc = "Long description. " * 20  # > 200 chars
    row = dict(rows[1], description=long_desc)
    assert long_desc in action_report._subcell_text(row)

    # Honest markers appear only for genuinely missing fields, joined with U+00B7.
    bare = action_report._subcell_text(rows[2])
    assert "(no owner recorded)" in bare
    assert "(no due date set)" in bare
    assert "(no description recorded)" in bare
    partial = action_report._subcell_text(rows[3])
    assert "(no owner recorded)" in partial
    assert "Write down the acceptance thresholds." in partial
    complete_sub = action_report._subcell_text(rows[1])
    assert complete_sub == "Enable MFA for all treasury staff accounts."  # no markers

    # Due cell: ISO date, overdue suffix only on active+past rows, (none) otherwise.
    assert action_report._due_cell(rows[1]).endswith(" (overdue)")
    assert action_report._due_cell(rows[3]) == "(none)"


def test_render_docx_contains_disclaimer_and_markers(action_doc):
    data = action_report.render_docx(action_doc)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "working draft" in xml
    assert corrective_actions.DISCLAIMER[:40] in xml
    # Status vocabulary renders verbatim; missing fields carry their markers.
    assert "in_progress" in xml
    assert "(no owner recorded)" in xml
    assert "(no due date set)" in xml
    assert "(no description recorded)" in xml


# ---------------------------------------------------------------------------
# API endpoints (spec §7): isolated DB; _state cleared so module order cannot leak engines
# ---------------------------------------------------------------------------

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture(scope="module")
def action_api():
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_corrective_actions_api_")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(Path(tmp_dir) / "corrective_actions_test.db")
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


def _create_assessment(action_api, name, framework="iso27001"):
    resp = action_api.post("/api/assessments", json={"name": name, "framework": framework})
    assert resp.status_code == 201
    return resp.json()


@pytest.fixture(scope="module")
def seeded(action_api):
    """ISO-linked risk with two actions (one overdue, one completed-past-due),
    a standalone risk with a bare action, and an assessment with no risks."""
    iso = _create_assessment(action_api, "Actions ISO baseline")
    empty = _create_assessment(action_api, "Actions no-risks baseline")

    r1 = action_api.post("/api/risks", json={
        "title": "Phishing exposure on finance desk",
        "description": "Repeat phishing attempts target the treasury desk.",
        "owner": "Khesvin",
        "inherent_likelihood": 4, "inherent_impact": 4,
        "assessment_id": iso["id"], "control_id": "A.5.1",
        "treatment": "mitigate",
        "treatment_rationale": "Awareness programme + MFA rollout planned.",
    })
    assert r1.status_code == 201
    r2 = action_api.post("/api/risks", json={
        "title": "Standalone register item",
        "inherent_likelihood": 3, "inherent_impact": 3,
    })
    assert r2.status_code == 201

    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    a1 = action_api.post(f"/api/risks/{r1.json()['id']}/actions", json={
        "title": "Roll out MFA on treasury desk",
        "description": "Enable MFA for all treasury staff accounts.",
        "owner": "Khesvin",
        "due_date": yesterday,  # past + open -> overdue at read time
        "status": "open",
    })
    assert a1.status_code == 201
    a2 = action_api.post(f"/api/risks/{r1.json()['id']}/actions", json={
        "title": "Legacy backup window review",
        "owner": "Meera",
        "due_date": yesterday,  # past but completed -> never overdue
        "status": "completed",
    })
    assert a2.status_code == 201
    a3 = action_api.post(f"/api/risks/{r2.json()['id']}/actions", json={
        "title": "Document risk acceptance criteria",
        # no description, owner or due date — the honesty-marker case
    })
    assert a3.status_code == 201

    return {"iso": iso, "empty": empty,
            "r1": r1.json(), "r2": r2.json(),
            "a1": a1.json(), "a2": a2.json(), "a3": a3.json()}


def test_action_payload_shape_and_computed_overdue(action_api, seeded):
    """POST 201 returns the full §5.1 payload: computed overdue + parent context."""
    payload = seeded["a1"]
    for key in ("id", "risk_id", "risk_title", "title", "description", "owner",
                "due_date", "status", "overdue", "source_assessment_id",
                "source_control_id", "created_at"):
        assert key in payload, key
    # Parent-risk context resolved so every payload stands alone for auditors.
    assert payload["risk_title"] == seeded["r1"]["title"]
    assert payload["source_assessment_id"] == seeded["iso"]["id"]
    assert payload["source_control_id"] == "A.5.1"
    # Overdue is computed, not stored: yesterday + open -> True; completed -> False.
    assert payload["overdue"] is True
    assert seeded["a2"]["overdue"] is False


def test_post_validation_errors(action_api, seeded):
    risk_id = seeded["r1"]["id"]

    blank = action_api.post(f"/api/risks/{risk_id}/actions", json={"title": "   "})
    assert blank.status_code == 400
    assert blank.json()["detail"] == "Action title is required"

    bad_status = action_api.post(f"/api/risks/{risk_id}/actions",
                                 json={"title": "x", "status": "done"})
    assert bad_status.status_code == 400
    assert "open, in_progress, completed, cancelled" in bad_status.json()["detail"]

    bad_due = action_api.post(f"/api/risks/{risk_id}/actions",
                              json={"title": "x", "due_date": "23-12-2026"})
    assert bad_due.status_code == 400
    assert "YYYY-MM-DD" in bad_due.json()["detail"]

    # Shape-valid but not a real calendar date is rejected too.
    fake_due = action_api.post(f"/api/risks/{risk_id}/actions",
                               json={"title": "x", "due_date": "2026-02-30"})
    assert fake_due.status_code == 400


def test_unknown_risk_404_on_per_risk_endpoints(action_api):
    resp = action_api.get("/api/risks/9999/actions")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Risk 9999 not found"

    resp = action_api.post("/api/risks/9999/actions", json={"title": "x"})
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Risk 9999 not found"


def test_list_risk_actions_returns_attached_only(action_api, seeded):
    resp = action_api.get(f"/api/risks/{seeded['r1']['id']}/actions")
    assert resp.status_code == 200
    ids = {row["id"] for row in resp.json()}
    assert ids == {seeded["a1"]["id"], seeded["a2"]["id"]}  # a3 belongs to r2


def test_patch_full_replacement_clears_omitted_fields(action_api):
    """§7.4: PATCH is full-replacement — clearing owner/due_date is an honest
    operation, not a gap to paper over. Uses its own rows so `seeded` stays intact."""
    risk = action_api.post("/api/risks", json={
        "title": "[patch-test] temp risk", "inherent_likelihood": 3, "inherent_impact": 3,
    })
    rid = risk.json()["id"]
    created = action_api.post(f"/api/risks/{rid}/actions", json={
        "title": "Original title", "description": "Original description",
        "owner": "Khesvin", "due_date": "2027-01-15", "status": "open",
    })
    assert created.status_code == 201

    patched = action_api.patch(f"/api/actions/{created.json()['id']}",
                               json={"title": "Renamed", "status": "in_progress"})
    assert patched.status_code == 200
    body = patched.json()
    assert body["title"] == "Renamed"
    assert body["status"] == "in_progress"
    # Omitted fields reset to null — the stored state honestly reflects the edit.
    assert body["owner"] is None
    assert body["due_date"] is None
    assert body["description"] is None
    assert body["overdue"] is False  # no due date -> never overdue

    # Cleanup: PATCH replaced fields but the row is still attached, so the guard
    # would 409 a bare risk delete - drop the action first or leak rows into
    # later module-scoped tests.
    assert action_api.delete(f"/api/actions/{body['id']}").status_code == 204
    assert action_api.delete(f"/api/risks/{rid}").status_code == 204


def test_patch_validation_and_unknown_id(action_api, seeded):
    bad = action_api.patch(f"/api/actions/{seeded['a3']['id']}",
                           json={"title": "x", "status": "done"})
    assert bad.status_code == 400

    missing = action_api.patch("/api/actions/9999", json={"title": "x"})
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Corrective action 9999 not found"


def test_delete_action_204_then_404(action_api):
    risk = action_api.post("/api/risks", json={
        "title": "[delete-test] temp risk", "inherent_likelihood": 3, "inherent_impact": 3,
    })
    rid = risk.json()["id"]
    created = action_api.post(f"/api/risks/{rid}/actions", json={"title": "temp"})
    aid = created.json()["id"]

    assert action_api.delete(f"/api/actions/{aid}").status_code == 204
    assert action_api.delete(f"/api/actions/{aid}").status_code == 404
    assert action_api.delete(f"/api/risks/{rid}").status_code == 204


def test_risk_delete_guard_blocks_while_actions_attached(action_api):
    """§7.3: no ORM cascade — attached actions block risk deletion with 409 so
    the audit trail stays explicit; 204 once they are deleted."""
    risk = action_api.post("/api/risks", json={
        "title": "[guard-test] temp risk", "inherent_likelihood": 3, "inherent_impact": 3,
    })
    rid = risk.json()["id"]
    created = action_api.post(f"/api/risks/{rid}/actions", json={"title": "temp"})
    aid = created.json()["id"]

    blocked = action_api.delete(f"/api/risks/{rid}")
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert "1 corrective action(s)" in detail  # the count is stated, not hidden
    assert "delete them first" in detail

    assert action_api.delete(f"/api/actions/{aid}").status_code == 204
    assert action_api.delete(f"/api/risks/{rid}").status_code == 204


def test_global_list_filter_by_assessment(action_api, seeded):
    resp = action_api.get(f"/api/corrective-actions?assessment_id={seeded['iso']['id']}")
    assert resp.status_code == 200
    ids = {row["id"] for row in resp.json()}
    assert ids == {seeded["a1"]["id"], seeded["a2"]["id"]}  # a3's risk is unlinked

    whole = action_api.get("/api/corrective-actions")
    assert {row["id"] for row in whole.json()} == {
        seeded["a1"]["id"], seeded["a2"]["id"], seeded["a3"]["id"],
    }


def test_unknown_assessment_404_on_every_global_endpoint(action_api):
    """A typo'd id must never silently return an empty list or document."""
    paths = ("", "/document", ".csv", ".pdf", ".docx")
    for path in paths:
        resp = action_api.get(f"/api/corrective-actions{path}?assessment_id=9999")
        assert resp.status_code == 404, path
        assert resp.json()["detail"] == "Assessment 9999 not found"


def test_empty_filter_is_200_with_total_zero(action_api, seeded):
    """An assessment with no linked risks is an honest empty document, not an error."""
    doc = action_api.get(f"/api/corrective-actions/document?assessment_id={seeded['empty']['id']}").json()
    assert doc["summary"]["total"] == 0
    assert doc["rows"] == []
    assert doc["scope"] == {"assessment_id": seeded["empty"]["id"]}


def test_document_json_shape(action_api, seeded):
    doc = action_api.get("/api/corrective-actions/document").json()
    assert set(doc) == {"generated_at", "scope", "summary", "rows", "disclaimer"}
    assert doc["generated_at"].endswith("Z")
    assert doc["scope"] is None
    assert "working draft" in doc["disclaimer"]

    s = doc["summary"]
    assert s["total"] == 3
    # a3 was POSTed without a status -> ActionIn/model default "open".
    assert s["by_status"] == {"open": 2, "in_progress": 0, "completed": 1, "cancelled": 0}
    assert s["overdue"] == 1          # a1: past due + open
    assert s["without_due_date"] == 1  # a3: surfaced, never hidden


# QA FIX-5: footer extraction helpers. fpdf2 compresses page content streams,
# so the attribution line is only visible after zlib-decoding each stream;
# DOCX stores body text as UTF-8 XML inside the zip container.
def _pdf_has_footer(pdf: bytes) -> bool:
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", pdf, re.DOTALL):
        try:
            dec = zlib.decompress(m.group(1))
        except zlib.error:
            continue
        if "Framework content" in dec.decode("latin-1", errors="replace"):
            return True
    return False


def _docx_has_footer(docx: bytes) -> bool:
    with zipfile.ZipFile(io.BytesIO(docx)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    return "Framework content" in xml


def test_file_endpoints_content_types_and_filenames(action_api, seeded):
    r = action_api.get("/api/corrective-actions.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert 'filename="corrective_actions.csv"' in r.headers["content-disposition"]

    r = action_api.get("/api/corrective-actions.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert 'filename="corrective_actions.pdf"' in r.headers["content-disposition"]
    # QA FIX-5: whole-register export cites no single framework -> no footer.
    assert not _pdf_has_footer(r.content)

    r = action_api.get("/api/corrective-actions.docx")
    assert r.status_code == 200
    assert "wordprocessingml" in r.headers["content-type"]
    assert r.content.startswith(b"PK")
    assert 'filename="corrective_actions.docx"' in r.headers["content-disposition"]
    assert not _docx_has_footer(r.content)

    # Filtered filename records the scope (no date stamp in HTTP filenames).
    r = action_api.get(f"/api/corrective-actions.csv?assessment_id={seeded['iso']['id']}")
    expected = f'filename="corrective_actions_assessment{seeded["iso"]["id"]}.csv"'
    assert expected in r.headers["content-disposition"]

    # QA FIX-5: assessment-scoped PDF/DOCX cite the framework -> attribution
    # footer present; CSV stays strictly tabular (no banner row).
    aid = seeded["iso"]["id"]
    r = action_api.get(f"/api/corrective-actions.pdf?assessment_id={aid}")
    assert r.status_code == 200
    assert _pdf_has_footer(r.content)

    r = action_api.get(f"/api/corrective-actions.docx?assessment_id={aid}")
    assert r.status_code == 200
    assert _docx_has_footer(r.content)

    r = action_api.get(f"/api/corrective-actions.csv?assessment_id={aid}")
    assert "Framework content" not in r.text


# ---------------------------------------------------------------------------
# CLI (spec §8): actions table/JSON, filters, exit codes; action-export formats
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def cli_env():
    """Throwaway DB: one ISO assessment with a decided risk and a standalone."""
    tmp_dir = tempfile.mkdtemp(prefix="grc_corrective_actions_cli_")
    db_path = str(Path(tmp_dir) / "corrective_actions_cli.db")
    engine = init_db(create_engine(f"sqlite:///{db_path}"))
    session = sessionmaker(bind=engine)()
    assessment = Assessment(name="Actions baseline", framework="iso27001")
    session.add(assessment)
    session.commit()
    aid = assessment.id
    risk = RiskEntry(title="Phishing exposure on finance desk",
                     description="Repeat phishing attempts target the treasury desk.",
                     owner="Khesvin", inherent_likelihood=4, inherent_impact=4,
                     assessment_id=aid, control_id="A.5.1",
                     treatment="mitigate", treatment_rationale="Awareness programme.")
    session.add(risk)
    session.commit()
    rid = risk.id
    standalone = RiskEntry(title="Standalone register item",
                           inherent_likelihood=3, inherent_impact=3)
    session.add(standalone)
    session.commit()

    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    session.add_all([
        CorrectiveAction(risk_id=rid, title="Roll out MFA on treasury desk",
                         description="Enable MFA for all treasury staff accounts.",
                         owner="Khesvin",
                         due_date=date.fromisoformat(yesterday), status="open"),
        CorrectiveAction(risk_id=rid, title="Legacy backup window review",
                         owner="Meera",
                         due_date=date.fromisoformat(yesterday), status="completed"),
        CorrectiveAction(risk_id=standalone.id, title="Document risk acceptance criteria"),
    ])
    session.commit()
    session.close()
    workdir = Path(tmp_dir) / "cwd"
    workdir.mkdir()
    return {"db": db_path, "aid": aid, "rid": rid, "workdir": workdir}


def _invoke(env, monkeypatch, args, in_workdir=False):
    """Invoke the CLI against the throwaway DB. click 8.x CliRunner has no cwd
    isolation, so chdir around invokes that depend on the working directory."""
    monkeypatch.setenv("GRC_DB_PATH", env["db"])
    monkeypatch.setenv("COLUMNS", "1000")  # keep rich from wrapping JSON lines
    runner = CliRunner()
    if not in_workdir:
        return runner.invoke(cli, args)
    # Isolate file-format tests: a previous test's export must not pollute globs.
    for stale in env["workdir"].glob("corrective_actions_*"):
        stale.unlink()
    old = os.getcwd()
    os.chdir(env["workdir"])
    try:
        return runner.invoke(cli, args)
    finally:
        os.chdir(old)


def test_cli_actions_table_shows_overdue_marker(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["actions"])
    assert result.exit_code == 0, result.output or result.exception
    assert "Corrective actions (3)" in result.output
    assert "Roll out MFA on treasury desk" in result.output
    assert "(overdue)" in result.output  # past due + open only
    # Completed-past-due row must NOT carry the marker; missing owner renders as em-dash.
    assert result.output.count("(overdue)") == 1


def test_cli_actions_json(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["actions", "--json"])
    assert result.exit_code == 0, result.output or result.exception
    rows = json.loads(result.output)
    assert len(rows) == 3
    by_title = {r["title"]: r for r in rows}
    mfa = by_title["Roll out MFA on treasury desk"]
    assert mfa["overdue"] is True
    assert mfa["source_assessment_id"] == cli_env["aid"]
    assert mfa["source_control_id"] == "A.5.1"
    assert by_title["Legacy backup window review"]["overdue"] is False
    bare = by_title["Document risk acceptance criteria"]
    assert bare["owner"] is None and bare["due_date"] is None


def test_cli_actions_filters(cli_env, monkeypatch):
    by_risk = _invoke(cli_env, monkeypatch, ["actions", "--risk", str(cli_env["rid"]), "--json"])
    assert by_risk.exit_code == 0, by_risk.output or by_risk.exception
    assert len(json.loads(by_risk.output)) == 2

    by_assessment = _invoke(cli_env, monkeypatch,
                            ["actions", "--assessment", str(cli_env["aid"]), "--json"])
    assert by_assessment.exit_code == 0, by_assessment.output or by_assessment.exception
    assert len(json.loads(by_assessment.output)) == 2


def test_cli_actions_unknown_ids_exit_1(cli_env, monkeypatch):
    bad_risk = _invoke(cli_env, monkeypatch, ["actions", "--risk", "9999"])
    assert bad_risk.exit_code == 1
    assert "not found" in bad_risk.output

    bad_assessment = _invoke(cli_env, monkeypatch, ["actions", "--assessment", "9999"])
    assert bad_assessment.exit_code == 1
    assert "not found" in bad_assessment.output


def test_cli_action_export_json_default(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["action-export"])
    assert result.exit_code == 0, result.output or result.exception
    doc = json.loads(result.output)
    assert doc["scope"] is None
    assert doc["summary"]["total"] == 3
    assert doc["summary"]["overdue"] == 1
    assert "working draft" in doc["disclaimer"]


def test_cli_action_export_summary_flag(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["action-export", "--summary"])
    assert result.exit_code == 0, result.output or result.exception
    assert "Total actions" in result.output
    assert "Overdue (active + past due)" in result.output
    assert "generated_at" not in result.output  # summary only, no document body


def test_cli_action_export_csv_default_filename(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["action-export", "--format", "csv"], in_workdir=True)
    assert result.exit_code == 0, result.output or result.exception
    csvs = sorted(cli_env["workdir"].glob("corrective_actions_*.csv"))
    assert len(csvs) == 1, csvs
    # Default name without --assessment: corrective_actions_<YYYYMMDD>.csv
    assert re.match(r"corrective_actions_\d{8}\.csv$", csvs[0].name)
    rows = list(csv.DictReader(io.StringIO(csvs[0].read_text(encoding="utf-8"))))
    assert len(rows) == 3
    overdue_row = next(r for r in rows if r["title"] == "Roll out MFA on treasury desk")
    assert overdue_row["overdue"] == "true"


def test_cli_action_export_assessment_filter_uses_slug_filename(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch,
                     ["action-export", "--assessment", str(cli_env["aid"]), "--format", "csv"],
                     in_workdir=True)
    assert result.exit_code == 0, result.output or result.exception
    csvs = sorted(cli_env["workdir"].glob("corrective_actions_*.csv"))
    assert len(csvs) == 1, csvs
    # Default name with --assessment: corrective_actions_<slug(name)>_<YYYYMMDD>.csv
    assert re.match(r"corrective_actions_actions_baseline_\d{8}\.csv$", csvs[0].name)
    rows = list(csv.DictReader(io.StringIO(csvs[0].read_text(encoding="utf-8"))))
    assert len(rows) == 2  # only the linked risk's actions


def test_cli_action_export_pdf_custom_out(cli_env, monkeypatch):
    out = cli_env["workdir"] / "custom.pdf"
    result = _invoke(cli_env, monkeypatch,
                     ["action-export", "--format", "pdf", "--out", str(out)])
    assert result.exit_code == 0, result.output or result.exception
    assert out.read_bytes().startswith(b"%PDF")


def test_cli_action_export_docx_contains_disclaimer(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["action-export", "--format", "docx"], in_workdir=True)
    assert result.exit_code == 0, result.output or result.exception
    docxs = sorted(cli_env["workdir"].glob("corrective_actions_*.docx"))
    assert len(docxs) == 1, docxs
    with zipfile.ZipFile(docxs[0]) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "working draft" in xml
    # QA FIX-5: whole register (no --assessment) cites no framework -> no footer.
    assert not _docx_has_footer(docxs[0].read_bytes())


def test_cli_action_export_pdf_assessment_carries_footer(cli_env, monkeypatch):
    """QA FIX-5: --assessment scopes a known catalog -> attribution footer."""
    out = cli_env["workdir"] / "scoped.pdf"
    result = _invoke(cli_env, monkeypatch,
                     ["action-export", "--assessment", str(cli_env["aid"]),
                      "--format", "pdf", "--out", str(out)])
    assert result.exit_code == 0, result.output or result.exception
    assert _pdf_has_footer(out.read_bytes())


def test_cli_action_export_unknown_assessment_exits_1(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["action-export", "--assessment", "9999"])
    assert result.exit_code == 1, result.output
    assert "not found" in result.output