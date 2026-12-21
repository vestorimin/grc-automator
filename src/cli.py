"""Command-line interface for GRC Automator."""

import sys

import click
from rich.console import Console
from rich.table import Table

from . import __version__
from .ai.client import BasaltClient
from .ai.grc_assistant import GrcAssistant
from .engines import gap_analyzer, mapper
from .engines import risk_scorer
from .engines import tpsa as tpsa_engine
from .models.db import init_db
from .utils.config import load_settings
from .utils.framework_loader import load_all, load_framework, resolve_framework_key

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
        direction = "improved" if comparison["improved"] else ("unchanged" if comparison["band_move"] == 0 else "worsened")
        console.print(
            f"Control effect: {inherent['band']} -> {residual['band']} "
            f"({direction}, score delta {comparison['score_delta']:+d})"
        )
    else:
        console.print(table)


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
        console.print(f"[yellow]{len(result['concerns'])} concern(s) flagged (score <= 2)[/yellow]")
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


if __name__ == "__main__":
    cli()