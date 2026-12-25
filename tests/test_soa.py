"""Tests for the Statement of Applicability generator (v0.6.0).

Covers: engine decision semantics (spec §4), the rationale column migration
(db.py `_migrate`), the three renderers (soa_report), the four API endpoints,
and the `soa` CLI command (spec §8). Spec: docs/specs/soa-generator.md.
"""

import csv
import io
import json
import os
import re
import tempfile
import zipfile
import zlib
from datetime import datetime
from pathlib import Path

import pytest
from click.testing import CliRunner
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.cli import cli
from src.engines import soa as soa_engine
from src.engines import soa_report
from src.models.db import Assessment, ControlState, _migrate, init_db
from src.utils.framework_loader import load_framework


# ---------------------------------------------------------------------------
# Engine: decision semantics (pure functions, real iso27001 catalog)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def iso_catalog():
    return load_framework("iso27001")


def test_every_declared_status_maps_to_a_decision(iso_catalog):
    """One row per status: applied decision + implementation label (spec §4).

    `not_implemented` is the only status whose SoA label is spaced ("not
    implemented") — the declared vocabulary uses underscores.
    """
    states = {cid: {"status": s, "rationale": None} for cid, s in zip(
        ("A.5.1", "A.5.2", "A.5.3", "A.5.4", "A.5.30"),
        ("implemented", "partial", "planned", "not_implemented", "not_applicable"),
    )}
    doc = soa_engine.build_soa(iso_catalog, states)
    rows = {r["control_id"]: r for r in doc["rows"]}

    assert rows["A.5.1"]["applied"] == "yes" and rows["A.5.1"]["implementation_status"] == "implemented"
    assert rows["A.5.2"]["applied"] == "yes" and rows["A.5.2"]["implementation_status"] == "partial"
    assert rows["A.5.3"]["applied"] == "yes" and rows["A.5.3"]["implementation_status"] == "planned"
    assert rows["A.5.4"]["applied"] == "yes" and rows["A.5.4"]["implementation_status"] == "not implemented"
    # Excluded row makes no implementation claim.
    assert rows["A.5.30"]["applied"] == "no" and rows["A.5.30"]["implementation_status"] is None


def test_undeclared_controls_are_pending_never_fabricated(iso_catalog):
    """No declared state -> pending decision, no implementation claim (spec §4)."""
    doc = soa_engine.build_soa(iso_catalog, {})
    s = doc["summary"]
    assert s["total_controls"] == 93
    assert s["applied"] == 0 and s["excluded"] == 0
    assert s["pending_decision"] == 93
    assert all(r["applied"] == "pending" for r in doc["rows"])
    assert all(r["implementation_status"] is None for r in doc["rows"])
    assert all(r["justification"] is None and not r["justification_recorded"] for r in doc["rows"])


def test_unknown_state_ids_are_ignored(iso_catalog):
    """The catalog defines the row set; states for IDs outside it never appear."""
    states = {
        "A.5.1": {"status": "implemented", "rationale": None},
        "A.9.9": {"status": "implemented", "rationale": "not a real control"},  # bogus
    }
    doc = soa_engine.build_soa(iso_catalog, states)
    assert len(doc["rows"]) == 93
    ids = {r["control_id"] for r in doc["rows"]}
    assert "A.9.9" not in ids
    # by_status counts only catalog-matched declarations.
    assert sum(doc["summary"]["by_status"].values()) == 1


def test_whitespace_only_justification_is_not_recorded(iso_catalog):
    """Blank rationale is None: it must not count as a recorded justification."""
    states = {"A.5.1": {"status": "implemented", "rationale": "   "}}
    doc = soa_engine.build_soa(iso_catalog, states)
    row = next(r for r in doc["rows"] if r["control_id"] == "A.5.1")
    assert row["justification"] is None
    assert row["justification_recorded"] is False
    # Applied without a real justification -> counted as missing.
    assert doc["summary"]["justification_missing"] == 1


def test_summary_counts_are_consistent(iso_catalog):
    states = {cid: {"status": s, "rationale": r} for cid, s, r in (
        ("A.5.1", "implemented", "Owners documented."),
        ("A.5.2", "partial", None),          # applied, justification missing
        ("A.6.5", "planned", "Roadmapped."),
        ("A.5.30", "not_applicable", "No physical media."),
    )}
    doc = soa_engine.build_soa(iso_catalog, states)
    s = doc["summary"]
    assert s["total_controls"] == 93
    assert s["applied"] == 3                  # A.5.1 + A.5.2 + A.6.5
    assert s["excluded"] == 1                 # A.5.30
    assert s["pending_decision"] == 89        # everything else
    assert s["applied"] + s["excluded"] + s["pending_decision"] == s["total_controls"]
    assert s["justification_missing"] == 1    # only A.5.2 (applied, no rationale)
    assert sum(s["by_status"].values()) == 4
    assert s["by_status"]["implemented"] == 1 and s["by_status"]["not_applicable"] == 1


def test_scope_note_present_for_partial_catalog(iso_catalog):
    """The iso27001 catalog is Annex-A-only: the SoA must carry that caveat."""
    doc = soa_engine.build_soa(iso_catalog, {})
    assert doc["scope_note"] is not None
    assert doc["scope_note"]["status"] == "partial"
    assert doc["scope_note"]["label"] and doc["scope_note"]["detail"]

    # A complete-scope catalog emits no scope note (honesty both ways).
    complete = iso_catalog.model_copy(update={"scope_status": "complete"})
    assert soa_engine.build_soa(complete, {})["scope_note"] is None


def test_non_iso_framework_is_rejected(iso_catalog):
    """Generating an 'SoA' for another standard would misrepresent the artifact."""
    csf = load_framework("nist-csf")
    with pytest.raises(ValueError, match="iso27001"):
        soa_engine.build_soa(csf, {})


def test_soa_document_carries_identity_and_stamp(iso_catalog):
    class Stub:  # duck-typed assessment (engine stays DB-free)
        id = 42
        name = "Stub assessment"

    doc = soa_engine.soa_document(Stub(), iso_catalog, {})
    assert doc["assessment"] == {"id": 42, "name": "Stub assessment"}
    assert doc["generated_at"].endswith("Z")
    datetime.fromisoformat(doc["generated_at"].replace("Z", "+00:00"))  # valid ISO-8601


# ---------------------------------------------------------------------------
# Migration: rationale column on databases that predate v0.6.0
# ---------------------------------------------------------------------------

def test_migrate_adds_rationale_to_legacy_table(tmp_path):
    """A pre-v0.6.0 control_states table (no rationale) gets the ALTER, data intact."""
    db_path = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE control_states ("
            "id INTEGER PRIMARY KEY, assessment_id INTEGER NOT NULL, "
            "control_id VARCHAR(50) NOT NULL, status VARCHAR(30) NOT NULL, "
            "evidence TEXT, updated_at DATETIME)"
        )
        conn.exec_driver_sql(
            "INSERT INTO control_states (assessment_id, control_id, status) "
            "VALUES (1, 'A.5.1', 'implemented')"
        )

    _migrate(engine)  # adds the column
    with engine.begin() as conn:
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(control_states)")}
        assert "rationale" in columns
        row = conn.exec_driver_sql(
            "SELECT control_id, status, rationale FROM control_states"
        ).fetchone()
    assert row == ("A.5.1", "implemented", None)

    _migrate(engine)  # idempotent: second run is a no-op, no error


def test_migrate_noops_on_fresh_and_empty_databases(tmp_path):
    """Fresh DBs get the column from create_all; missing tables are skipped."""
    engine = init_db(create_engine(f"sqlite:///{tmp_path / 'fresh.db'}"))
    with engine.begin() as conn:
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(control_states)")}
    assert "rationale" in columns

    empty = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    _migrate(empty)  # no tables yet -> must not raise


# ---------------------------------------------------------------------------
# Renderers (spec §6)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def soa_doc(iso_catalog):
    """Full document shape (assessment identity + stamp) — what renderers expect."""

    class Stub:
        id = 1
        name = "Renderer test baseline"

    states = {cid: {"status": s, "evidence": None, "rationale": r} for cid, s, r in (
        ("A.5.1", "implemented", "Owners documented."),
        ("A.5.30", "not_applicable", "No physical media handling."),
    )}
    return soa_engine.soa_document(Stub(), iso_catalog, states)


def test_render_csv_is_strictly_tabular(soa_doc):
    text = soa_report.render_csv(soa_doc)
    parsed = list(csv.reader(io.StringIO(text)))
    assert parsed[0] == [
        "control_id", "title", "theme", "theme_name",
        "applied", "implementation_status", "justification",
    ]
    assert len(parsed) == 94  # header + 93 controls, no truncation

    rows = {r[0]: r for r in parsed[1:]}
    assert rows["A.5.1"][4] == "yes" and rows["A.5.1"][6] == "Owners documented."
    # Empty justification -> empty cell (never a placeholder like "n/a").
    pending = next(r for r in parsed[1:] if r[0] == "A.5.2")
    assert pending[4] == "pending" and pending[5] == "" and pending[6] == ""


def test_render_pdf_paginates_and_repeats_header(soa_doc):
    """93 rows cannot fit one A4 page: plain cell() does not auto-break, so the
    renderer must break explicitly (regression guard for the pagination fix)."""
    data = soa_report.render_pdf(soa_doc)
    assert data.startswith(b"%PDF")
    pages = len(re.findall(rb"/Type\s*/Page(?![s])", data))
    assert pages >= 3, f"expected multi-page PDF, got {pages} page(s)"


def test_render_docx_contains_disclaimer(soa_doc):
    data = soa_report.render_docx(soa_doc)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "working draft" in xml
    assert soa_engine.DISCLAIMER[:40] in xml


# ---------------------------------------------------------------------------
# API endpoints (isolated DB; _state cleared so module order cannot leak engines)
# ---------------------------------------------------------------------------

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture(scope="module")
def soa_api():
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_soa_api_")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(Path(tmp_dir) / "soa_test.db")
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


def _create(soa_api, name, framework="iso27001"):
    resp = soa_api.post("/api/assessments", json={"name": name, "framework": framework})
    assert resp.status_code == 201
    return resp.json()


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


def test_soa_json_round_trip(soa_api):
    aid = _create(soa_api, "SoA round trip")["id"]
    states = [
        {"control_id": "A.5.9", "status": "implemented", "evidence": "Register exported",
         "rationale": "Asset owners documented."},
        {"control_id": "A.6.5", "status": "planned"},  # applied, justification missing
        {"control_id": "A.5.30", "status": "not_applicable",
         "rationale": "Out of scope: no physical media handling."},
    ]
    assert soa_api.put(f"/api/assessments/{aid}/states", json=states).status_code == 200

    # Rationale survives the assessment payload (frontend re-population path).
    got = {s["control_id"]: s for s in soa_api.get(f"/api/assessments/{aid}").json()["states"]}
    assert got["A.5.9"]["rationale"] == "Asset owners documented."
    assert got["A.6.5"]["rationale"] is None

    doc = soa_api.get(f"/api/assessments/{aid}/soa").json()
    assert doc["framework"] == "iso27001"
    assert doc["assessment"] == {"id": aid, "name": "SoA round trip"}
    assert doc["generated_at"].endswith("Z")
    s = doc["summary"]
    assert (s["total_controls"], s["applied"], s["excluded"]) == (93, 2, 1)
    assert s["pending_decision"] == 90 and s["justification_missing"] == 1
    assert "working draft" in doc["disclaimer"]

    rows = {r["control_id"]: r for r in doc["rows"]}
    assert rows["A.5.30"]["applied"] == "no" and rows["A.5.30"]["implementation_status"] is None
    # Evidence must never leak into SoA rows (justification is rationale only).
    assert all("evidence" not in row for row in doc["rows"])
    assert rows["A.5.9"]["justification"] == "Asset owners documented."


def test_soa_exports(soa_api):
    aid = _create(soa_api, "SoA exports")["id"]
    soa_api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.1", "status": "implemented", "rationale": "Documented."},
    ])

    r = soa_api.get(f"/api/assessments/{aid}/soa.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert f"soa_iso27001_soa_exports.csv" in r.headers["content-disposition"]
    assert len(r.text.splitlines()) == 94
    # QA FIX-5/FIX-6: CSV stays strictly tabular — the attribution footer is
    # PDF/DOCX-only, so no banner row may appear here.
    assert "Framework content" not in r.text

    r = soa_api.get(f"/api/assessments/{aid}/soa.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert "soa_iso27001_soa_exports.pdf" in r.headers["content-disposition"]
    # QA FIX-5: framework content is cited -> attribution footer must be present.
    assert _pdf_has_footer(r.content)

    r = soa_api.get(f"/api/assessments/{aid}/soa.docx")
    assert r.status_code == 200
    assert "wordprocessingml" in r.headers["content-type"]
    assert r.content.startswith(b"PK")
    assert "soa_iso27001_soa_exports.docx" in r.headers["content-disposition"]
    assert _docx_has_footer(r.content)


def test_soa_non_iso_is_400_on_every_endpoint(soa_api):
    """An SoA for another standard would misrepresent the artifact — refuse."""
    cid = _create(soa_api, "CSF no SoA", framework="nist-csf")["id"]
    assert soa_api.get(f"/api/assessments/{cid}/soa").status_code == 400
    detail = soa_api.get(f"/api/assessments/{cid}/soa").json()["detail"]
    assert "iso27001" in detail
    for ext in ("csv", "pdf", "docx"):
        assert soa_api.get(f"/api/assessments/{cid}/soa.{ext}").status_code == 400


def test_soa_unknown_assessment_is_404(soa_api):
    for path in ("/soa", "/soa.csv", "/soa.pdf", "/soa.docx"):
        assert soa_api.get(f"/api/assessments/9999{path}").status_code == 404


# ---------------------------------------------------------------------------
# CLI (spec §8): JSON default, --summary, csv/pdf/docx, exit codes
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def cli_env():
    """Throwaway DB seeded with one ISO and one non-ISO assessment."""
    tmp_dir = tempfile.mkdtemp(prefix="grc_soa_cli_")
    db_path = str(Path(tmp_dir) / "soa_cli.db")
    engine = init_db(create_engine(f"sqlite:///{db_path}"))
    session = sessionmaker(bind=engine)()
    iso = Assessment(name="CLI baseline", framework="iso27001")
    csf = Assessment(name="CSF baseline", framework="nist-csf")
    session.add_all([iso, csf])
    session.commit()
    iso_id, csf_id = iso.id, csf.id
    session.add_all([
        ControlState(assessment_id=iso_id, control_id="A.5.9", status="implemented",
                     evidence="Register exported", rationale="Owners documented."),
        ControlState(assessment_id=iso_id, control_id="A.6.5", status="planned"),
        ControlState(assessment_id=iso_id, control_id="A.5.30", status="not_applicable",
                     rationale="No physical media handling."),
    ])
    session.commit()
    session.close()
    workdir = Path(tmp_dir) / "cwd"
    workdir.mkdir()
    return {"db": db_path, "iso_id": iso_id, "csf_id": csf_id, "workdir": workdir}


def _invoke(env, monkeypatch, args, in_workdir=False):
    """Invoke the CLI against the throwaway DB. click 8.x CliRunner has no cwd
    isolation, so chdir around invokes that depend on the working directory."""
    monkeypatch.setenv("GRC_DB_PATH", env["db"])
    monkeypatch.setenv("COLUMNS", "1000")  # keep rich from wrapping JSON lines
    runner = CliRunner()
    if not in_workdir:
        return runner.invoke(cli, args)
    old = os.getcwd()
    os.chdir(env["workdir"])
    try:
        return runner.invoke(cli, args)
    finally:
        os.chdir(old)


def test_soa_cli_json_default(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["soa", str(cli_env["iso_id"])])
    assert result.exit_code == 0, result.output or result.exception
    doc = json.loads(result.output)
    s = doc["summary"]
    assert (s["total_controls"], s["applied"], s["excluded"]) == (93, 2, 1)
    assert s["pending_decision"] == 90 and s["justification_missing"] == 1
    assert "working draft" in doc["disclaimer"]


def test_soa_cli_summary_flag(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["soa", str(cli_env["iso_id"]), "--summary"])
    assert result.exit_code == 0, result.output or result.exception
    assert "Pending decision" in result.output and "90" in result.output
    assert '"rows"' not in result.output  # summary only, no document body


def test_soa_cli_csv_default_filename(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["soa", str(cli_env["iso_id"]), "--format", "csv"],
                     in_workdir=True)
    assert result.exit_code == 0, result.output or result.exception
    csvs = sorted(cli_env["workdir"].glob("soa_*.csv"))
    assert len(csvs) == 1, csvs
    # Default name: soa_<slug(name)>_<YYYYMMDD>.csv
    assert re.match(r"soa_cli_baseline_\d{8}\.csv$", csvs[0].name)
    assert len(csvs[0].read_text(encoding="utf-8").splitlines()) == 94


def test_soa_cli_pdf_custom_out(cli_env, monkeypatch):
    out = cli_env["workdir"] / "custom.pdf"
    result = _invoke(cli_env, monkeypatch,
                     ["soa", str(cli_env["iso_id"]), "--format", "pdf", "--out", str(out)])
    assert result.exit_code == 0, result.output or result.exception
    assert out.read_bytes().startswith(b"%PDF")
    # QA FIX-5: the CLI stamps the same attribution footer as the web endpoint.
    assert _pdf_has_footer(out.read_bytes())


def test_soa_cli_docx_contains_disclaimer(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["soa", str(cli_env["iso_id"]), "--format", "docx"],
                     in_workdir=True)
    assert result.exit_code == 0, result.output or result.exception
    docxs = sorted(cli_env["workdir"].glob("soa_*.docx"))
    assert len(docxs) == 1, docxs
    with zipfile.ZipFile(docxs[0]) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "working draft" in xml
    # QA FIX-5: disclaimer and attribution footer coexist in the DOCX body.
    assert _docx_has_footer(docxs[0].read_bytes())


def test_soa_cli_non_iso_exits_2(cli_env, monkeypatch):
    """Spec §5.1/§8: non-ISO framework is a usage error (exit 2), not a crash."""
    result = _invoke(cli_env, monkeypatch, ["soa", str(cli_env["csf_id"])])
    assert result.exit_code == 2, result.output
    assert "iso27001" in result.output.lower()


def test_soa_cli_unknown_assessment_exits_1(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["soa", "9999"])
    assert result.exit_code == 1, result.output
    assert "not found" in result.output