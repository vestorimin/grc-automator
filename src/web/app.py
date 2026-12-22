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

import re
import socket
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from .. import __version__
from ..ai.client import BasaltClient
from ..ai.grc_assistant import GrcAssistant
from ..ai.summary_writer import write_executive_summary
from ..engines import compliance_report, coverage_map, crosswalk, derive, gap_analyzer, mapper
from ..engines import maturity as maturity_engine
from ..engines import risk_scorer, summary_report, tpsa as tpsa_engine
from ..models.db import (
    Assessment,
    ControlState,
    RiskEntry,
    TpsaResponse,
    Vendor,
    init_db,
    make_engine,
    utcnow_naive,
)
from ..utils.config import load_settings, resolve_path
from ..utils.framework_loader import load_all, resolve_framework_key

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="GRC Automator", version=__version__)

# Lazily initialised shared state: engine, session factory, catalogs, matrix.
_state: dict[str, Any] = {}


def _ensure_initialized() -> None:
    if not _state:
        engine = init_db(make_engine())
        _state["engine"] = engine
        _state["SessionFactory"] = sessionmaker(bind=engine)
        _state["catalogs"] = load_all()
        _state["crosswalks"] = crosswalk.load_crosswalks()
        _state["matrix"] = risk_scorer.RiskMatrix()


def _session():
    return _state["SessionFactory"]()


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class AssessmentIn(BaseModel):
    name: str
    framework: str
    notes: str | None = None


class AssessmentPatch(BaseModel):
    name: str | None = None
    notes: str | None = None


class StateItem(BaseModel):
    control_id: str
    status: str
    evidence: str | None = None


class RiskIn(BaseModel):
    title: str
    description: str | None = None
    inherent_likelihood: int
    inherent_impact: int
    residual_likelihood: int | None = None
    residual_impact: int | None = None
    owner: str | None = None
    status: str = "open"


class VendorIn(BaseModel):
    name: str
    service: str | None = None
    criticality: str = "medium"


class TpsaAnswerIn(BaseModel):
    question_id: str
    score: int
    notes: str | None = None


class ChatIn(BaseModel):
    question: str
    framework: str | None = None
    use_context: bool = True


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
    return {row.control_id: {"status": row.status, "evidence": row.evidence} for row in rows}


def _assessment_payload(session, assessment: Assessment) -> dict:
    states = [
        {"control_id": s.control_id, "status": s.status, "evidence": s.evidence}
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
    if entry.residual_likelihood is not None or entry.residual_impact is not None:
        if entry.residual_likelihood is None or entry.residual_impact is None:
            raise HTTPException(
                status_code=400, detail="Residual risk needs both likelihood and impact"
            )
        residual = matrix.assess(entry.residual_likelihood, entry.residual_impact)
        comparison = risk_scorer.compare(inherent, residual)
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
        "created_at": entry.created_at.isoformat(timespec="seconds"),
    }


def _validate_risk_input(payload: RiskIn) -> None:
    """Reject out-of-scale values early with a clear message."""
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


def _basalt_reachable(host: str, port: int, timeout: float = 2.0) -> bool:
    """Fast TCP probe - avoids the OpenAI client's long retry/timeout on chat."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "report"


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
    "malaysian-regulation": ("Malaysian regulation", ["bnm-rmit", "mas-trm"]),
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
        if payload.name is not None:
            if not payload.name.strip():
                raise HTTPException(status_code=400, detail="Assessment name cannot be empty")
            assessment.name = payload.name.strip()
        if payload.notes is not None:
            assessment.notes = payload.notes
        assessment.updated_at = utcnow_naive()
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
        session.delete(assessment)  # cascades to control states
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

        for item in items:
            existing = session.execute(
                select(ControlState).where(
                    ControlState.assessment_id == assessment.id,
                    ControlState.control_id == item.control_id,
                )
            ).scalar_one_or_none()
            if existing is None:
                session.add(
                    ControlState(
                        assessment_id=assessment.id,
                        control_id=item.control_id,
                        status=item.status,
                        evidence=item.evidence,
                    )
                )
            else:
                existing.status = item.status
                existing.evidence = item.evidence
                existing.updated_at = utcnow_naive()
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
        session.delete(row)
        assessment.updated_at = utcnow_naive()
        session.commit()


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
        status=payload.status or "open",
    )
    with _session() as session:
        session.add(entry)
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
        entry.title = payload.title.strip()
        entry.description = payload.description
        entry.inherent_likelihood = payload.inherent_likelihood
        entry.inherent_impact = payload.inherent_impact
        entry.residual_likelihood = payload.residual_likelihood
        entry.residual_impact = payload.residual_impact
        entry.owner = payload.owner
        entry.status = payload.status or "open"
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
        session.delete(entry)
        session.commit()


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
    with _session() as session:
        vendor = Vendor(
            name=payload.name.strip(), service=payload.service, criticality=payload.criticality or "medium"
        )
        session.add(vendor)
        try:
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
        session.delete(vendor)  # cascades to responses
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
        for item in items:
            row = existing.get(item.question_id)
            if row is None:
                session.add(
                    TpsaResponse(vendor_id=vendor.id, question_id=item.question_id,
                                 score=item.score, notes=item.notes)
                )
            else:
                row.score = item.score
                row.notes = item.notes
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
# Cross-framework mapping + AI chat
# ---------------------------------------------------------------------------

@app.get("/api/map")
def map_control(framework: str, control_id: str, top_k: int = 5) -> dict:
    _ensure_initialized()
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


# Static frontend last, so /api/* routes take precedence.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")