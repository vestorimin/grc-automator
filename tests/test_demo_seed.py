"""Tests for the demo-seed command (v0.7.1).

Covers: one-command seeding of a realistic demo workspace from the shipped
example files (ISO + RMiT + PDPA assessments, risk register with treatment
decisions, scored TPSA vendor), the validate-before-write guarantee, and the
re-run guard.

Honesty rules under test: all seeded content is labelled fictional; the
undecided risk stays undecided (treatment NULL); standalone risks keep NULL
linkage; a failed seed never leaves partial data behind.
"""

import json
from datetime import date, datetime, timezone
from pathlib import Path

from click.testing import CliRunner
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.cli import DEMO_NOTE, DEMO_ORG_DEFAULT, cli
from src.models.db import (Assessment, ControlState, Incident, Obligation,
                           Policy, RiskEntry, TpsaResponse, Vendor,
                           get_session, init_db)
from src.utils.framework_loader import load_framework


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _invoke(monkeypatch, db_path, args):
    """Invoke the CLI against a throwaway DB (click 8.x CliRunner has no env isolation)."""
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    monkeypatch.setenv("COLUMNS", "1000")  # keep rich from wrapping output lines
    return CliRunner().invoke(cli, args)


def _rows(model, db_path):
    """Read all rows of a model from the seeded database (CLI sessions are closed)."""
    session = sessionmaker(bind=create_engine(f"sqlite:///{db_path}"))()
    try:
        return session.query(model).all()
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Happy path: payload, database contents, cross-command consistency
# ---------------------------------------------------------------------------

def test_demo_seed_json_payload_and_database(tmp_path, monkeypatch):
    db_path = tmp_path / "demo.db"
    result = _invoke(monkeypatch, db_path, ["demo-seed", "--json"])
    assert result.exit_code == 0, result.output or result.exception

    payload = json.loads(result.output)
    # Fictional-data labelling is part of the payload contract.
    assert "fictional" in payload["note"] and "demo-seed" in payload["note"]
    # Counts mirror the shipped example files (data/example_control_states.yaml:
    # 7 declarations, data/example_rmit_states.yaml: 4,
    # data/example_pdpa_states.yaml: 6, answers file: 15).
    assert payload["iso_declarations"] == 7
    assert payload["rmit_declarations"] == 4
    assert payload["pdpa_declarations"] == 6
    assert payload["risk_entries"] == 4
    assert payload["vendor_responses"] == 15
    assert isinstance(payload["tpsa_overall_score"], (int, float))
    assert payload["tpsa_rating"]  # a rating band label, never empty
    assert payload["tpsa_concerns"] == 2  # T-05 and O-04 are scored 2 in the example file

    assessments = {a.name: a for a in _rows(Assessment, db_path)}
    assert set(assessments) == {"Demo Bank Berhad - ISMS Assessment",
                                "Demo Bank Berhad - RMiT Assessment",
                                "Demo Bank Berhad - PDPA Assessment"}
    frameworks = {a.framework for a in assessments.values()}
    # alias 'rmit' resolved to the catalog key; 'pdpa' likewise.
    assert frameworks == {"iso27001", "bnm-rmit", "pdpa"}
    for assessment in assessments.values():
        assert "fictional" in assessment.notes  # demo label persisted, not just printed

    iso_id = assessments["Demo Bank Berhad - ISMS Assessment"].id
    rmit_id = assessments["Demo Bank Berhad - RMiT Assessment"].id
    pdpa_id = assessments["Demo Bank Berhad - PDPA Assessment"].id
    states = _rows(ControlState, db_path)
    assert sum(1 for s in states if s.assessment_id == iso_id) == 7
    assert sum(1 for s in states if s.assessment_id == rmit_id) == 4
    assert sum(1 for s in states if s.assessment_id == pdpa_id) == 6
    # Every seeded control ID really exists in its catalog.
    catalogs = {iso_id: load_framework("iso27001"),
                rmit_id: load_framework("bnm-rmit"),
                pdpa_id: load_framework("pdpa")}
    for state in states:
        assert catalogs[state.assessment_id].get(state.control_id) is not None

    risks = _rows(RiskEntry, db_path)
    assert len(risks) == 4
    linked = [r for r in risks if r.assessment_id == iso_id]
    standalone = [r for r in risks if r.assessment_id is None]
    assert len(linked) == 3 and len(standalone) == 1
    assert {r.control_id for r in linked} == {"A.5.9", "A.5.15", "A.6.5"}
    undecided = [r for r in risks if r.treatment is None]
    assert len(undecided) == 1  # the undecided entry stays visible, treatment NULL
    assert undecided[0].control_id == "A.6.5" and undecided[0].treatment_rationale is None
    assert standalone[0].control_id is None  # standalone linkage stays NULL
    assert standalone[0].treatment == "transfer"

    vendors = _rows(Vendor, db_path)
    assert len(vendors) == 1 and vendors[0].criticality == "high"
    responses = _rows(TpsaResponse, db_path)
    assert len(responses) == 15
    assert all(0 <= r.score <= 5 for r in responses)


def test_demo_seed_register_readable_by_existing_commands(tmp_path, monkeypatch):
    """Seeded data must flow through the v0.7.0 register commands unchanged."""
    db_path = tmp_path / "demo.db"
    seeded = _invoke(monkeypatch, db_path, ["demo-seed", "--json"])
    assert seeded.exit_code == 0, seeded.output or seeded.exception

    result = _invoke(monkeypatch, db_path, ["risks", "--json"])
    assert result.exit_code == 0, result.output or result.exception
    rows = json.loads(result.output)
    assert len(rows) == 4
    treatments = sorted(r["treatment"] or "undecided" for r in rows)
    assert treatments == ["mitigate", "mitigate", "transfer", "undecided"]


def test_demo_seed_human_output(tmp_path, monkeypatch):
    db_path = tmp_path / "demo.db"
    result = _invoke(monkeypatch, db_path, ["demo-seed"])
    assert result.exit_code == 0, result.output or result.exception
    assert "Demo workspace seeded" in result.output
    assert "fictional" in result.output  # labelling survives in human output too
    assert "mitigate x2" in result.output and "transfer x1" in result.output
    assert "undecided x1" in result.output  # undecided surfaced, never hidden
    assert "Acme Cloud Sdn Bhd" in result.output


# ---------------------------------------------------------------------------
# v0.19.0: compliance-calendar obligations (spec docs/specs/compliance-calendar.md §8)
# ---------------------------------------------------------------------------

def test_demo_seed_obligations(tmp_path, monkeypatch):
    """Three fictional obligations seed with engine-validated cadence/anchor."""
    db_path = tmp_path / "demo.db"
    seeded = _invoke(monkeypatch, db_path, ["demo-seed", "--json"])
    assert seeded.exit_code == 0, seeded.output or seeded.exception
    assert json.loads(seeded.output)["obligations"] == 3

    obligations = {o.title: o for o in _rows(Obligation, db_path)}
    assert set(obligations) == {"Information security policy review",
                                "Privileged access review",
                                "TPSA reassessment of critical vendors"}
    by_title = obligations
    assert by_title["Information security policy review"].cadence == "annual"
    assert by_title["Information security policy review"].framework == "iso27001"
    assert by_title["Privileged access review"].cadence == "quarterly"
    # Internal practice: no framework label invented (stays NULL, not guessed).
    assert by_title["Privileged access review"].framework is None
    assert by_title["TPSA reassessment of critical vendors"].cadence == "semiannual"
    # One owner deliberately unset - the optional field stays visibly optional.
    assert by_title["TPSA reassessment of critical vendors"].owner is None
    # Anchors are fixed past acts, so next-due computation is deterministic.
    for obligation in obligations.values():
        assert obligation.anchor_date is not None  # NOT NULL by design

    human = _invoke(monkeypatch, tmp_path / "human.db", ["demo-seed"])  # fresh DB, human output
    assert human.exit_code == 0, human.output or human.exception
    assert "Compliance calendar: 3 obligations" in human.output


def test_demo_seed_obligation_guard_fires_on_titles(tmp_path, monkeypatch):
    """The obligation guard is title-based and aborts before any write.

    A fresh DB holds one pre-existing obligation carrying a demo title: the
    assessment/vendor guards pass (nothing else seeded), so the obligation-title
    guard is what fires — proving it works independently of the other guards.
    """
    db_path = tmp_path / "demo.db"
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    engine = init_db()
    session = get_session(engine)
    try:
        session.add(Obligation(title="Privileged access review", cadence="quarterly",
                               anchor_date=date(2025, 10, 15)))
        session.commit()
    finally:
        session.close()

    result = _invoke(monkeypatch, db_path, ["demo-seed"])
    assert result.exit_code == 1
    assert "Privileged access review" in result.output and "already exists" in result.output

    # The refused run wrote nothing: still exactly the one pre-existing obligation.
    assert len(_rows(Obligation, db_path)) == 1


# ---------------------------------------------------------------------------
# v0.20.0: PDPA breach-notification incidents (spec docs/specs/breach-notification.md §8)
# ---------------------------------------------------------------------------

TODAY = datetime.now(timezone.utc).date()  # derived states are computed against UTC today


def test_demo_seed_incidents(tmp_path, monkeypatch):
    """Three fictional incidents seed; recorded acts and NULLs stay literal."""
    db_path = tmp_path / "demo.db"
    seeded = _invoke(monkeypatch, db_path, ["demo-seed", "--json"])
    assert seeded.exit_code == 0, seeded.output or seeded.exception
    assert json.loads(seeded.output)["incidents"] == 3

    incidents = {i.title: i for i in _rows(Incident, db_path)}
    assert set(incidents) == {"Customer records exposed via misconfigured cloud bucket",
                              "Unencrypted laptop with staff records lost in transit",
                              "Suspected phishing compromise - under investigation"}
    for incident in incidents.values():
        assert DEMO_NOTE in incident.notes  # fictional label persisted, not just printed

    complete = incidents["Customer records exposed via misconfigured cloud bucket"]
    assert complete.harm_assessment == "significant_harm"
    assert complete.data_subjects_affected == 1200  # recorded count; fires the scale flag
    assert complete.notified_commissioner_on == date(2025, 10, 4)
    assert complete.notified_subjects_on == date(2025, 10, 8)
    assert complete.owner is None  # owner deliberately unset - optional field stays visible

    overdue = incidents["Unencrypted laptop with staff records lost in transit"]
    assert overdue.harm_assessment is None  # undecided stays NULL, never defaulted
    assert overdue.notified_commissioner_on is None and overdue.notified_subjects_on is None
    assert overdue.data_subjects_affected is None  # count unknown; never estimated
    assert overdue.owner == DEMO_ORG_DEFAULT

    unanchored = incidents["Suspected phishing compromise - under investigation"]
    assert unanchored.occurred_on is None and unanchored.became_aware_on is None
    assert unanchored.harm_assessment is None and unanchored.data_subjects_affected is None


def test_demo_seed_incident_states_via_engine(tmp_path, monkeypatch):
    """Seeded incidents produce exact derived states: one overdue, zero pending."""
    db_path = tmp_path / "demo.db"
    seeded = _invoke(monkeypatch, db_path, ["demo-seed", "--json"])
    assert seeded.exit_code == 0, seeded.output or seeded.exception

    result = _invoke(monkeypatch, db_path, ["incidents", "--json"])
    assert result.exit_code == 0, result.output or result.exception
    doc = json.loads(result.output)

    # Non-empty list: the six honesty notes stand alone; no empty-list seventh note.
    assert len(doc["notes"]) == 6
    assert doc["summary"] == {"total": 3, "overdue_notifications": 1,
                              "pending_notifications": 0, "harm_undecided": 2}

    # Urgency order: the overdue row first, then neutral rows by id.
    titles = [r["title"] for r in doc["rows"]]
    assert titles[0] == "Unencrypted laptop with staff records lost in transit"
    assert titles[-1] == "Suspected phishing compromise - under investigation"

    by_title = {r["title"]: r for r in doc["rows"]}
    complete = by_title["Customer records exposed via misconfigured cloud bucket"]
    assert complete["commissioner"]["state"] == "notified"
    assert complete["subjects"]["state"] == "notified"  # recorded act wins over any state
    assert complete["significant_scale"] is True
    assert "1,000" in complete["significant_scale_note"]

    overdue_row = by_title["Unencrypted laptop with staff records lost in transit"]
    # Awareness 2026-01-15 + 3-day guideline window -> due 2026-01-18; fixed past date,
    # so the row is permanently overdue whenever the demo runs.
    assert overdue_row["commissioner"]["state"] == "overdue"
    assert overdue_row["commissioner"]["due_date"] == "2026-01-18"
    assert overdue_row["commissioner"]["days_overdue"] == (TODAY - date(2026, 1, 18)).days
    assert overdue_row["subjects"]["state"] == "undecided"  # assessment not made

    unanchored = by_title["Suspected phishing compromise - under investigation"]
    assert unanchored["commissioner"]["state"] == "unanchored"
    assert unanchored["subjects"]["state"] == "undecided"


def test_demo_seed_incident_guard_fires_on_titles(tmp_path, monkeypatch):
    """The incident guard is title-based and aborts before any write.

    A fresh DB holds one pre-existing incident carrying a demo title: the
    assessment/vendor/obligation guards pass (nothing else seeded), so the
    incident-title guard is what fires — independently of the other guards.
    """
    db_path = tmp_path / "demo.db"
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    engine = init_db()
    session = get_session(engine)
    try:
        session.add(Incident(title="Suspected phishing compromise - under investigation"))
        session.commit()
    finally:
        session.close()

    result = _invoke(monkeypatch, db_path, ["demo-seed"])
    assert result.exit_code == 1
    assert "Suspected phishing compromise" in result.output and "already exists" in result.output

    # The refused run wrote nothing: still exactly the one pre-existing incident.
    assert len(_rows(Incident, db_path)) == 1


def test_demo_seed_incidents_human_output(tmp_path, monkeypatch):
    db_path = tmp_path / "demo.db"
    result = _invoke(monkeypatch, db_path, ["demo-seed"])
    assert result.exit_code == 0, result.output or result.exception
    assert "Breach incidents: 3 recorded (PDPA s12B)" in result.output


def test_demo_seed_incident_titles_fixed_under_custom_org(tmp_path, monkeypatch):
    """Incident titles are fixed fiction - they do not vary with --org-name."""
    db_path = tmp_path / "company_a.db"
    result = _invoke(monkeypatch, db_path, ["demo-seed", "--org-name", "Company A", "--json"])
    assert result.exit_code == 0, result.output or result.exception
    assert json.loads(result.output)["incidents"] == 3
    titles = {i.title for i in _rows(Incident, db_path)}
    assert len(titles) == 3  # same fictional incidents under any org name


# ---------------------------------------------------------------------------
# v0.22.0: policy-hub documents (spec docs/specs/policy-hub.md §8)
# ---------------------------------------------------------------------------

def test_demo_seed_policies(tmp_path, monkeypatch):
    """Three fictional policies seed; recorded acts and NULLs stay literal."""
    db_path = tmp_path / "demo.db"
    seeded = _invoke(monkeypatch, db_path, ["demo-seed", "--json"])
    assert seeded.exit_code == 0, seeded.output or seeded.exception
    assert json.loads(seeded.output)["policies"] == 3

    policies = {p.title: p for p in _rows(Policy, db_path)}
    assert set(policies) == {"Information security policy",
                             "Acceptable use policy",
                             "Data classification standard"}
    for policy in policies.values():
        assert DEMO_NOTE in policy.notes  # fictional label persisted, not just printed

    top = policies["Information security policy"]
    assert top.status == "approved"
    assert top.owner == "Security Team"
    assert top.control_ref == "A.5.1"  # factual pointer, not catalog-validated
    assert top.approved_on == date(2025, 3, 1)
    assert top.last_reviewed_on == date(2025, 4, 20)
    assert top.review_cadence == "annual"
    # The same recorded act visible in two modules: this policy's review date
    # equals the demo obligation's anchor date (no second act invented).
    obligations = {o.title: o for o in _rows(Obligation, db_path)}
    assert top.last_reviewed_on == obligations["Information security policy review"].anchor_date

    acceptable = policies["Acceptable use policy"]
    assert acceptable.status == "approved"
    assert acceptable.owner == "Head of IT Operations"
    assert acceptable.control_ref is None  # no mapping invented
    assert acceptable.approved_on is None  # approval date not recorded - never estimated
    assert acceptable.last_reviewed_on == date(2026, 6, 15)
    assert acceptable.review_cadence == "annual"

    draft = policies["Data classification standard"]
    assert draft.status == "draft"
    assert draft.owner is None  # owner not yet assigned - optional field stays visible
    assert draft.approved_on is None and draft.last_reviewed_on is None
    assert draft.review_cadence is None  # a draft has no review history to derive from

    human = _invoke(monkeypatch, tmp_path / "human.db", ["demo-seed"])  # fresh DB, human output
    assert human.exit_code == 0, human.output or human.exception
    assert "Policy hub: 3 documents" in human.output


def test_demo_seed_policy_states_via_engine(tmp_path, monkeypatch):
    """Seeded policies produce exact derived states under a fixed UTC date."""
    db_path = tmp_path / "demo.db"
    seeded = _invoke(monkeypatch, db_path, ["demo-seed", "--json"])
    assert seeded.exit_code == 0, seeded.output or seeded.exception

    result = _invoke(monkeypatch, db_path, ["policies", "--json"])
    assert result.exit_code == 0, result.output or result.exception
    doc = json.loads(result.output)

    # Recorded counts are deterministic: statuses are recorded acts.
    assert doc["summary"]["total"] == 3
    assert doc["summary"]["by_status"] == {"draft": 1, "approved": 2,
                                           "retired": 0, "unrecorded": 0}

    by_title = {r["title"]: r for r in doc["rows"]}

    # Row 1: single step from the recorded review date (2025-04-20 + annual ->
    # 2026-04-20). Permanently overdue for any run date after that due date -
    # a missed review stays overdue, never silently stepped forward.
    top = by_title["Information security policy"]
    assert top["next_review_due"] == "2026-04-20"
    assert top["review_overdue"] is True
    assert top["days_overdue"] == (TODAY - date(2026, 4, 20)).days

    # Row 3: the derivation gate blocks a draft with no recorded history.
    draft = by_title["Data classification standard"]
    assert draft["next_review_due"] is None
    assert draft["review_overdue"] is False
    assert draft["days_overdue"] is None

    # Row 2's due date is deterministic (2026-06-15 + annual -> 2027-06-15); its
    # overdue flag is deliberately NOT pinned - it flips honestly when that date
    # passes (single-step semantics; the flip behaviour is pinned in
    # test_policy_hub.py instead).
    acceptable = by_title["Acceptable use policy"]
    assert acceptable["next_review_due"] == "2027-06-15"

    # Summary/rows consistency: the overdue count always matches the rows.
    assert doc["summary"]["review_overdue"] == sum(
        1 for r in doc["rows"] if r["review_overdue"])

    # Order: row 1 first (overdue, or earliest due), draft last (non-derivable).
    titles = [r["title"] for r in doc["rows"]]
    assert titles[0] == "Information security policy"
    assert titles[-1] == "Data classification standard"


def test_demo_seed_policy_guard_fires_on_titles(tmp_path, monkeypatch):
    """The policy guard is title-based and aborts before any write.

    A fresh DB holds one pre-existing policy carrying a demo title: the
    assessment/vendor/obligation/incident guards pass (nothing else seeded),
    so the policy-title guard is what fires - independently of the others.
    """
    db_path = tmp_path / "demo.db"
    monkeypatch.setenv("GRC_DB_PATH", str(db_path))
    engine = init_db()
    session = get_session(engine)
    try:
        session.add(Policy(title="Information security policy", status="approved"))
        session.commit()
    finally:
        session.close()

    result = _invoke(monkeypatch, db_path, ["demo-seed"])
    assert result.exit_code == 1
    assert "Information security policy" in result.output and "already exists" in result.output

    # The refused run wrote nothing: still exactly the one pre-existing policy.
    assert len(_rows(Policy, db_path)) == 1


# ---------------------------------------------------------------------------
# Re-run guard: demo data is seeded once, never duplicated
# ---------------------------------------------------------------------------

def test_demo_seed_refuses_second_run(tmp_path, monkeypatch):
    db_path = tmp_path / "demo.db"
    first = _invoke(monkeypatch, db_path, ["demo-seed", "--json"])
    assert first.exit_code == 0, first.output or first.exception

    second = _invoke(monkeypatch, db_path, ["demo-seed"])
    assert second.exit_code == 1
    assert "already exists" in second.output

    # The refused run wrote nothing: counts are exactly the first seed's.
    assert len(_rows(Assessment, db_path)) == 3
    assert len(_rows(RiskEntry, db_path)) == 4
    assert len(_rows(Vendor, db_path)) == 1


# ---------------------------------------------------------------------------
# Validate-before-write: a failed seed leaves zero side effects
# ---------------------------------------------------------------------------

def test_demo_seed_unknown_control_fails_before_writes(tmp_path, monkeypatch):
    db_path = tmp_path / "demo.db"
    monkeypatch.setattr(
        "src.cli.gap_analyzer.parse_input_file",
        lambda path: {"A.9.99": {"status": "implemented", "evidence": None, "rationale": None}},
    )
    result = _invoke(monkeypatch, db_path, ["demo-seed"])
    assert result.exit_code == 1
    assert "A.9.99" in result.output and "not in the catalog" in result.output
    # Validation runs before init_db: not even the database file is created.
    assert not Path(db_path).exists()


def test_demo_seed_bad_tpsa_answers_fails_before_writes(tmp_path, monkeypatch):
    db_path = tmp_path / "demo.db"

    def broken_answers(path):
        raise ValueError("broken answers file")

    monkeypatch.setattr("src.cli.tpsa_engine.load_answers", broken_answers)
    result = _invoke(monkeypatch, db_path, ["demo-seed"])
    assert result.exit_code == 1
    assert "broken answers file" in result.output
    assert not Path(db_path).exists()  # nothing written, database never initialised


# ---------------------------------------------------------------------------
# v0.15.0: --org-name (demo scenarios - docs/specs/demo-scenarios.md)
# ---------------------------------------------------------------------------

def test_demo_seed_custom_org_name(tmp_path, monkeypatch):
    """The same fictional workspace seeds under any org name; labels intact."""
    db_path = tmp_path / "company_a.db"
    result = _invoke(monkeypatch, db_path, ["demo-seed", "--org-name", "Company A", "--json"])
    assert result.exit_code == 0, result.output or result.exception

    payload = json.loads(result.output)
    assert payload["org_name"] == "Company A"
    assert "fictional" in payload["note"]  # labelling survives the rename

    assessments = {a.name: a for a in _rows(Assessment, db_path)}
    assert set(assessments) == {"Company A - ISMS Assessment",
                                "Company A - RMiT Assessment",
                                "Company A - PDPA Assessment"}
    # Same declaration counts as the default org - only the names change.
    states = _rows(ControlState, db_path)
    assert len(states) == 7 + 4 + 6
    for assessment in assessments.values():
        assert "fictional" in assessment.notes
    assert len(_rows(RiskEntry, db_path)) == 4
    assert len(_rows(TpsaResponse, db_path)) == 15


def test_demo_seed_empty_org_name_rejected_before_writes(tmp_path, monkeypatch):
    """Whitespace-only org names fail before anything is written."""
    db_path = tmp_path / "demo.db"
    result = _invoke(monkeypatch, db_path, ["demo-seed", "--org-name", "   "])
    assert result.exit_code == 1
    assert "--org-name must not be empty" in result.output
    assert not Path(db_path).exists()  # validation precedes init_db


def test_demo_seed_second_org_aborts_on_vendor_guard(tmp_path, monkeypatch):
    """The vendor guard is org-independent: two demo workspaces never share a DB."""
    db_path = tmp_path / "demo.db"
    first = _invoke(monkeypatch, db_path, ["demo-seed"])  # default org
    assert first.exit_code == 0, first.output or first.exception

    second = _invoke(monkeypatch, db_path, ["demo-seed", "--org-name", "Company A"])
    assert second.exit_code == 1
    assert "Acme Cloud Sdn Bhd" in second.output and "already exists" in second.output

    # The refused run wrote nothing: the database still holds only the first seed.
    names = {a.name for a in _rows(Assessment, db_path)}
    assert names == {"Demo Bank Berhad - ISMS Assessment",
                     "Demo Bank Berhad - RMiT Assessment",
                     "Demo Bank Berhad - PDPA Assessment"}
    assert len(_rows(Vendor, db_path)) == 1