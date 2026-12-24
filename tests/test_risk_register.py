"""Tests for the risk-register extension (v0.7.0).

Covers: the linkage/treatment column migration (db.py `_migrate`), the engine
contracts in src/engines/risk_register.py (spec §5), the extended risk CRUD +
candidates/summary endpoints (spec §6), and the `risks` / `risk-candidates`
CLI commands (spec §7). Spec: docs/specs/risk-register.md.

Honesty rules under test: candidates carry no fabricated scores, every derived
artifact is labelled provisional, undecided treatments are surfaced not hidden.
"""

import json
import os
import tempfile
from pathlib import Path

import pytest
from click.testing import CliRunner
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.cli import cli
from src.engines import risk_register, risk_scorer
from src.models.db import Assessment, ControlState, RiskEntry, _migrate, init_db
from src.utils.framework_loader import load_framework


# ---------------------------------------------------------------------------
# Migration: linkage/treatment columns on databases that predate v0.7.0
# ---------------------------------------------------------------------------

def test_migrate_adds_linkage_columns_to_legacy_table(tmp_path):
    """A pre-v0.7.0 risk_register table gets all four ALTERs, data intact."""
    db_path = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE risk_register ("
            "id INTEGER PRIMARY KEY, title VARCHAR(300) NOT NULL, description TEXT, "
            "inherent_likelihood INTEGER NOT NULL, inherent_impact INTEGER NOT NULL, "
            "residual_likelihood INTEGER, residual_impact INTEGER, "
            "owner VARCHAR(200), status VARCHAR(30) NOT NULL, created_at DATETIME)"
        )
        conn.exec_driver_sql(
            "INSERT INTO risk_register (title, inherent_likelihood, inherent_impact, status) "
            "VALUES ('Legacy risk', 3, 3, 'open')"
        )

    _migrate(engine)  # adds the four v0.7.0 columns
    with engine.begin() as conn:
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(risk_register)")}
        assert {"assessment_id", "control_id", "treatment", "treatment_rationale"} <= columns
        row = conn.exec_driver_sql(
            "SELECT title, assessment_id, control_id, treatment, treatment_rationale "
            "FROM risk_register"
        ).fetchone()
    assert row == ("Legacy risk", None, None, None, None)  # existing row survives, new fields NULL

    _migrate(engine)  # idempotent: second run is a no-op, no error


def test_migrate_fresh_db_has_all_columns(tmp_path):
    """Fresh DBs get the columns from create_all; missing tables are skipped."""
    engine = init_db(create_engine(f"sqlite:///{tmp_path / 'fresh.db'}"))
    with engine.begin() as conn:
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(risk_register)")}
    assert {"assessment_id", "control_id", "treatment", "treatment_rationale"} <= columns

    empty = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    _migrate(empty)  # no tables yet -> must not raise


# ---------------------------------------------------------------------------
# Engine (pure functions, real iso27001 catalog — spec §5)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def iso_catalog():
    return load_framework("iso27001")


def test_validate_treatment_accepts_vocabulary_and_none():
    assert risk_register.validate_treatment(None) is None
    for option in risk_register.TREATMENT_OPTIONS:
        assert risk_register.validate_treatment(option) == option
    assert risk_register.validate_treatment("  Mitigate ") == "mitigate"  # strip/lower


def test_validate_treatment_rejects_unknown():
    with pytest.raises(ValueError, match="mitigate"):
        risk_register.validate_treatment("eliminate")


def test_derive_candidates_one_per_gap_in_severity_order(iso_catalog):
    states = {
        "A.5.1": {"status": "partial", "evidence": "Rollout to branches in progress"},
        "A.6.5": {"status": "not_implemented", "evidence": None},
        "A.5.30": {"status": "planned", "evidence": None},
        "A.5.9": {"status": "implemented", "evidence": "Register exported"},
        "A.5.14": {"status": "not_applicable", "evidence": None},
    }
    candidates = risk_register.derive_candidates(iso_catalog, states)

    # GAP_STATUSES severity order: not_implemented, planned, partial; ids tiebreak.
    assert [c["control_id"] for c in candidates] == ["A.6.5", "A.5.30", "A.5.1"]
    for candidate in candidates:
        assert candidate["derived"] is True
        # Exact key set — no likelihood/impact/score fields are ever fabricated.
        assert set(candidate) == {
            "control_id", "title", "description", "group", "gap_status", "evidence", "derived",
        }
    by_id = {c["control_id"]: c for c in candidates}
    assert by_id["A.5.1"]["gap_status"] == "partial"
    assert "Evidence on record: Rollout to branches in progress" in by_id["A.5.1"]["description"]
    assert "Evidence on record" not in by_id["A.6.5"]["description"]  # no evidence -> no line


def test_candidate_note_is_provisional_label():
    assert "Provisional" in risk_register.CANDIDATE_NOTE
    assert "not a formal risk assessment" in risk_register.CANDIDATE_NOTE


def test_summarize_counts_bands_treatments_and_linkage():
    matrix = risk_scorer.RiskMatrix()

    def entry(**overrides):
        base = {
            "inherent": matrix.assess(3, 3),
            "treatment": None,
            "status": "open",
            "assessment_id": None,
            "residual": None,
        }
        base.update(overrides)
        return base

    summary = risk_register.summarize([
        entry(treatment="mitigate", status="treating", assessment_id=5,
              residual=matrix.assess(2, 2)),
        entry(inherent=matrix.assess(1, 1)),  # undecided, unlinked, unscored
        entry(inherent=matrix.assess(5, 5), treatment="accept", status="accepted"),
    ])

    assert summary["total"] == 3
    assert sum(summary["by_inherent_band"].values()) == 3
    assert summary["by_treatment"] == {
        "mitigate": 1, "transfer": 0, "avoid": 0, "accept": 1, "undecided": 1,
    }
    assert summary["linked_to_assessment"] == 1
    assert summary["residual_unscored"] == 2
    assert summary["by_status"]["treating"] == 1


# ---------------------------------------------------------------------------
# API endpoints (isolated DB; _state cleared so module order cannot leak engines)
# ---------------------------------------------------------------------------

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture(scope="module")
def risk_api():
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_risk_api_")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(Path(tmp_dir) / "risk_test.db")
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


def _create_assessment(risk_api, name, framework="iso27001"):
    resp = risk_api.post("/api/assessments", json={"name": name, "framework": framework})
    assert resp.status_code == 201
    return resp.json()


def test_risk_round_trip_new_fields(risk_api):
    aid = _create_assessment(risk_api, "Risk linkage baseline")["id"]
    payload = {
        "title": "Phishing exposure on finance desk",
        "inherent_likelihood": 4,
        "inherent_impact": 4,
        "assessment_id": aid,
        "control_id": "A.5.1",  # must exist in the iso27001 catalog
        "treatment": "  Mitigate ",  # normalised at persist time
        "treatment_rationale": "Awareness programme + MFA rollout planned.",
    }
    created = risk_api.post("/api/risks", json=payload)
    assert created.status_code == 201
    body = created.json()
    assert body["assessment_id"] == aid
    assert body["control_id"] == "A.5.1"
    assert body["treatment"] == "mitigate"
    assert body["treatment_rationale"].startswith("Awareness programme")
    assert body["derived"] is True  # linked to an assessment

    listed = risk_api.get("/api/risks").json()
    match = next(r for r in listed if r["id"] == body["id"])
    assert match["treatment"] == "mitigate" and match["assessment_id"] == aid


def test_treatment_vocabulary_rejected(risk_api):
    resp = risk_api.post("/api/risks", json={
        "title": "Bad treatment", "inherent_likelihood": 2, "inherent_impact": 2,
        "treatment": "eliminate",
    })
    assert resp.status_code == 400
    assert "mitigate" in resp.json()["detail"]


def test_status_vocabulary_rejected(risk_api):
    resp = risk_api.post("/api/risks", json={
        "title": "Bad status", "inherent_likelihood": 2, "inherent_impact": 2,
        "status": "mitigating",
    })
    assert resp.status_code == 400
    assert "treating" in resp.json()["detail"]

    # PATCH validates too - validation runs before the existence check, so an
    # unknown id with a bad status still gets 400 (not 404).
    patch = risk_api.patch("/api/risks/9999", json={
        "title": "Ghost patch", "inherent_likelihood": 2, "inherent_impact": 2,
        "status": "bogus",
    })
    assert patch.status_code == 400


def test_status_normalised_at_persist(risk_api):
    created = risk_api.post("/api/risks", json={
        "title": "Status normalisation", "inherent_likelihood": 2, "inherent_impact": 2,
        "status": "  Treating ",
    })
    assert created.status_code == 201
    assert created.json()["status"] == "treating"

    patched = risk_api.patch(f"/api/risks/{created.json()['id']}", json={
        "title": "Status normalisation", "inherent_likelihood": 2, "inherent_impact": 2,
        "status": "Accepted",
    })
    assert patched.status_code == 200
    assert patched.json()["status"] == "accepted"

    # Omitted status falls back to the "open" default (full-replacement semantics).
    defaulted = risk_api.patch(f"/api/risks/{created.json()['id']}", json={
        "title": "Status normalisation", "inherent_likelihood": 2, "inherent_impact": 2,
    })
    assert defaulted.json()["status"] == "open"

    risk_api.delete(f"/api/risks/{created.json()['id']}")


def test_half_set_residual_degrades_per_row(risk_api):
    # The write API rejects half-set residuals, so simulate the only path that
    # can produce one: a ServiceNow pull landing in the DB directly. Trigger a
    # cheap request first so lazy init has created the schema for the insert.
    risk_api.get("/api/risk-summary")
    engine = create_engine(f"sqlite:///{os.environ['GRC_DB_PATH']}")
    session = sessionmaker(bind=engine)()
    entry = RiskEntry(
        title="Half-set residual (sync-shaped)",
        inherent_likelihood=3, inherent_impact=3,
        residual_likelihood=2, residual_impact=None,  # only one half recorded
    )
    session.add(entry)
    session.commit()
    eid = entry.id
    session.close()

    listed = risk_api.get("/api/risks")
    assert listed.status_code == 200  # one bad row must not 400 the whole list
    row = next(r for r in listed.json() if r["id"] == eid)
    assert row["residual"] is None and row["comparison"] is None
    assert row["data_warning"] and "likelihood/impact" in row["data_warning"]
    assert row["residual_likelihood"] == 2 and row["residual_impact"] is None

    # The export projects the recorded half instead of dropping it; the band
    # stays null because one value cannot be banded.
    doc = risk_api.get("/api/risk-export").json()
    exp_row = next(r for r in doc["rows"] if r["id"] == eid)
    assert exp_row["residual_likelihood"] == 2
    assert exp_row["residual_impact"] is None
    assert exp_row["residual_band"] is None

    # A fully scored row carries no warning.
    clean = risk_api.post("/api/risks", json={
        "title": "Fully scored comparison", "inherent_likelihood": 3, "inherent_impact": 3,
        "residual_likelihood": 2, "residual_impact": 2,
    }).json()
    assert clean["data_warning"] is None

    risk_api.delete(f"/api/risks/{eid}")
    risk_api.delete(f"/api/risks/{clean['id']}")


def test_control_id_requires_assessment(risk_api):
    resp = risk_api.post("/api/risks", json={
        "title": "Orphan control link", "inherent_likelihood": 2, "inherent_impact": 2,
        "control_id": "A.5.1",
    })
    assert resp.status_code == 400
    assert "assessment_id" in resp.json()["detail"]


def test_unknown_assessment_rejected(risk_api):
    resp = risk_api.post("/api/risks", json={
        "title": "Ghost assessment", "inherent_likelihood": 2, "inherent_impact": 2,
        "assessment_id": 9999,
    })
    # Referenced resource missing -> 404 (not 400): consistent with every other
    # "not found" path in the API (probe-attach, risk/action/vendor lookups).
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"]

    # Same rule on the update path: an existing risk pointing at a ghost assessment.
    created = risk_api.post("/api/risks", json={
        "title": "Link later", "inherent_likelihood": 2, "inherent_impact": 2,
    })
    assert created.status_code == 201
    resp = risk_api.patch(f"/api/risks/{created.json()['id']}", json={
        "title": "Link later", "inherent_likelihood": 2, "inherent_impact": 2,
        "assessment_id": 9999,
    })
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"]


def test_control_must_exist_in_catalog(risk_api):
    aid = _create_assessment(risk_api, "Catalog check baseline")["id"]
    resp = risk_api.post("/api/risks", json={
        "title": "Wrong catalog", "inherent_likelihood": 2, "inherent_impact": 2,
        "assessment_id": aid, "control_id": "A.9.99",
    })
    assert resp.status_code == 400
    assert "catalog" in resp.json()["detail"]


def test_risk_candidates_endpoint_shape(risk_api):
    aid = _create_assessment(risk_api, "Candidates baseline")["id"]
    states = [
        {"control_id": "A.5.1", "status": "partial", "evidence": "Partial rollout"},
        {"control_id": "A.6.5", "status": "not_implemented"},
        {"control_id": "A.5.30", "status": "planned"},
    ]
    assert risk_api.put(f"/api/assessments/{aid}/states", json=states).status_code == 200

    payload = risk_api.get(f"/api/assessments/{aid}/risk-candidates").json()
    assert payload["assessment_id"] == aid
    assert payload["framework"] == "iso27001"
    assert payload["derived"] is True
    assert payload["note"] == risk_register.CANDIDATE_NOTE
    assert [c["control_id"] for c in payload["candidates"]] == ["A.6.5", "A.5.30", "A.5.1"]
    for candidate in payload["candidates"]:
        assert set(candidate) == {
            "control_id", "title", "description", "group", "gap_status", "evidence", "derived",
        }

    # Preview only: nothing persisted by the derivation itself.
    listed = risk_api.get("/api/risks").json()
    assert all(r["title"] != c["title"] for r in listed for c in payload["candidates"])


def test_risk_candidates_unknown_assessment_404(risk_api):
    assert risk_api.get("/api/assessments/9999/risk-candidates").status_code == 404


def test_risk_candidates_framework_agnostic(risk_api):
    """Gap derivation works for any framework — ISO is the headline case, not a gate."""
    csf = load_framework("nist-csf")
    first_id = csf.controls[0].id
    aid = _create_assessment(risk_api, "CSF candidates baseline", framework="nist-csf")["id"]
    assert risk_api.put(
        f"/api/assessments/{aid}/states",
        json=[{"control_id": first_id, "status": "not_implemented"}],
    ).status_code == 200

    payload = risk_api.get(f"/api/assessments/{aid}/risk-candidates").json()
    assert payload["framework"] == "nist-csf"
    assert [c["control_id"] for c in payload["candidates"]] == [first_id]


def test_risk_summary_counts(risk_api):
    risks = risk_api.get("/api/risks").json()
    summary = risk_api.get("/api/risk-summary").json()

    assert summary["total"] == len(risks)
    assert sum(summary["by_inherent_band"].values()) == summary["total"]
    assert sum(summary["by_treatment"].values()) == summary["total"]
    assert "undecided" in summary["by_treatment"]  # surfaced, never hidden
    assert summary["linked_to_assessment"] == sum(
        1 for r in risks if r["assessment_id"] is not None
    )
    assert summary["residual_unscored"] == sum(1 for r in risks if r["residual"] is None)


def test_risk_summary_exposes_matrix_thresholds(risk_api):
    """The summary carries the server's band thresholds so client-side heatmap
    colours/legends never diverge from server verdicts (risk-heatmap.md §4)."""
    summary = risk_api.get("/api/risk-summary").json()
    thresholds = summary["matrix"]["thresholds"]
    assert thresholds == {"low": 6, "medium": 12, "high": 19}  # settings.yaml defaults

    def expected_band(score):
        if score <= thresholds["low"]:
            return "Low"
        if score <= thresholds["medium"]:
            return "Medium"
        if score <= thresholds["high"]:
            return "High"
        return "Critical"

    # Consistency: every listed risk's server-assigned band matches the exposed
    # thresholds — the frontend derives its displays from exactly these numbers.
    for r in risk_api.get("/api/risks").json():
        assert r["inherent"]["band"] == expected_band(r["inherent"]["score"])


def test_patch_full_replacement_clears_new_fields(risk_api):
    aid = _create_assessment(risk_api, "PATCH semantics baseline")["id"]
    created = risk_api.post("/api/risks", json={
        "title": "Before patch", "inherent_likelihood": 3, "inherent_impact": 3,
        "assessment_id": aid, "control_id": "A.5.1",
        "treatment": "transfer", "treatment_rationale": "Cyber insurance bound.",
    }).json()

    patched = risk_api.patch(f"/api/risks/{created['id']}", json={
        "title": "After patch", "inherent_likelihood": 2, "inherent_impact": 2,
    }).json()
    # Full-replacement semantics (unchanged from v0.6.x): omitted fields reset to null.
    assert patched["assessment_id"] is None
    assert patched["control_id"] is None
    assert patched["treatment"] is None
    assert patched["treatment_rationale"] is None
    assert patched["derived"] is False


def test_assessment_delete_guard_then_unlink(risk_api):
    aid = _create_assessment(risk_api, "Delete guard baseline")["id"]
    risk_id = risk_api.post("/api/risks", json={
        "title": "Guarded risk", "inherent_likelihood": 3, "inherent_impact": 3,
        "assessment_id": aid,
    }).json()["id"]

    blocked = risk_api.delete(f"/api/assessments/{aid}")
    assert blocked.status_code == 409
    assert "linked" in blocked.json()["detail"]

    unlinked = risk_api.patch(f"/api/risks/{risk_id}", json={
        "title": "Guarded risk", "inherent_likelihood": 3, "inherent_impact": 3,
    })
    assert unlinked.status_code == 200
    assert unlinked.json()["assessment_id"] is None

    assert risk_api.delete(f"/api/assessments/{aid}").status_code == 204


# ---------------------------------------------------------------------------
# CLI (spec §7): table/JSON/filter, candidate banner, exit codes
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def cli_env():
    """Throwaway DB with one ISO assessment, gap states, and two register rows."""
    tmp_dir = tempfile.mkdtemp(prefix="grc_risk_cli_")
    db_path = str(Path(tmp_dir) / "risk_cli.db")
    engine = init_db(create_engine(f"sqlite:///{db_path}"))
    session = sessionmaker(bind=engine)()
    iso = Assessment(name="CLI baseline", framework="iso27001")
    session.add(iso)
    session.commit()
    iso_id = iso.id
    session.add_all([
        ControlState(assessment_id=iso_id, control_id="A.5.1", status="partial",
                     evidence="Partial rollout"),
        ControlState(assessment_id=iso_id, control_id="A.6.5", status="not_implemented"),
        RiskEntry(title="Linked risk", inherent_likelihood=3, inherent_impact=3,
                  assessment_id=iso_id, control_id="A.5.1", treatment="mitigate",
                  status="treating"),
        RiskEntry(title="Standalone risk", inherent_likelihood=2, inherent_impact=2),
    ])
    session.commit()
    session.close()
    return {"db": db_path, "iso_id": iso_id}


def _invoke(env, monkeypatch, args):
    """Invoke the CLI against the throwaway DB (click 8.x CliRunner has no env isolation)."""
    monkeypatch.setenv("GRC_DB_PATH", env["db"])
    monkeypatch.setenv("COLUMNS", "1000")  # keep rich from wrapping table cells
    return CliRunner().invoke(cli, args)


def test_risks_cli_table_shows_treatment_and_source(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risks"])
    assert result.exit_code == 0, result.output or result.exception
    assert "Linked risk" in result.output and "Standalone risk" in result.output
    assert "mitigate" in result.output
    assert "undecided" in result.output  # undecided surfaced, never hidden
    assert f"assessment #{cli_env['iso_id']} · A.5.1" in result.output


def test_risks_cli_json(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risks", "--json"])
    assert result.exit_code == 0, result.output or result.exception
    rows = json.loads(result.output)
    linked = next(r for r in rows if r["title"] == "Linked risk")
    standalone = next(r for r in rows if r["title"] == "Standalone risk")
    assert linked["treatment"] == "mitigate"
    assert linked["assessment_id"] == cli_env["iso_id"] and linked["control_id"] == "A.5.1"
    assert standalone["treatment"] is None and standalone["assessment_id"] is None


def test_risks_cli_assessment_filter(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risks", "--assessment", str(cli_env["iso_id"]), "--json"])
    assert result.exit_code == 0, result.output or result.exception
    rows = json.loads(result.output)
    assert len(rows) == 1 and rows[0]["title"] == "Linked risk"


def test_risks_cli_unknown_assessment_exits_1(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risks", "--assessment", "9999"])
    assert result.exit_code == 1
    assert "not found" in result.output


def test_risk_candidates_cli_banner_and_table(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risk-candidates", str(cli_env["iso_id"])])
    assert result.exit_code == 0, result.output or result.exception
    assert "Provisional candidates" in result.output  # provisional label never lost
    assert risk_register.CANDIDATE_NOTE.split(".")[0] in result.output
    assert "A.6.5" in result.output and "A.5.1" in result.output


def test_risk_candidates_cli_json(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risk-candidates", str(cli_env["iso_id"]), "--json"])
    assert result.exit_code == 0, result.output or result.exception
    payload = json.loads(result.output)
    assert payload["derived"] is True
    assert payload["note"] == risk_register.CANDIDATE_NOTE
    assert [c["control_id"] for c in payload["candidates"]] == ["A.6.5", "A.5.1"]
    for candidate in payload["candidates"]:
        assert set(candidate) == {
            "control_id", "title", "description", "group", "gap_status", "evidence", "derived",
        }


def test_risk_candidates_cli_unknown_assessment_exits_1(cli_env, monkeypatch):
    result = _invoke(cli_env, monkeypatch, ["risk-candidates", "9999"])
    assert result.exit_code == 1
    assert "not found" in result.output