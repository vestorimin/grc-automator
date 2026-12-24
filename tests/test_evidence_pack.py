"""Evidence pack tests (v0.18.0) — spec docs/specs/evidence-pack.md §8.

Engine purity (no DB): build_files path tree, manifest schema, slug-collision
disambiguation, null-score vendor passthrough, probe value parse/fallback.
CLI integration on isolated temp databases: empty-DB pack, seeded workspace
verbatim assertions (undecided treatment stays null, evidence/rationale stay
distinct, partial TPSA answers never score), manifest-vs-file count cross-checks,
README mirroring the manifest, --summary writing nothing, default output name.

Honesty rules under test: every section is always present (empty lists with
count 0); counts are computed from data so they cannot drift; the working-
snapshot disclaimer travels in manifest + README; ServiceNow data is excluded
and stated as such.
"""

import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from pathlib import Path

import pytest
from click.testing import CliRunner
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src import __version__
from src.cli import _parse_json_field, cli
from src.engines import evidence_pack, tpsa as tpsa_engine
from src.models.db import ProbeResult, ProbeRun


# ---------------------------------------------------------------------------
# Engine purity (no DB) — spec §8 items 1-5
# ---------------------------------------------------------------------------

ROOT_FILES = {
    "manifest.json",
    "README.md",
    "risks.json",
    "actions.json",
    "tpsa/vendors.json",
    "probes/targets.json",
    "probes/runs.json",
    "audit/audit_log.json",
}


def test_build_files_empty_has_all_paths_zero_counts():
    """Empty sections → every path present, counts zero, disclaimer + exclusions in README."""
    files = evidence_pack.build_files({}, "0.0.0-test")

    assert set(files) == ROOT_FILES  # nothing omitted (§1/§6.7)
    manifest = json.loads(files["manifest.json"])
    assert all(count == 0 for count in manifest["counts"].values())
    readme = files["README.md"].decode("utf-8")
    assert evidence_pack.DISCLAIMER in readme
    for item in evidence_pack.NOT_INCLUDED:
        assert item in readme


def test_manifest_schema_and_generated_at():
    """Manifest keys per §5; tool_version echoed; generated_at is UTC with Z suffix."""
    files = evidence_pack.build_files({}, "9.9.9-test")
    manifest = json.loads(files["manifest.json"])

    assert set(manifest) == {
        "pack", "pack_version", "tool_version", "generated_at", "scope",
        "timestamp_note", "counts", "not_included", "disclaimer",
    }
    assert manifest["pack"] == evidence_pack.PACK_NAME
    assert manifest["pack_version"] == evidence_pack.PACK_VERSION
    assert manifest["tool_version"] == "9.9.9-test"
    assert manifest["scope"]["type"] == "full_snapshot"
    assert manifest["generated_at"].endswith("Z")  # engine default stamp is UTC

    # Caller-stamped generated_at is used verbatim (deterministic engine tests).
    stamped = "2026-12-24T00:00:00Z"
    files2 = evidence_pack.build_files({"generated_at": stamped}, "test")
    assert json.loads(files2["manifest.json"])["generated_at"] == stamped


def test_slug_collision_gets_id_suffix():
    """Two assessments with the same slug → deterministic ``<slug>-<id>`` (§3)."""
    sections = {
        "assessments": [
            {"id": 1, "name": "Q1 2026", "framework": "iso27001",
             "declarations": [], "gap_markdown": ""},
            {"id": 2, "name": "Q1 2026", "framework": "iso27001",
             "declarations": [], "gap_markdown": ""},
        ]
    }
    files = evidence_pack.build_files(sections, "test")

    assert "assessments/q1_2026/declarations.json" in files
    assert "assessments/q1_2026-2/declarations.json" in files
    manifest = json.loads(files["manifest.json"])
    assert manifest["counts"]["assessments"] == 2


def test_vendor_null_score_keeps_note_and_verbatim_answers():
    """A vendor that cannot be scored keeps score_result null + factual note (§4.3)."""
    answers = [{"question_id": "T-01", "score": 3, "notes": None}]
    vendor = {
        "id": 7, "name": "Partial Vendor", "service": None, "criticality": "medium",
        "created_at": "2026-12-01T00:00:00",
        "answers": answers,
        "score_result": None,
        "score_note": "1 of 15 questions answered — scoring requires a complete answer set",
    }
    files = evidence_pack.build_files({"vendors": [vendor]}, "test")
    data = json.loads(files["tpsa/vendors.json"])

    assert data["vendors"][0]["score_result"] is None
    assert data["vendors"][0]["score_note"] == vendor["score_note"]
    assert data["vendors"][0]["answers"] == answers  # verbatim, no coercion


def test_parse_json_field_value_fallback():
    """Probe value parsing: valid JSON → object; invalid/None → kept verbatim (§4.4)."""
    assert _parse_json_field('{"days_left": 210}') == {"days_left": 210}
    assert _parse_json_field("not json{") == "not json{"  # raw string preserved
    assert _parse_json_field(None) is None


# ---------------------------------------------------------------------------
# CLI integration — isolated temp DBs (test_audit_trail fixture pattern)
# ---------------------------------------------------------------------------

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture(scope="module")
def pack_stack():
    """(TestClient, db_path) against an isolated temp database."""
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_evidence_pack_")
    db_path = str(Path(tmp_dir) / "evidence_pack_test.db")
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


@pytest.fixture(scope="module")
def seeded_env(pack_stack):
    """Seed a full workspace via API writes (audited) + direct probe-row seeding.

    Probe runs hit the network, so ProbeRun/ProbeResult rows are inserted
    directly — the pack only reads stored observations, never runs probes.
    """
    api, db_path = pack_stack
    questionnaire = tpsa_engine.load_questionnaire()
    question_ids = [q["id"] for q in questionnaire["questions"]]

    # Assessment + declarations (evidence and rationale stay distinct fields).
    r = api.post("/api/assessments",
                 json={"name": "Evidence baseline", "framework": "iso27001"})
    assert r.status_code == 201, r.text
    aid = r.json()["id"]

    declarations = [
        {"control_id": "A.5.1", "status": "implemented",
         "evidence": "Information security policy approved by management",
         "rationale": None},
        {"control_id": "A.6.2", "status": "partial",
         "evidence": "Access review procedure drafted, not yet run",
         "rationale": "Rollout scheduled for next quarter"},
    ]
    r = api.put(f"/api/assessments/{aid}/states", json=declarations)
    assert r.status_code == 200, r.text

    # Risk with an undecided treatment (null) and no owner — nothing invented.
    r = api.post("/api/risks", json={
        "title": "Unencrypted backup media in transit",
        "description": "Backups to the offsite vault travel over plain links.",
        "inherent_likelihood": 4, "inherent_impact": 4,
        "assessment_id": aid, "control_id": "A.8.13",
        "treatment": None,  # undecided — must stay null in the pack
    })
    assert r.status_code == 201, r.text
    risk_id = r.json()["id"]

    r = api.post(f"/api/risks/{risk_id}/actions", json={"title": "Encrypt backup transfers"})
    assert r.status_code == 201, r.text

    # Vendor with a PARTIAL answer set (API accepts partials; scoring needs all).
    r = api.post("/api/tpsa/vendors", json={
        "name": "CloudSync Sdn Bhd", "service": "Managed backup", "criticality": "high",
    })
    assert r.status_code == 201, r.text
    vendor_id = r.json()["id"]

    partial_answers = [
        {"question_id": qid, "score": 3, "notes": None} for qid in question_ids[:5]
    ]
    partial_answers[0]["notes"] = "Contract reviewed, evidence pending"
    r = api.put(f"/api/tpsa/vendors/{vendor_id}/responses", json=partial_answers)
    assert r.status_code == 200, r.text

    # Probe target via API (config validated against kind).
    r = api.post("/api/probes/targets", json={
        "name": "Portal HTTPS", "kind": "https",
        "config": {"url": "https://portal.example.test"},
    })
    assert r.status_code == 201, r.text
    target_id = r.json()["id"]

    # Probe run + result seeded directly (no network): stored observation only.
    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    run = ProbeRun(triggered_by="cli",
                   summary=json.dumps({"pass": 1, "warn": 0, "fail": 0, "error": 0}))
    session.add(run)
    session.flush()
    session.add(ProbeResult(
        run_id=run.id, target_id=target_id, probe_key="tls_expiry", status="pass",
        value=json.dumps({"days_left": 210}),
        detail="certificate valid for 210 days",
    ))
    session.commit()
    session.close()

    return {
        "db": db_path,
        "aid": aid,
        "risk_id": risk_id,
        "vendor_id": vendor_id,
        "target_id": target_id,
        "declarations": declarations,
        "partial_answers": partial_answers,
        "question_total": len(question_ids),
    }


def _audit_count(db_path):
    """Exact audit row count straight from SQLite (immune to the API clamp)."""
    con = sqlite3.connect(db_path)
    try:
        return con.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    finally:
        con.close()


def _invoke(env, monkeypatch, args):
    """Invoke the CLI against an isolated DB. click 8.x CliRunner has no cwd
    isolation, so chdir around invokes that depend on the working directory."""
    monkeypatch.setenv("GRC_DB_PATH", env["db"])
    monkeypatch.setenv("COLUMNS", "1000")
    runner = CliRunner()
    old = os.getcwd()
    os.chdir(env["workdir"])
    try:
        return runner.invoke(cli, args)
    finally:
        os.chdir(old)


def _export_zip(env, monkeypatch):
    """Run `grc export --out` into a fresh file and return the parsed pack."""
    out = Path(env["workdir"]) / "pack.zip"
    result = _invoke(env, monkeypatch, ["export", "--out", str(out)])
    assert result.exit_code == 0, result.output or result.exception
    with zipfile.ZipFile(out) as zf:
        assert zf.testzip() is None  # every member passes its CRC
        return {name: zf.read(name) for name in zf.namelist()}


@pytest.fixture()
def empty_env(tmp_path):
    """Fresh DB + isolated cwd for the empty-workspace test (order-independent)."""
    workdir = tmp_path / "cwd"
    workdir.mkdir()
    return {"db": str(tmp_path / "empty.db"), "workdir": workdir}


@pytest.fixture()
def seeded_workdir(seeded_env, tmp_path):
    """Seeded DB with a per-test isolated cwd (default-name/summary tests)."""
    workdir = tmp_path / "cwd"
    workdir.mkdir()
    return {**seeded_env, "workdir": workdir}


# --- 6. Empty database -----------------------------------------------------

def test_empty_db_export(empty_env, monkeypatch):
    """Empty workspace → exit 0, valid ZIP, all sections present with count 0."""
    files = _export_zip(empty_env, monkeypatch)

    assert set(files) == ROOT_FILES
    manifest = json.loads(files["manifest.json"])
    assert all(count == 0 for count in manifest["counts"].values())
    # Empty sections are empty lists, never omitted (§6.7).
    assert json.loads(files["risks.json"])["rows"] == []
    assert json.loads(files["actions.json"])["rows"] == []
    assert json.loads(files["tpsa/vendors.json"])["vendors"] == []
    assert json.loads(files["audit/audit_log.json"])["entries"] == []
    assert evidence_pack.DISCLAIMER in files["README.md"].decode("utf-8")


# --- 7. Seeded workspace, verbatim -----------------------------------------

def test_seeded_export_verbatim(seeded_workdir, monkeypatch):
    """Declarations/risk/action/TPSA/probe/audit content matches what was stored."""
    files = _export_zip(seeded_workdir, monkeypatch)
    manifest = json.loads(files["manifest.json"])

    # tool_version pins the shipped catalogs (spec §5).
    assert manifest["tool_version"] == __version__

    # Declarations: status/evidence/rationale verbatim, both fields distinct.
    # (The CLI adds an updated_at stamp; the four stored fields must match exactly.)
    decl_doc = json.loads(files["assessments/evidence_baseline/declarations.json"])
    assert decl_doc["name"] == "Evidence baseline"
    assert decl_doc["framework"] == "iso27001"
    assert [
        {k: d[k] for k in ("control_id", "status", "evidence", "rationale")}
        for d in decl_doc["declarations"]
    ] == seeded_workdir["declarations"]

    # Gap analysis carries the framework name (render_markdown header).
    gap = files["assessments/evidence_baseline/gap_analysis.md"].decode("utf-8")
    assert gap.startswith("# Gap Analysis — ISO/IEC 27001:2022 Annex A Reference Controls")

    # Risk row keeps treatment null (undecided) and owner null — nothing invented.
    risks = json.loads(files["risks.json"])["rows"]
    assert len(risks) == 1
    assert risks[0]["title"] == "Unencrypted backup media in transit"
    assert risks[0]["treatment"] is None
    assert risks[0]["owner"] is None

    # Action row present with the computed overdue flag.
    actions = json.loads(files["actions.json"])["rows"]
    assert len(actions) == 1
    assert actions[0]["title"] == "Encrypt backup transfers"
    assert isinstance(actions[0]["overdue"], bool)

    # TPSA: partial answer set → no score, factual arithmetic note, verbatim answers.
    vendors = json.loads(files["tpsa/vendors.json"])["vendors"]
    assert len(vendors) == 1
    vendor = vendors[0]
    assert vendor["score_result"] is None
    answered = len(seeded_workdir["partial_answers"])
    total = seeded_workdir["question_total"]
    assert vendor["score_note"] == (
        f"{answered} of {total} questions answered — "
        "scoring requires a complete answer set"
    )
    assert vendor["answers"] == seeded_workdir["partial_answers"]

    # Probe result value parsed from stored JSON text into an object (§4.4).
    runs = json.loads(files["probes/runs.json"])["runs"]
    assert len(runs) == 1
    result = runs[0]["results"][0]
    assert result["probe_key"] == "tls_expiry"
    assert result["status"] == "pass"
    assert result["value"] == {"days_left": 210}  # parsed, not the raw string

    # Audit log: all entries, id ascending, count matches the database exactly.
    audit = json.loads(files["audit/audit_log.json"])
    ids = [entry["id"] for entry in audit["entries"]]
    assert ids == sorted(ids)
    assert len(audit["entries"]) == _audit_count(seeded_workdir["db"])
    assert audit["entries"], "API seeding must have produced audit entries"


# --- 8. Manifest counts cross-check ----------------------------------------

def test_manifest_counts_match_file_contents(seeded_workdir, monkeypatch):
    """Counts are computed from the data — they cannot drift (§5)."""
    files = _export_zip(seeded_workdir, monkeypatch)
    counts = json.loads(files["manifest.json"])["counts"]

    decl_total = 0
    for name in files:
        if name.startswith("assessments/") and name.endswith("/declarations.json"):
            decl_total += len(json.loads(files[name])["declarations"])
    assert counts["declarations"] == decl_total

    assert counts["risks"] == len(json.loads(files["risks.json"])["rows"])
    assert counts["actions"] == len(json.loads(files["actions.json"])["rows"])
    assert counts["vendors"] == len(json.loads(files["tpsa/vendors.json"])["vendors"])
    assert counts["probe_targets"] == len(json.loads(files["probes/targets.json"])["targets"])

    runs = json.loads(files["probes/runs.json"])["runs"]
    assert counts["probe_runs"] == len(runs)
    assert counts["probe_results"] == sum(len(run["results"]) for run in runs)

    assert counts["audit_entries"] == len(json.loads(files["audit/audit_log.json"])["entries"])


# --- 9. README mirrors the manifest (§6.8) ---------------------------------

def test_readme_mirrors_manifest_counts(seeded_workdir, monkeypatch):
    """Every README contents row carries exactly the manifest's count."""
    files = _export_zip(seeded_workdir, monkeypatch)
    counts = json.loads(files["manifest.json"])["counts"]
    readme = files["README.md"].decode("utf-8")

    expected_rows = [
        f"| Assessments & declarations | assessments/<slug>/declarations.json + "
        f"gap_analysis.md | {counts['assessments']} assessment(s), "
        f"{counts['declarations']} declaration(s) |",
        f"| Risk register | risks.json | {counts['risks']} risk(s) |",
        f"| Corrective actions | actions.json | {counts['actions']} action(s) |",
        f"| TPSA vendor assessments | tpsa/vendors.json | {counts['vendors']} vendor(s) |",
        f"| Probe targets | probes/targets.json | {counts['probe_targets']} target(s) |",
        f"| Probe runs & results | probes/runs.json | {counts['probe_runs']} run(s), "
        f"{counts['probe_results']} result(s) |",
        f"| Audit log | audit/audit_log.json | {counts['audit_entries']} "
        f"entr{'y' if counts['audit_entries'] == 1 else 'ies'} |",
    ]
    for row in expected_rows:
        assert row in readme


# --- 10. --summary writes nothing ------------------------------------------

def test_summary_prints_counts_writes_nothing(seeded_workdir, monkeypatch):
    """--summary shows the manifest counts and leaves the filesystem untouched."""
    out = Path(seeded_workdir["workdir"]) / "must_not_exist.zip"
    result = _invoke(seeded_workdir, monkeypatch, ["export", "--summary", "--out", str(out)])

    assert result.exit_code == 0, result.output or result.exception
    # Rich wraps the title to the table width, so match across line breaks.
    assert re.search(
        r"Evidence pack — manifest\s+counts \(nothing written\)", result.output
    )
    assert "risks" in result.output
    assert not out.exists()
    assert not list(Path(seeded_workdir["workdir"]).glob("evidence_pack_*.zip"))


# --- 11. Default output name -----------------------------------------------

def test_default_output_name(seeded_workdir, monkeypatch):
    """Default: evidence_pack_<YYYYMMDD>.zip in cwd (UTC date stamp)."""
    for stale in Path(seeded_workdir["workdir"]).glob("evidence_pack_*.zip"):
        stale.unlink()

    result = _invoke(seeded_workdir, monkeypatch, ["export"])
    assert result.exit_code == 0, result.output or result.exception

    produced = sorted(Path(seeded_workdir["workdir"]).glob("evidence_pack_*.zip"))
    assert len(produced) == 1
    assert re.fullmatch(r"evidence_pack_\d{8}\.zip", produced[0].name)
    with zipfile.ZipFile(produced[0]) as zf:
        assert zf.testzip() is None
        assert set(zf.namelist()) == ROOT_FILES | {
            "assessments/evidence_baseline/declarations.json",
            "assessments/evidence_baseline/gap_analysis.md",
        }