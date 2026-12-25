"""SQLAlchemy models and SQLite session helpers."""

from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, create_engine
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
    """A risk-register item with inherent and residual likelihood/impact.

    v0.7.0: risks can be linked to an assessment (and a framework control),
    carry a treatment decision using the ISO/IEC 27001 cl. 6.1.3 vocabulary
    (mitigate/transfer/avoid/accept; NULL = undecided) and its rationale.
    All linkage fields are nullable — standalone risks remain valid. No ORM
    relationship/cascade: linkage is validated at the API layer and assessment
    deletion is guarded, keeping the gap-to-risk audit trail explicit.
    """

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
    assessment_id: Mapped[int | None] = mapped_column(ForeignKey("assessments.id"), index=True)
    control_id: Mapped[str | None] = mapped_column(String(50))
    treatment: Mapped[str | None] = mapped_column(String(20))  # mitigate/transfer/avoid/accept; NULL = undecided
    treatment_rationale: Mapped[str | None] = mapped_column(Text)  # decision record, distinct from evidence
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)


class CorrectiveAction(Base):
    """Tracked remediation work attached to a registered risk.

    v0.9.0: the clause 10.2 loop - a treatment decision says what will be done;
    an action records the work (owner, due date, status). Actions attach only to
    registered risks, never to preview-only candidates. No ORM cascade: risk
    deletion is guarded while actions are attached, keeping the audit trail
    explicit (same pattern as assessment deletion and risk linkage).
    """

    __tablename__ = "corrective_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    risk_id: Mapped[int] = mapped_column(ForeignKey("risk_register.id"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    owner: Mapped[str | None] = mapped_column(String(200))
    due_date: Mapped[date | None] = mapped_column(Date)  # ISO date; NULL = no due date set
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)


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


class ServiceNowMapping(Base):
    """One local <-> remote record pair for ServiceNow sync (spec §7).

    `last_synced_hash` is the baseline both sides agreed on at last sync — the
    divergence test is "current-side hash != baseline". Fresh table: create_all
    handles it, no _migrate ALTER needed.
    """

    __tablename__ = "servicenow_mappings"

    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(10), nullable=False, index=True)  # risk | action
    local_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    sys_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    last_synced_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)


class ServiceNowSyncRun(Base):
    """One sync execution (direction push|pull|both); mirrors the probe_runs precedent."""

    __tablename__ = "servicenow_sync_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    direction: Mapped[str] = mapped_column(String(5), nullable=False)  # push | pull | both
    status: Mapped[str] = mapped_column(String(5), nullable=False)  # ok | error
    summary: Mapped[str] = mapped_column(Text, nullable=False)  # JSON counts

    events: Mapped[list["ServiceNowSyncEvent"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class ServiceNowSyncEvent(Base):
    """One logged sync event — provenance is auditable from the log alone (§11.7).

    Action vocabulary: created, updated, imported, skipped, conflict,
    resolved_local, resolved_remote, error. Conflicts are logged, never
    auto-resolved; resolution only via an explicit operator choice (§8.3).
    """

    __tablename__ = "servicenow_sync_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("servicenow_sync_runs.id"), index=True)
    entity_type: Mapped[str] = mapped_column(String(10), nullable=False)  # risk | action
    local_id: Mapped[int | None] = mapped_column(Integer)
    sys_id: Mapped[str | None] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    detail: Mapped[str] = mapped_column(Text, nullable=False)

    run: Mapped["ServiceNowSyncRun"] = relationship(back_populates="events")


class Obligation(Base):
    """A human-recorded recurring compliance obligation (v0.19.0).

    Spec docs/specs/compliance-calendar.md §2. The calendar never fabricates
    dates: `anchor_date` is a recorded act (NOT NULL — an obligation without an
    anchor cannot compute anything), and the next due date is derived at read
    time from anchor + cadence, never stored. No status column: an obligation
    is recurring by definition and does not "complete"; occurrence-level
    tracking belongs to corrective actions.
    """

    __tablename__ = "obligations"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    framework: Mapped[str | None] = mapped_column(String(50))  # free text; not catalog-validated
    cadence: Mapped[str] = mapped_column(String(20), nullable=False)  # monthly|quarterly|semiannual|annual|biennial
    anchor_date: Mapped[date] = mapped_column(Date, nullable=False)  # recorded reference date; strict ISO
    owner: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)


class Incident(Base):
    """A human-recorded personal-data-breach incident (v0.20.0).

    Spec docs/specs/breach-notification.md §2. Every date is a recorded act —
    the tool never guesses when anything happened, and guideline-derived
    deadlines (72h/7d, JPDP DBN v1.0) are computed at read time by the engine,
    never stored. `harm_assessment` is tri-state: significant_harm |
    no_significant_harm | NULL = undecided (literal NULL, never defaulted). No
    status column: recorded notification acts are the state; per-channel state
    is derived at read time.
    """

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    occurred_on: Mapped[date | None] = mapped_column(Date)  # recorded act; often approximate
    became_aware_on: Mapped[date | None] = mapped_column(Date)  # computation anchor (§6.2 examples)
    harm_assessment: Mapped[str | None] = mapped_column(String(20))  # significant_harm|no_significant_harm|NULL=undecided
    data_subjects_affected: Mapped[int | None] = mapped_column(Integer)  # recorded count only
    notified_commissioner_on: Mapped[date | None] = mapped_column(Date)  # recorded act
    notified_subjects_on: Mapped[date | None] = mapped_column(Date)  # recorded act
    owner: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)


class Policy(Base):
    """A human-recorded information-security policy document (v0.22.0).

    Spec docs/specs/policy-hub.md §2. The hub records documents as they are
    approved and reviewed; it never drafts or infers them. `status` is
    four-state: draft | approved | retired | NULL = unrecorded (literal NULL,
    never defaulted to draft). Review state is derived at read time by the
    engine from recorded review history + cadence with a single step forward -
    a missed review stays honestly overdue until a human records a new one
    (§3.3). No linkage to assessment control states: assessments remain the
    authoritative compliance record.
    """

    __tablename__ = "policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)  # scope/purpose summary
    status: Mapped[str | None] = mapped_column(String(20))  # draft|approved|retired|NULL=unrecorded
    owner: Mapped[str | None] = mapped_column(String(200))  # role name, recorded
    control_ref: Mapped[str | None] = mapped_column(String(50))  # free-text pointer; not catalog-validated
    approved_on: Mapped[date | None] = mapped_column(Date)  # recorded act; drafts may lack it
    last_reviewed_on: Mapped[date | None] = mapped_column(Date)  # recorded act; review anchor
    review_cadence: Mapped[str | None] = mapped_column(String(20))  # calendar vocabulary or NULL
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)


class AuditLog(Base):
    """Append-only change history for GRC state changes made via the web API.

    One row per actual change, committed in the same session/transaction as the
    change it describes (spec docs/specs/audit-trail.md). Action vocabulary:
    created, updated, deleted, attached. Entity-type vocabulary: assessment,
    control_state, risk, corrective_action, vendor, vendor_response,
    probe_target, obligation, incident, policy. No actor attribution — the app
    has no auth; entries record what changed and when (server UTC), never a
    fabricated user/IP.
    """

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, index=True)
    action: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    entity_id: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[str] = mapped_column(Text, nullable=False)


def make_engine(db_path: str | Path | None = None):
    """Create a SQLite engine; relative paths resolve against the project root."""
    settings = load_settings()
    path = resolve_path(db_path or settings["database"]["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(f"sqlite:///{path}")


def _migrate(engine) -> None:
    """Idempotent column migrations for databases that predate a release.

    create_all() never adds columns to existing tables, so new columns must be
    ALTERed explicitly (ControlState.rationale in v0.6.0; the risk_register
    linkage/treatment columns in v0.7.0 — the NAS database predates both).
    Safe on every startup and CLI invocation: PRAGMA check first, no-op when
    the column is present or the table does not exist yet (create_all runs
    before this and creates fresh tables with all columns). Each table is
    checked independently so a missing one never skips the other's migration.
    """
    with engine.begin() as conn:
        def columns_for(table: str) -> set[str] | None:
            exists = conn.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if exists is None:
                return None  # fresh database — create_all will add the table with all columns
            return {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}

        cols = columns_for("control_states")
        if cols is not None and "rationale" not in cols:
            conn.exec_driver_sql("ALTER TABLE control_states ADD COLUMN rationale TEXT")

        cols = columns_for("risk_register")
        if cols is not None:
            for name, ddl in (
                ("assessment_id", "ALTER TABLE risk_register ADD COLUMN assessment_id INTEGER"),
                ("control_id", "ALTER TABLE risk_register ADD COLUMN control_id VARCHAR(50)"),
                ("treatment", "ALTER TABLE risk_register ADD COLUMN treatment VARCHAR(20)"),
                ("treatment_rationale", "ALTER TABLE risk_register ADD COLUMN treatment_rationale TEXT"),
            ):
                if name not in cols:
                    conn.exec_driver_sql(ddl)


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