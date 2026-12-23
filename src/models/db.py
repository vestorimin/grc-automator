"""SQLAlchemy models and SQLite session helpers."""

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
    sessionmaker,
)

from ..utils.config import load_settings, resolve_path


def utcnow_naive() -> datetime:
    """UTC now without tzinfo (SQLite stores naive timestamps)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Assessment(Base):
    """A named gap-analysis run against one framework."""

    __tablename__ = "assessments"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    framework: Mapped[str] = mapped_column(String(50), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)

    states: Mapped[list["ControlState"]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan"
    )


class ControlState(Base):
    """Declared implementation status of one control within an assessment.

    `rationale` is the SoA justification (ISO/IEC 27001 clause 6.1.3(d)): why
    the control is applied or excluded. It is deliberately distinct from
    `evidence` (proof of implementation) — the two are never conflated.
    """

    __tablename__ = "control_states"

    id: Mapped[int] = mapped_column(primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id"), index=True)
    control_id: Mapped[str] = mapped_column(String(50), index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    evidence: Mapped[str | None] = mapped_column(Text)
    rationale: Mapped[str | None] = mapped_column(Text)  # SoA justification, cl. 6.1.3(d)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)

    assessment: Mapped["Assessment"] = relationship(back_populates="states")


class RiskEntry(Base):
    """A risk-register item with inherent and residual likelihood/impact."""

    __tablename__ = "risk_register"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    inherent_likelihood: Mapped[int] = mapped_column(Integer, nullable=False)
    inherent_impact: Mapped[int] = mapped_column(Integer, nullable=False)
    residual_likelihood: Mapped[int | None] = mapped_column(Integer)
    residual_impact: Mapped[int | None] = mapped_column(Integer)
    owner: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), default="open", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)


class Vendor(Base):
    """A third party under assessment in the TPSA workflow."""

    __tablename__ = "vendors"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    service: Mapped[str | None] = mapped_column(Text)
    criticality: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)

    responses: Mapped[list["TpsaResponse"]] = relationship(
        back_populates="vendor", cascade="all, delete-orphan"
    )


class TpsaResponse(Base):
    """One scored questionnaire answer for a vendor."""

    __tablename__ = "tpsa_responses"

    id: Mapped[int] = mapped_column(primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    question_id: Mapped[str] = mapped_column(String(20), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)

    vendor: Mapped["Vendor"] = relationship(back_populates="responses")


class ProbeTarget(Base):
    """A named observation point for infrastructure evidence probes.

    The kind determines which probes apply and which config fields are valid:
    https (url), host_ports (host + expect_open/expect_closed), path (path +
    max_age_hours + optional glob). Config is stored as JSON text and validated
    against the kind at add/update time — never at probe-run time.
    """

    __tablename__ = "probe_targets"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # https | host_ports | path
    config: Mapped[str] = mapped_column(Text, nullable=False)  # JSON
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)


class ProbeRun(Base):
    """One execution of the probe suite over enabled (or filtered) targets."""

    __tablename__ = "probe_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    triggered_by: Mapped[str] = mapped_column(String(10), nullable=False)  # cli | api
    summary: Mapped[str] = mapped_column(Text, nullable=False)  # JSON {pass, warn, fail, error}

    results: Mapped[list["ProbeResult"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class ProbeResult(Base):
    """One probe observation against one target within a run.

    Evidence, not assessment: statuses describe what was observed on declared
    targets at observed_at. Nothing here feeds control status automatically —
    attaching to a control is an explicit, logged action (engines/probes.py).
    """

    __tablename__ = "probe_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("probe_runs.id"), index=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("probe_targets.id"), index=True)
    probe_key: Mapped[str] = mapped_column(String(40), index=True)  # the trend query key
    status: Mapped[str] = mapped_column(String(10), nullable=False)  # pass | warn | fail | error
    value: Mapped[str] = mapped_column(Text, nullable=False)  # JSON payload per probe
    detail: Mapped[str] = mapped_column(Text, nullable=False)  # human-readable one-liner
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, index=True)

    run: Mapped["ProbeRun"] = relationship(back_populates="results")


def make_engine(db_path: str | Path | None = None):
    """Create a SQLite engine; relative paths resolve against the project root."""
    settings = load_settings()
    path = resolve_path(db_path or settings["database"]["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(f"sqlite:///{path}")


def _migrate(engine) -> None:
    """Idempotent column migrations for databases that predate a release.

    create_all() never adds columns to existing tables, so new columns must be
    ALTERed explicitly (e.g. ControlState.rationale, added in v0.6.0 — the NAS
    database predates it). Safe on every startup and CLI invocation: PRAGMA
    check first, no-op when the column is present or the table does not exist
    yet (create_all runs before this and creates fresh tables with all columns).
    """
    with engine.begin() as conn:
        exists = conn.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='control_states'"
        ).fetchone()
        if exists is None:
            return  # fresh database — nothing to migrate
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(control_states)")}
        if "rationale" not in columns:
            conn.exec_driver_sql("ALTER TABLE control_states ADD COLUMN rationale TEXT")


def init_db(engine=None):
    """Create all tables and apply pending column migrations. Returns the engine."""
    engine = engine if engine is not None else make_engine()
    Base.metadata.create_all(engine)
    _migrate(engine)
    return engine


def get_session(engine=None):
    """Return a new Session bound to the configured (or given) engine."""
    engine = engine if engine is not None else make_engine()
    return sessionmaker(bind=engine)()