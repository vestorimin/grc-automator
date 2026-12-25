"""Tests for the risk-register export (v0.8.0).

Covers: the document engine (src/engines/risk_export.py), the three renderers
(src/engines/risk_report.py), the four API endpoints, and the `risk-export`
CLI command. Spec: docs/specs/risk-export.md (§9 test plan).

Honesty rules under test: undecided treatments are surfaced as a recorded state
(literal "undecided"), never hidden; unscored residual risks say "(not scored)"
in human formats and keep empty cells in CSV; missing text gets explicit
parenthesised markers only in PDF/DOCX; the export is a read-only projection —
no scores or treatments are ever invented.
"""

import csv
import io
import json
import os
import re
import tempfile
import zipfile
import zlib
from pathlib import Path

import pytest
from click.testing import CliRunner
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.cli import cli
from src.engines import risk_export, risk_register, risk_report, risk_scorer
from src.models.db import Assessment, RiskEntry, init_db


# ---------------------------------------------------------------------------
# Engine (spec §4): pure functions, `_risk_payload`-shaped inputs
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def matrix():
    return risk_scorer.RiskMatrix()


def _payload(matrix, **overrides):
    """A `_risk_payload`-shaped dict — the only input shape register_document accepts."""
    base = {
        "id": 1,
        "title": "Baseline risk",
        "description": None,
        "owner": None,
        "status": "open",
        "inherent_likelihood": 3,
        "inherent_impact": 3,
        "residual_likelihood": None,
        "residual_impact": None,
        "inherent": matrix.assess(3, 3),
        "residual": None,
        "assessment_id": None,
        "control_id": None,
        "treatment": None,
        "treatment_rationale": None,
        "created_at": "2026-12-23T00:00:00",
    }
    base.update(overrides)
    return base


def test_document_shape_whole_register(matrix):
    entries = [_payload(matrix)]
    doc = risk_export.register_document(entries)

    assert set(doc) == {"generated_at", "scope", "summary", "rows", "disclaimer"}
    assert doc["generated_at"].endswith("Z")
    assert doc["scope"] is None  # whole register: no filter provenance recorded
    assert doc["disclaimer"] == risk_export.DISCLAIMER
    assert "working draft" in doc["disclaimer"]
    assert len(doc["rows"]) == 1


def test_scope_records_filter_provenance(matrix):
    """A filtered document must never look like the whole register."""
    doc = risk_export.register_document([_payload(matrix)], scope_assessment_id=7)
    assert doc["scope"] == {"assessment_id": 7}


def test_row_projection_is_pure(matrix):
    """Projection invents nothing: bands come from the payload, None stays None,
    undecided treatment stays None in rows (labelling is the renderer's job)."""
    residual = matrix.assess(2, 2)
    doc = risk_export.register_document([
        _payload(matrix, id=10, inherent=matrix.assess(4, 4), residual=residual,
                 residual_likelihood=2, residual_impact=2, treatment="mitigate"),
        _payload(matrix, id=11, treatment=None, treatment_rationale=None),
    ])
    rows = {r["id"]: r for r in doc["rows"]}

    assert rows[10]["inherent_band"] == matrix.assess(4, 4)["band"]
    assert rows[10]["residual_band"] == residual["band"]
    assert rows[10]["treatment"] == "mitigate"

    undecided = rows[11]
    assert undecided["residual_likelihood"] is None
    assert undecided["residual_impact"] is None
    assert undecided["residual_band"] is None
    # The engine records the state; only renderers turn it into the word "undecided".
    assert undecided["treatment"] is None


def test_summary_reuses_summarize_vocabulary(matrix):
    entries = [
        _payload(matrix, id=1, treatment="mitigate", assessment_id=5),
        _payload(matrix, id=2),  # undecided, unlinked, unscored
    ]
    doc = risk_export.register_document(entries)
    assert doc["summary"] == risk_register.summarize(entries)
    assert doc["summary"]["by_treatment"]["undecided"] == 1


def test_empty_register_is_a_valid_document(matrix):
    doc = risk_export.register_document([])
    assert doc["rows"] == []
    assert doc["summary"]["total"] == 0


# ---------------------------------------------------------------------------
# Renderers (spec §5): CSV strictly tabular, PDF/DOCX with honest markers
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def export_doc(matrix):
    """Three rows covering every honesty case the renderers must surface."""
    residual = matrix.assess(2, 2)
    entries = [
        # Complete row: everything recorded.
        _payload(matrix, id=1, title="Phishing exposure on finance desk",
                 description="Repeat phishing attempts target the treasury desk.",
                 owner="Khesvin", inherent=matrix.assess(4, 4), residual=residual,
                 residual_likelihood=2, residual_impact=2, treatment="mitigate",
                 treatment_rationale="Awareness programme + MFA rollout planned."),
        # Honesty trio: undecided treatment, unscored residual, no description/owner.
        _payload(matrix, id=2, title="Unassessed third-party dependency"),
        # Decided but no rationale recorded.
        _payload(matrix, id=3, title="Legacy backup window", treatment="accept"),
    ]
    return risk_export.register_document(entries)


def test_render_csv_header_and_cell_rules(export_doc):
    text = risk_report.render_csv(export_doc)
    reader = csv.DictReader(io.StringIO(text))
    assert reader.fieldnames == risk_report.CSV_COLUMNS
    rows = {int(r["id"]): r for r in reader}
    assert len(rows) == 3

    complete = rows[1]
    assert complete["description"].startswith("Repeat phishing")
    assert complete["owner"] == "Khesvin"
    assert complete["treatment"] == "mitigate"
    assert complete["residual_likelihood"] == "2"

    undecided = rows[2]
    # Genuinely missing values are empty cells — never a placeholder like "n/a".
    assert undecided["description"] == ""
    assert undecided["owner"] == ""
    assert undecided["residual_likelihood"] == ""
    assert undecided["residual_impact"] == ""
    assert undecided["residual_band"] == ""
    assert undecided["treatment_rationale"] == ""
    # Undecided is the recorded state of the decision, not a placeholder.
    assert undecided["treatment"] == "undecided"

    decided = rows[3]
    assert decided["treatment"] == "accept"
    assert decided["treatment_rationale"] == ""  # empty cell, marker is PDF/DOCX-only


def test_render_pdf_magic_pagination_and_marker_helpers(export_doc):
    data = risk_report.render_pdf(export_doc)
    assert data.startswith(b"%PDF")

    # Pagination regression guard: many rows cannot fit one A4 page; plain cell()
    # does not auto-break, so the renderer must break explicitly (SoA pattern).
    matrix = risk_scorer.RiskMatrix()
    many = risk_export.register_document([
        _payload(matrix, id=i, title=f"Row {i}", description="x" * 120)
        for i in range(40)
    ])
    pages = len(re.findall(rb"/Type\s*/Page(?![s])", risk_report.render_pdf(many)))
    assert pages >= 2, f"expected multi-page PDF, got {pages} page(s)"

    # Audit text survives the sub-row path in full (multi_cell wraps, never clips).
    long_desc = "Long description. " * 20  # > 200 chars
    row = dict(export_doc["rows"][1], description=long_desc)
    assert risk_report._description_text(row) == long_desc

    # Honest markers: undecided is distinct from decided-but-unrationaled.
    rows = {r["id"]: r for r in export_doc["rows"]}
    assert risk_report._description_text(rows[2]) == "(no description recorded)"
    assert risk_report._rationale_text(rows[2]) == "(treatment undecided - no rationale recorded)"
    assert risk_report._rationale_text(rows[3]) == "(no rationale recorded)"
    assert risk_report._rationale_text(rows[1]).startswith("Awareness programme")

    # Score cells: compact "LxI Band" or the not-scored marker.
    assert risk_report._score_text(rows[2], "inherent_likelihood", "inherent_impact", "inherent_band") \
        == f"3x3 {rows[2]['inherent_band']}"
    assert risk_report._score_text(rows[2], "residual_likelihood", "residual_impact", "residual_band") \
        == "(not scored)"


def test_render_docx_contains_disclaimer_and_markers(export_doc):
    data = risk_report.render_docx(export_doc)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "working draft" in xml
    assert risk_export.DISCLAIMER[:40] in xml
    # Undecided state + honest markers for the fixture rows.
    assert ">undecided<" in xml or "undecided" in xml
    assert "(not scored)" in xml
    assert "(no description recorded)" in xml
    assert "(treatment undecided - no rationale recorded)" in xml
    assert "(no rationale recorded)" in xml


# ---------------------------------------------------------------------------
# API endpoints (spec §6): isolated DB; _state cleared so module order cannot leak engines
# ---------------------------------------------------------------------------

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture(scope="module")
def export_api():
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_risk_export_api_")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(Path(tmp_dir) / "risk_export_test.db")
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


def _create_assessment(export_api, name, framework="iso27001"):
    resp = export_api.post("/api/assessments", json={"name": name, "framework": framework})
    assert resp.status_code == 201
    return resp.json()


@pytest.fixture(scope="module")
def seeded(export_api):
    """ISO-linked, CSF-linked (framework-agnostic check), unlinked, and empty assessments."""
    iso = _create_assessment(export_api, "Export ISO baseline")
    csf = _create_assessment(export_api, "Export CSF baseline", framework="nist-csf")
    empty = _create_assessment(export_api, "Export no-risks baseline")

    r1 = export_api.post("/api/risks", json={
        "title": "Phishing exposure on finance desk",
        "description": "Repeat phishing attempts target the treasury desk.",
        "owner": "Khesvin",
        "inherent_likelihood": 4, "inherent_impact": 4,
        "residual_likelihood": 2, "residual_impact": 2,
        "assessment_id": iso["id"], "control_id": "A.5.1",
        "treatment": "mitigate",
        "treatment_rationale": "Awareness programme + MFA rollout planned.",
    })
    assert r1.status_code == 201
    r2 = export_api.post("/api/risks", json={
        "title": "Unassessed third-party dependency",
        "inherent_likelihood": 3, "inherent_impact": 3,
        "assessment_id": csf["id"],  # linked to a NON-ISO assessment on purpose
    })
    assert r2.status_code == 201
    r3 = export_api.post("/api/risks", json={
        "title": "Standalone register item",
        "inherent_likelihood": 5, "inherent_impact": 5,
    })
    assert r3.status_code == 201
    return {"iso": iso, "csf": csf, "empty": empty, "r1": r1.json(), "r2": r2.json(), "r3": r3.json()}


def test_export_json_whole_register(export_api, seeded):
    doc = export_api.get("/api/risk-export").json()
    assert doc["scope"] is None
    assert doc["generated_at"].endswith("Z")
    assert "working draft" in doc["disclaimer"]
    s = doc["summary"]
    assert s["total"] == 3
    assert s["by_treatment"]["undecided"] == 2  # r2 and r3 carry no treatment
    assert s["linked_to_assessment"] == 2
    assert s["residual_unscored"] == 2

    rows = {r["id"]: r for r in doc["rows"]}
    assert rows[seeded["r1"]["id"]]["residual_band"] is not None
    # Projection keeps undecided as None — the renderer turns it into the label.
    assert rows[seeded["r3"]["id"]]["treatment"] is None


def test_assessment_filter_returns_only_linked_rows(export_api, seeded):
    doc = export_api.get(f"/api/risk-export?assessment_id={seeded['iso']['id']}").json()
    assert doc["scope"] == {"assessment_id": seeded["iso"]["id"]}
    assert [r["id"] for r in doc["rows"]] == [seeded["r1"]["id"]]
    assert doc["summary"]["total"] == 1
    assert doc["summary"]["by_treatment"]["undecided"] == 0


def test_export_has_no_framework_gate(export_api, seeded):
    """The register is framework-agnostic (v0.7.0 §5): a CSF-linked risk exports fine."""
    doc = export_api.get(f"/api/risk-export?assessment_id={seeded['csf']['id']}").json()
    assert [r["id"] for r in doc["rows"]] == [seeded["r2"]["id"]]


def test_unknown_assessment_is_404_on_every_endpoint(export_api):
    """A typo'd id must not silently export an empty register — 404 everywhere."""
    for path in ("", ".csv", ".pdf", ".docx"):
        resp = export_api.get(f"/api/risk-export{path}?assessment_id=9999")
        assert resp.status_code == 404, path
        assert resp.json()["detail"] == "Assessment 9999 not found"


def test_empty_filter_is_200_with_total_zero(export_api, seeded):
    """An assessment with no linked risks is an honest empty document, not an error."""
    doc = export_api.get(f"/api/risk-export?assessment_id={seeded['empty']['id']}").json()
    assert doc["summary"]["total"] == 0
    assert doc["rows"] == []
    assert doc["scope"] == {"assessment_id": seeded["empty"]["id"]}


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


def test_file_endpoints_content_types_and_filenames(export_api, seeded):
    r = export_api.get("/api/risk-export.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert 'filename="risk_register.csv"' in r.headers["content-disposition"]
    # The served body is the rendered document (not just the right content
    # type): round-trip it and spot-check an honesty invariant end to end.
    body_rows = {row["title"]: row for row in csv.DictReader(io.StringIO(r.text))}
    assert len(body_rows) == 3
    assert body_rows["Unassessed third-party dependency"]["treatment"] == "undecided"

    r = export_api.get("/api/risk-export.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert 'filename="risk_register.pdf"' in r.headers["content-disposition"]
    # QA FIX-5: whole-register export cites no single framework -> no footer.
    assert not _pdf_has_footer(r.content)

    r = export_api.get("/api/risk-export.docx")
    assert r.status_code == 200
    assert "wordprocessingml" in r.headers["content-type"]
    assert r.content.startswith(b"PK")
    assert 'filename="risk_register.docx"' in r.headers["content-disposition"]
    assert not _docx_has_footer(r.content)

    # Filtered filename records the scope (no date stamp in HTTP filenames).
    r = export_api.get(f"/api/risk-export.csv?assessment_id={seeded['iso']['id']}")
    expected = f'filename="risk_register_assessment{seeded["iso"]["id"]}.csv"'
    assert expected in r.headers["content-disposition"]

    # QA FIX-5: assessment-scoped PDF/DOCX cite the framework -> attribution
    # footer present; CSV stays strictly tabular (no banner row).
    aid = seeded["iso"]["id"]
    r = export_api.get(f"/api/risk-export.pdf?assessment_id={aid}")
    assert r.status_code == 200
    assert _pdf_has_footer(r.content)

    r = export_api.get(f"/api/risk-export.docx?assessment_id={aid}")
    assert r.status_code == 200
    assert _docx_has_footer(r.content)

    r = export_api.get(f"/api/risk-export.csv?assessment_id={aid}")
    assert "Framework content" not in r.text


# ---------------------------------------------------------------------------
# CLI (spec §7): JSON default, --summary, formats, --out, exit codes
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def cli_env():
    """Throwaway DB: one ISO assessment with a decided risk and an undecided standalone."""
    tmp_dir = tempfile.mkdtemp(prefix="grc_risk_export_cli_")
    db_path = str(Path(tmp_dir) / "risk_export_cli.db")
    engine = init_db(create_engine(f"sqlite:///{db_path}"))
    session = sessionmaker(bind=engine)()
    assessment = Assessment(name="Export baseline", framework="iso27001")
    session.add(assessment)
    session.commit()
    aid = assessment.id
    session.add_all([
        RiskEntry(title="Phishing exposure on finance desk",
                  description="Repeat phishing attempts target the treasury desk.",
                  owner="Khesvin", inherent_likelihood=4, inherent_impact=4,
                  residual_likelihood=2, residual_impact=2,
                  assessment_id=aid, control_id="A.5.1",
                  treatment="mitigate", treatment_rationale="Awareness programme."),
        RiskEntry(title="Unassessed third-party dependency",
                  inherent_likelihood=3, inherent_impact=3),  # undecided + unscored
    ])
    session.commit()
    session.close()
    workdir = Path(tmp_dir) / "cwd"
    workdir.mkdir()
    return {"db": db_path, "aid": aid, "workdir": workdir}


def _invoke(env, monkeypatch, args, in_workdir=False):
    """Invoke the CLI against the throwaway DB. click 8.x CliRunner has no cwd
    isolation, so chdir around invokes that depend on the working directory."""
    monkeypatch.setenv("GRC_DB_PATH", env["db"])
    monkeypatch.setenv("COLUMNS", "1000")  # keep rich from wrapping JSON lines
    runner = CliRunner()
    if not in_workdir:
        return runner.invoke(cli, args)
    # Isolate file-format tests: a previous test's export must not pollute globs.
    for stale in env["workdir"].glob("risk_register_*"):
        stale.unlink()
    old = os.getcwd()
    os.chdir(env["workdir"])
    try:
        return runner.invoke(cli, args)
    finally:
        os.chdir(old)


def test_cli_json_default(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risk-export"])
    assert result.exit_code == 0, result.output or result.exception
    doc = json.loads(result.output)
    assert doc["scope"] is None
    assert doc["summary"]["total"] == 2
    assert doc["summary"]["by_treatment"]["undecided"] == 1
    assert "working draft" in doc["disclaimer"]


def test_cli_summary_flag(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risk-export", "--summary"])
    assert result.exit_code == 0, result.output or result.exception
    assert "Total risks" in result.output and "undecided" in result.output
    assert '"generated_at"' not in result.output  # summary only, no document body


def test_cli_whole_register_csv_default_filename(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risk-export", "--format", "csv"], in_workdir=True)
    assert result.exit_code == 0, result.output or result.exception
    csvs = sorted(cli_env["workdir"].glob("risk_register_*.csv"))
    assert len(csvs) == 1, csvs
    # Default name without --assessment: risk_register_<YYYYMMDD>.csv
    assert re.match(r"risk_register_\d{8}\.csv$", csvs[0].name)
    rows = list(csv.DictReader(io.StringIO(csvs[0].read_text(encoding="utf-8"))))
    assert len(rows) == 2
    undecided = next(r for r in rows if r["title"] == "Unassessed third-party dependency")
    assert undecided["treatment"] == "undecided"


def test_cli_assessment_filter_uses_slug_filename(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch,
                     ["risk-export", "--assessment", str(cli_env["aid"]), "--format", "csv"],
                     in_workdir=True)
    assert result.exit_code == 0, result.output or result.exception
    csvs = sorted(cli_env["workdir"].glob("risk_register_*.csv"))
    assert len(csvs) == 1, csvs
    # Default name with --assessment: risk_register_<slug(name)>_<YYYYMMDD>.csv
    assert re.match(r"risk_register_export_baseline_\d{8}\.csv$", csvs[0].name)
    rows = list(csv.DictReader(io.StringIO(csvs[0].read_text(encoding="utf-8"))))
    assert len(rows) == 1  # only the linked risk
    assert rows[0]["treatment"] == "mitigate"


def test_cli_pdf_custom_out(cli_env, monkeypatch):
    out = cli_env["workdir"] / "custom.pdf"
    result = _invoke(cli_env, monkeypatch,
                     ["risk-export", "--format", "pdf", "--out", str(out)])
    assert result.exit_code == 0, result.output or result.exception
    assert out.read_bytes().startswith(b"%PDF")


def test_cli_docx_contains_disclaimer(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risk-export", "--format", "docx"], in_workdir=True)
    assert result.exit_code == 0, result.output or result.exception
    docxs = sorted(cli_env["workdir"].glob("risk_register_*.docx"))
    assert len(docxs) == 1, docxs
    with zipfile.ZipFile(docxs[0]) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "working draft" in xml
    # QA FIX-5: whole register (no --assessment) cites no framework -> no footer.
    assert not _docx_has_footer(docxs[0].read_bytes())


def test_cli_pdf_assessment_carries_footer(cli_env, monkeypatch):
    """QA FIX-5: --assessment scopes a known catalog -> attribution footer."""
    out = cli_env["workdir"] / "scoped.pdf"
    result = _invoke(cli_env, monkeypatch,
                     ["risk-export", "--assessment", str(cli_env["aid"]),
                      "--format", "pdf", "--out", str(out)])
    assert result.exit_code == 0, result.output or result.exception
    assert _pdf_has_footer(out.read_bytes())


def test_cli_unknown_assessment_exits_1(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risk-export", "--assessment", "9999"])
    assert result.exit_code == 1, result.output
    assert "not found" in result.output