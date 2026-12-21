"""Tests for SQLAlchemy models and database initialisation (uses temp DBs only)."""

from src.models.control import Control, FrameworkCatalog
from src.models.db import Assessment, ControlState, Vendor, init_db, make_engine


def test_control_model_defaults():
    control = Control(id="A.5.1", framework="iso27001")
    assert control.title == ""
    assert control.extra == {}
    assert control.parent is None


def test_catalog_lookup():
    catalog = FrameworkCatalog(
        framework="test", name="Test", version="1", publisher="n/a",
        controls=[Control(id="X.1", framework="test"), Control(id="X.2", framework="test")],
    )
    assert catalog.get("X.1").id == "X.1"
    assert catalog.get("X.9") is None


def test_init_db_creates_tables(tmp_path):
    engine = make_engine(tmp_path / "test.db")
    init_db(engine)
    from sqlalchemy import inspect

    tables = set(inspect(engine).get_table_names())
    assert {"assessments", "control_states", "risk_register", "vendors", "tpsa_responses"} <= tables


def test_assessment_state_relationship(tmp_path):
    engine = make_engine(tmp_path / "rel.db")
    init_db(engine)
    from src.models.db import get_session

    session = get_session(engine)
    assessment = Assessment(name="test-run", framework="iso27001")
    assessment.states.append(ControlState(control_id="A.5.1", status="implemented"))
    session.add(assessment)
    session.add(Vendor(name="Acme", criticality="high"))
    session.commit()

    loaded = session.query(Assessment).one()
    assert len(loaded.states) == 1
    assert loaded.states[0].status == "implemented"