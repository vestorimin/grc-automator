"""FastAPI backend: JSON API + static dashboard for GRC Automator.

Design notes:
- One SQLAlchemy engine and one set of framework catalogs are created lazily
  on first use (lazy init keeps tests simple: set GRC_DB_PATH before the first
  request and everything follows).
- All engines (gap, maturity, risk, TPSA, mapper) are reused as-is; this layer
  only serialises payloads and validates input.
- The AI chat endpoint degrades gracefully: Basalt runs on the operator's PC,
  not necessarily on the NAS, so an unreachable server yields a clear 503
  instead of a hung request (fast socket probe before calling the model).
"""

import json
import socket
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from .. import __version__
from ..ai.client import BasaltClient
from ..ai.grc_assistant import GrcAssistant
from ..ai.summary_writer import write_executive_summary
from ..engines import compliance_report, coverage_map, crosswalk, derive, gap_analyzer, mapper
from ..engines import maturity as maturity_engine
from ..engines import probes
from ..engines import (
    action_report,
    calendar as calendar_engine,
    corrective_actions,
    incidents as incidents_engine,
    policies as policies_engine,
    risk_export,
    risk_register,
    risk_report,
    risk_scorer,
    soa,
    soa_report,
    summary_report,
    tpsa as tpsa_engine,
)
from ..integrations.servicenow.client import ServiceNowNotConfigured, require_client
from ..integrations.servicenow.sync import run_sync
from ..models.db import (
    Assessment,
    AuditLog,
    ControlState,
    CorrectiveAction,
    Incident,
    Obligation,
    Policy,
    ProbeResult,
    ProbeRun,
    ProbeTarget,
    RiskEntry,
    ServiceNowMapping,
    ServiceNowSyncEvent,
    ServiceNowSyncRun,
    TpsaResponse,
    Vendor,
    init_db,
    make_engine,
    utcnow_naive,
)
from ..utils.config import load_settings, resolve_path
from ..utils.framework_loader import load_all, resolve_framework_key
from ..utils.reporter import slug as _slug

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="GRC Automator", version=__version__)


# ---------------------------------------------------------------------------
# Security response headers — the dashboard ships its own remediation, so the
# security_headers probe observes real hardening rather than a gap. The strict
# CSP is safe by audit (2026-12-23): the frontend loads exactly two external
# scripts (/vendor/chart.umd.js, /app.js) with zero inline <script>/<style>
# blocks, style attributes or handlers, and no data: URIs — so 'self'-only
# directives hold. CSSOM .style writes in app.js are not subject to style-src.
# HSTS is only honoured by browsers over HTTPS (RFC 6797 §7.2), so setting it
# unconditionally is harmless on plain HTTP and effective once TLS is enabled.
# ---------------------------------------------------------------------------
@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["Strict-Transport-Security"] = "max-age=31536000"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


# Lazily initialised shared state: engine, session factory, catalogs, matrix.
# Endpoints run in a thread pool, so concurrent first requests can race the
# lazy init. The lock plus the "matrix" completion sentinel (the LAST key
# written) make a partial state impossible to observe or reuse — a plain
# "if not _state" check let a second request skip init after "engine" was set
# and then KeyError on "catalogs" (seen on fresh databases, v0.15.0 smoke).
# A failed init leaves no sentinel, so the next request retries instead of
# poisoning the process permanently.
_state: dict[str, Any] = {}
_init_lock = threading.Lock()


def _ensure_initialized() -> None:
    if "matrix" in _state:  # completion sentinel — last key written below
        return
    with _init_lock:
        if "matrix" in _state:
            return
        try:
            engine = init_db(make_engine())
        except (sqlite3.DatabaseError, SQLAlchemyError) as exc:
            # Unwritable/corrupt database (e.g. NAS volume full or read-only):
            # surface 503 instead of a 500 stack trace. SQLAlchemy wraps raw
            # sqlite errors, so both families are caught. The sentinel is not
            # set, so the next request retries initialization once fixed.
            raise HTTPException(status_code=503, detail=f"Database unavailable: {exc}") from exc
        _state["engine"] = engine
        _state["SessionFactory"] = sessionmaker(bind=engine)
        _state["catalogs"] = load_all()
        _state["crosswalks"] = crosswalk.load_crosswalks()
        _state["matrix"] = risk_scorer.RiskMatrix()


def _session():
    return _state["SessionFactory"]()


# ---------------------------------------------------------------------------
# Audit trail (spec: docs/specs/audit-trail.md)
#
# Append-only change history for GRC state changes made through the web API.
# Every mutating endpoint queues its entry in the SAME session before commit,
# so the entry and the change persist together or not at all; guard failures
# (400/404/409/422) raise before any mutation and write nothing. No actor
# attribution anywhere — the app has no auth, so entries record what changed
# and when (server UTC), never a fabricated user/IP. Bulk endpoints log only
# rows that actually changed (server-side diff), so re-saving an unchanged
# form produces zero noise.
# ---------------------------------------------------------------------------

def _audit(session, action: str, entity_type: str, detail: str, entity_id: int | None = None) -> None:
    """Queue one audit entry in the caller's session (commits with the change)."""
    session.add(AuditLog(action=action, entity_type=entity_type, entity_id=entity_id, detail=detail))


def _fmt_change(field: str, old: Any, new: Any) -> str | None:
    """One 'field: old → new' fragment for a changed field; None when unchanged.

    Values render factually: strings quoted (empty string as 'empty'), null as
    'unset', dates/numbers as-is. Used by full-replacement PATCH diffs so the
    log never claims a change that did not happen.
    """
    if old == new:
        return None

    def show(value: Any) -> str:
        if value is None:
            return "unset"
        if isinstance(value, str):
            return f"'{value}'" if value else "empty"
        return str(value)

    return f"{field}: {show(old)} → {show(new)}"


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

# max_length values mirror the String(n) column widths in models/db.py — SQLite
# does not enforce VARCHAR lengths, so without these an oversized input would
# persist beyond the declared schema intent. Text columns stay unbounded (they
# have no width to violate). Over-long input yields FastAPI's standard 422.


class AssessmentIn(BaseModel):
    name: str = Field(max_length=200)
    framework: str = Field(max_length=50)
    notes: str | None = None


class AssessmentPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    notes: str | None = None


class StateItem(BaseModel):
    control_id: str = Field(max_length=50)
    status: str = Field(max_length=30)
    evidence: str | None = None
    rationale: str | None = None  # SoA justification (cl. 6.1.3(d)); distinct from evidence


class RiskIn(BaseModel):
    title: str = Field(max_length=300)
    description: str | None = None
    inherent_likelihood: int
    inherent_impact: int
    residual_likelihood: int | None = None
    residual_impact: int | None = None
    owner: str | None = Field(default=None, max_length=200)
    status: str = "open"
    # v0.7.0: assessment/control linkage + treatment decision (cl. 6.1.3 vocabulary)
    assessment_id: int | None = None
    control_id: str | None = None  # requires assessment_id
    treatment: str | None = None  # mitigate/transfer/avoid/accept; null = undecided
    treatment_rationale: str | None = None  # decision record, distinct from evidence


class ActionIn(BaseModel):
    """Corrective-action input (v0.9.0, spec docs/specs/corrective-actions.md §7).

    Full-replacement semantics on PATCH, identical to RiskIn: omitted fields
    reset to null/default, so clearing owner/due_date is a supported honest
    operation. due_date is ISO YYYY-MM-DD or null (= no due date set); status
    uses the clause 10.2 tracking vocabulary (open/in_progress/completed/cancelled).
    """

    title: str = Field(max_length=300)
    description: str | None = None
    owner: str | None = Field(default=None, max_length=200)
    due_date: str | None = None  # ISO YYYY-MM-DD; null = no due date set
    status: str = "open"  # open | in_progress | completed | cancelled


class VendorIn(BaseModel):
    name: str = Field(max_length=200)
    service: str | None = None
    criticality: str = "medium"


class TpsaAnswerIn(BaseModel):
    question_id: str = Field(max_length=20)
    score: int
    notes: str | None = None


class ChatIn(BaseModel):
    # No DB backing, but the question is forwarded to the local model — cap it
    # so a stray paste cannot balloon prompt context.
    question: str = Field(max_length=4000)
    framework: str | None = None
    use_context: bool = True


class ProbeTargetIn(BaseModel):
    name: str = Field(max_length=100)
    kind: str = Field(max_length=20)  # https | host_ports | path
    config: dict[str, Any]
    enabled: bool = True


class ProbeTargetPatch(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    kind: str | None = Field(default=None, max_length=20)
    config: dict[str, Any] | None = None
    enabled: bool | None = None


class ProbeRunIn(BaseModel):
    target: str | None = None  # run only this named target; default: all enabled


class AttachEvidenceIn(BaseModel):
    assessment_id: int
    control_id: str


class SyncIn(BaseModel):
    """ServiceNow sync request (spec §10). direction/on_conflict are validated
    in the endpoint so bad values yield 400 rather than a silent fallback."""

    direction: str = "both"
    on_conflict: str | None = None
    dry_run: bool = False


class ObligationIn(BaseModel):
    """Compliance-obligation input (v0.19.0, spec docs/specs/compliance-calendar.md §5).

    Reused for PATCH with full-replacement semantics (same as RiskIn): title,
    cadence and anchor_date are required on every write — they are the essence
    of an obligation and their columns are NOT NULL, so there is nothing honest
    to reset them to. Omitted optional fields (description/framework/owner/notes)
    reset to null. cadence/anchor_date are validated by the engine before
    persist; bad values yield 400 with the vocabulary in the message.
    """

    title: str = Field(max_length=300)
    description: str | None = None
    framework: str | None = Field(default=None, max_length=50)  # free text; not catalog-validated
    cadence: str = ""  # monthly|quarterly|semiannual|annual|biennial (required)
    anchor_date: str = ""  # ISO YYYY-MM-DD, required — a recorded act, never NULL
    owner: str | None = Field(default=None, max_length=200)
    notes: str | None = None


class IncidentIn(BaseModel):
    """Breach-incident input (v0.20.0, spec docs/specs/breach-notification.md §5).

    Reused for PATCH with full-replacement semantics (same as obligations):
    title is required on every write; omitted optional fields reset to null.
    All dates are recorded acts and may be null - an incident under investigation
    legitimately has no awareness date yet. harm_assessment accepts the engine
    vocabulary or null/blank (= undecided, never defaulted); it and the date
    strings are validated by the engine before persist - bad values yield 400.
    Oversized title / negative count hit Pydantic constraints → standard 422.
    """

    title: str = Field(max_length=300)
    description: str | None = None
    occurred_on: str | None = None  # ISO YYYY-MM-DD or null (context, not an anchor)
    became_aware_on: str | None = None  # ISO YYYY-MM-DD or null — the computation anchor
    harm_assessment: str | None = None  # significant_harm|no_significant_harm|null/blank=undecided
    data_subjects_affected: int | None = Field(default=None, ge=0)
    notified_commissioner_on: str | None = None
    notified_subjects_on: str | None = None
    owner: str | None = Field(default=None, max_length=200)
    notes: str | None = None


class PolicyIn(BaseModel):
    """Policy-hub input (v0.22.0, spec docs/specs/policy-hub.md §5).

    Reused for PATCH with full-replacement semantics (same as obligations/
    incidents): title is required on every write; omitted optional fields
    reset to null. Status accepts the engine vocabulary or null/blank (=
    unrecorded, literal NULL - never defaulted to draft); control_ref is a
    free-text factual pointer (e.g. 'A.5.1'), not catalog-validated. All dates
    are recorded acts and may be null; status/cadence/dates are validated by
    the engine before persist - bad values yield 400. Oversized title/owner/
    control_ref hit Pydantic constraints → standard 422.
    """

    title: str = Field(max_length=300)
    description: str | None = None
    status: str | None = None  # draft|approved|retired|null/blank=unrecorded
    owner: str | None = Field(default=None, max_length=200)
    control_ref: str | None = Field(default=None, max_length=50)  # free text; not catalog-validated
    approved_on: str | None = None  # ISO YYYY-MM-DD or null (drafts may lack it)
    last_reviewed_on: str | None = None  # ISO YYYY-MM-DD or null — the review anchor
    review_cadence: str | None = None  # calendar vocabulary or null/blank=not recorded
    notes: str | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _catalog_or_400(key: str):
    """Resolve a user-supplied framework name to its loaded catalog."""
    try:
        canonical = resolve_framework_key(key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    catalog = _state["catalogs"].get(canonical)
    if catalog is None:  # pragma: no cover - loader and registry stay in sync
        raise HTTPException(status_code=404, detail=f"Framework '{canonical}' not loaded")
    return canonical, catalog


def _assessment_or_404(session, assessment_id: int) -> Assessment:
    assessment = session.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status_code=404, detail=f"Assessment {assessment_id} not found")
    return assessment


def _states_dict(session, assessment_id: int) -> dict[str, dict]:
    rows = session.execute(
        select(ControlState).where(ControlState.assessment_id == assessment_id)
    ).scalars()
    return {
        row.control_id: {"status": row.status, "evidence": row.evidence, "rationale": row.rationale}
        for row in rows
    }


def _assessment_payload(session, assessment: Assessment) -> dict:
    states = [
        {"control_id": s.control_id, "status": s.status, "evidence": s.evidence, "rationale": s.rationale}
        for s in sorted(assessment.states, key=lambda s: s.control_id)
    ]
    return {
        "id": assessment.id,
        "name": assessment.name,
        "framework": assessment.framework,
        "framework_name": _state["catalogs"][assessment.framework].name
        if assessment.framework in _state["catalogs"] else assessment.framework,
        "notes": assessment.notes,
        "created_at": assessment.created_at.isoformat(timespec="seconds"),
        "updated_at": assessment.updated_at.isoformat(timespec="seconds"),
        "states": states,
    }


def _risk_payload(entry: RiskEntry) -> dict:
    matrix = _state["matrix"]
    inherent = matrix.assess(entry.inherent_likelihood, entry.inherent_impact)
    residual = None
    comparison = None
    data_warning = None
    if entry.residual_likelihood is not None and entry.residual_impact is not None:
        residual = matrix.assess(entry.residual_likelihood, entry.residual_impact)
        comparison = risk_scorer.compare(inherent, residual)
    elif entry.residual_likelihood is not None or entry.residual_impact is not None:
        # A half-set residual can only reach the DB via ServiceNow pull (the
        # mapping projects the two halves independently); the write API rejects
        # it. Degrade per row instead of 400-ing the whole list: show exactly
        # what is recorded, compute nothing, and surface the anomaly.
        data_warning = (
            "Residual risk records only one of likelihood/impact; no residual "
            "score was computed. Record both halves to enable comparison."
        )
    return {
        "id": entry.id,
        "title": entry.title,
        "description": entry.description,
        "owner": entry.owner,
        "status": entry.status,
        "inherent_likelihood": entry.inherent_likelihood,
        "inherent_impact": entry.inherent_impact,
        "residual_likelihood": entry.residual_likelihood,
        "residual_impact": entry.residual_impact,
        "inherent": inherent,
        "residual": residual,
        "comparison": comparison,
        "data_warning": data_warning,  # None unless a half-set residual is stored
        "assessment_id": entry.assessment_id,
        "control_id": entry.control_id,
        "treatment": entry.treatment,
        "treatment_rationale": entry.treatment_rationale,
        "derived": entry.assessment_id is not None,
        "created_at": entry.created_at.isoformat(timespec="seconds"),
    }


def _action_payload(action: CorrectiveAction, risk: RiskEntry) -> dict:
    """Project a stored action into the row shape used by API and exports (§5.1).

    Parent-risk context (title, assessment/control linkage) is resolved from the
    action's risk so every payload stands alone for auditors. `overdue` is
    computed here at read time from recorded fields - never stored, never
    inferred; completed/cancelled actions are never flagged however old their
    due date (spec §3.3). One shape everywhere: per-risk and global endpoints
    return identical payloads.
    """
    today = datetime.now(timezone.utc).date()
    return {
        "id": action.id,
        "risk_id": action.risk_id,
        "risk_title": risk.title,
        "title": action.title,
        "description": action.description,
        "owner": action.owner,
        "due_date": action.due_date.isoformat() if action.due_date else None,
        "status": action.status,
        "overdue": corrective_actions.is_overdue(action.due_date, action.status, today),
        "source_assessment_id": risk.assessment_id,
        "source_control_id": risk.control_id,
        "created_at": action.created_at.isoformat(timespec="seconds"),
    }


def _validate_action_input(payload: ActionIn) -> None:
    """Reject blank titles and invalid vocabulary early with clear messages.

    Mirrors _validate_risk_input style: status via validate_action_status (the
    error message lists the full vocabulary), due_date via parse_due_date (strict
    ISO YYYY-MM-DD, so an unparseable date is never silently stored as NULL).
    """
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Action title is required")
    try:
        corrective_actions.validate_action_status(payload.status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        corrective_actions.parse_due_date(payload.due_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _validate_risk_input(payload: RiskIn) -> None:
    """Reject out-of-scale values and invalid linkage early with clear messages."""
    matrix = _state["matrix"]
    try:
        matrix.assess(payload.inherent_likelihood, payload.inherent_impact)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if (payload.residual_likelihood is None) != (payload.residual_impact is None):
        raise HTTPException(
            status_code=400, detail="Residual risk needs both likelihood and impact"
        )
    if payload.residual_likelihood is not None:
        try:
            matrix.assess(payload.residual_likelihood, payload.residual_impact)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Treatment vocabulary (cl. 6.1.3 options); normalisation happens at persist time.
    try:
        risk_register.validate_treatment(payload.treatment)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Status vocabulary (the register's four-status style); blank falls back to
    # the "open" default, normalisation happens at persist time.
    try:
        risk_register.validate_risk_status(payload.status or "open")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if payload.control_id is not None and payload.assessment_id is None:
        raise HTTPException(
            status_code=400, detail="control_id requires assessment_id (linkage needs assessment context)"
        )
    if payload.assessment_id is not None:
        with _session() as session:
            assessment = session.get(Assessment, payload.assessment_id)
            if assessment is None:
                # Referenced resource missing -> 404, matching every other
                # "not found" path (probe-attach precedent, risk/action/vendor GETs).
                raise HTTPException(status_code=404, detail=f"Assessment {payload.assessment_id} not found")
            if payload.control_id is not None:
                catalog = _state["catalogs"].get(assessment.framework)
                known = {c.id for c in catalog.controls} if catalog else set()
                if payload.control_id not in known:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Control '{payload.control_id}' is not in the {assessment.framework} catalog",
                    )


def _normalised_treatment(value: str | None) -> str | None:
    """Strip/lower a treatment value; vocabulary already validated by the caller."""
    if value is None:
        return None
    return risk_register.validate_treatment(value)


def _normalised_risk_status(value: str | None) -> str:
    """Strip/lower a risk status (blank -> "open"); vocabulary already validated."""
    return risk_register.validate_risk_status(value or "open")


def _basalt_reachable(host: str, port: int, timeout: float = 2.0) -> bool:
    """Fast TCP probe - avoids the OpenAI client's long retry/timeout on chat."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _markdown_response(text: str, filename: str) -> Response:
    return Response(
        content=text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Meta / health
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health() -> dict:
    _ensure_initialized()
    cfg = load_settings()["basalt_api"]
    host, port = str(cfg["host"]), int(cfg["port"])
    return {
        "status": "ok",
        "version": __version__,
        "frameworks": sorted(_state["catalogs"]),
        "basalt": {"host": host, "port": port, "reachable": _basalt_reachable(host, port)},
    }


@app.get("/api/frameworks")
def list_frameworks() -> list[dict]:
    _ensure_initialized()
    return [
        {
            "key": key,
            "name": catalog.name,
            "version": catalog.version,
            "publisher": catalog.publisher,
            "license": catalog.license,
            "verified_date": catalog.verified_date,
            "unit": catalog.unit,
            "scope_status": catalog.scope_status,
            "scope_label": catalog.scope_label,
            "scope_detail": catalog.scope_detail,
            "control_count": len(catalog.controls),
            "source_url": catalog.source_url,
        }
        for key, catalog in sorted(_state["catalogs"].items())
    ]


@app.get("/api/frameworks/{key}/controls")
def browse_controls(key: str, q: str = "", group: str = "") -> list[dict]:
    _ensure_initialized()
    _, catalog = _catalog_or_400(key)
    needle = q.strip().lower()
    items = []
    for control in catalog.controls:
        label = control.extra.get("parent_label") or control.parent or ""
        if group and label != group:
            continue
        if needle and needle not in f"{control.id} {control.title} {control.statement}".lower():
            continue
        items.append(
            {
                "id": control.id,
                "title": control.title,
                "statement": control.statement,
                "group": label,
                "parent": control.parent,
                "extra": control.extra,
            }
        )
    return items


# ---------------------------------------------------------------------------
# Unified view + connection map (catalog-level, cross-framework)
# ---------------------------------------------------------------------------

# Presentational domain clusters for the connection map. Grouping is by subject
# matter for layout only — it never implies an assessed relationship between
# frameworks, and the UI labels it as presentational.
_DOMAIN_GROUPS = {
    "infosec": ("Information security", ["iso27001", "nist-csf", "cis-controls", "nist-sp800-53"]),
    "ai-governance": ("AI governance", ["iso42001", "genai-profile", "nist-ai-rmf"]),
    "malaysian-regulation": ("Malaysian regulation", ["bnm-rmit", "mas-trm", "pdpa"]),
}


def _domain_of(key: str) -> str:
    for domain, (_label, members) in _DOMAIN_GROUPS.items():
        if key in members:
            return domain
    return "other"


@app.get("/api/unified")
def unified_catalog() -> dict:
    """Side-by-side control database across every loaded framework.

    Each column is one catalog exactly as published — no shared taxonomy is
    invented across frameworks, so the view never implies an equivalence that
    has not been hand-checked. The only cross-framework links surfaced here are
    curated crosswalk entries, each carrying its verification status; candidate
    entries are reported as candidates, never as authoritative mappings.
    """
    _ensure_initialized()
    columns = []
    for key, catalog in sorted(_state["catalogs"].items()):
        columns.append({
            "framework": key,
            "name": catalog.name,
            "version": catalog.version,
            "publisher": catalog.publisher,
            "unit": catalog.unit,
            "scope_status": catalog.scope_status,
            "scope_label": catalog.scope_label,
            "scope_detail": catalog.scope_detail,
            "control_count": len(catalog.controls),
            "controls": [
                {
                    "id": control.id,
                    "title": control.title,
                    "statement": control.statement,
                    "group": control.extra.get("parent_label") or control.parent or "",
                }
                for control in catalog.controls
            ],
        })

    links = []
    for file in _state["crosswalks"]:
        for entry in file["entries"]:
            links.append({
                "source_framework": file["source_framework"],
                "source_id": entry["source"],
                "target_framework": file["target_framework"],
                "target_id": entry["target"],
                "relationship": entry["relationship"],
                "rationale": entry["rationale"],
                "verification": entry["verification"],
                "verified_against": entry["verified_against"],
            })

    return {
        "columns": columns,
        "links": links,
        "relationship_labels": crosswalk.RELATIONSHIP_LABELS,
        "disclaimer": (
            "Columns are the source catalogs shown side by side; no shared taxonomy "
            "is invented across frameworks. Cross-framework links come only from "
            "curated crosswalk entries and carry their verification status."
        ),
    }


@app.get("/api/connections")
def connection_map() -> dict:
    """Framework-level connection graph for the Connection Map tab.

    Edges are drawn only from two honest sources:

    1. ``crosswalk`` — curated, hand-verified control pairs between two
       frameworks, aggregated per framework pair and split by verification.
    2. ``structural`` — catalog-declared structural links, e.g. NIST GenAI
       Profile actions whose parent IDs are NIST AI RMF subcategories.

    Same-ID collisions and token-overlap suggestions are deliberately excluded:
    neither is an authoritative mapping (see :mod:`coverage_map`).
    """
    _ensure_initialized()
    catalogs = _state["catalogs"]

    nodes = [
        {
            "key": key,
            "name": catalog.name,
            "version": catalog.version,
            "publisher": catalog.publisher,
            "unit": catalog.unit,
            "scope_status": catalog.scope_status,
            "scope_label": catalog.scope_label,
            "control_count": len(catalog.controls),
            "domain": _domain_of(key),
        }
        for key, catalog in sorted(catalogs.items())
    ]

    edges: list[dict] = []
    for file in _state["crosswalks"]:
        src, tgt = file["source_framework"], file["target_framework"]
        if src not in catalogs or tgt not in catalogs:  # pragma: no cover - loader keeps these in sync
            continue
        relationships: dict[str, int] = {}
        for entry in file["entries"]:
            relationships[entry["relationship"]] = relationships.get(entry["relationship"], 0) + 1
        verified = sum(1 for e in file["entries"] if e["verification"] == "verified")
        edges.append({
            "source": src,
            "target": tgt,
            "kind": "crosswalk",
            "pairs": len(file["entries"]),
            "verified": verified,
            "candidate": len(file["entries"]) - verified,
            "relationships": relationships,
            "label": f"{len(file['entries'])} curated control pairs",
        })

    genai = catalogs.get("genai-profile")
    rmf = catalogs.get("nist-ai-rmf")
    if genai is not None and rmf is not None:
        count = sum(1 for control in genai.controls if rmf.get(control.parent) is not None)
        if count:
            edges.append({
                "source": "genai-profile",
                "target": "nist-ai-rmf",
                "kind": "structural",
                "pairs": count,
                "verified": count,
                "candidate": 0,
                "relationships": {},
                "label": f"{count} actions operationalise RMF subcategories",
            })

    return {
        "nodes": nodes,
        "edges": edges,
        "domains": {key: label for key, (label, _members) in _DOMAIN_GROUPS.items()},
        "relationship_labels": crosswalk.RELATIONSHIP_LABELS,
        "disclaimer": (
            "Edges come only from curated crosswalk pairs and catalog-declared "
            "structural links. Domain clusters are a presentational grouping by "
            "subject matter, not an assessed relationship."
        ),
    }


@app.get("/api/example/states")
def example_states() -> dict:
    """Parsed example control states (ISO 27001) for the 'load example' button."""
    path = resolve_path("data/example_control_states.yaml")
    try:
        return {"framework": "iso27001", "states": gap_analyzer.parse_input_file(path)}
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=f"Example file unavailable: {exc}") from exc


@app.get("/api/example/tpsa-answers")
def example_tpsa_answers() -> dict:
    path = resolve_path("data/example_tpsa_answers.yaml")
    try:
        return {"responses": tpsa_engine.load_answers(path)}
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=f"Example file unavailable: {exc}") from exc


# ---------------------------------------------------------------------------
# Assessments + control states
# ---------------------------------------------------------------------------

@app.get("/api/assessments")
def list_assessments() -> list[dict]:
    _ensure_initialized()
    with _session() as session:
        assessments = session.query(Assessment).order_by(Assessment.updated_at.desc()).all()
        return [
            {
                "id": a.id,
                "name": a.name,
                "framework": a.framework,
                "framework_name": _state["catalogs"][a.framework].name
                if a.framework in _state["catalogs"] else a.framework,
                "notes": a.notes,
                "updated_at": a.updated_at.isoformat(timespec="seconds"),
                "declared": session.execute(
                    select(func.count())
                    .select_from(ControlState)
                    .where(ControlState.assessment_id == a.id)
                ).scalar_one(),
            }
            for a in assessments
        ]


@app.post("/api/assessments", status_code=201)
def create_assessment(payload: AssessmentIn) -> dict:
    _ensure_initialized()
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Assessment name is required")
    key, _ = _catalog_or_400(payload.framework)
    with _session() as session:
        assessment = Assessment(
            name=payload.name.strip(), framework=key, notes=payload.notes
        )
        session.add(assessment)
        try:
            session.flush()  # assigns id; unique-name violation surfaces here
            _audit(session, "created", "assessment",
                   f"created assessment '{assessment.name}' ({assessment.framework})", assessment.id)
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(status_code=409, detail=f"An assessment named '{payload.name}' already exists") from None
        session.refresh(assessment)
        return _assessment_payload(session, assessment)


@app.get("/api/assessments/{assessment_id}")
def get_assessment(assessment_id: int) -> dict:
    _ensure_initialized()
    with _session() as session:
        return _assessment_payload(session, _assessment_or_404(session, assessment_id))


@app.patch("/api/assessments/{assessment_id}")
def update_assessment(assessment_id: int, payload: AssessmentPatch) -> dict:
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        # Diff first: a no-op PATCH (or one that changes nothing) logs nothing —
        # an audit entry claiming activity that did not happen would misrepresent
        # the log (spec §6 rule 6). The updated_at bookkeeping alone is not a change.
        changes: list[str] = []
        if payload.name is not None:
            new_name = payload.name.strip()
            if not new_name:
                raise HTTPException(status_code=400, detail="Assessment name cannot be empty")
            frag = _fmt_change("name", assessment.name, new_name)
            if frag:
                changes.append(frag)
            assessment.name = new_name
        if payload.notes is not None:
            frag = _fmt_change("notes", assessment.notes, payload.notes)
            if frag:
                changes.append(frag)
            assessment.notes = payload.notes
        assessment.updated_at = utcnow_naive()
        if changes:
            _audit(session, "updated", "assessment", "; ".join(changes), assessment.id)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(status_code=409, detail=f"An assessment named '{payload.name}' already exists") from None
        session.refresh(assessment)
        return _assessment_payload(session, assessment)


@app.delete("/api/assessments/{assessment_id}", status_code=204)
def delete_assessment(assessment_id: int) -> None:
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        # Guard the gap-to-risk audit trail: linked risks must be unlinked first.
        linked = (
            session.query(RiskEntry)
            .filter(RiskEntry.assessment_id == assessment_id)
            .count()
        )
        if linked:
            raise HTTPException(
                status_code=409,
                detail=f"{linked} risk(s) are linked to this assessment — unlink or delete them first",
            )
        # Capture identity before the row is gone; entity_id keeps the deleted
        # row's id as a historical reference (spec §3.4).
        name, framework = assessment.name, assessment.framework
        session.delete(assessment)  # cascades to control states
        _audit(session, "deleted", "assessment", f"deleted assessment '{name}' ({framework})", assessment_id)
        session.commit()


@app.put("/api/assessments/{assessment_id}/states")
def upsert_states(assessment_id: int, items: list[StateItem]) -> dict:
    """Bulk upsert declared control states; unknown IDs / bad statuses are rejected."""
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        catalog = _state["catalogs"][assessment.framework]
        known_ids = {c.id for c in catalog.controls}

        unknown = sorted({i.control_id for i in items if i.control_id not in known_ids})
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown control IDs for {assessment.framework}: {', '.join(unknown)}",
            )
        invalid = sorted({i.status for i in items if i.status not in gap_analyzer.VALID_STATUSES})
        if invalid:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid statuses (allowed: {', '.join(sorted(gap_analyzer.VALID_STATUSES))}): {', '.join(invalid)}",
            )

        # Diff-based logging (spec §3.2): the frontend saves ALL rows in one
        # request, so only items that actually changed get an entry — an
        # unchanged "Save all edits" click logs nothing.
        for item in items:
            existing = session.execute(
                select(ControlState).where(
                    ControlState.assessment_id == assessment.id,
                    ControlState.control_id == item.control_id,
                )
            ).scalar_one_or_none()
            if existing is None:
                row = ControlState(
                    assessment_id=assessment.id,
                    control_id=item.control_id,
                    status=item.status,
                    evidence=item.evidence,
                    rationale=item.rationale,
                )
                session.add(row)
                session.flush()  # assigns id for the audit entry
                _audit(session, "created", "control_state",
                       f"declared {item.control_id} as {item.status}", row.id)
            else:
                changes = []
                if item.status != existing.status:
                    changes.append(f"status {existing.status} → {item.status}")
                if item.evidence != existing.evidence:
                    changes.append("evidence updated")
                if item.rationale != existing.rationale:
                    changes.append("rationale updated")
                if changes:
                    existing.status = item.status
                    existing.evidence = item.evidence
                    existing.rationale = item.rationale
                    existing.updated_at = utcnow_naive()
                    _audit(session, "updated", "control_state",
                           f"{item.control_id}: {'; '.join(changes)}", existing.id)
        assessment.updated_at = utcnow_naive()
        session.commit()
        return {"updated": len(items), "states": _states_dict(session, assessment.id)}


@app.delete("/api/assessments/{assessment_id}/states/{control_id}", status_code=204)
def delete_state(assessment_id: int, control_id: str) -> None:
    """Remove a declared state (control returns to 'unassessed')."""
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        row = session.execute(
            select(ControlState).where(
                ControlState.assessment_id == assessment.id,
                ControlState.control_id == control_id,
            )
        ).scalar_one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail=f"No state declared for {control_id}")
        status = row.status  # capture before the row is gone (spec §3.4)
        session.delete(row)
        _audit(session, "deleted", "control_state",
               f"removed declaration of {control_id} (was {status})", row.id)
        assessment.updated_at = utcnow_naive()
        session.commit()


# ---------------------------------------------------------------------------
# Statement of Applicability (ISO/IEC 27001 only — clause 6.1.3(d) artifact)
# ---------------------------------------------------------------------------

def _soa_doc(session, assessment_id: int) -> tuple[dict, Assessment, dict | None]:
    """Build the SoA document for an assessment.

    404 for unknown assessments; 400 for non-ISO frameworks — generating an
    "SoA" for another standard would misrepresent the artifact (spec §5.1).
    Returns (doc, assessment, provenance); provenance feeds the PDF/DOCX
    attribution footer (QA FIX-5) and is None-safe for CSV consumers.
    """
    assessment = _assessment_or_404(session, assessment_id)
    catalog = _state["catalogs"][assessment.framework]
    try:
        doc = soa.soa_document(assessment, catalog, _states_dict(session, assessment.id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    provenance = compliance_report.provenance_from_catalog(catalog)
    return doc, assessment, provenance


@app.get("/api/assessments/{assessment_id}/soa")
def soa_json(assessment_id: int) -> dict:
    """SoA document as JSON: one row per catalog control, pending decisions explicit."""
    _ensure_initialized()
    with _session() as session:
        doc, _, _ = _soa_doc(session, assessment_id)
        return doc


@app.get("/api/assessments/{assessment_id}/soa.csv")
def soa_export_csv(assessment_id: int) -> Response:
    _ensure_initialized()
    with _session() as session:
        doc, assessment, _ = _soa_doc(session, assessment_id)
        filename = f"soa_{_slug(assessment.framework)}_{_slug(assessment.name)}.csv"
    return Response(
        content=soa_report.render_csv(doc),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/assessments/{assessment_id}/soa.pdf")
def soa_export_pdf(assessment_id: int) -> Response:
    _ensure_initialized()
    with _session() as session:
        doc, assessment, provenance = _soa_doc(session, assessment_id)
        filename = f"soa_{_slug(assessment.framework)}_{_slug(assessment.name)}.pdf"
    return Response(
        content=soa_report.render_pdf(doc, provenance=provenance),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/assessments/{assessment_id}/soa.docx")
def soa_export_docx(assessment_id: int) -> Response:
    _ensure_initialized()
    with _session() as session:
        doc, assessment, provenance = _soa_doc(session, assessment_id)
        filename = f"soa_{_slug(assessment.framework)}_{_slug(assessment.name)}.docx"
    return Response(
        content=soa_report.render_docx(doc, provenance=provenance),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Analysis: gap + maturity
# ---------------------------------------------------------------------------

@app.get("/api/assessments/{assessment_id}/gap")
def gap_report(assessment_id: int) -> dict:
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        catalog = _state["catalogs"][assessment.framework]
        return gap_analyzer.analyze(catalog, _states_dict(session, assessment.id))


@app.get("/api/assessments/{assessment_id}/gap/report.md")
def gap_report_markdown(assessment_id: int) -> Response:
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        catalog = _state["catalogs"][assessment.framework]
        report = gap_analyzer.analyze(catalog, _states_dict(session, assessment.id))
    return _markdown_response(
        gap_analyzer.render_markdown(report), f"gap_{_slug(assessment.framework)}_{_slug(assessment.name)}.md"
    )


@app.get("/api/assessments/{assessment_id}/mapping")
def coverage_mapping(assessment_id: int) -> dict:
    """Verified coverage ripple for the declared states.

    Reports only standard-sanctioned cross-references (ISO/IEC 42001 ``related``
    pairs) and structural parent links (GenAI Profile <-> AI RMF). Same-ID
    cross-framework matching is deliberately excluded because every observed ID
    collision is a coincidental numbering clash; heuristic token-overlap
    suggestions remain behind /api/map, labelled for human review.
    """
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        catalog = _state["catalogs"][assessment.framework]
        states = _states_dict(session, assessment.id)
    return coverage_map.build_coverage_map(catalog, states, _state["catalogs"])


@app.get("/api/assessments/{assessment_id}/crosswalk")
def crosswalk_report(assessment_id: int) -> dict:
    """Curated cross-framework mappings for the declared states.

    Reads hand-verified pairing files from ``crosswalks/`` (each entry carries an
    original rationale and a verification status). Entries still marked
    ``candidate`` are surfaced with an explicit badge — they are proposed pairings
    pending SME review, not authoritative mappings. Unlike /mapping, links here
    come from curated human analysis rather than catalog structure.
    """
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        catalog = _state["catalogs"][assessment.framework]
        states = _states_dict(session, assessment.id)
    return crosswalk.build_crosswalk_report(
        catalog, states, _state["crosswalks"], _state["catalogs"]
    )


@app.get("/api/assessments/{assessment_id}/derive")
def derived_postures(assessment_id: int) -> dict:
    """Provisional counterpart-framework postures from verified crosswalks.

    UICF-style "assess once on a verified pair": declared states in one framework
    of a hand-verified crosswalk are used to derive provisional postures for the
    paired framework's controls. Only ``verification: verified`` entries
    contribute; results are labelled derived/provisional and are a review aid,
    never a formal assessment. Like the crosswalk feature, derivation is web-only
    — the CLI deliberately does not touch crosswalks.
    """
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        catalog = _state["catalogs"][assessment.framework]
        states = _states_dict(session, assessment.id)
    return derive.build_derived_postures(
        catalog, states, _state["crosswalks"], _state["catalogs"]
    )


@app.get("/api/assessments/{assessment_id}/summary.md")
def summary_markdown(assessment_id: int) -> Response:
    """Deterministic summary report as a Markdown download."""
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        catalog = _state["catalogs"][assessment.framework]
        states = _states_dict(session, assessment.id)
        gap = gap_analyzer.analyze(catalog, states)
        maturity = maturity_engine.overall_maturity(catalog, states)
    markdown = summary_report.render_summary_markdown(
        assessment.name, catalog.name, gap, maturity
    )
    return _markdown_response(
        markdown, f"summary_{_slug(assessment.framework)}_{_slug(assessment.name)}.md"
    )


@app.post("/api/assessments/{assessment_id}/summary")
def generate_summary(assessment_id: int) -> dict:
    """One-click compliance summary.

    Always returns the deterministic report (coverage, priority gaps, focus
    areas). When Basalt is reachable an AI-written executive narrative is
    prepended; its control-ID citations are verified against the catalog.
    A model failure degrades to the deterministic report, never a 500.
    """
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        catalog = _state["catalogs"][assessment.framework]
        states = _states_dict(session, assessment.id)

    gap = gap_analyzer.analyze(catalog, states)
    maturity = maturity_engine.overall_maturity(catalog, states)

    narrative = None
    cited_ids: list[str] = []
    ai_note = "Executive narrative unavailable (local AI model offline)."
    cfg = load_settings()["basalt_api"]
    host, port = str(cfg["host"]), int(cfg["port"])
    if _basalt_reachable(host, port):
        try:
            result = write_executive_summary(
                BasaltClient.from_settings(), catalog, assessment.name, gap, maturity
            )
            narrative = result["narrative"]
            cited_ids = result["cited_ids"]
            ai_note = None
        except Exception as exc:  # model error must not break the report
            ai_note = f"Executive narrative unavailable ({exc.__class__.__name__})."

    markdown = summary_report.render_summary_markdown(
        assessment.name, catalog.name, gap, maturity, narrative=narrative, ai_note=ai_note
    )
    return {
        "assessment_id": assessment_id,
        "framework": assessment.framework,
        "ai_generated": narrative is not None,
        "cited_ids": cited_ids,
        "markdown": markdown,
        "download_url": f"/api/assessments/{assessment_id}/summary.md",
    }


@app.get("/api/assessments/{assessment_id}/maturity")
def maturity_report(assessment_id: int) -> dict:
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        catalog = _state["catalogs"][assessment.framework]
        states = _states_dict(session, assessment.id)
        return {
            "framework": assessment.framework,
            "framework_name": catalog.name,
            "overall": maturity_engine.overall_maturity(catalog, states),
            "domains": maturity_engine.domain_maturity(catalog, states),
        }


@app.get("/api/maturity/unified")
def unified_maturity() -> dict:
    """Cross-framework maturity. Latest declared state per framework wins."""
    _ensure_initialized()
    merged: dict[str, dict[str, dict]] = {}
    with _session() as session:
        assessments = session.query(Assessment).order_by(Assessment.updated_at.asc()).all()
        for assessment in assessments:
            if assessment.framework not in _state["catalogs"]:
                continue
            merged.setdefault(assessment.framework, {}).update(
                _states_dict(session, assessment.id)
            )
    pairs = [(_state["catalogs"][key], states) for key, states in sorted(merged.items())]
    result = maturity_engine.unified_maturity(pairs)
    result["frameworks"] = sorted(merged)
    return result


# ---------------------------------------------------------------------------
# Compliance overview (cross-standard dashboard + exports)
# ---------------------------------------------------------------------------

def _compliance_entries(session) -> list[dict]:
    """One entry per assessment: gap summary, maturity and catalog scope labelling.

    Assessments whose framework is no longer loaded are skipped rather than
    reported with invented numbers; the frontend surfaces this honestly.
    """
    assessments = session.query(Assessment).order_by(Assessment.updated_at.desc()).all()
    entries: list[dict] = []
    for a in assessments:
        catalog = _state["catalogs"].get(a.framework)
        if catalog is None:  # pragma: no cover - loader and DB stay in sync
            continue
        states = _states_dict(session, a.id)
        gap = gap_analyzer.analyze(catalog, states)
        entries.append(
            {
                "assessment_id": a.id,
                "name": a.name,
                "framework": a.framework,
                "framework_name": catalog.name,
                "version": catalog.version,
                "scope_status": catalog.scope_status,
                "scope_label": catalog.scope_label,
                "scope_detail": catalog.scope_detail,
                "summary": gap["summary"],
                "maturity": maturity_engine.overall_maturity(catalog, states),
                "updated_at": a.updated_at.isoformat(timespec="seconds"),
            }
        )
    return entries


@app.get("/api/compliance")
def compliance_overview() -> dict:
    """Cross-standard compliance overview for the Compliance dashboard.

    Each entry carries met/assessable counts, coverage %, overall maturity and
    the catalog's scope labelling, so a partial-scope percentage is always
    presented as mapped-scope — never as a whole-standard figure.
    """
    _ensure_initialized()
    with _session() as session:
        entries = _compliance_entries(session)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "entries": entries,
    }


@app.get("/api/compliance/export.csv")
def compliance_export_csv() -> Response:
    _ensure_initialized()
    with _session() as session:
        entries = _compliance_entries(session)
    return Response(
        content=compliance_report.render_csv(entries),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="compliance_overview.csv"'},
    )


@app.get("/api/compliance/export.pdf")
def compliance_export_pdf() -> Response:
    _ensure_initialized()
    with _session() as session:
        entries = _compliance_entries(session)
    return Response(
        content=compliance_report.render_pdf(entries),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="compliance_overview.pdf"'},
    )


@app.get("/api/compliance/export.docx")
def compliance_export_docx() -> Response:
    _ensure_initialized()
    with _session() as session:
        entries = _compliance_entries(session)
    return Response(
        content=compliance_report.render_docx(entries),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="compliance_overview.docx"'},
    )


# ---------------------------------------------------------------------------
# Risk register
# ---------------------------------------------------------------------------

@app.get("/api/risks")
def list_risks() -> list[dict]:
    _ensure_initialized()
    with _session() as session:
        entries = session.query(RiskEntry).order_by(RiskEntry.created_at.desc()).all()
        return [_risk_payload(entry) for entry in entries]


@app.post("/api/risks", status_code=201)
def create_risk(payload: RiskIn) -> dict:
    _ensure_initialized()
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Risk title is required")
    _validate_risk_input(payload)
    entry = RiskEntry(
        title=payload.title.strip(),
        description=payload.description,
        inherent_likelihood=payload.inherent_likelihood,
        inherent_impact=payload.inherent_impact,
        residual_likelihood=payload.residual_likelihood,
        residual_impact=payload.residual_impact,
        owner=payload.owner,
        status=_normalised_risk_status(payload.status),
        assessment_id=payload.assessment_id,
        control_id=payload.control_id,
        treatment=_normalised_treatment(payload.treatment),
        treatment_rationale=payload.treatment_rationale,
    )
    with _session() as session:
        session.add(entry)
        session.flush()  # assigns id for the audit entry
        _audit(session, "created", "risk", f"created risk '{entry.title}'", entry.id)
        session.commit()
        session.refresh(entry)
        return _risk_payload(entry)


@app.patch("/api/risks/{risk_id}")
def update_risk(risk_id: int, payload: RiskIn) -> dict:
    _ensure_initialized()
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Risk title is required")
    _validate_risk_input(payload)
    with _session() as session:
        entry = session.get(RiskEntry, risk_id)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"Risk {risk_id} not found")
        # Full-replacement semantics (unchanged from v0.6.x): omitted new fields reset to null.
        # Diff before applying so the audit log only records fields that actually changed.
        new_values = {
            "title": payload.title.strip(),
            "description": payload.description,
            "inherent_likelihood": payload.inherent_likelihood,
            "inherent_impact": payload.inherent_impact,
            "residual_likelihood": payload.residual_likelihood,
            "residual_impact": payload.residual_impact,
            "owner": payload.owner,
            "status": _normalised_risk_status(payload.status),
            "assessment_id": payload.assessment_id,
            "control_id": payload.control_id,
            "treatment": _normalised_treatment(payload.treatment),
            "treatment_rationale": payload.treatment_rationale,
        }
        changes = [frag for field, new in new_values.items()
                   if (frag := _fmt_change(field, getattr(entry, field), new)) is not None]
        for field, new in new_values.items():
            setattr(entry, field, new)
        if changes:
            _audit(session, "updated", "risk", "; ".join(changes), entry.id)
        session.commit()
        session.refresh(entry)
        return _risk_payload(entry)


@app.delete("/api/risks/{risk_id}", status_code=204)
def delete_risk(risk_id: int) -> None:
    _ensure_initialized()
    with _session() as session:
        entry = session.get(RiskEntry, risk_id)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"Risk {risk_id} not found")
        # Delete guard (spec §7.3): no ORM cascade - actions attached to this
        # risk block deletion with 409 so the audit trail stays explicit, same
        # pattern as the assessment-deletion guard above.
        attached = (
            session.query(func.count(CorrectiveAction.id))
            .filter(CorrectiveAction.risk_id == risk_id)
            .scalar()
        )
        if attached:
            raise HTTPException(
                status_code=409,
                detail=f"{attached} corrective action(s) are attached to this risk — delete them first",
            )
        title = entry.title
        session.delete(entry)
        _audit(session, "deleted", "risk", f"deleted risk '{title}'", risk_id)
        session.commit()


# ---------------------------------------------------------------------------
# Corrective actions per risk (spec: docs/specs/corrective-actions.md §7.2)
#
# Actions attach only to registered risks - never to preview-only candidates
# (§3.1). Listed in created_at ascending order (work order); unknown risk 404.
# ---------------------------------------------------------------------------

@app.get("/api/risks/{risk_id}/actions")
def list_risk_actions(risk_id: int) -> list[dict]:
    _ensure_initialized()
    with _session() as session:
        risk = session.get(RiskEntry, risk_id)
        if risk is None:
            raise HTTPException(status_code=404, detail=f"Risk {risk_id} not found")
        actions = (
            session.query(CorrectiveAction)
            .filter(CorrectiveAction.risk_id == risk_id)
            .order_by(CorrectiveAction.created_at.asc())
            .all()
        )
        return [_action_payload(action, risk) for action in actions]


@app.post("/api/risks/{risk_id}/actions", status_code=201)
def create_risk_action(risk_id: int, payload: ActionIn) -> dict:
    _ensure_initialized()
    _validate_action_input(payload)
    with _session() as session:
        risk = session.get(RiskEntry, risk_id)
        if risk is None:
            raise HTTPException(status_code=404, detail=f"Risk {risk_id} not found")
        action = CorrectiveAction(
            risk_id=risk.id,
            title=payload.title.strip(),
            description=payload.description,
            owner=payload.owner,
            due_date=corrective_actions.parse_due_date(payload.due_date),
            status=corrective_actions.validate_action_status(payload.status),
        )
        session.add(action)
        session.flush()  # assigns id for the audit entry
        _audit(session, "created", "corrective_action",
               f"created action '{action.title}' for risk {risk.id}", action.id)
        session.commit()
        session.refresh(action)
        return _action_payload(action, risk)


@app.get("/api/assessments/{assessment_id}/risk-candidates")
def risk_candidates(assessment_id: int) -> dict:
    """Provisional risk candidates derived from the assessment's gap analysis.

    Preview only — nothing is persisted here, and no likelihood/impact scores
    are fabricated. A risk owner reviews and scores each candidate before it
    enters the register (see CANDIDATE_NOTE).
    """
    _ensure_initialized()
    with _session() as session:
        assessment = _assessment_or_404(session, assessment_id)
        catalog = _state["catalogs"][assessment.framework]
        states = _states_dict(session, assessment.id)

    return {
        "assessment_id": assessment.id,
        "name": assessment.name,
        "framework": assessment.framework,
        "framework_name": catalog.name,
        "derived": True,
        "note": risk_register.CANDIDATE_NOTE,
        "candidates": risk_register.derive_candidates(catalog, states),
    }


@app.get("/api/risk-summary")
def risk_summary() -> dict:
    """Aggregate counts over the whole register; undecided treatments are surfaced."""
    _ensure_initialized()
    with _session() as session:
        entries = session.query(RiskEntry).order_by(RiskEntry.created_at.desc()).all()
        summary = risk_register.summarize([_risk_payload(entry) for entry in entries])
        # Derived at read time (spec: docs/specs/treatment-link.md §3): mitigate
        # decisions with zero tracked actions. Never stored, recomputed per
        # request — same principle as overdue (corrective-actions spec §3.3).
        actioned_risk_ids = {
            row.risk_id for row in session.query(CorrectiveAction.risk_id).distinct()
        }
        summary["mitigate_untracked"] = sum(
            1
            for entry in entries
            if entry.treatment == "mitigate" and entry.id not in actioned_risk_ids
        )
        # Band thresholds from the same matrix that bands every risk payload, so
        # client-side heatmap colours/legends never diverge from server verdicts
        # (spec: docs/specs/risk-heatmap.md §4). Read-time projection, nothing stored.
        matrix = _state["matrix"]
        summary["matrix"] = {
            "thresholds": {"low": matrix.low, "medium": matrix.medium, "high": matrix.high}
        }
        return summary


# ---------------------------------------------------------------------------
# Risk-register export (spec: docs/specs/risk-export.md)
#
# Read-only projection of stored rows — no candidate auto-add, no score
# derivation, no treatment inference. Unknown assessment ids 404; an
# assessment with no linked risks yields an empty-but-valid document.
# ---------------------------------------------------------------------------

def _risk_export_doc(session, assessment_id: int | None) -> dict:
    """Build the export document for the whole register or one assessment's risks."""
    if assessment_id is not None:
        _assessment_or_404(session, assessment_id)
    query = session.query(RiskEntry).order_by(RiskEntry.created_at.desc())
    if assessment_id is not None:
        query = query.filter(RiskEntry.assessment_id == assessment_id)
    entries = [_risk_payload(entry) for entry in query.all()]
    return risk_export.register_document(entries, scope_assessment_id=assessment_id)


def _export_provenance(session, assessment_id: int | None) -> dict | None:
    """Framework attribution metadata for export footers (QA FIX-5).

    Shared by the risk-export and corrective-actions PDF/DOCX endpoints.
    Returns provenance when the assessment's framework is a known catalog;
    None for whole-register exports (no framework in scope) or legacy
    free-text framework keys — the renderers skip stamping on None.
    """
    if assessment_id is None:
        return None
    assessment = _assessment_or_404(session, assessment_id)
    catalog = _state["catalogs"].get(assessment.framework)
    if catalog is None:
        return None  # legacy free-text framework key: skip stamping
    return compliance_report.provenance_from_catalog(catalog)


def _risk_export_filename(ext: str, assessment_id: int | None) -> str:
    if assessment_id is not None:
        return f"risk_register_assessment{assessment_id}.{ext}"
    return f"risk_register.{ext}"


@app.get("/api/risk-export")
def risk_export_json(assessment_id: int | None = None) -> dict:
    """Risk-register export document as JSON (whole register or assessment-filtered)."""
    _ensure_initialized()
    with _session() as session:
        return _risk_export_doc(session, assessment_id)


@app.get("/api/risk-export.csv")
def risk_export_csv(assessment_id: int | None = None) -> Response:
    _ensure_initialized()
    with _session() as session:
        doc = _risk_export_doc(session, assessment_id)
        filename = _risk_export_filename("csv", assessment_id)
    return Response(
        content=risk_report.render_csv(doc),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/risk-export.pdf")
def risk_export_pdf(assessment_id: int | None = None) -> Response:
    _ensure_initialized()
    with _session() as session:
        doc = _risk_export_doc(session, assessment_id)
        provenance = _export_provenance(session, assessment_id)
        filename = _risk_export_filename("pdf", assessment_id)
    return Response(
        content=risk_report.render_pdf(doc, provenance=provenance),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/risk-export.docx")
def risk_export_docx(assessment_id: int | None = None) -> Response:
    _ensure_initialized()
    with _session() as session:
        doc = _risk_export_doc(session, assessment_id)
        provenance = _export_provenance(session, assessment_id)
        filename = _risk_export_filename("docx", assessment_id)
    return Response(
        content=risk_report.render_docx(doc, provenance=provenance),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Corrective actions - global endpoints (spec: docs/specs/corrective-actions.md §7)
#
# Read-only projection of stored rows; overdue is computed at read time, never
# stored. The bare list endpoint stays list-shaped for the frontend; the export
# document lives at /document - no ambiguity between the two. Unknown assessment
# ids 404 (a typo'd id must never silently return an empty list).
# ---------------------------------------------------------------------------

def _action_rows(session, assessment_id: int | None) -> list[dict]:
    """Project all corrective actions, optionally filtered by parent-risk assessment."""
    if assessment_id is not None:
        _assessment_or_404(session, assessment_id)
    query = session.query(CorrectiveAction, RiskEntry).join(
        RiskEntry, CorrectiveAction.risk_id == RiskEntry.id
    )
    if assessment_id is not None:
        query = query.filter(RiskEntry.assessment_id == assessment_id)
    rows = query.order_by(CorrectiveAction.created_at.asc()).all()
    return [_action_payload(action, risk) for action, risk in rows]


def _action_export_doc(session, assessment_id: int | None) -> dict:
    """Build the export document for all actions or one assessment's actions."""
    return corrective_actions.action_document(
        _action_rows(session, assessment_id), scope_assessment_id=assessment_id
    )


def _action_export_filename(ext: str, assessment_id: int | None) -> str:
    if assessment_id is not None:
        return f"corrective_actions_assessment{assessment_id}.{ext}"
    return f"corrective_actions.{ext}"


@app.get("/api/corrective-actions")
def list_corrective_actions(assessment_id: int | None = None) -> list[dict]:
    """Plain list of action payloads (whole set or assessment-filtered)."""
    _ensure_initialized()
    with _session() as session:
        return _action_rows(session, assessment_id)


@app.get("/api/actions/{action_id}")
def get_action(action_id: int) -> dict:
    _ensure_initialized()
    with _session() as session:
        action = session.get(CorrectiveAction, action_id)
        if action is None:
            raise HTTPException(status_code=404, detail=f"Corrective action {action_id} not found")
        risk = session.get(RiskEntry, action.risk_id)
        return _action_payload(action, risk)


@app.patch("/api/actions/{action_id}")
def update_action(action_id: int, payload: ActionIn) -> dict:
    """Full-replacement update (v0.6.x convention): omitted fields reset to null.

    Clearing owner or due_date is a supported honest operation - "we no longer
    track an owner/date for this" - not a gap to be papered over (§7.4).
    """
    _ensure_initialized()
    _validate_action_input(payload)
    with _session() as session:
        action = session.get(CorrectiveAction, action_id)
        if action is None:
            raise HTTPException(status_code=404, detail=f"Corrective action {action_id} not found")
        risk = session.get(RiskEntry, action.risk_id)
        # Full replacement (v0.6.x convention); diff first so unchanged fields
        # never appear in the audit log (spec §3.2).
        new_values = {
            "title": payload.title.strip(),
            "description": payload.description,
            "owner": payload.owner,
            "due_date": corrective_actions.parse_due_date(payload.due_date),
            "status": corrective_actions.validate_action_status(payload.status),
        }
        changes = [frag for field, new in new_values.items()
                   if (frag := _fmt_change(field, getattr(action, field), new)) is not None]
        for field, new in new_values.items():
            setattr(action, field, new)
        if changes:
            _audit(session, "updated", "corrective_action", "; ".join(changes), action.id)
        session.commit()
        session.refresh(action)
        return _action_payload(action, risk)


@app.delete("/api/actions/{action_id}", status_code=204)
def delete_action(action_id: int) -> None:
    _ensure_initialized()
    with _session() as session:
        action = session.get(CorrectiveAction, action_id)
        if action is None:
            raise HTTPException(status_code=404, detail=f"Corrective action {action_id} not found")
        title, risk_id = action.title, action.risk_id
        session.delete(action)
        _audit(session, "deleted", "corrective_action",
               f"deleted action '{title}' (attached to risk {risk_id})", action_id)
        session.commit()


@app.get("/api/corrective-actions/document")
def corrective_actions_json(assessment_id: int | None = None) -> dict:
    """Corrective-action export document as JSON (whole set or assessment-filtered)."""
    _ensure_initialized()
    with _session() as session:
        return _action_export_doc(session, assessment_id)


@app.get("/api/corrective-actions.csv")
def corrective_actions_csv(assessment_id: int | None = None) -> Response:
    _ensure_initialized()
    with _session() as session:
        doc = _action_export_doc(session, assessment_id)
        filename = _action_export_filename("csv", assessment_id)
    return Response(
        content=action_report.render_csv(doc),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/corrective-actions.pdf")
def corrective_actions_pdf(assessment_id: int | None = None) -> Response:
    _ensure_initialized()
    with _session() as session:
        doc = _action_export_doc(session, assessment_id)
        provenance = _export_provenance(session, assessment_id)  # shared helper (QA FIX-5)
        filename = _action_export_filename("pdf", assessment_id)
    return Response(
        content=action_report.render_pdf(doc, provenance=provenance),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/corrective-actions.docx")
def corrective_actions_docx(assessment_id: int | None = None) -> Response:
    _ensure_initialized()
    with _session() as session:
        doc = _action_export_doc(session, assessment_id)
        provenance = _export_provenance(session, assessment_id)  # shared helper (QA FIX-5)
        filename = _action_export_filename("docx", assessment_id)
    return Response(
        content=action_report.render_docx(doc, provenance=provenance),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# TPSA workflow
# ---------------------------------------------------------------------------

@app.get("/api/tpsa/questionnaire")
def tpsa_questionnaire() -> dict:
    _ensure_initialized()
    return tpsa_engine.load_questionnaire()


@app.get("/api/tpsa/vendors")
def list_vendors() -> list[dict]:
    _ensure_initialized()
    with _session() as session:
        vendors = session.query(Vendor).order_by(Vendor.name.asc()).all()
        return [
            {
                "id": v.id,
                "name": v.name,
                "service": v.service,
                "criticality": v.criticality,
                "answered": len(v.responses),
            }
            for v in vendors
        ]


@app.post("/api/tpsa/vendors", status_code=201)
def create_vendor(payload: VendorIn) -> dict:
    _ensure_initialized()
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Vendor name is required")
    # Criticality vocabulary (the dashboard's form offers exactly these three);
    # blank falls back to the "medium" default. Vendors have no update endpoint,
    # so creation is the only write path that needs this check.
    try:
        criticality = tpsa_engine.validate_criticality(payload.criticality or "medium")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with _session() as session:
        vendor = Vendor(
            name=payload.name.strip(), service=payload.service, criticality=criticality
        )
        session.add(vendor)
        try:
            session.flush()  # assigns id; unique-name violation surfaces here
            _audit(session, "created", "vendor",
                   f"created vendor '{vendor.name}' ({vendor.service or 'no service listed'}, "
                   f"criticality {vendor.criticality})", vendor.id)
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(status_code=409, detail=f"A vendor named '{payload.name}' already exists") from None
        session.refresh(vendor)
        return {"id": vendor.id, "name": vendor.name, "service": vendor.service,
                "criticality": vendor.criticality, "answered": 0}


@app.get("/api/tpsa/vendors/{vendor_id}")
def get_vendor(vendor_id: int) -> dict:
    _ensure_initialized()
    with _session() as session:
        vendor = session.get(Vendor, vendor_id)
        if vendor is None:
            raise HTTPException(status_code=404, detail=f"Vendor {vendor_id} not found")
        return {
            "id": vendor.id,
            "name": vendor.name,
            "service": vendor.service,
            "criticality": vendor.criticality,
            "responses": [
                {"question_id": r.question_id, "score": r.score, "notes": r.notes}
                for r in sorted(vendor.responses, key=lambda r: r.question_id)
            ],
        }


@app.delete("/api/tpsa/vendors/{vendor_id}", status_code=204)
def delete_vendor(vendor_id: int) -> None:
    _ensure_initialized()
    with _session() as session:
        vendor = session.get(Vendor, vendor_id)
        if vendor is None:
            raise HTTPException(status_code=404, detail=f"Vendor {vendor_id} not found")
        name = vendor.name
        n_responses = len(vendor.responses)  # count before the cascade removes them
        session.delete(vendor)  # cascades to responses
        _audit(session, "deleted", "vendor",
               f"deleted vendor '{name}' and its {n_responses} questionnaire response(s)", vendor_id)
        session.commit()


@app.put("/api/tpsa/vendors/{vendor_id}/responses")
def upsert_responses(vendor_id: int, items: list[TpsaAnswerIn]) -> dict:
    """Bulk upsert questionnaire answers. Partial sets are fine; scoring needs all."""
    _ensure_initialized()
    questionnaire = tpsa_engine.load_questionnaire()
    question_ids = {q["id"] for q in questionnaire["questions"]}

    unknown = sorted({i.question_id for i in items if i.question_id not in question_ids})
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown question IDs: {', '.join(unknown)}")
    out_of_range = sorted({i.question_id for i in items if not 0 <= i.score <= 5})
    if out_of_range:
        raise HTTPException(status_code=400, detail="Scores must be integers 0-5")

    with _session() as session:
        vendor = session.get(Vendor, vendor_id)
        if vendor is None:
            raise HTTPException(status_code=404, detail=f"Vendor {vendor_id} not found")
        existing = {r.question_id: r for r in vendor.responses}
        # Diff-based logging (spec §3.2): only answers that actually changed get
        # an entry, so re-saving an unchanged questionnaire logs nothing.
        for item in items:
            row = existing.get(item.question_id)
            if row is None:
                new_row = TpsaResponse(vendor_id=vendor.id, question_id=item.question_id,
                                       score=item.score, notes=item.notes)
                session.add(new_row)
                session.flush()  # assigns id for the audit entry
                _audit(session, "created", "vendor_response",
                       f"answered question {item.question_id}: score {item.score}", new_row.id)
            else:
                changes = []
                if item.score != row.score:
                    changes.append(f"question {item.question_id}: score {row.score} → {item.score}")
                if item.notes != row.notes:
                    changes.append("notes updated")
                if changes:
                    row.score = item.score
                    row.notes = item.notes
                    _audit(session, "updated", "vendor_response", "; ".join(changes), row.id)
        session.commit()
        return {"answered": len(vendor.responses), "total": len(question_ids)}


def _vendor_score(session, vendor_id: int) -> tuple[Vendor, dict, dict]:
    vendor = session.get(Vendor, vendor_id)
    if vendor is None:
        raise HTTPException(status_code=404, detail=f"Vendor {vendor_id} not found")
    questionnaire = tpsa_engine.load_questionnaire()
    responses = {r.question_id: {"score": r.score, "notes": r.notes} for r in vendor.responses}
    try:
        result = tpsa_engine.score(responses, questionnaire)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result["vendor"] = vendor.name
    return vendor, result, questionnaire


@app.post("/api/tpsa/vendors/{vendor_id}/score")
def score_vendor(vendor_id: int) -> dict:
    _ensure_initialized()
    with _session() as session:
        _, result, _ = _vendor_score(session, vendor_id)
        return result


@app.get("/api/tpsa/vendors/{vendor_id}/report.md")
def vendor_report_markdown(vendor_id: int) -> Response:
    _ensure_initialized()
    with _session() as session:
        vendor, result, questionnaire = _vendor_score(session, vendor_id)
    return _markdown_response(
        tpsa_engine.render_markdown(vendor.name, result, questionnaire),
        f"tpsa_{_slug(vendor.name)}.md",
    )


# ---------------------------------------------------------------------------
# Compliance calendar (spec: docs/specs/compliance-calendar.md §5)
#
# Obligations are human-recorded recurring duties; next-due dates are computed
# at read time by the engine, never stored. There is no shipped obligation
# catalog and no statutory-deadline data — an empty calendar means "nothing
# recorded", never "nothing due". Because computation always steps forward
# from the anchor, nothing is ever overdue; the document says so explicitly.
# ---------------------------------------------------------------------------

def _obligation_payload(obligation: Obligation) -> dict:
    """Stored row → engine input dict (no derived fields; those are read-time)."""
    return {
        "id": obligation.id,
        "title": obligation.title,
        "description": obligation.description,
        "framework": obligation.framework,
        "cadence": obligation.cadence,
        "anchor_date": obligation.anchor_date.isoformat(),
        "owner": obligation.owner,
        "notes": obligation.notes,
    }


def _validate_obligation_input(payload: ObligationIn) -> tuple[str, Any]:
    """Engine-validate cadence + anchor before any DB work (400 on bad values).

    Runs before the existence check on PATCH (§API-audit precedent): a bad
    payload is rejected even for an unknown id, consistent with risks/actions.
    """
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Obligation title is required")
    try:
        cadence = calendar_engine.validate_cadence(payload.cadence)
        anchor = calendar_engine.parse_anchor_date(payload.anchor_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return cadence, anchor


@app.get("/api/calendar")
def get_calendar() -> dict:
    """Full calendar document: summary + rows sorted by computed next-due."""
    _ensure_initialized()
    with _session() as session:
        obligations = session.query(Obligation).order_by(Obligation.id.asc()).all()
        payloads = [_obligation_payload(o) for o in obligations]
    return calendar_engine.calendar_document(payloads)


@app.post("/api/calendar/obligations", status_code=201)
def create_obligation(payload: ObligationIn) -> dict:
    _ensure_initialized()
    cadence, anchor = _validate_obligation_input(payload)
    with _session() as session:
        obligation = Obligation(
            title=payload.title.strip(),
            description=payload.description,
            framework=payload.framework,
            cadence=cadence,
            anchor_date=anchor,
            owner=payload.owner,
            notes=payload.notes,
        )
        session.add(obligation)
        session.flush()  # assigns id for the audit entry
        _audit(session, "created", "obligation",
               f"recorded obligation '{obligation.title}' ({cadence} from {anchor.isoformat()})",
               obligation.id)
        session.commit()
        session.refresh(obligation)
        return _obligation_payload(obligation)


@app.patch("/api/calendar/obligations/{obligation_id}")
def update_obligation(obligation_id: int, payload: ObligationIn) -> dict:
    """Full-replacement semantics (same as risks/actions): title/cadence/anchor
    are required on every write; omitted optional fields reset to null."""
    _ensure_initialized()
    cadence, anchor = _validate_obligation_input(payload)
    with _session() as session:
        obligation = session.get(Obligation, obligation_id)
        if obligation is None:
            raise HTTPException(status_code=404, detail=f"Obligation {obligation_id} not found")
        new_values = {
            "title": payload.title.strip(),
            "description": payload.description,
            "framework": payload.framework,
            "cadence": cadence,
            "anchor_date": anchor,
            "owner": payload.owner,
            "notes": payload.notes,
        }
        changes = [frag for field, new in new_values.items()
                   if (frag := _fmt_change(field, getattr(obligation, field), new)) is not None]
        for field, new in new_values.items():
            setattr(obligation, field, new)
        if changes:
            _audit(session, "updated", "obligation", "; ".join(changes), obligation.id)
        session.commit()
        session.refresh(obligation)
        return _obligation_payload(obligation)


@app.delete("/api/calendar/obligations/{obligation_id}", status_code=204)
def delete_obligation(obligation_id: int) -> None:
    _ensure_initialized()
    with _session() as session:
        obligation = session.get(Obligation, obligation_id)
        if obligation is None:
            raise HTTPException(status_code=404, detail=f"Obligation {obligation_id} not found")
        title = obligation.title
        session.delete(obligation)
        _audit(session, "deleted", "obligation", f"deleted obligation '{title}'", obligation_id)
        session.commit()


# ---------------------------------------------------------------------------
# Breach notification (spec: docs/specs/breach-notification.md §5)
#
# Incidents are human-recorded acts (dates, harm assessment, notifications);
# per-channel states and deadlines are computed at read time by the engine from
# PDPA s12B duties + JPDP DBN Guideline v1.0 windows — never stored. An empty
# list means "nothing recorded", never "no breaches occurred". There is no
# status column: recorded acts ARE the state; everything else is derived.
# ---------------------------------------------------------------------------

def _incident_payload(incident: Incident) -> dict:
    """Stored row → engine input dict (no derived fields; those are read-time)."""
    return {
        "id": incident.id,
        "title": incident.title,
        "description": incident.description,
        "occurred_on": incident.occurred_on.isoformat() if incident.occurred_on else None,
        "became_aware_on": (
            incident.became_aware_on.isoformat() if incident.became_aware_on else None
        ),
        "harm_assessment": incident.harm_assessment,
        "data_subjects_affected": incident.data_subjects_affected,
        "notified_commissioner_on": (
            incident.notified_commissioner_on.isoformat()
            if incident.notified_commissioner_on else None
        ),
        "notified_subjects_on": (
            incident.notified_subjects_on.isoformat() if incident.notified_subjects_on else None
        ),
        "owner": incident.owner,
        "notes": incident.notes,
    }


def _validate_incident_input(payload: IncidentIn) -> dict:
    """Engine-validate harm vocabulary + dates before any DB work (400 on bad values).

    Runs before the existence check on PATCH (§API-audit precedent): a bad
    payload is rejected even for an unknown id, consistent with obligations.
    Blank/whitespace harm normalises to None (undecided); blank dates to None.
    """
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Incident title is required")
    try:
        harm = incidents_engine.validate_harm_assessment(payload.harm_assessment)
        occurred = incidents_engine.parse_date(payload.occurred_on, "occurred_on")
        aware = incidents_engine.parse_date(payload.became_aware_on, "became_aware_on")
        notified_c = incidents_engine.parse_date(
            payload.notified_commissioner_on, "notified_commissioner_on"
        )
        notified_s = incidents_engine.parse_date(
            payload.notified_subjects_on, "notified_subjects_on"
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "harm_assessment": harm,
        "occurred_on": occurred,
        "became_aware_on": aware,
        "notified_commissioner_on": notified_c,
        "notified_subjects_on": notified_s,
    }


@app.get("/api/incidents")
def get_incidents() -> dict:
    """Full breach-notification document: summary + rows sorted by urgency."""
    _ensure_initialized()
    with _session() as session:
        incidents = session.query(Incident).order_by(Incident.id.asc()).all()
        payloads = [_incident_payload(i) for i in incidents]
    return incidents_engine.incident_document(payloads)


@app.post("/api/incidents", status_code=201)
def create_incident(payload: IncidentIn) -> dict:
    _ensure_initialized()
    validated = _validate_incident_input(payload)
    with _session() as session:
        incident = Incident(
            title=payload.title.strip(),
            description=payload.description,
            occurred_on=validated["occurred_on"],
            became_aware_on=validated["became_aware_on"],
            harm_assessment=validated["harm_assessment"],
            data_subjects_affected=payload.data_subjects_affected,
            notified_commissioner_on=validated["notified_commissioner_on"],
            notified_subjects_on=validated["notified_subjects_on"],
            owner=payload.owner,
            notes=payload.notes,
        )
        session.add(incident)
        session.flush()  # assigns id for the audit entry
        detail = f"recorded incident '{incident.title}'"
        if validated["became_aware_on"] is not None:
            detail += f" (aware {validated['became_aware_on'].isoformat()})"
        _audit(session, "created", "incident", detail, incident.id)
        session.commit()
        session.refresh(incident)
        return _incident_payload(incident)


@app.patch("/api/incidents/{incident_id}")
def update_incident(incident_id: int, payload: IncidentIn) -> dict:
    """Full-replacement semantics (same as obligations): title required on every
    write; omitted optional fields reset to null. Validation runs before the
    404 existence check."""
    _ensure_initialized()
    validated = _validate_incident_input(payload)
    with _session() as session:
        incident = session.get(Incident, incident_id)
        if incident is None:
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
        new_values = {
            "title": payload.title.strip(),
            "description": payload.description,
            "occurred_on": validated["occurred_on"],
            "became_aware_on": validated["became_aware_on"],
            "harm_assessment": validated["harm_assessment"],
            "data_subjects_affected": payload.data_subjects_affected,
            "notified_commissioner_on": validated["notified_commissioner_on"],
            "notified_subjects_on": validated["notified_subjects_on"],
            "owner": payload.owner,
            "notes": payload.notes,
        }
        changes = [frag for field, new in new_values.items()
                   if (frag := _fmt_change(field, getattr(incident, field), new)) is not None]
        for field, new in new_values.items():
            setattr(incident, field, new)
        if changes:
            _audit(session, "updated", "incident", "; ".join(changes), incident.id)
        session.commit()
        session.refresh(incident)
        return _incident_payload(incident)


@app.delete("/api/incidents/{incident_id}", status_code=204)
def delete_incident(incident_id: int) -> None:
    _ensure_initialized()
    with _session() as session:
        incident = session.get(Incident, incident_id)
        if incident is None:
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
        title = incident.title
        session.delete(incident)
        _audit(session, "deleted", "incident", f"deleted incident '{title}'", incident_id)
        session.commit()


def _policy_payload(policy: Policy) -> dict:
    """Stored row → engine input dict (no derived fields; those are read-time)."""
    return {
        "id": policy.id,
        "title": policy.title,
        "description": policy.description,
        "status": policy.status,
        "owner": policy.owner,
        "control_ref": policy.control_ref,
        "approved_on": policy.approved_on.isoformat() if policy.approved_on else None,
        "last_reviewed_on": (
            policy.last_reviewed_on.isoformat() if policy.last_reviewed_on else None
        ),
        "review_cadence": policy.review_cadence,
        "notes": policy.notes,
    }


def _validate_policy_input(payload: PolicyIn) -> dict:
    """Engine-validate status/cadence/dates before any DB work (400 on bad values).

    Runs before the existence check on PATCH (§API-audit precedent): a bad
    payload is rejected even for an unknown id, consistent with obligations/
    incidents. Blank/whitespace status normalises to None (unrecorded - never
    defaulted to draft); blank dates/cadence to None.
    """
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Policy title is required")
    try:
        status = policies_engine.validate_status(payload.status)
        cadence = policies_engine.validate_cadence_optional(payload.review_cadence)
        approved = policies_engine.parse_optional_date(payload.approved_on, "approved_on")
        reviewed = policies_engine.parse_optional_date(
            payload.last_reviewed_on, "last_reviewed_on"
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": status, "review_cadence": cadence,
            "approved_on": approved, "last_reviewed_on": reviewed}


@app.get("/api/policies")
def get_policies() -> dict:
    """Full policy-hub document: summary + rows sorted overdue-first."""
    _ensure_initialized()
    today = datetime.now(timezone.utc).date()
    with _session() as session:
        policies = session.query(Policy).order_by(Policy.id.asc()).all()
        payloads = [_policy_payload(p) for p in policies]
    return policies_engine.policy_document(payloads, today)


@app.post("/api/policies", status_code=201)
def create_policy(payload: PolicyIn) -> dict:
    _ensure_initialized()
    validated = _validate_policy_input(payload)
    with _session() as session:
        policy = Policy(
            title=payload.title.strip(),
            description=payload.description,
            status=validated["status"],
            owner=payload.owner,
            control_ref=payload.control_ref,
            approved_on=validated["approved_on"],
            last_reviewed_on=validated["last_reviewed_on"],
            review_cadence=validated["review_cadence"],
            notes=payload.notes,
        )
        session.add(policy)
        session.flush()  # assigns id for the audit entry
        detail = f"recorded policy '{policy.title}'"
        if validated["status"] is not None:
            detail += f" (status {validated['status']})"
        _audit(session, "created", "policy", detail, policy.id)
        session.commit()
        session.refresh(policy)
        return _policy_payload(policy)


@app.patch("/api/policies/{policy_id}")
def update_policy(policy_id: int, payload: PolicyIn) -> dict:
    """Full-replacement semantics (same as obligations): title required on every
    write; omitted optional fields reset to null. Validation runs before the
    404 existence check."""
    _ensure_initialized()
    validated = _validate_policy_input(payload)
    with _session() as session:
        policy = session.get(Policy, policy_id)
        if policy is None:
            raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
        new_values = {
            "title": payload.title.strip(),
            "description": payload.description,
            "status": validated["status"],
            "owner": payload.owner,
            "control_ref": payload.control_ref,
            "approved_on": validated["approved_on"],
            "last_reviewed_on": validated["last_reviewed_on"],
            "review_cadence": validated["review_cadence"],
            "notes": payload.notes,
        }
        changes = [frag for field, new in new_values.items()
                   if (frag := _fmt_change(field, getattr(policy, field), new)) is not None]
        for field, new in new_values.items():
            setattr(policy, field, new)
        if changes:
            _audit(session, "updated", "policy", "; ".join(changes), policy.id)
        session.commit()
        session.refresh(policy)
        return _policy_payload(policy)


@app.delete("/api/policies/{policy_id}", status_code=204)
def delete_policy(policy_id: int) -> None:
    _ensure_initialized()
    with _session() as session:
        policy = session.get(Policy, policy_id)
        if policy is None:
            raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")
        title = policy.title
        session.delete(policy)
        _audit(session, "deleted", "policy", f"deleted policy '{title}'", policy_id)
        session.commit()


# ---------------------------------------------------------------------------
# Cross-framework mapping + AI chat
# ---------------------------------------------------------------------------

@app.get("/api/map")
def map_control(framework: str, control_id: str, top_k: int = 5) -> dict:
    _ensure_initialized()
    # Clamp instead of trusting the query param: a huge top_k would return the
    # entire catalog; <=0 is meaningless for "top k".
    top_k = max(1, min(top_k, 50))
    key, catalog = _catalog_or_400(framework)
    control = catalog.get(control_id)
    if control is None:
        raise HTTPException(status_code=404, detail=f"Control '{control_id}' not found in {key}")
    return {
        "source": {"framework": key, "id": control.id, "title": control.title},
        "suggestions": mapper.suggest_mappings(control, _state["catalogs"], top_k=top_k),
        "note": "Heuristic token-overlap suggestions for human review - not an authoritative crosswalk.",
    }


@app.post("/api/chat")
def chat(payload: ChatIn) -> dict:
    """Proxy a question to the local Basalt model, grounded in catalog excerpts."""
    _ensure_initialized()
    if not payload.question.strip():
        raise HTTPException(status_code=400, detail="Question is required")

    cfg = load_settings()["basalt_api"]
    host, port = str(cfg["host"]), int(cfg["port"])
    if not _basalt_reachable(host, port):
        raise HTTPException(
            status_code=503,
            detail=(
                f"Basalt inference server is not reachable at {host}:{port}. "
                "It runs on the operator's PC - start it there, or set GRC_BASALT_HOST "
                "to the PC's Tailscale IP for NAS deployments."
            ),
        )

    catalogs = _state["catalogs"]
    if payload.framework:
        key, catalog = _catalog_or_400(payload.framework)
        catalogs = {key: catalog}

    try:
        return GrcAssistant(BasaltClient.from_settings()).ask(
            payload.question.strip(), catalogs, use_context=payload.use_context
        )
    except HTTPException:
        raise
    except Exception as exc:  # model error, timeout, malformed response
        raise HTTPException(status_code=502, detail=f"Basalt request failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Evidence probes (spec: docs/specs/evidence-probes.md §9)
#
# Observations about declared targets only — never control status. Attaching a
# result to a control is an explicit action that appends an evidence note; it
# refuses to fabricate a declaration (spec erratum §16, E2 -> 400).
# ---------------------------------------------------------------------------

def _probe_target_payload(target: ProbeTarget) -> dict:
    return {
        "id": target.id,
        "name": target.name,
        "kind": target.kind,
        "config": json.loads(target.config),
        "enabled": target.enabled,
        "created_at": target.created_at.isoformat(timespec="seconds"),
        "updated_at": target.updated_at.isoformat(timespec="seconds"),
    }


def _result_payload(result: ProbeResult) -> dict:
    return {
        "id": result.id,
        "run_id": result.run_id,
        "target_id": result.target_id,
        "probe_key": result.probe_key,
        "status": result.status,
        "value": json.loads(result.value),
        "detail": result.detail,
        "observed_at": result.observed_at.isoformat(timespec="seconds"),
    }


@app.get("/api/probes/targets")
def list_probe_targets() -> dict:
    """List declared targets plus probe registry metadata (labels, mappings)."""
    _ensure_initialized()
    with _session() as session:
        targets = session.query(ProbeTarget).order_by(ProbeTarget.name).all()
        registry = {
            key: {
                "label": meta["label"],
                "description": meta["description"],
                "maps_to": [{"framework": fw, "control_id": cid} for fw, cid in meta["maps_to"]],
            }
            for key, meta in probes.PROBE_REGISTRY.items()
        }
        return {
            "targets": [_probe_target_payload(t) for t in targets],
            "probes": registry,
        }


@app.post("/api/probes/targets", status_code=201)
def add_probe_target(payload: ProbeTargetIn) -> dict:
    """Declare a target; config is validated against the kind (422 on bad config)."""
    _ensure_initialized()
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Target name is required")
    try:
        cleaned = probes.validate_target(payload.kind, payload.config)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    with _session() as session:
        target = ProbeTarget(
            name=payload.name.strip(), kind=payload.kind,
            config=json.dumps(cleaned), enabled=payload.enabled,
        )
        session.add(target)
        try:
            session.flush()  # assigns id; unique-name violation surfaces here
            _audit(session, "created", "probe_target",
                   f"declared probe target '{target.name}' ({target.kind})", target.id)
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(status_code=409, detail=f"A target named '{payload.name}' already exists") from None
        session.refresh(target)
        return _probe_target_payload(target)


@app.put("/api/probes/targets/{target_id}")
def update_probe_target(target_id: int, payload: ProbeTargetPatch) -> dict:
    """Update a target (name/kind/config/enabled); revalidates the merged config."""
    _ensure_initialized()
    with _session() as session:
        target = session.get(ProbeTarget, target_id)
        if target is None:
            raise HTTPException(status_code=404, detail=f"Probe target {target_id} not found")

        name = payload.name.strip() if payload.name is not None else target.name
        if not name:
            raise HTTPException(status_code=400, detail="Target name is required")
        kind = payload.kind or target.kind
        config_raw = payload.config if payload.config is not None else json.loads(target.config)
        try:
            cleaned = probes.validate_target(kind, config_raw)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        # Diff before applying (spec §3.2): config compared semantically (dicts),
        # so reformatting noise never becomes a logged "change".
        changes = []
        frag = _fmt_change("name", target.name, name)
        if frag:
            changes.append(frag)
        frag = _fmt_change("kind", target.kind, kind)
        if frag:
            changes.append(frag)
        if cleaned != json.loads(target.config):
            changes.append("config updated")
        if payload.enabled is not None:
            frag = _fmt_change("enabled", target.enabled, payload.enabled)
            if frag:
                changes.append(frag)

        target.name = name
        target.kind = kind
        target.config = json.dumps(cleaned)
        if payload.enabled is not None:
            target.enabled = payload.enabled
        if changes:
            _audit(session, "updated", "probe_target", "; ".join(changes), target.id)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(status_code=409, detail=f"A target named '{name}' already exists") from None
        session.refresh(target)
        return _probe_target_payload(target)


@app.delete("/api/probes/targets/{target_id}")
def delete_probe_target(target_id: int) -> dict:
    """Remove a declared target. Past results are kept as history."""
    _ensure_initialized()
    with _session() as session:
        target = session.get(ProbeTarget, target_id)
        if target is None:
            raise HTTPException(status_code=404, detail=f"Probe target {target_id} not found")
        name, kind = target.name, target.kind
        session.delete(target)
        _audit(session, "deleted", "probe_target",
               f"removed probe target '{name}' ({kind}); past results kept as history", target_id)
        session.commit()
        return {"deleted": target_id}


@app.post("/api/probes/run")
def run_probes(payload: ProbeRunIn | None = None) -> dict:
    """Run the suite synchronously over enabled targets (or one named target).

    Hard cap is targets x probes x timeout; for the seed target set that's
    seconds. Phase 2 can add a background task if this ever grows.
    """
    _ensure_initialized()
    with _session() as session:
        target_name = payload.target.strip() if payload and payload.target else None
        if target_name:
            target = session.query(ProbeTarget).filter(ProbeTarget.name == target_name).one_or_none()
            if target is None:
                raise HTTPException(status_code=404, detail=f"No target named '{target_name}'")
            if not target.enabled:
                raise HTTPException(status_code=400, detail=f"Target '{target_name}' is disabled - enable it first")

        enabled_count = session.query(ProbeTarget).filter(ProbeTarget.enabled.is_(True)).count()
        if enabled_count == 0:
            raise HTTPException(status_code=400, detail="No enabled targets - declare one first")

        run = probes.run_suite(session, triggered_by="api", target_filter=target_name)
        results = session.query(ProbeResult).filter(ProbeResult.run_id == run.id).all()
        return {
            "run_id": run.id,
            "started_at": run.started_at.isoformat(timespec="seconds"),
            "finished_at": run.finished_at.isoformat(timespec="seconds") if run.finished_at else None,
            "triggered_by": run.triggered_by,
            "summary": json.loads(run.summary),
            "results": [_result_payload(r) for r in results],
        }


@app.get("/api/probes/runs")
def list_probe_runs(limit: int = 20) -> dict:
    """Recent runs, newest first, with summary counts."""
    _ensure_initialized()
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 200")
    with _session() as session:
        runs = (
            session.query(ProbeRun)
            .order_by(ProbeRun.started_at.desc(), ProbeRun.id.desc())
            .limit(limit)
            .all()
        )
        return {
            "runs": [
                {
                    "id": r.id,
                    "started_at": r.started_at.isoformat(timespec="seconds"),
                    "finished_at": r.finished_at.isoformat(timespec="seconds") if r.finished_at else None,
                    "triggered_by": r.triggered_by,
                    "summary": json.loads(r.summary),
                    "result_count": len(r.results),
                }
                for r in runs
            ]
        }


@app.get("/api/probes/trends")
def probe_trends(target_id: int, probe_key: str) -> dict:
    """Time series for one target+probe pair (chart input), oldest first.

    Capped at the 500 most recent observations so long-running deployments
    keep chart payloads bounded; the cap is documented in the UI tooltip.
    """
    _ensure_initialized()
    with _session() as session:
        query = (
            session.query(ProbeResult)
            .filter(ProbeResult.target_id == target_id, ProbeResult.probe_key == probe_key)
            .order_by(ProbeResult.observed_at.desc(), ProbeResult.id.desc())
            .limit(500)
        )
        rows = list(reversed(query.all()))
        return {
            "target_id": target_id,
            "probe_key": probe_key,
            "points": [
                {
                    "observed_at": r.observed_at.isoformat(timespec="seconds"),
                    "status": r.status,
                    "value": json.loads(r.value),
                }
                for r in rows
            ],
        }


@app.post("/api/probes/results/{result_id}/attach")
def attach_probe_result(result_id: int, payload: AttachEvidenceIn) -> dict:
    """Append an observation snippet to a declared control's evidence.

    Explicit action only - the control's status is never changed. Refuses with
    400 when no ControlState row exists for that control (spec erratum §16 E2):
    declare a status first; attaching evidence never fabricates a declaration.
    """
    _ensure_initialized()
    control_id = payload.control_id.strip()
    if not control_id:
        raise HTTPException(status_code=400, detail="control_id is required")

    with _session() as session:
        result = session.get(ProbeResult, result_id)
        if result is None:
            raise HTTPException(status_code=404, detail=f"Probe result {result_id} not found")
        assessment = _assessment_or_404(session, payload.assessment_id)
        state_row = session.execute(
            select(ControlState).where(
                ControlState.assessment_id == assessment.id,
                ControlState.control_id == control_id,
            )
        ).scalar_one_or_none()
        # Audit row queued BEFORE the engine call: attach_evidence commits
        # internally on this session, so entry and evidence append share one
        # transaction (spec §3.4). If no declared state exists the engine 400s
        # and the pending entry is discarded with the uncommitted session.
        _audit(session, "attached", "control_state",
               f"attached evidence from probe result {result.id} ({result.probe_key}) "
               f"to control {control_id}",
               state_row.id if state_row else None)
        try:
            state = probes.attach_evidence(session, result_id, payload.assessment_id, control_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "attached": True,
            "assessment_id": assessment.id,
            "assessment_name": assessment.name,
            "control_id": state.control_id,
            "status": state.status,  # unchanged - returned so the UI can prove it
        }


# ---------------------------------------------------------------------------
# ServiceNow sync (demo Table API integration - spec docs/specs/servicenow-sync.md §10)
#
# Same gates as the CLI: unconfigured -> 409 with setup guidance; conflicts are
# logged, never auto-resolved. Credentials never leave the server — status
# exposes config state only (base_url is not a secret). A hard failure returns
# the run result with status="error" in the body (the run row and events are
# persisted either way); the dashboard renders that prominently.
# ---------------------------------------------------------------------------

_SYNC_DIRECTIONS = ("push", "pull", "both")
_SYNC_RESOLUTIONS = ("keep-local", "keep-remote")


def _sn_section() -> dict:
    return load_settings().get("servicenow") or {}


def _sn_tables(section: dict) -> dict:
    tables_cfg = section.get("tables") or {}
    return {
        "risk": tables_cfg.get("risk") or "sn_risk_risk",
        "action": tables_cfg.get("action") or "task",
    }


@app.get("/api/servicenow/status")
def servicenow_status() -> dict:
    """Config state, mapping counts, last run and open-conflict count.

    Never exposes credentials; `base_url` is shown as-is (not a secret). An
    "open" conflict is one with no resolution event after it for the same
    record — resolutions are logged immediately after the conflict they
    resolve, so event id order is the timeline.
    """
    _ensure_initialized()
    section = _sn_section()
    enabled = bool(section.get("enabled"))
    base_url = (section.get("base_url") or "").strip()

    with _session() as session:
        mappings = {
            entity: session.query(ServiceNowMapping)
            .filter(ServiceNowMapping.entity_type == entity)
            .count()
            for entity in ("risk", "action")
        }

        run_row = (
            session.query(ServiceNowSyncRun)
            .order_by(ServiceNowSyncRun.started_at.desc(), ServiceNowSyncRun.id.desc())
            .first()
        )
        last_run = None
        if run_row is not None:
            last_run = {
                "id": run_row.id,
                "started_at": run_row.started_at.isoformat(timespec="seconds"),
                "finished_at": (
                    run_row.finished_at.isoformat(timespec="seconds")
                    if run_row.finished_at is not None else None
                ),
                "direction": run_row.direction,
                "status": run_row.status,
                "summary": json.loads(run_row.summary),
            }

        resolved_after: dict[tuple[str, int | None], int] = {}
        for entity_type, local_id, event_id in session.query(
            ServiceNowSyncEvent.entity_type,
            ServiceNowSyncEvent.local_id,
            ServiceNowSyncEvent.id,
        ).filter(ServiceNowSyncEvent.action.in_(("resolved_local", "resolved_remote"))).all():
            key = (entity_type, local_id)
            if key not in resolved_after or event_id > resolved_after[key]:
                resolved_after[key] = event_id

        open_conflicts = 0
        for entity_type, local_id, event_id in session.query(
            ServiceNowSyncEvent.entity_type,
            ServiceNowSyncEvent.local_id,
            ServiceNowSyncEvent.id,
        ).filter(ServiceNowSyncEvent.action == "conflict").all():
            if resolved_after.get((entity_type, local_id), -1) < event_id:
                open_conflicts += 1

    return {
        "enabled": enabled,
        "configured": enabled and bool(base_url),
        "base_url": base_url,
        "auth_mode": section.get("auth_mode") or "basic",
        "mappings": mappings,
        "last_run": last_run,
        "open_conflicts": open_conflicts,
    }


@app.post("/api/servicenow/sync")
def servicenow_sync(payload: SyncIn) -> dict:
    """Run one sync pass synchronously (demo scale); returns summary + events.

    409 with setup guidance when not configured/enabled; 400 on invalid
    direction/on_conflict. Hard failures come back as status="error" in the
    body — the run row and its events are persisted either way.
    """
    _ensure_initialized()
    if payload.direction not in _SYNC_DIRECTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"direction must be one of: {', '.join(_SYNC_DIRECTIONS)}",
        )
    if payload.on_conflict is not None and payload.on_conflict not in _SYNC_RESOLUTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"on_conflict must be one of: {', '.join(_SYNC_RESOLUTIONS)}",
        )

    settings = load_settings()
    try:
        client = require_client(settings)
    except ServiceNowNotConfigured as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    with _session() as session:
        return run_sync(
            client, session, _sn_tables(settings.get("servicenow") or {}),
            direction=payload.direction, on_conflict=payload.on_conflict,
            dry_run=payload.dry_run,
        )


@app.get("/api/servicenow/events")
def servicenow_events(limit: int = 20) -> dict:
    """Recent sync log entries (newest first), clamped to 1..100."""
    _ensure_initialized()
    limit = max(1, min(limit, 100))
    with _session() as session:
        rows = (
            session.query(ServiceNowSyncEvent, ServiceNowSyncRun.started_at)
            .join(ServiceNowSyncRun, ServiceNowSyncEvent.run_id == ServiceNowSyncRun.id)
            .order_by(ServiceNowSyncEvent.id.desc())
            .limit(limit)
            .all()
        )
        events = [
            {
                "id": event.id,
                "run_id": event.run_id,
                "run_started_at": started_at.isoformat(timespec="seconds"),
                "entity_type": event.entity_type,
                "local_id": event.local_id,
                "sys_id": event.sys_id,
                "action": event.action,
                "detail": event.detail,
            }
            for event, started_at in rows
        ]
    return {"limit": limit, "events": events}


# ---------------------------------------------------------------------------
# Audit trail (spec docs/specs/audit-trail.md §4)
#
# Append-only: this GET is the ONLY route that reads audit_log; entries are
# written exclusively inside the instrumented mutating endpoints above. There
# is no update/delete route for entries — PUT/PATCH/DELETE /api/audit 405s.
# ---------------------------------------------------------------------------

@app.get("/api/audit")
def audit_entries(limit: int = 20) -> dict:
    """Recent audit entries (newest first), clamped to 1..100."""
    _ensure_initialized()
    limit = max(1, min(limit, 100))
    with _session() as session:
        rows = (
            session.query(AuditLog)
            .order_by(AuditLog.id.desc())
            .limit(limit)
            .all()
        )
        entries = [
            {
                "id": row.id,
                "created_at": row.created_at.isoformat(timespec="seconds"),
                "action": row.action,
                "entity_type": row.entity_type,
                "entity_id": row.entity_id,
                "detail": row.detail,
            }
            for row in rows
        ]
    return {"limit": limit, "entries": entries}


# Static frontend last, so /api/* routes take precedence.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")