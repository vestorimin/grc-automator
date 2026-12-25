"""Command-line interface for GRC Automator."""

import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table

from . import __version__
from .ai.client import BasaltClient
from .ai.grc_assistant import GrcAssistant
from .engines import evidence_pack, gap_analyzer, mapper
from .engines import probes
from .engines import action_report, calendar as calendar_engine, compliance_report, corrective_actions, incidents as incidents_engine, policies as policies_engine, risk_export, risk_register, risk_report, risk_scorer, soa, soa_report
from .engines import tpsa as tpsa_engine
from .models.db import (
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
    TpsaResponse,
    Vendor,
    get_session,
    init_db,
)
from .integrations.servicenow.client import ServiceNowNotConfigured, require_client
from .integrations.servicenow.sync import run_sync
from .utils.config import load_settings, resolve_path
from .utils.framework_loader import load_all, load_framework, resolve_framework_key
from .utils.reporter import slug as _slug

# Legacy Windows consoles default to cp1252, which crashes on characters like
# arrows or em dashes (including anything the model returns). Force UTF-8 with
# replacement so output never raises UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass

console = Console()


def _resolve_or_fail(framework: str) -> str:
    """Resolve a framework alias or fail with a CLI-friendly error."""
    try:
        return resolve_framework_key(framework)
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint="--framework") from exc


@click.group()
@click.version_option(version=__version__, prog_name="grc-automator")
def cli() -> None:
    """GRC Automator - multi-framework governance, risk & compliance toolkit."""


@cli.command("init-db")
def init_db_command() -> None:
    """Create the SQLite database and tables."""
    engine = init_db()
    console.print(f"[green]Database ready:[/green] {engine.url}")


@cli.command("list-frameworks")
def list_frameworks_command() -> None:
    """List available framework catalogs with verification metadata."""
    table = Table(title="Framework catalogs")
    table.add_column("Key", no_wrap=True)  # identifiers must never split across lines
    for column in ("Name", "Version", "Unit", "Entries", "Verified"):
        table.add_column(column)
    for key, catalog in load_all().items():
        table.add_row(
            key,
            catalog.name,
            catalog.version,
            catalog.unit,
            str(len(catalog.controls)),
            catalog.verified_date,
        )
    console.print(table)


@cli.command("gap-analysis")
@click.option("--framework", "-f", required=True, help="Framework key or alias (e.g. iso27001, rmit).")
@click.option(
    "--input", "-i", "input_path", required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="YAML/JSON file of declared control states.",
)
@click.option("--out-dir", default=None, help="Report output directory (default: from settings).")
@click.option(
    "--format", "formats", multiple=True,
    type=click.Choice(["markdown", "json"]),
    help="Output format(s); default comes from config/settings.yaml.",
)
def gap_analysis_command(framework: str, input_path: str, out_dir: str | None, formats: tuple[str, ...]) -> None:
    """Compare declared control states against a framework catalog."""
    key = _resolve_or_fail(framework)
    catalog = load_framework(key)
    settings = load_settings()
    out = out_dir or settings["reporting"]["output_dir"]
    fmts = list(formats) or settings["reporting"]["formats"]

    try:
        report, paths = gap_analyzer.run(catalog, input_path, out, fmts)
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint="--input") from exc

    summary = report["summary"]
    console.print(
        f"[bold]{report['framework_name']}[/bold] - coverage [bold]{summary['coverage_pct']}%[/bold] "
        f"of {summary['assessable']} assessable controls"
    )
    console.print(
        f"Declared: {summary['declared']} | Unassessed: {summary['unassessed']} | Gaps: {summary['gap_count']}"
    )
    for path in paths:
        console.print(f"[green]Wrote[/green] {path}")


@cli.command("risk")
@click.option("--likelihood", "-l", type=int, required=True, help="Likelihood 1-5.")
@click.option("--impact", "-i", type=int, required=True, help="Impact 1-5.")
@click.option("--residual-likelihood", type=int, default=None, help="Post-control likelihood (optional).")
@click.option("--residual-impact", type=int, default=None, help="Post-control impact (optional).")
def risk_command(likelihood: int, impact: int, residual_likelihood: int | None, residual_impact: int | None) -> None:
    """Score a risk (likelihood x impact); optionally compare inherent vs residual."""
    matrix = risk_scorer.RiskMatrix()
    try:
        inherent = matrix.assess(likelihood, impact)
    except ValueError as exc:
        raise click.BadParameter(str(exc), param_hint="--likelihood/--impact") from exc

    table = Table(title="Risk assessment")
    table.add_column("Stage")
    table.add_column("Likelihood")
    table.add_column("Impact")
    table.add_column("Score")
    table.add_column("Band")
    table.add_row(
        "Inherent", str(inherent["likelihood"]), str(inherent["impact"]),
        str(inherent["score"]), inherent["band"],
    )

    if residual_likelihood is None and residual_impact is not None:
        raise click.BadParameter(
            "--residual-impact requires --residual-likelihood (both halves or neither)",
            param_hint="--residual-impact",
        )
    if residual_impact is None and residual_likelihood is not None:
        raise click.BadParameter(
            "--residual-likelihood requires --residual-impact (both halves or neither)",
            param_hint="--residual-likelihood",
        )

    if residual_likelihood is not None and residual_impact is not None:
        try:
            residual = matrix.assess(residual_likelihood, residual_impact)
        except ValueError as exc:
            raise click.BadParameter(str(exc), param_hint="--residual-likelihood/--residual-impact") from exc
        table.add_row(
            "Residual", str(residual["likelihood"]), str(residual["impact"]),
            str(residual["score"]), residual["band"],
        )
        console.print(table)
        comparison = risk_scorer.compare(inherent, residual)
        # Honest direction from both signals: bands are monotonic in score, so
        # a same-band score drop (e.g. 16 -> 15, both High) is still an
        # improvement — the old band_move-only check called it "unchanged".
        delta = comparison["score_delta"]
        if delta < 0 or comparison["improved"]:
            direction = "improved"
        elif delta > 0:
            direction = "worsened"
        else:
            direction = "unchanged"
        console.print(
            f"Control effect: {inherent['band']} -> {residual['band']} "
            f"({direction}, score delta {comparison['score_delta']:+d})"
        )
    else:
        console.print(table)


@cli.command("risks")
@click.option("--assessment", "assessment_id", type=int, default=None, help="Only risks linked to this assessment.")
@click.option("--json", "as_json", is_flag=True, help="Print raw JSON instead of a table.")
def risks_command(assessment_id: int | None, as_json: bool) -> None:
    """List the risk register with treatment decisions and sources."""
    engine = init_db()  # idempotent create_all — also runs pending column migrations
    session = get_session(engine)
    try:
        if assessment_id is not None and session.get(Assessment, assessment_id) is None:
            raise click.ClickException(f"assessment {assessment_id} not found")
        query = session.query(RiskEntry).order_by(RiskEntry.created_at.desc())
        if assessment_id is not None:
            query = query.filter(RiskEntry.assessment_id == assessment_id)
        entries = query.all()
    finally:
        session.close()

    matrix = risk_scorer.RiskMatrix()

    if as_json:
        rows = []
        for entry in entries:
            inherent = matrix.assess(entry.inherent_likelihood, entry.inherent_impact)
            residual = None
            if entry.residual_likelihood is not None and entry.residual_impact is not None:
                residual = matrix.assess(entry.residual_likelihood, entry.residual_impact)
            rows.append(
                {
                    "id": entry.id,
                    "title": entry.title,
                    "owner": entry.owner,
                    "status": entry.status,
                    "inherent": inherent,
                    "residual": residual,
                    "treatment": entry.treatment,
                    "assessment_id": entry.assessment_id,
                    "control_id": entry.control_id,
                }
            )
        click.echo(json.dumps(rows, indent=2))
        return

    table = Table(title=f"Risk register ({len(entries)} risk(s))")
    table.add_column("ID")
    table.add_column("Title", overflow="fold")
    table.add_column("Inherent")
    table.add_column("Residual")
    table.add_column("Treatment")
    table.add_column("Status")
    table.add_column("Source")
    for entry in entries:
        inherent = matrix.assess(entry.inherent_likelihood, entry.inherent_impact)
        if entry.residual_likelihood is not None and entry.residual_impact is not None:
            residual = matrix.assess(entry.residual_likelihood, entry.residual_impact)
            residual_text = f"{residual['likelihood']}x{residual['impact']} ({residual['band']})"
        else:
            residual_text = "unscored"
        source = "—"
        if entry.assessment_id is not None:
            source = f"assessment #{entry.assessment_id}"
            if entry.control_id:
                source += f" · {entry.control_id}"
        table.add_row(
            str(entry.id),
            entry.title,
            f"{inherent['likelihood']}x{inherent['impact']} ({inherent['band']})",
            residual_text,
            entry.treatment or "undecided",
            entry.status,
            source,
        )
    console.print(table)


@cli.command("actions")
@click.option("--risk", "risk_id", type=int, default=None, help="Only actions attached to this risk.")
@click.option("--assessment", "assessment_id", type=int, default=None, help="Only actions whose parent risk is linked to this assessment.")
@click.option("--json", "as_json", is_flag=True, help="Print raw JSON instead of a table.")
def actions_command(risk_id: int | None, assessment_id: int | None, as_json: bool) -> None:
    """List corrective actions attached to register risks (cl. 10.2 tracking).

    Overdue is computed from recorded due dates and statuses - never stored,
    never inferred; completed/cancelled actions are never flagged however old
    their due date (spec: docs/specs/corrective-actions.md §3.3).
    """
    engine = init_db()  # idempotent create_all — also runs pending column migrations
    session = get_session(engine)
    try:
        if risk_id is not None and session.get(RiskEntry, risk_id) is None:
            raise click.ClickException(f"risk {risk_id} not found")
        if assessment_id is not None and session.get(Assessment, assessment_id) is None:
            raise click.ClickException(f"assessment {assessment_id} not found")
        query = (
            session.query(CorrectiveAction, RiskEntry)
            .join(RiskEntry, CorrectiveAction.risk_id == RiskEntry.id)
            .order_by(CorrectiveAction.created_at.asc())
        )
        if risk_id is not None:
            query = query.filter(CorrectiveAction.risk_id == risk_id)
        if assessment_id is not None:
            query = query.filter(RiskEntry.assessment_id == assessment_id)
        rows = query.all()
    finally:
        session.close()

    today = datetime.now(timezone.utc).date()
    payloads = [
        {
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
        for action, risk in rows
    ]

    if as_json:
        click.echo(json.dumps(payloads, indent=2))
        return

    table = Table(title=f"Corrective actions ({len(payloads)})")
    table.add_column("ID")
    table.add_column("Risk", overflow="fold")
    table.add_column("Action", overflow="fold")
    table.add_column("Owner")
    table.add_column("Due")
    table.add_column("Status")
    for row in payloads:
        due_text = row["due_date"] or "(none)"
        if row["overdue"]:
            due_text += " (overdue)"
        table.add_row(
            str(row["id"]),
            row["risk_title"],
            row["title"],
            row["owner"] or "—",
            due_text,
            row["status"],
        )
    console.print(table)


@cli.command("calendar")
@click.option("--json", "as_json", is_flag=True, help="Print the calendar document as JSON.")
@click.option(
    "--window",
    type=int,
    default=90,
    show_default=True,
    help="Days ahead to include in the table (rows beyond are still counted in the summary).",
)
def calendar_command(as_json: bool, window: int) -> None:
    """List recorded recurring obligations with computed next-due dates.

    Obligations are human-recorded acts (title + anchor date + cadence); the
    tool computes next-due at read time and never infers statutory deadlines
    or an obligation catalog (spec: docs/specs/compliance-calendar.md §6).
    Because computation always steps forward from the anchor, nothing is ever
    overdue - only upcoming.
    """
    if window < 1:
        raise click.BadParameter("window must be a positive number of days", param_hint="--window")
    engine = init_db()  # idempotent create_all — also runs pending column migrations
    session = get_session(engine)
    try:
        obligations = session.query(Obligation).order_by(Obligation.id.asc()).all()
        payloads = [
            {
                "id": o.id,
                "title": o.title,
                "description": o.description,
                "framework": o.framework,
                "cadence": o.cadence,
                "anchor_date": o.anchor_date.isoformat(),
                "owner": o.owner,
                "notes": o.notes,
            }
            for o in obligations
        ]
    finally:
        session.close()

    today = datetime.now(timezone.utc).date()
    document = calendar_engine.calendar_document(payloads, today)

    if as_json:
        click.echo(json.dumps(document, indent=2))
        return

    rows = [r for r in document["rows"] if r["days_until_due"] <= window]
    summary = document["summary"]
    console.print(
        f"Obligations: {summary['total']} recorded · due within 30 days: "
        f"{summary['next_30_days']} · overdue: 0 (obligations recompute forward; never stale)"
    )
    if not payloads:
        console.print("No obligations recorded. The tool never infers statutory deadlines.")
        return
    table = Table(title=f"Upcoming obligations (within {window} days)")
    table.add_column("Due")
    table.add_column("Days")
    table.add_column("Title", overflow="fold")
    table.add_column("Cadence")
    table.add_column("Framework")
    table.add_column("Owner")
    for row in rows:
        table.add_row(
            row["next_due"],
            str(row["days_until_due"]),
            row["title"],
            row["cadence"],
            row["framework"] or "—",
            row["owner"] or "—",
        )
    console.print(table)
    if len(rows) < summary["total"]:
        console.print(
            f"{summary['total'] - len(rows)} obligation(s) fall beyond the {window}-day window."
        )


def _incident_channel_text(row: dict, channel_key: str) -> str:
    """Short CLI rendering of one notification channel's derived state (spec §4).

    Recorded acts win and show their date; overdue carries the OVERDUE token
    (text only - no colour in the CLI); pending shows days-left against the
    guideline-derived deadline.
    """
    channel = row[channel_key]
    state = channel["state"]
    if state == "notified":
        recorded = (
            row["notified_commissioner_on"] if channel_key == "commissioner"
            else row["notified_subjects_on"]
        )
        return f"notified {recorded}"
    if state == "overdue":
        return f"OVERDUE by {channel['days_overdue']}d"
    if state == "pending":
        days = channel["days_left"]
        return "due today" if days == 0 else f"due in {days}d"
    if state == "unanchored":
        return "unanchored (record awareness)"
    if state == "undecided":
        return "assessment not made"
    if state == "not_required":
        return "not required (per assessment)"
    return "awaiting commissioner"  # significant harm, initial notification outstanding


def _incident_harm_text(harm: str | None) -> str:
    """Harm assessment label; NULL renders 'Undecided', never a default."""
    if harm == "significant_harm":
        return "Significant harm"
    if harm == "no_significant_harm":
        return "No significant harm"
    return "Undecided"


@cli.command("incidents")
@click.option("--json", "as_json", is_flag=True, help="Print the incident document as JSON.")
def incidents_command(as_json: bool) -> None:
    """List recorded breach incidents with guideline-derived notification deadlines.

    Incidents are human-recorded acts (dates, harm assessment, notifications);
    the tool computes per-channel states and deadlines at read time from the
    PDPA s12B duties and JPDP DBN Guideline v1.0 windows - the statute itself
    sets no numeric deadlines (spec: docs/specs/breach-notification.md §6).
    """
    engine = init_db()  # idempotent create_all — also runs pending column migrations
    session = get_session(engine)
    try:
        incidents = session.query(Incident).order_by(Incident.id.asc()).all()
        payloads = [
            {
                "id": i.id,
                "title": i.title,
                "description": i.description,
                "occurred_on": i.occurred_on.isoformat() if i.occurred_on else None,
                "became_aware_on": i.became_aware_on.isoformat() if i.became_aware_on else None,
                "harm_assessment": i.harm_assessment,
                "data_subjects_affected": i.data_subjects_affected,
                "notified_commissioner_on": (
                    i.notified_commissioner_on.isoformat() if i.notified_commissioner_on else None
                ),
                "notified_subjects_on": (
                    i.notified_subjects_on.isoformat() if i.notified_subjects_on else None
                ),
                "owner": i.owner,
                "notes": i.notes,
            }
            for i in incidents
        ]
    finally:
        session.close()

    today = datetime.now(timezone.utc).date()
    document = incidents_engine.incident_document(payloads, today)

    if as_json:
        click.echo(json.dumps(document, indent=2))
        return

    summary = document["summary"]
    console.print(
        f"Breach notification duties (PDPA s12B): {summary['total']} incident(s) recorded · "
        f"overdue: {summary['overdue_notifications']} · pending: {summary['pending_notifications']} · "
        f"harm undecided: {summary['harm_undecided']}"
    )
    if not payloads:
        console.print("No incidents recorded.")
        console.print(
            "An empty list is not a statement that no breaches have occurred - "
            "record incidents as they happen."
        )
        return
    table = Table(title="Breach incidents (urgency order)")
    table.add_column("Title", overflow="fold")
    table.add_column("Harm")
    table.add_column("Commissioner", overflow="fold")
    table.add_column("Subjects", overflow="fold")
    table.add_column("Aware")
    for row in document["rows"]:
        aware = row["became_aware_on"] or "—"
        scale = " (significant scale)" if row["significant_scale"] else ""
        table.add_row(
            row["title"] + scale,
            _incident_harm_text(row["harm_assessment"]),
            _incident_channel_text(row, "commissioner"),
            _incident_channel_text(row, "subjects"),
            aware,
        )
    console.print(table)
    console.print(
        "[dim]Deadlines are guideline-derived (JPDP DBN Guideline v1.0 §6.1/§9.1); "
        "the statute itself sets no numeric deadlines.[/dim]"
    )


def _policy_status_text(status: str | None) -> str:
    """Policy status label; NULL renders 'Unrecorded', never a default (§6 note 2)."""
    return status.capitalize() if status else "Unrecorded"


def _policy_review_text(row: dict) -> str:
    """Short CLI rendering of the derived review state (spec §4); computed, never stored.

    Overdue carries the OVERDUE token (text only - no colour in the CLI); a
    missed review stays overdue until a human records a new one (§3.3). The
    derivation gate (status/review-date/cadence not all recorded) renders
    'not derivable' - an honest absence, never an estimated date.
    """
    if row["review_overdue"]:
        return f"OVERDUE by {row['days_overdue']}d"
    if row["next_review_due"] is None:
        return "not derivable"
    due = date.fromisoformat(row["next_review_due"])
    days = (datetime.now(timezone.utc).date() - due).days  # <= 0 here (not overdue)
    return "due today" if days == 0 else f"due in {-days}d"


@cli.command("policies")
@click.option("--json", "as_json", is_flag=True, help="Print the policy document as JSON.")
def policies_command(as_json: bool) -> None:
    """List recorded policy documents with derived review state.

    Policies are human-recorded acts (status, approval, review history); the
    tool computes next-review-due at read time with a single step forward from
    the recorded review date - a missed review stays honestly overdue until a
    new one is recorded (spec: docs/specs/policy-hub.md §3.3). The tool never
    drafts or infers policy documents, and recording a policy here does not
    assert control compliance.
    """
    engine = init_db()  # idempotent create_all — also runs pending column migrations
    session = get_session(engine)
    try:
        policies = session.query(Policy).order_by(Policy.id.asc()).all()
        payloads = [
            {
                "id": p.id,
                "title": p.title,
                "description": p.description,
                "status": p.status,
                "owner": p.owner,
                "control_ref": p.control_ref,
                "approved_on": p.approved_on.isoformat() if p.approved_on else None,
                "last_reviewed_on": (
                    p.last_reviewed_on.isoformat() if p.last_reviewed_on else None
                ),
                "review_cadence": p.review_cadence,
                "notes": p.notes,
            }
            for p in policies
        ]
    finally:
        session.close()

    today = datetime.now(timezone.utc).date()
    document = policies_engine.policy_document(payloads, today)

    if as_json:
        click.echo(json.dumps(document, indent=2))
        return

    summary = document["summary"]
    by_status = summary["by_status"]
    console.print(
        f"Policies: {summary['total']} recorded · approved: {by_status['approved']} · "
        f"draft: {by_status['draft']} · retired: {by_status['retired']} · "
        f"unrecorded: {by_status['unrecorded']} · review overdue: {summary['review_overdue']}"
    )
    if not payloads:
        console.print("No policies recorded.")
        console.print(
            "The tool records policy documents as they are approved and reviewed - "
            "it never drafts or infers them."
        )
        return
    table = Table(title="Policy register (overdue first)")
    table.add_column("Title", overflow="fold")
    table.add_column("Status")
    table.add_column("Owner")
    table.add_column("Approved")
    table.add_column("Last reviewed")
    table.add_column("Cadence")
    table.add_column("Next review due (computed)")
    table.add_column("Review state (computed)")
    for row in document["rows"]:
        table.add_row(
            row["title"],
            _policy_status_text(row["status"]),
            row["owner"] or "—",
            row["approved_on"] or "—",
            row["last_reviewed_on"] or "—",
            row["review_cadence"] or "—",
            row["next_review_due"] or "—",
            _policy_review_text(row),
        )
    console.print(table)
    console.print(
        "[dim]Next-review-due and review state are computed at read time from recorded "
        "review history and cadence (one step forward - a missed review stays overdue).[/dim]"
    )


@cli.command("risk-candidates")
@click.argument("assessment_id", type=int, metavar="ASSESSMENT_ID")
@click.option("--json", "as_json", is_flag=True, help="Print the candidate payload as JSON.")
def risk_candidates_command(assessment_id: int, as_json: bool) -> None:
    """Preview provisional risk candidates derived from an assessment's gaps.

    Candidates carry no likelihood/impact scores — scoring and treatment
    decisions are human acts (spec: docs/specs/risk-register.md).
    """
    engine = init_db()
    session = get_session(engine)
    try:
        assessment = session.get(Assessment, assessment_id)
        if assessment is None:
            raise click.ClickException(f"assessment {assessment_id} not found")
        catalog = load_framework(assessment.framework)
        states = {
            row.control_id: {"status": row.status, "evidence": row.evidence}
            for row in session.query(ControlState).filter(
                ControlState.assessment_id == assessment_id
            )
        }
    finally:
        session.close()

    payload = {
        "assessment_id": assessment.id,
        "name": assessment.name,
        "framework": assessment.framework,
        "framework_name": catalog.name,
        "derived": True,
        "note": risk_register.CANDIDATE_NOTE,
        "candidates": risk_register.derive_candidates(catalog, states),
    }

    if as_json:
        click.echo(json.dumps(payload, indent=2))
        return

    console.print(f"[yellow]Provisional candidates — {risk_register.CANDIDATE_NOTE}[/yellow]")
    table = Table(title=f"Risk candidates for '{assessment.name}' ({catalog.name})")
    table.add_column("Control")
    table.add_column("Title", overflow="fold")
    table.add_column("Gap status")
    table.add_column("Group", overflow="fold")
    for candidate in payload["candidates"]:
        table.add_row(
            candidate["control_id"],
            candidate["title"],
            candidate["gap_status"],
            candidate["group"],
        )
    console.print(table)


# ---------------------------------------------------------------------------
# demo-seed — one-command demo workspace (fictional data, clearly labelled)
#
# Seeds the shipped example files into the database so the dashboard tells the
# full story immediately: gap analysis -> provisional candidates -> risk
# register with treatment decisions -> SoA -> scored TPSA vendor, plus three
# fictional compliance-calendar obligations. Everything is validated BEFORE
# anything is written (control IDs checked against their catalogs, questionnaire
# answers fully scored, obligation cadences/anchors parsed), so a failed seed
# never leaves partial data. The command refuses to run when demo names exist.
# ---------------------------------------------------------------------------

DEMO_NOTE = "Seeded demo data (fictional) via 'grc-automator demo-seed' - for evaluation only."
DEMO_ORG_DEFAULT = "Demo Bank Berhad"
DEMO_VENDOR_NAME = "Acme Cloud Sdn Bhd"


def _demo_assessment_names(org: str) -> tuple[str, str, str]:
    """Assessment names for a demo org; the fictional label lives in DEMO_NOTE."""
    return (
        f"{org} - ISMS Assessment",
        f"{org} - RMiT Assessment",
        f"{org} - PDPA Assessment",
    )


def _demo_fail_unknown(states: dict[str, dict], catalog, source: str) -> None:
    """Fail the seed if any declared control ID is missing from its catalog."""
    unknown = sorted(cid for cid in states if catalog.get(cid) is None)
    if unknown:
        raise click.ClickException(
            f"{source}: control IDs not in the catalog: {', '.join(unknown)}"
        )


def _demo_risk_rows() -> list[dict]:
    """Fictional register entries demonstrating the treatment vocabulary.

    Scores are demo values written as a risk owner would - never derived from
    gaps. One entry is deliberately undecided (treatment NULL) so the
    undecided surface stays visible, and one is standalone (no linkage).
    `link_iso` marks rows that attach to the seeded ISO assessment; it is
    popped before the RiskEntry is built.
    """
    return [
        {
            "title": "Information asset inventory not reviewed for over a year",
            "description": "Owners have not confirmed ownership or completeness; stale records undermine downstream risk decisions.",
            "inherent_likelihood": 3,
            "inherent_impact": 3,
            "residual_likelihood": 2,
            "residual_impact": 2,
            "owner": "Head of IT Operations",
            "status": "treating",
            "link_iso": True,
            "control_id": "A.5.9",
            "treatment": "mitigate",
            "treatment_rationale": "Quarterly inventory review agreed; asset owners assigned per business unit.",
        },
        {
            "title": "Privileged access segregation incomplete for admin accounts",
            "description": "Access control policy is approved but enforcement lags for privileged accounts, widening the blast radius of credential compromise.",
            "inherent_likelihood": 4,
            "inherent_impact": 4,
            "residual_likelihood": None,
            "residual_impact": None,
            "owner": "Security Team",
            "status": "open",
            "link_iso": True,
            "control_id": "A.5.15",
            "treatment": "mitigate",
            "treatment_rationale": "Admin-account enforcement roadmap approved; MFA rollout scheduled next quarter.",
        },
        {
            "title": "Departed staff may retain logical access",
            "description": "Offboarding checklist does not cover revocation of logical access, so orphaned accounts can persist after termination.",
            "inherent_likelihood": 4,
            "inherent_impact": 3,
            "residual_likelihood": None,
            "residual_impact": None,
            "owner": None,
            "status": "open",
            "link_iso": True,
            "control_id": "A.6.5",
            "treatment": None,  # undecided on purpose - the register must surface this
            "treatment_rationale": None,
        },
        {
            "title": "Single cloud provider outage disrupts customer services",
            "description": "Standalone risk (no assessment linkage): concentration on one hosting provider without a tested fallback.",
            "inherent_likelihood": 3,
            "inherent_impact": 4,
            "residual_likelihood": None,
            "residual_impact": None,
            "owner": "Head of Procurement",
            "status": "open",
            "link_iso": False,
            "control_id": None,
            "treatment": "transfer",
            "treatment_rationale": "SLA service credits and cyber insurance transfer part of the financial exposure; resilience clauses strengthened at renewal.",
        },
    ]


def _demo_obligation_rows() -> list[dict]:
    """Fictional recurring obligations for the compliance calendar (spec §8).

    Anchors are fixed past dates so next-due computation is deterministic and
    every row lands on an upcoming due; owners reuse the demo register's
    fictional role names, with one left unset to show the optional field.
    Frameworks are free-text labels, not catalog-validated references.
    """
    return [
        {
            "title": "Information security policy review",
            "description": "Annual review and re-approval of the information security policy.",
            "framework": "iso27001",
            "cadence": "annual",
            "anchor_date": "2025-04-20",
            "owner": "Security Team",
            "notes": None,
        },
        {
            "title": "Privileged access review",
            "description": "Quarterly review of privileged account entitlements on critical systems.",
            "framework": None,  # internal practice; no framework label invented
            "cadence": "quarterly",
            "anchor_date": "2025-10-15",
            "owner": "Head of IT Operations",
            "notes": None,
        },
        {
            "title": "TPSA reassessment of critical vendors",
            "description": "Semiannual TPSA reassessment for critical third-party providers.",
            "framework": "bnm-rmit",
            "cadence": "semiannual",
            "anchor_date": "2025-08-01",
            "owner": None,  # deliberately unset - the optional field stays visible
            "notes": None,
        },
    ]


def _demo_incident_rows() -> list[dict]:
    """Fictional breach-notification incidents for the PDPA module (spec §8).

    Fixed past dates so the derived states are deterministic: #1 is the complete
    case (both channels notified, significant scale via a recorded count), #2 is
    intentionally overdue whenever it is run (overdue Commissioner window +
    undecided harm), #3 demonstrates the unanchored state (nothing recorded to
    compute from). Every row carries DEMO_NOTE in notes.
    """
    return [
        {
            "title": "Customer records exposed via misconfigured cloud bucket",
            "description": (
                "A cloud storage bucket was left publicly readable for several hours; "
                "customer account records were accessible without authentication. "
                "Detected via a vendor security alert."
            ),
            "occurred_on": "2025-10-02",
            "became_aware_on": "2025-10-03",
            "harm_assessment": "significant_harm",
            "data_subjects_affected": 1200,  # recorded count; fires the significant-scale flag
            "notified_commissioner_on": "2025-10-04",
            "notified_subjects_on": "2025-10-08",
            "owner": None,
            "notes": DEMO_NOTE,
        },
        {
            "title": "Unencrypted laptop with staff records lost in transit",
            "description": (
                "A staff laptop containing HR records was lost in courier transit; the "
                "carrier confirmed the loss. Harm assessment not yet made."
            ),
            "occurred_on": "2026-01-14",
            "became_aware_on": "2026-01-15",
            "harm_assessment": None,  # undecided on purpose - the register must surface this
            "data_subjects_affected": None,  # count unknown; never estimated
            "notified_commissioner_on": None,
            "notified_subjects_on": None,
            "owner": DEMO_ORG_DEFAULT,
            "notes": DEMO_NOTE,
        },
        {
            "title": "Suspected phishing compromise - under investigation",
            "description": (
                "Anomalous sign-in activity reported by a staff member; compromise "
                "suspected but not confirmed. Investigation ongoing - awareness date "
                "not yet recorded."
            ),
            "occurred_on": None,  # all dates NULL: the unanchored state
            "became_aware_on": None,
            "harm_assessment": None,
            "data_subjects_affected": None,
            "notified_commissioner_on": None,
            "notified_subjects_on": None,
            "owner": None,
            "notes": DEMO_NOTE,
        },
    ]


def _demo_policy_rows() -> list[dict]:
    """Fictional policy-hub documents (spec §8).

    Fixed dates so derived review states are deterministic for any run date
    after mid-2026: #1 is approved with an annual cadence whose single-step
    next-review-due (2026-04-20) is already past -> honestly overdue; #2 is
    approved and upcoming (due 2027-06-15); #3 is a draft with nothing recorded
    -> the derivation gate blocks any review state. Row 1's review date
    deliberately matches the demo obligation "Information security policy
    review" anchor - the same recorded act visible in two modules. Every row
    carries DEMO_NOTE in notes.
    """
    return [
        {
            "title": "Information security policy",
            "description": (
                "Top-level information security policy: scope, objectives, roles and the "
                "commitment to maintain and review the ISMS."
            ),
            "status": "approved",
            "owner": "Security Team",
            "control_ref": "A.5.1",  # factual pointer to the policies control; not catalog-validated
            "approved_on": "2025-03-01",
            "last_reviewed_on": "2025-04-20",  # matches the demo obligation anchor (same recorded act)
            "review_cadence": "annual",
            "notes": DEMO_NOTE,
        },
        {
            "title": "Acceptable use policy",
            "description": (
                "Rules for acceptable use of company systems, accounts and data by staff "
                "and contractors."
            ),
            "status": "approved",
            "owner": "Head of IT Operations",
            "control_ref": None,  # no mapping invented
            "approved_on": None,  # approval date not recorded - surfaced as such, never estimated
            "last_reviewed_on": "2026-06-15",
            "review_cadence": "annual",
            "notes": DEMO_NOTE,
        },
        {
            "title": "Data classification standard",
            "description": (
                "Draft standard defining data sensitivity tiers and handling rules per tier."
            ),
            "status": "draft",
            "owner": None,  # owner not yet assigned - the optional field stays visible
            "control_ref": None,
            "approved_on": None,  # a draft legitimately has no approval date yet
            "last_reviewed_on": None,
            "review_cadence": None,
            "notes": DEMO_NOTE,
        },
    ]


@cli.command("demo-seed")
@click.option("--json", "as_json", is_flag=True, help="Print the seeded payload as JSON.")
@click.option(
    "--org-name",
    default=DEMO_ORG_DEFAULT,
    show_default=True,
    help="Organisation name for the three demo assessments.",
)
def demo_seed_command(as_json: bool, org_name: str) -> None:
    """Seed a realistic demo workspace from the shipped example files.

    Creates an ISO/IEC 27001 assessment, a BNM RMiT assessment and a PDPA
    (Act 709) assessment with declared control states, a risk register
    demonstrating the treatment vocabulary (including one undecided entry),
    three compliance-calendar obligations, three policy-hub documents, three
    fictional breach-notification incidents, and a scored TPSA vendor. All
    content is fictional demo data - labelled as such in the database and in
    this output.

    ``--org-name`` sets the organisation the assessments belong to (default
    "Demo Bank Berhad"); the same fictional workspace can therefore be shown
    under any org name, e.g. "Company A".

    Fails if the demo names already exist; nothing is written unless every
    input validates first. The vendor guard is org-independent: seeding a
    second org into an already-seeded database still aborts.
    """
    org = org_name.strip()
    if not org:
        raise click.ClickException("--org-name must not be empty")
    iso_name, rmit_name, pdpa_name = _demo_assessment_names(org)

    iso_key = resolve_framework_key("iso27001")
    rmit_key = resolve_framework_key("rmit")
    pdpa_key = resolve_framework_key("pdpa")
    iso_catalog = load_framework(iso_key)
    rmit_catalog = load_framework(rmit_key)
    pdpa_catalog = load_framework(pdpa_key)

    # Validate everything before touching the database.
    iso_states = gap_analyzer.parse_input_file(resolve_path("data/example_control_states.yaml"))
    _demo_fail_unknown(iso_states, iso_catalog, "data/example_control_states.yaml")
    rmit_states = gap_analyzer.parse_input_file(resolve_path("data/example_rmit_states.yaml"))
    _demo_fail_unknown(rmit_states, rmit_catalog, "data/example_rmit_states.yaml")
    pdpa_states = gap_analyzer.parse_input_file(resolve_path("data/example_pdpa_states.yaml"))
    _demo_fail_unknown(pdpa_states, pdpa_catalog, "data/example_pdpa_states.yaml")

    try:
        answers = tpsa_engine.load_answers(resolve_path("data/example_tpsa_answers.yaml"))
        tpsa_result = tpsa_engine.score(answers, tpsa_engine.load_questionnaire())
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    risk_rows = _demo_risk_rows()  # link_iso patched below once ids exist
    for row in risk_rows:
        if row["control_id"] is not None and iso_catalog.get(row["control_id"]) is None:
            raise click.ClickException(f"demo risk references unknown control '{row['control_id']}'")

    demo_obligations = _demo_obligation_rows()
    for row in demo_obligations:
        try:
            calendar_engine.validate_cadence(row["cadence"])
            calendar_engine.parse_anchor_date(row["anchor_date"])
        except ValueError as exc:
            raise click.ClickException(f"demo obligation '{row['title']}': {exc}") from exc

    demo_incidents = _demo_incident_rows()
    for row in demo_incidents:
        try:
            incidents_engine.validate_harm_assessment(row["harm_assessment"])
            for field in ("occurred_on", "became_aware_on",
                          "notified_commissioner_on", "notified_subjects_on"):
                incidents_engine.parse_date(row[field], field)
        except ValueError as exc:
            raise click.ClickException(f"demo incident '{row['title']}': {exc}") from exc

    demo_policies = _demo_policy_rows()
    for row in demo_policies:
        try:
            policies_engine.validate_status(row["status"])
            policies_engine.validate_cadence_optional(row["review_cadence"])
            for field in ("approved_on", "last_reviewed_on"):
                policies_engine.parse_optional_date(row[field], field)
        except ValueError as exc:
            raise click.ClickException(f"demo policy '{row['title']}': {exc}") from exc

    engine = init_db()  # idempotent create_all — also runs pending column migrations
    session = get_session(engine)
    try:
        for name in (iso_name, rmit_name, pdpa_name):
            if session.query(Assessment).filter(Assessment.name == name).first() is not None:
                raise click.ClickException(
                    f"assessment '{name}' already exists - demo data looks seeded; "
                    "remove it first or point at a fresh database (GRC_DB_PATH)"
                )
        if session.query(Vendor).filter(Vendor.name == DEMO_VENDOR_NAME).first() is not None:
            raise click.ClickException(
                f"vendor '{DEMO_VENDOR_NAME}' already exists - demo data looks seeded; "
                "remove it first or point at a fresh database (GRC_DB_PATH)"
            )
        for row in demo_obligations:
            if session.query(Obligation).filter(Obligation.title == row["title"]).first() is not None:
                raise click.ClickException(
                    f"obligation '{row['title']}' already exists - demo data looks seeded; "
                    "remove it first or point at a fresh database (GRC_DB_PATH)"
                )
        for row in demo_incidents:
            if session.query(Incident).filter(Incident.title == row["title"]).first() is not None:
                raise click.ClickException(
                    f"incident '{row['title']}' already exists - demo data looks seeded; "
                    "remove it first or point at a fresh database (GRC_DB_PATH)"
                )
        for row in demo_policies:
            if session.query(Policy).filter(Policy.title == row["title"]).first() is not None:
                raise click.ClickException(
                    f"policy '{row['title']}' already exists - demo data looks seeded; "
                    "remove it first or point at a fresh database (GRC_DB_PATH)"
                )

        iso = Assessment(name=iso_name, framework=iso_key, notes=DEMO_NOTE)
        rmit = Assessment(name=rmit_name, framework=rmit_key, notes=DEMO_NOTE)
        pdpa = Assessment(name=pdpa_name, framework=pdpa_key, notes=DEMO_NOTE)
        session.add_all([iso, rmit, pdpa])
        session.flush()  # assign ids before linking states and risks

        for assessment, states in ((iso, iso_states), (rmit, rmit_states), (pdpa, pdpa_states)):
            session.add_all([
                ControlState(
                    assessment_id=assessment.id,
                    control_id=control_id,
                    status=value["status"],
                    evidence=value["evidence"],
                    rationale=value["rationale"],
                )
                for control_id, value in states.items()
            ])

        entries = []
        for row in risk_rows:
            link_iso = row.pop("link_iso")
            entry = RiskEntry(**row)
            if link_iso:
                entry.assessment_id = iso.id
            entries.append(entry)
        session.add_all(entries)

        vendor = Vendor(
            name=DEMO_VENDOR_NAME,
            service="Managed cloud hosting for the customer-facing payments platform",
            criticality="high",
        )
        session.add(vendor)
        session.flush()
        session.add_all([
            TpsaResponse(
                vendor_id=vendor.id,
                question_id=question_id,
                score=answer["score"],
                notes=answer["notes"],
            )
            for question_id, answer in sorted(answers.items())
        ])
        for row in demo_obligations:
            session.add(Obligation(
                title=row["title"],
                description=row["description"],
                framework=row["framework"],
                cadence=calendar_engine.validate_cadence(row["cadence"]),
                anchor_date=calendar_engine.parse_anchor_date(row["anchor_date"]),
                owner=row["owner"],
                notes=row["notes"],
            ))
        for row in demo_incidents:
            session.add(Incident(
                title=row["title"],
                description=row["description"],
                occurred_on=incidents_engine.parse_date(row["occurred_on"], "occurred_on"),
                became_aware_on=incidents_engine.parse_date(row["became_aware_on"], "became_aware_on"),
                harm_assessment=incidents_engine.validate_harm_assessment(row["harm_assessment"]),
                data_subjects_affected=row["data_subjects_affected"],
                notified_commissioner_on=incidents_engine.parse_date(
                    row["notified_commissioner_on"], "notified_commissioner_on"
                ),
                notified_subjects_on=incidents_engine.parse_date(
                    row["notified_subjects_on"], "notified_subjects_on"
                ),
                owner=row["owner"],
                notes=row["notes"],
            ))
        for row in demo_policies:
            session.add(Policy(
                title=row["title"],
                description=row["description"],
                status=policies_engine.validate_status(row["status"]),
                owner=row["owner"],
                control_ref=row["control_ref"],
                approved_on=policies_engine.parse_optional_date(row["approved_on"], "approved_on"),
                last_reviewed_on=policies_engine.parse_optional_date(
                    row["last_reviewed_on"], "last_reviewed_on"
                ),
                review_cadence=policies_engine.validate_cadence_optional(row["review_cadence"]),
                notes=row["notes"],
            ))
        session.commit()
        ids = {"iso": iso.id, "rmit": rmit.id, "pdpa": pdpa.id, "vendor": vendor.id}
    finally:
        session.close()

    rating_label = (tpsa_result["rating"] or {}).get("label", "unrated")
    payload = {
        "note": DEMO_NOTE,
        "org_name": org,
        "iso_assessment_id": ids["iso"],
        "rmit_assessment_id": ids["rmit"],
        "pdpa_assessment_id": ids["pdpa"],
        "vendor_id": ids["vendor"],
        "iso_declarations": len(iso_states),
        "rmit_declarations": len(rmit_states),
        "pdpa_declarations": len(pdpa_states),
        "risk_entries": len(risk_rows),
        "obligations": len(demo_obligations),
        "policies": len(demo_policies),
        "incidents": len(demo_incidents),
        "vendor_responses": len(answers),
        "tpsa_overall_score": tpsa_result["overall_score"],
        "tpsa_rating": rating_label,
        "tpsa_concerns": len(tpsa_result["concerns"]),
    }

    if as_json:
        click.echo(json.dumps(payload, indent=2))
        return

    treatments: dict[str, int] = {}
    for row in risk_rows:
        key = row["treatment"] or "undecided"
        treatments[key] = treatments.get(key, 0) + 1
    treatment_text = ", ".join(f"{name} x{count}" for name, count in sorted(treatments.items()))

    console.print(f"[green]Demo workspace seeded for '{org}'.[/green] {DEMO_NOTE}")
    console.print(f"  ISO/IEC 27001 assessment #{ids['iso']}: {iso_name} ({len(iso_states)} declarations)")
    console.print(f"  BNM RMiT assessment #{ids['rmit']}: {rmit_name} ({len(rmit_states)} declarations)")
    console.print(f"  PDPA (Act 709) assessment #{ids['pdpa']}: {pdpa_name} ({len(pdpa_states)} declarations)")
    console.print(f"  Risk register: {len(risk_rows)} entries (3 linked, 1 standalone) - treatments: {treatment_text}")
    console.print(
        f"  Compliance calendar: {len(demo_obligations)} obligations - "
        "see 'grc calendar' or the Calendar tab"
    )
    console.print(
        f"  Policy hub: {len(demo_policies)} documents - see 'grc policies' or the Policy Hub tab"
    )
    console.print(
        f"  Breach incidents: {len(demo_incidents)} recorded (PDPA s12B) - "
        "see 'grc incidents' or the Incidents tab"
    )
    console.print(
        f"  TPSA vendor #{ids['vendor']}: {DEMO_VENDOR_NAME} ({len(answers)} responses) - "
        f"overall {tpsa_result['overall_score']}/5 -> {rating_label}, "
        f"{len(tpsa_result['concerns'])} concern(s)"
    )
    console.print(
        "[dim]Open the dashboard (grc-automator serve): gap analysis, risk candidates, "
        "SoA and the TPSA tab all reflect this data.[/dim]"
    )


@cli.command("map")
@click.argument("control_id")
@click.option("--top-k", default=5, show_default=True, help="Number of suggestions per framework set.")
def map_command(control_id: str, top_k: int) -> None:
    """Suggest cross-framework mappings for one control (heuristic, review required)."""
    catalogs = load_all()
    found = mapper.find_control(catalogs, control_id)
    if found is None:
        raise click.BadParameter(
            f"No control with ID '{control_id}' in any catalog", param_hint="CONTROL_ID"
        )
    key, control = found
    console.print(f"[bold]{key} {control.id}[/bold] - {control.title}")

    suggestions = mapper.suggest_mappings(control, catalogs, top_k=top_k)
    if not suggestions:
        console.print("No overlapping controls found in other frameworks.")
        return

    table = Table(title=f"Suggested mappings for {control.id} (heuristic)")
    table.add_column("Framework")
    table.add_column("ID")
    table.add_column("Title")
    table.add_column("Overlap")
    for suggestion in suggestions:
        table.add_row(
            suggestion["framework"], suggestion["id"], suggestion["title"],
            f"{suggestion['score']:.3f}",
        )
    console.print(table)


@cli.command("tpsa")
@click.option("--vendor", "-v", required=True, help="Vendor name.")
@click.option(
    "--answers", "-i", "answers_path", required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="YAML/JSON file of questionnaire responses.",
)
@click.option(
    "--questionnaire", "-q", default=None,
    type=click.Path(exists=True, dir_okay=False),
    help="Questionnaire file (default: data/default_tpsa_questions.yaml).",
)
@click.option("--out-dir", default=None, help="Report output directory (default: from settings).")
@click.option(
    "--format", "formats", multiple=True,
    type=click.Choice(["markdown", "json"]),
    help="Output format(s); default comes from config/settings.yaml.",
)
def tpsa_command(vendor: str, answers_path: str, questionnaire: str | None, out_dir: str | None, formats: tuple[str, ...]) -> None:
    """Score a vendor's third-party security assessment responses."""
    settings = load_settings()
    out = out_dir or settings["reporting"]["output_dir"]
    fmts = list(formats) or settings["reporting"]["formats"]
    try:
        result, _questionnaire, paths = tpsa_engine.assess_vendor(vendor, answers_path, questionnaire, out_dir=out, formats=fmts)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    rating = result["rating"] or {"label": "unrated", "action": ""}
    console.print(
        f"[bold]{vendor}[/bold] - overall [bold]{result['overall_score']} / 5[/bold] -> [bold]{rating['label']}[/bold]"
    )
    if rating.get("action"):
        console.print(f"Action: {rating['action']}")
    for class_name, average in result["class_averages"].items():
        console.print(f"  {class_name}: {average}")
    if result["concerns"]:
        console.print(f"[yellow]{len(result['concerns'])} concern(s) flagged (score <= {tpsa_engine.CONCERN_THRESHOLD})[/yellow]")
    for path in paths:
        console.print(f"[green]Wrote[/green] {path}")


@cli.command("ask")
@click.argument("question")
@click.option("--no-context", is_flag=True, help="Do not inject framework catalog excerpts.")
@click.option("--framework", "-f", default=None, help="Restrict retrieval to one framework.")
def ask_command(question: str, no_context: bool, framework: str | None) -> None:
    """Ask the local GRC assistant a question (requires Basalt running)."""
    client = BasaltClient.from_settings()
    if not client.is_available():
        console.print(f"[red]Basalt server is not reachable at {client.base_url}.[/red]")
        console.print("Start the local inference server, or check config/settings.yaml.")
        sys.exit(1)

    catalogs = load_all()
    if framework:
        key = _resolve_or_fail(framework)
        catalogs = {key: catalogs[key]}

    result = GrcAssistant(client).ask(question, catalogs, use_context=not no_context)
    console.print(result["answer"])
    if result["context_used"]:
        console.print(f"[dim]Grounded in catalog excerpts: {', '.join(result['sources'])}[/dim]")


@cli.command("serve")
@click.option("--host", default=None, help="Bind address (default: web.host in config/settings.yaml).")
@click.option("--port", default=None, type=int, help="Port (default: web.port in config/settings.yaml).")
@click.option("--reload", "reload_code", is_flag=True, help="Auto-reload on code changes (development only).")
def serve_command(host: str | None, port: int | None, reload_code: bool) -> None:
    """Start the web dashboard and JSON API server."""
    from .web.run import run_server

    run_server(host=host, port=port, reload=reload_code)


# ---------------------------------------------------------------------------
# probe — infrastructure evidence probes (spec: docs/specs/evidence-probes.md)
#
# Observations about declared targets only; nothing here feeds control status.
# `probe run` is the scheduling entrypoint (TrueNAS cron / Task Scheduler):
# exit 0 when every result passed, exit 1 when anything was warn/fail/error.
# ---------------------------------------------------------------------------

_STATUS_COLORS = {"pass": "green", "warn": "yellow", "fail": "red", "error": "magenta"}


def _status_cell(status: str) -> str:
    color = _STATUS_COLORS.get(status, "white")
    return f"[{color}]{status}[/{color}]"


def _probe_session():
    """Open a DB session for probe commands; creates tables on first use."""
    engine = init_db()  # idempotent create_all — safe on every invocation
    return get_session(engine)


def _config_summary(kind: str, cfg: dict) -> str:
    """One-line human-readable rendering of a target's cleaned config."""
    if kind == "https":
        summary = str(cfg.get("url", ""))
        if cfg.get("verify_tls") is False:
            summary += " (TLS trust not verified)"
        return summary
    if kind == "host_ports":
        parts = [str(cfg.get("host", ""))]
        if cfg.get("expect_open"):
            parts.append("open:" + ",".join(str(p) for p in cfg["expect_open"]))
        if cfg.get("expect_closed"):
            parts.append("closed:" + ",".join(str(p) for p in cfg["expect_closed"]))
        return " ".join(parts)
    summary = f"{cfg.get('path', '')} (max {cfg.get('max_age_hours')}h)"
    if cfg.get("glob"):
        summary += f" glob:{cfg['glob']}"
    return summary


@cli.group()
def probe() -> None:
    """Infrastructure evidence probes - observe declared targets, record timestamped snapshots."""


@probe.command("add-target")
@click.argument("name")
@click.option(
    "--kind", "-k", required=True, type=click.Choice(list(probes.KIND_PROBES)),
    help="Target kind: https | host_ports | path.",
)
@click.option("--url", default=None, help="https kind: URL to observe (http://host:port or https://host).")
@click.option(
    "--no-verify-tls", is_flag=True, default=False,
    help="https kind: skip certificate trust verification for self-signed endpoints; "
         "results record that trust was not verified.",
)
@click.option("--host", default=None, help="host_ports kind: hostname or IP whose declared ports are checked.")
@click.option(
    "--expect-open", multiple=True, type=int, metavar="PORT",
    help="host_ports kind: ports expected open (repeatable).",
)
@click.option(
    "--expect-closed", multiple=True, type=int, metavar="PORT",
    help="host_ports kind: ports expected closed (repeatable).",
)
@click.option("--path", "target_path", default=None, help="path kind: filesystem path whose newest file age is checked.")
@click.option("--max-age-hours", type=float, default=None, help="path kind: maximum acceptable file age in hours.")
@click.option(
    "--glob", "glob_pattern", default=None,
    help="path kind: optional glob selecting which files count (default: any file).",
)
def probe_add_target_command(
    name: str, kind: str, url: str | None, no_verify_tls: bool, host: str | None,
    expect_open: tuple[int, ...], expect_closed: tuple[int, ...],
    target_path: str | None, max_age_hours: float | None, glob_pattern: str | None,
) -> None:
    """Declare an observation target for the evidence probes."""
    if kind == "https":
        raw = {"url": url}
        if no_verify_tls:
            raw["verify_tls"] = False
    elif kind == "host_ports":
        raw = {"host": host, "expect_open": list(expect_open), "expect_closed": list(expect_closed)}
    else:
        raw = {"path": target_path, "max_age_hours": max_age_hours}
        if glob_pattern:
            raw["glob"] = glob_pattern

    try:
        cleaned = probes.validate_target(kind, raw)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    session = _probe_session()
    try:
        existing = session.query(ProbeTarget).filter(ProbeTarget.name == name).one_or_none()
        if existing is not None:
            raise click.ClickException(f"target '{name}' already exists (id {existing.id})")
        target = ProbeTarget(name=name, kind=kind, config=json.dumps(cleaned))
        session.add(target)
        session.commit()
        target_id = target.id
    finally:
        session.close()

    console.print(f"[green]Added[/green] target [bold]{name}[/bold] (id {target_id}, kind {kind})")


@probe.command("list-targets")
def probe_list_targets_command() -> None:
    """List declared probe targets."""
    session = _probe_session()
    try:
        rows = [
            (t.id, t.name, t.kind, t.enabled, json.loads(t.config))
            for t in session.query(ProbeTarget).order_by(ProbeTarget.name).all()
        ]
    finally:
        session.close()

    if not rows:
        console.print("No targets declared yet. Add one with: grc-automator probe add-target NAME --kind ...")
        return

    table = Table(title="Probe targets")
    table.add_column("ID", justify="right", no_wrap=True)
    table.add_column("Name", no_wrap=True)
    table.add_column("Kind", no_wrap=True)
    table.add_column("Enabled", no_wrap=True)
    table.add_column("Config")
    for target_id, name, kind, enabled, cfg in rows:
        table.add_row(
            str(target_id), name, kind, "yes" if enabled else "no", _config_summary(kind, cfg),
        )
    console.print(table)


@probe.command("remove-target")
@click.argument("name")
def probe_remove_target_command(name: str) -> None:
    """Remove a declared target (its past results are kept as history)."""
    session = _probe_session()
    try:
        target = session.query(ProbeTarget).filter(ProbeTarget.name == name).one_or_none()
        if target is None:
            raise click.ClickException(f"no target named '{name}'")
        session.delete(target)
        session.commit()
    finally:
        session.close()
    console.print(f"[green]Removed[/green] target [bold]{name}[/bold]")


@probe.command("run")
@click.option(
    "--target", "target_name", default=None,
    help="Run only this target (must exist and be enabled). Default: all enabled targets.",
)
def probe_run_command(target_name: str | None) -> None:
    """Run the probe suite now; prints a results table.

    Exit code: 0 when every result passed, 1 when anything was warn/fail/error
    — so schedulers (cron / Task Scheduler) can alert on attention-worthy runs.
    """
    session = _probe_session()
    try:
        if target_name is not None:
            target = session.query(ProbeTarget).filter(ProbeTarget.name == target_name).one_or_none()
            if target is None:
                raise click.ClickException(f"no target named '{target_name}'")
            if not target.enabled:
                raise click.ClickException(f"target '{target_name}' is disabled — enable it first or drop --target")

        enabled_count = session.query(ProbeTarget).filter(ProbeTarget.enabled.is_(True)).count()
        if enabled_count == 0:
            raise click.ClickException("no enabled targets — add one with: grc-automator probe add-target NAME --kind ...")

        run = probes.run_suite(session, triggered_by="cli", target_filter=target_name)
        results = session.query(ProbeResult).filter(ProbeResult.run_id == run.id).all()
        rows = [(r.target_id, r.probe_key, r.status, r.detail, r.observed_at) for r in results]
        names = {t.id: t.name for t in session.query(ProbeTarget).all()}
        summary = json.loads(run.summary)
        run_id = run.id
    finally:
        session.close()

    table = Table(title=f"Probe run #{run_id}")
    table.add_column("Target", no_wrap=True)
    table.add_column("Probe", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Detail")
    table.add_column("Observed (UTC)", no_wrap=True)
    for target_id, probe_key, status, detail, observed_at in rows:
        table.add_row(
            names.get(target_id, str(target_id)), probe_key, _status_cell(status),
            detail, observed_at.strftime("%Y-%m-%d %H:%M"),
        )
    console.print(table)
    console.print(
        f"Summary: pass {summary.get('pass', 0)} | warn {summary.get('warn', 0)} | "
        f"fail {summary.get('fail', 0)} | error {summary.get('error', 0)}"
    )

    attention = summary.get("warn", 0) + summary.get("fail", 0) + summary.get("error", 0)
    if attention:
        console.print(f"[yellow]{attention} result(s) need attention.[/yellow]")
        sys.exit(1)


@probe.command("history")
@click.option("--limit", default=20, show_default=True, type=int, help="Number of recent runs to show.")
def probe_history_command(limit: int) -> None:
    """Show recent probe runs with per-run summary counts."""
    session = _probe_session()
    try:
        runs = (
            session.query(ProbeRun)
            .order_by(ProbeRun.started_at.desc(), ProbeRun.id.desc())
            .limit(limit)
            .all()
        )
        rows = [(r.id, r.started_at, r.triggered_by, json.loads(r.summary), len(r.results)) for r in runs]
    finally:
        session.close()

    if not rows:
        console.print("No probe runs recorded yet. Start with: grc-automator probe run")
        return

    table = Table(title=f"Recent probe runs (last {limit})")
    table.add_column("Run", justify="right", no_wrap=True)
    table.add_column("Started (UTC)", no_wrap=True)
    table.add_column("Triggered", no_wrap=True)
    table.add_column("pass", justify="right")
    table.add_column("warn", justify="right")
    table.add_column("fail", justify="right")
    table.add_column("error", justify="right")
    table.add_column("Results", justify="right")
    for run_id, started_at, triggered_by, summary, result_count in rows:
        table.add_row(
            str(run_id), started_at.strftime("%Y-%m-%d %H:%M"), triggered_by,
            str(summary.get("pass", 0)), str(summary.get("warn", 0)),
            str(summary.get("fail", 0)), str(summary.get("error", 0)), str(result_count),
        )
    console.print(table)


# ---------------------------------------------------------------------------
# soa — Statement of Applicability (spec: docs/specs/soa-generator.md)
#
# ISO/IEC 27001 clause 6.1.3(d) artifact. Non-ISO frameworks are rejected with
# exit code 2 (an SoA for another standard would misrepresent the artifact).
# ---------------------------------------------------------------------------


@cli.command("soa")
@click.argument("assessment_id", type=int, metavar="ASSESSMENT_ID")
@click.option(
    "--format", "fmt", default=None, type=click.Choice(["csv", "pdf", "docx"]),
    help="Render CSV/PDF/DOCX instead of printing the JSON document.",
)
@click.option(
    "--out", "out_path", default=None, type=click.Path(dir_okay=False),
    help="Output file (default with --format: soa_<slug>_<date>.<ext> in cwd).",
)
@click.option("--summary", is_flag=True, help="Print only the summary counts (no document render).")
def soa_command(assessment_id: int, fmt: str | None, out_path: str | None, summary: bool) -> None:
    """Generate a Statement of Applicability for an ISO/IEC 27001 assessment."""
    engine = init_db()  # idempotent create_all — also runs the rationale migration
    session = get_session(engine)
    try:
        assessment = session.get(Assessment, assessment_id)
        if assessment is None:
            raise click.ClickException(f"assessment {assessment_id} not found")
        catalog = load_framework(assessment.framework)
        states = {
            row.control_id: {"status": row.status, "evidence": row.evidence, "rationale": row.rationale}
            for row in session.query(ControlState).filter(ControlState.assessment_id == assessment_id)
        }
        try:
            doc = soa.soa_document(assessment, catalog, states)
        except ValueError as exc:
            err = click.ClickException(str(exc))
            err.exit_code = 2  # spec §5.1/§8: non-ISO framework is a usage error
            raise err from exc
    finally:
        session.close()

    if summary:
        table = Table(title=f"SoA summary — {assessment.name} (assessment {assessment.id})")
        for column in ("Metric", "Count"):
            table.add_column(column)
        s = doc["summary"]
        table.add_row("Total controls", str(s["total_controls"]))
        table.add_row("Applied", str(s["applied"]))
        table.add_row("Excluded", str(s["excluded"]))
        table.add_row("Pending decision", str(s["pending_decision"]))
        table.add_row("Justification missing", str(s["justification_missing"]))
        for status, count in sorted(s["by_status"].items()):
            table.add_row(f"  {status}", str(count))
        console.print(table)
        return

    if fmt is None:
        # Default: JSON document on stdout (pipe-friendly for scripting).
        console.print_json(json.dumps(doc))
        return

    renderer = {"csv": soa_report.render_csv, "pdf": soa_report.render_pdf, "docx": soa_report.render_docx}[fmt]
    if fmt == "csv":
        data = renderer(doc)  # strictly tabular (QA FIX-6): no footer in CSV
    else:
        # QA FIX-5: PDF/DOCX carry the framework attribution footer.
        data = renderer(doc, provenance=compliance_report.provenance_from_catalog(catalog))
    if out_path is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        out_path = f"soa_{_slug(assessment.name)}_{stamp}.{fmt}"
    path = Path(out_path)
    if fmt == "csv":
        path.write_text(data, encoding="utf-8", newline="")
    else:
        path.write_bytes(data)
    console.print(f"[green]Wrote[/green] {path}")


# ---------------------------------------------------------------------------
# risk-export — risk-register export document (spec: docs/specs/risk-export.md)
#
# Companion to the SoA command. The register is framework-agnostic, so there
# is no framework gate here; undecided treatments and unscored residual risks
# are surfaced in every format, never hidden or invented.
# ---------------------------------------------------------------------------

@cli.command("risk-export")
@click.option("--assessment", "assessment_id", type=int, default=None, help="Only risks linked to this assessment.")
@click.option(
    "--format", "fmt", default=None, type=click.Choice(["csv", "pdf", "docx"]),
    help="Render CSV/PDF/DOCX instead of printing the JSON document.",
)
@click.option(
    "--out", "out_path", default=None, type=click.Path(dir_okay=False),
    help="Output file (default with --format: risk_register[_<slug>]_<date>.<ext> in cwd).",
)
@click.option("--summary", is_flag=True, help="Print only the summary counts (no document render).")
def risk_export_command(assessment_id: int | None, fmt: str | None, out_path: str | None, summary: bool) -> None:
    """Export the risk register — whole register, or one assessment's linked risks."""
    engine = init_db()  # idempotent create_all — also runs pending column migrations
    session = get_session(engine)
    try:
        assessment_name = None
        provenance = None
        if assessment_id is not None:
            assessment = session.get(Assessment, assessment_id)
            if assessment is None:
                raise click.ClickException(f"assessment {assessment_id} not found")
            assessment_name = assessment.name
            try:
                # QA FIX-5: attribute exports to the framework when one is in scope.
                provenance = compliance_report.provenance_from_catalog(
                    load_framework(assessment.framework)
                )
            except KeyError:
                provenance = None  # legacy free-text framework key: skip stamping
        query = session.query(RiskEntry).order_by(RiskEntry.created_at.desc())
        if assessment_id is not None:
            query = query.filter(RiskEntry.assessment_id == assessment_id)
        entries = query.all()

        matrix = risk_scorer.RiskMatrix()
        rows = []
        for entry in entries:
            inherent = matrix.assess(entry.inherent_likelihood, entry.inherent_impact)
            residual = None
            if entry.residual_likelihood is not None and entry.residual_impact is not None:
                residual = matrix.assess(entry.residual_likelihood, entry.residual_impact)
            rows.append(
                {
                    "id": entry.id,
                    "title": entry.title,
                    "description": entry.description,
                    "owner": entry.owner,
                    "status": entry.status or "open",
                    "inherent_likelihood": entry.inherent_likelihood,
                    "inherent_impact": entry.inherent_impact,
                    "residual_likelihood": entry.residual_likelihood,
                    "residual_impact": entry.residual_impact,
                    "inherent": inherent,
                    "residual": residual,
                    "assessment_id": entry.assessment_id,
                    "control_id": entry.control_id,
                    "treatment": entry.treatment,
                    "treatment_rationale": entry.treatment_rationale,
                    "created_at": entry.created_at.isoformat(timespec="seconds"),
                }
            )
        doc = risk_export.register_document(rows, scope_assessment_id=assessment_id)
    finally:
        session.close()

    if summary:
        scope_label = "whole register" if assessment_id is None else f"linked to assessment {assessment_id}"
        table = Table(title=f"Risk export — {scope_label}")
        for column in ("Metric", "Count"):
            table.add_column(column)
        s = doc["summary"]
        table.add_row("Total risks", str(s["total"]))
        for band, count in s["by_inherent_band"].items():
            table.add_row(f"  inherent {band}", str(count))
        for option, count in s["by_treatment"].items():
            table.add_row(f"  treatment {option}", str(count))
        table.add_row("Linked to assessments", str(s["linked_to_assessment"]))
        table.add_row("Residual unscored", str(s["residual_unscored"]))
        console.print(table)
        return

    if fmt is None:
        # Default: JSON document on stdout (pipe-friendly for scripting).
        console.print_json(json.dumps(doc))
        return

    renderer = {"csv": risk_report.render_csv, "pdf": risk_report.render_pdf, "docx": risk_report.render_docx}[fmt]
    if fmt == "csv":
        data = renderer(doc)  # strictly tabular (QA FIX-6): no footer in CSV
    else:
        # QA FIX-5: PDF/DOCX carry the framework attribution footer when an
        # assessment is in scope; whole-register exports have no framework.
        data = renderer(doc, provenance=provenance)
    if out_path is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        stem = f"risk_register_{_slug(assessment_name)}" if assessment_name else "risk_register"
        out_path = f"{stem}_{stamp}.{fmt}"
    path = Path(out_path)
    if fmt == "csv":
        path.write_text(data, encoding="utf-8", newline="")
    else:
        path.write_bytes(data)
    console.print(f"[green]Wrote[/green] {path}")


# ---------------------------------------------------------------------------
# action-export — corrective-action export document (spec: docs/specs/corrective-actions.md)
#
# Companion to risk-export. Overdue flags are computed at read time from recorded
# due dates and statuses - never stored, never invented; actions without a due
# date are surfaced in the summary, never hidden.
# ---------------------------------------------------------------------------

@cli.command("action-export")
@click.option("--assessment", "assessment_id", type=int, default=None, help="Only actions whose parent risk is linked to this assessment.")
@click.option(
    "--format", "fmt", default=None, type=click.Choice(["csv", "pdf", "docx"]),
    help="Render CSV/PDF/DOCX instead of printing the JSON document.",
)
@click.option(
    "--out", "out_path", default=None, type=click.Path(dir_okay=False),
    help="Output file (default with --format: corrective_actions[_<slug>]_<date>.<ext> in cwd).",
)
@click.option("--summary", is_flag=True, help="Print only the summary counts (no document render).")
def action_export_command(assessment_id: int | None, fmt: str | None, out_path: str | None, summary: bool) -> None:
    """Export corrective actions — whole set, or one assessment's linked actions."""
    engine = init_db()  # idempotent create_all — also runs pending column migrations
    session = get_session(engine)
    try:
        assessment_name = None
        provenance = None
        if assessment_id is not None:
            assessment = session.get(Assessment, assessment_id)
            if assessment is None:
                raise click.ClickException(f"assessment {assessment_id} not found")
            assessment_name = assessment.name
            try:
                # QA FIX-5: attribute exports to the framework when one is in scope.
                provenance = compliance_report.provenance_from_catalog(
                    load_framework(assessment.framework)
                )
            except KeyError:
                provenance = None  # legacy free-text framework key: skip stamping
        query = (
            session.query(CorrectiveAction, RiskEntry)
            .join(RiskEntry, CorrectiveAction.risk_id == RiskEntry.id)
            .order_by(CorrectiveAction.created_at.asc())
        )
        if assessment_id is not None:
            query = query.filter(RiskEntry.assessment_id == assessment_id)
        rows_db = query.all()

        today = datetime.now(timezone.utc).date()
        rows = []
        for action, risk in rows_db:
            rows.append(
                {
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
            )
        doc = corrective_actions.action_document(rows, scope_assessment_id=assessment_id)
    finally:
        session.close()

    if summary:
        scope_label = "all actions" if assessment_id is None else f"linked to assessment {assessment_id}"
        table = Table(title=f"Action export — {scope_label}")
        for column in ("Metric", "Count"):
            table.add_column(column)
        s = doc["summary"]
        table.add_row("Total actions", str(s["total"]))
        for option, count in s["by_status"].items():
            table.add_row(f"  status {option}", str(count))
        table.add_row("Overdue (active + past due)", str(s["overdue"]))
        table.add_row("Without due date", str(s["without_due_date"]))
        console.print(table)
        return

    if fmt is None:
        # Default: JSON document on stdout (pipe-friendly for scripting).
        console.print_json(json.dumps(doc))
        return

    renderer = {"csv": action_report.render_csv, "pdf": action_report.render_pdf, "docx": action_report.render_docx}[fmt]
    if fmt == "csv":
        data = renderer(doc)  # strictly tabular (QA FIX-6): no footer in CSV
    else:
        # QA FIX-5: PDF/DOCX carry the framework attribution footer when an
        # assessment is in scope; whole-register exports have no framework.
        data = renderer(doc, provenance=provenance)
    if out_path is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        stem = f"corrective_actions_{_slug(assessment_name)}" if assessment_name else "corrective_actions"
        out_path = f"{stem}_{stamp}.{fmt}"
    path = Path(out_path)
    if fmt == "csv":
        path.write_text(data, encoding="utf-8", newline="")
    else:
        path.write_bytes(data)
    console.print(f"[green]Wrote[/green] {path}")


# ---------------------------------------------------------------------------
# export — evidence pack ZIP (spec: docs/specs/evidence-pack.md)
#
# Full snapshot of the whole workspace in one portable ZIP: declarations + gap
# analyses, risk register, corrective actions, TPSA vendors, probe observations
# and the audit log. Pure assembly lives in engines/evidence_pack.py; this verb
# only queries the DB, projects rows into plain dicts and calls the existing
# pure engines so vocabulary matches every other export. No new dependencies
# (stdlib zipfile). ServiceNow sync data is deliberately excluded (spec §7).
# ---------------------------------------------------------------------------


def _iso(dt) -> str | None:
    """Naive-UTC datetime → ISO-8601 seconds string; None stays None."""
    return dt.isoformat(timespec="seconds") if dt is not None else None


def _parse_json_field(text: str):
    """Parse a stored JSON text field; keep the raw string verbatim on failure.

    Probe values/summaries/target configs are stored as JSON text. A parse
    failure must never lose data (spec §4.4) — the raw string is kept as-is.
    """
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return text


@cli.command("export")
@click.option(
    "--out", "out_path", default=None, type=click.Path(dir_okay=False),
    help="Output .zip path (default: evidence_pack_<YYYYMMDD>.zip in cwd, UTC date).",
)
@click.option("--summary", is_flag=True, help="Print only the manifest counts table (write nothing).")
def export_command(out_path: str | None, summary: bool) -> None:
    """Build an evidence pack ZIP — a full snapshot of the GRC workspace."""
    engine = init_db()  # idempotent create_all — also runs pending column migrations
    session = get_session(engine)
    try:
        # Assessments + declarations + per-assessment gap analysis.
        assessments_section = []
        for assessment in session.query(Assessment).order_by(Assessment.id).all():
            states = {
                row.control_id: {"status": row.status, "evidence": row.evidence}
                for row in session.query(ControlState)
                .filter(ControlState.assessment_id == assessment.id)
                .order_by(ControlState.control_id)
                .all()
            }
            try:
                catalog = load_framework(assessment.framework)
                gap_markdown = gap_analyzer.render_markdown(
                    gap_analyzer.analyze(catalog, states)
                )
            except (KeyError, ValueError) as exc:
                raise click.ClickException(f"assessment {assessment.id}: {exc}") from exc
            declarations = [
                {
                    "control_id": row.control_id,
                    "status": row.status,
                    "evidence": row.evidence,
                    "rationale": row.rationale,
                    "updated_at": _iso(row.updated_at),
                }
                for row in session.query(ControlState)
                .filter(ControlState.assessment_id == assessment.id)
                .order_by(ControlState.control_id)
                .all()
            ]
            assessments_section.append(
                {
                    "id": assessment.id,
                    "name": assessment.name,
                    "framework": assessment.framework,
                    "notes": assessment.notes,
                    "created_at": _iso(assessment.created_at),
                    "updated_at": _iso(assessment.updated_at),
                    "declarations": declarations,
                    "gap_markdown": gap_markdown,
                }
            )

        # Risk register — same projection as `risk-export` (whole register).
        matrix = risk_scorer.RiskMatrix()
        risk_rows = []
        for entry in session.query(RiskEntry).order_by(RiskEntry.created_at.desc()).all():
            inherent = matrix.assess(entry.inherent_likelihood, entry.inherent_impact)
            residual = None
            if entry.residual_likelihood is not None and entry.residual_impact is not None:
                residual = matrix.assess(entry.residual_likelihood, entry.residual_impact)
            risk_rows.append(
                {
                    "id": entry.id,
                    "title": entry.title,
                    "description": entry.description,
                    "owner": entry.owner,
                    "status": entry.status or "open",
                    "inherent_likelihood": entry.inherent_likelihood,
                    "inherent_impact": entry.inherent_impact,
                    "residual_likelihood": entry.residual_likelihood,
                    "residual_impact": entry.residual_impact,
                    "inherent": inherent,
                    "residual": residual,
                    "assessment_id": entry.assessment_id,
                    "control_id": entry.control_id,
                    "treatment": entry.treatment,  # None = undecided (spec §6.2)
                    "treatment_rationale": entry.treatment_rationale,
                    "created_at": _iso(entry.created_at),
                }
            )

        # Corrective actions — same projection as `action-export`, incl. overdue flag.
        today = datetime.now(timezone.utc).date()
        action_rows = []
        for action, risk in session.query(CorrectiveAction, RiskEntry).join(
            RiskEntry, CorrectiveAction.risk_id == RiskEntry.id
        ).order_by(CorrectiveAction.id).all():
            action_rows.append(
                {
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
                    "created_at": _iso(action.created_at),
                }
            )

        # TPSA vendors — raw answers verbatim; score only for complete answer sets.
        questionnaire = tpsa_engine.load_questionnaire()
        question_ids = {q["id"] for q in questionnaire["questions"]}
        vendors_section = []
        for vendor in session.query(Vendor).order_by(Vendor.id).all():
            responses = {
                r.question_id: {"score": r.score, "notes": r.notes} for r in vendor.responses
            }
            answers = [
                {"question_id": r.question_id, "score": r.score, "notes": r.notes}
                for r in sorted(vendor.responses, key=lambda r: r.id)
            ]
            score_result = None
            score_note = None
            missing = question_ids - set(responses)
            unknown = set(responses) - question_ids
            if missing or unknown:
                # Incomplete/unknown answers: never partial-score, never invent
                # a rating — state the factual arithmetic instead (spec §4.3).
                score_note = (
                    f"{len(responses)} of {len(question_ids)} questions answered — "
                    "scoring requires a complete answer set"
                )
            else:
                try:
                    score_result = tpsa_engine.score(responses, questionnaire)
                except ValueError as exc:
                    # Complete set but stored values fail validation (e.g. a
                    # hand-edited out-of-range score): surface it, don't invent.
                    score_note = f"stored answers failed scoring validation: {exc}"
            vendors_section.append(
                {
                    "id": vendor.id,
                    "name": vendor.name,
                    "service": vendor.service,
                    "criticality": vendor.criticality,
                    "created_at": _iso(vendor.created_at),
                    "answers": answers,
                    "score_result": score_result,
                    "score_note": score_note,
                }
            )

        # Probe targets/runs/results — observations only (spec §6.3).
        targets_section = [
            {
                "id": t.id,
                "name": t.name,
                "kind": t.kind,
                "config": _parse_json_field(t.config),
                "enabled": t.enabled,
                "created_at": _iso(t.created_at),
                "updated_at": _iso(t.updated_at),
            }
            for t in session.query(ProbeTarget).order_by(ProbeTarget.id).all()
        ]
        runs_section = []
        for run in session.query(ProbeRun).order_by(ProbeRun.id).all():
            runs_section.append(
                {
                    "id": run.id,
                    "started_at": _iso(run.started_at),
                    "finished_at": _iso(run.finished_at),
                    "triggered_by": run.triggered_by,
                    "summary": _parse_json_field(run.summary),
                    "results": [
                        {
                            "probe_key": r.probe_key,
                            "target_id": r.target_id,
                            "status": r.status,
                            "detail": r.detail,
                            "observed_at": _iso(r.observed_at),
                            "value": _parse_json_field(r.value),
                        }
                        for r in sorted(run.results, key=lambda r: r.id)
                    ],
                }
            )

        # Audit log — all entries, id ascending (chronological; spec §4.5).
        audit_section = [
            {
                "id": e.id,
                "created_at": _iso(e.created_at),
                "action": e.action,
                "entity_type": e.entity_type,
                "entity_id": e.entity_id,
                "detail": e.detail,
            }
            for e in session.query(AuditLog).order_by(AuditLog.id).all()
        ]
    finally:
        session.close()

    generated_at = (
        datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    )
    sections = {
        "generated_at": generated_at,
        "assessments": assessments_section,
        "risks_document": risk_export.register_document(risk_rows),
        "actions_document": corrective_actions.action_document(action_rows),
        "vendors": vendors_section,
        "probe_targets": targets_section,
        "probe_runs": runs_section,
        "audit_entries": audit_section,
    }
    files = evidence_pack.build_files(sections, __version__)

    if summary:
        # Read the counts back from the assembled manifest so --summary shows
        # exactly what a written pack would claim (spec §2).
        counts = json.loads(files["manifest.json"])["counts"]
        table = Table(title="Evidence pack — manifest counts (nothing written)")
        for column in ("Section", "Count"):
            table.add_column(column)
        for key, count in counts.items():
            table.add_row(key, str(count))
        console.print(table)
        return

    if out_path is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        out_path = f"evidence_pack_{stamp}.zip"
    path = Path(out_path)
    try:
        evidence_pack.write_pack(files, path)
    except OSError as exc:
        raise click.ClickException(f"cannot write {path}: {exc}") from exc
    console.print(f"[green]Wrote[/green] {path}")


# ---------------------------------------------------------------------------
# sync-servicenow — ServiceNow Table API sync (spec: docs/specs/servicenow-sync.md)
#
# Demo integration: runs against the built-in mock or a real instance per config.
# Conflicts are logged, never auto-resolved; resolution only via explicit
# --on-conflict. Exit 0 even with conflicts (they are handled, not failures);
# exit 1 on hard failure (not configured / unreachable) with setup guidance.
# ---------------------------------------------------------------------------

_SYNC_EVENT_STYLES = {
    "created": "green",
    "updated": "cyan",
    "imported": "magenta",
    "skipped": "dim",
    "conflict": "bold red",
    "resolved_local": "yellow",
    "resolved_remote": "yellow",
    "error": "bold red",
}


@cli.command("sync-servicenow")
@click.option(
    "--direction", default="both", type=click.Choice(["push", "pull", "both"]), show_default=True,
    help="Sync direction: push local->remote, pull remote->local, or both (push then pull).",
)
@click.option(
    "--on-conflict", default=None, type=click.Choice(["keep-local", "keep-remote"]),
    help="Resolve diverged records explicitly. Default: log the conflict and change nothing.",
)
@click.option("--dry-run", is_flag=True, help="Compute the full plan without writing anything (no DB rows, no remote writes).")
@click.option("--json", "as_json", is_flag=True, help="Print the run summary + events as JSON (scriptable demo).")
def sync_servicenow_command(direction: str, on_conflict: str | None, dry_run: bool, as_json: bool) -> None:
    """Sync risks and corrective actions with ServiceNow (demo Table API integration)."""
    settings = load_settings()
    try:
        client = require_client(settings)
    except ServiceNowNotConfigured as exc:
        raise click.ClickException(str(exc)) from exc  # exit 1 with setup guidance

    section = settings.get("servicenow") or {}
    tables_cfg = section.get("tables") or {}
    tables = {
        "risk": tables_cfg.get("risk") or "sn_risk_risk",
        "action": tables_cfg.get("action") or "task",
    }

    engine = init_db()  # idempotent create_all — also creates the sync tables
    session = get_session(engine)
    try:
        result = run_sync(client, session, tables, direction=direction,
                          on_conflict=on_conflict, dry_run=dry_run)
    finally:
        session.close()

    if as_json:
        console.print_json(json.dumps(result))
    else:
        mode = " [dim](dry run — nothing written)[/dim]" if result["dry_run"] else ""
        counts = {k: v for k, v in result["summary"].items() if k != "error"}
        summary_line = "  ".join(f"{k}={v}" for k, v in counts.items())
        console.print(f"[bold]ServiceNow sync — direction {result['direction']}[/bold]{mode}")
        console.print(f"[dim]{summary_line}[/dim]")
        if result["status"] == "error":
            console.print(f"[bold red]Run failed:[/bold red] {result['summary'].get('error', '')}")
        events = result["events"]
        if events:
            table = Table(title=f"Events ({len(events)})")
            table.add_column("Entity", no_wrap=True)
            table.add_column("Action", no_wrap=True)
            table.add_column("Record", no_wrap=True)
            table.add_column("Detail")
            for event in events:
                record = f"#{event['local_id']}" if event["local_id"] is not None else "-"
                if event["sys_id"]:
                    record = f"{record} -> {event['sys_id'][:12]}" if event["local_id"] is not None else event["sys_id"][:12]
                style = _SYNC_EVENT_STYLES.get(event["action"], "")
                table.add_row(
                    event["entity_type"],
                    f"[{style}]{event['action']}[/]" if style else event["action"],
                    record,
                    event["detail"],
                )
            console.print(table)
        elif result["status"] == "ok":
            console.print("[dim]No events — everything already in sync.[/dim]")
        if counts.get("conflicts"):
            console.print(
                "[bold red]Conflicts logged — nothing auto-resolved.[/bold red] "
                "Re-run with --on-conflict keep-local|keep-remote to resolve explicitly."
            )

    if result["status"] == "error":
        raise click.ClickException(f"sync failed: {result['summary'].get('error', 'unknown error')}")


if __name__ == "__main__":
    cli()