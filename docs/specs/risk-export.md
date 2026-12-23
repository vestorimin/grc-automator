# Risk-register export — v0.8.0 specification

Status: approved design, implemented in this release.
Spec author: project owner + AI assistant. Clause references are paraphrased;
no verbatim standard text is reproduced (licensing stance, same as the SoA and
risk-register specs).

## 1. Goal and positioning

v0.7.0 made the register a first-class artifact: linked risks, treatment
decisions, gap-derived candidates. What it cannot yet do is hand the register
to an auditor or a risk owner **as a document**. The v0.7.0 spec explicitly
deferred "treatment plan export (PDF/DOCX)" to backlog; this release delivers
it.

v0.8.0 adds a risk-register export in three formats — CSV, PDF, DOCX — plus a
JSON document endpoint, available from the API, the CLI, and the dashboard:

- The **whole register** by default (the artifact an ISMS owner maintains is
  organisation-wide), with an optional **assessment filter** exporting only the
  risks linked to one assessment (the audit-trail slice: "these are the risks
  that came out of this assessment").
- Every non-CSV format carries the working-draft disclaimer and an explicit
  summary block; undecided treatments and unscored residual risks are surfaced,
  never hidden or smoothed over.

Positioning: companion to the SoA generator (v0.6.0). The SoA answers "which
controls apply and why"; this export answers "what risks remain, what did we
decide, and where did they come from" — as a document that can be reviewed,
signed off, or filed.

## 2. Scope

### In v0.8.0

1. Engine: `src/engines/risk_export.py` — register-document builder (row
   projection + summary reuse). Renderer: `src/engines/risk_report.py` —
   CSV/PDF/DOCX, mirroring `soa_report.py` conventions.
2. API: `GET /api/risk-export` (JSON) and `/api/risk-export.csv|.pdf|.docx`,
   each with optional `?assessment_id=` filter.
3. CLI: `risk-export [--assessment ID] [--format csv|pdf|docx] [--out PATH]
   [--summary]`.
4. Frontend: export row in the register panel — assessment filter select and
   CSV/PDF/DOCX download links, working-draft hint.
5. Tests: `tests/test_risk_export.py` (engine, renderers, API, CLI).

### Explicitly out of v0.8.0 (backlog)

- Exporting gap-derived **candidates** as a document section. Candidates are
  preview-only and never persisted; folding them into the register export would
  blur the persisted/derived line. The candidates panel stays on screen.
- Per-band risk-appetite flags in the document (needs the appetite-threshold
  backlog item first).
- Signature/approval workflow fields on the document.

## 3. Honesty constraints (binding for every format)

Carried from the v0.7.0 spec and extended for documents:

1. **Working draft, always labelled.** PDF/DOCX carry a disclaimer stating the
   document was generated automatically from the stored register and requires
   review and approval by the ISMS owner before use as an audit artifact. CSV
   is strictly tabular (no preamble block — same rule as the SoA CSV); its
   provenance lives in the filename and the dashboard hint.
2. **Undecided treatments are surfaced, never hidden.** The summary counts them;
   PDF/DOCX rows say "undecided"; the CSV treatment column carries the literal
   value `undecided` (see §5.1 for why this is a state label, not a placeholder).
3. **Unscored residual risks say so.** PDF/DOCX render "(not scored)"; CSV keeps
   empty cells — no invented scores anywhere. Residual scores remain human
   judgement; the export only projects what was recorded.
4. **Audit content is never truncated.** Descriptions and treatment rationales
   render in full-width wrapped cells (PDF sub-row, DOCX cell); measured `_fit`
   clipping applies only to compact columns, so anything that fits is never cut.
5. **Missing text gets explicit markers in human formats, empty cells in CSV.**
   A placeholder like "N/A" in CSV could be mistaken for recorded data; a
   parenthesised marker in PDF/DOCX cannot (it is visibly not register content).
6. **The export never mutates anything.** Read-only projection of stored rows;
   no candidate auto-add, no score derivation, no treatment inference.

## 4. Engine (`src/engines/risk_export.py`)

Pure functions, no DB access — same contract style as `risk_register.py`.

### 4.1 Document builder

```python
DISCLAIMER = (
    "Generated working draft: this document was produced automatically from the "
    "stored risk register. It requires review and approval by the ISMS owner "
    "before use as an audit artifact. Undecided treatments and unscored residual "
    "risks are surfaced as recorded; scoring and treatment decisions remain human acts."
)

def register_document(entries: list[dict], scope_assessment_id: int | None = None) -> dict:
```

Input: `_risk_payload`-shaped dicts (the API shape, keys `inherent`, `residual`,
`treatment`, ...). Filtering by assessment happens in the caller (API/CLI) before
this call; `scope_assessment_id` only records provenance in the document.

Output:

```python
{
    "generated_at": "<iso8601 Z>",            # same stamp format as soa_document
    "scope": {"assessment_id": N} | None,     # filter provenance; None = whole register
    "summary": risk_register.summarize(entries),   # reused unchanged — one vocabulary
    "rows": [ ... ],                          # projection, see below
    "disclaimer": DISCLAIMER,
}
```

### 4.2 Row projection

One row per entry; a pure projection — no new judgements, no defaults invented:

```python
{
    "id": int,
    "title": str,
    "description": str | None,
    "owner": str | None,
    "status": str,
    "inherent_likelihood": int,
    "inherent_impact": int,
    "inherent_band": str,                    # payload["inherent"]["band"]
    "residual_likelihood": int | None,       # None when unscored
    "residual_impact": int | None,
    "residual_band": str | None,             # None when unscored
    "treatment": str | None,                 # None = undecided (renderer labels it)
    "treatment_rationale": str | None,
    "assessment_id": int | None,
    "control_id": str | None,
    "created_at": str,                       # ISO string from the payload
}
```

## 5. Renderer (`src/engines/risk_report.py`)

Mirrors `soa_report.py`: shared `_latin1` / `_now_stamp` from
`compliance_report`, 14mm PDF margins (182mm usable), measured `_fit` clipping,
DOCX "Table Grid" + Pt(9) runs.

### 5.1 CSV — strictly tabular

Columns (order fixed; header row first, no preamble):

```
id,title,description,owner,status,
inherent_likelihood,inherent_impact,inherent_band,
residual_likelihood,residual_impact,residual_band,
treatment,treatment_rationale,
assessment_id,control_id,created_at
```

Cell rules:

- `None` → empty cell: description, owner, residual likelihood/impact/band,
  treatment_rationale, assessment_id, control_id.
- `treatment is None` → literal `undecided`. This is **not** a placeholder: it
  is the recorded state of the decision (the same vocabulary `summarize()` and
  the UI badge use), and hiding it behind an empty cell would violate constraint
  2. The contrast with empty justification cells in the SoA CSV is deliberate:
  there, blank means "no text recorded"; here, undecided *is* the record.

### 5.2 PDF

- Header block: title "Risk Register", scope line (whole register, or
  `Linked to assessment #N`), generated stamp, summary line, disclaimer in
  italic — same layout as the SoA header.
- Summary line format:
  `Risks: N total | inherent: L Low / M Medium / H High / C Critical | treatments: mitigate n, transfer n, avoid n, accept n, undecided n | linked to assessments: n | residual unscored: n`
- Table columns and widths (sum 180mm ≤ 182mm usable):

  | Column | Width | Content |
  |---|---|---|
  | ID | 10mm | row id |
  | Title | 58mm | measured `_fit` clip |
  | Inherent | 30mm | `4x3 High` (likelihood×impact + band) |
  | Residual | 30mm | same format, or `(not scored)` |
  | Treatment | 22mm | value or `undecided` |
  | Owner | 30mm | or empty |

- Per-row full-width sub-cell (never clipped): description and treatment
  rationale with honest markers:
  - description missing → `(no description recorded)`
  - treatment undecided → `(treatment undecided — no rationale recorded)`
  - decided but no rationale → `(no rationale recorded)`
- Pagination mirrors the SoA pattern: explicit `will_page_break` check before
  each data row, header repeated on continuation pages; the sub-row multi_cell
  auto-breaks for long text.

### 5.3 DOCX

- Heading "Risk Register"; paragraphs: scope line, generated stamp, summary
  paragraph, disclaimer — same order as PDF.
- One "Table Grid" table, Pt(9) runs, bold header row; columns:
  `ID | Title | Inherent | Residual | Treatment | Owner | Description | Treatment rationale`.
  DOCX cells wrap natively, so no width budget applies; missing values use the
  same honest markers as the PDF sub-row.

## 6. API (`src/web/app.py`)

Four endpoints, all accepting optional query param `assessment_id: int | None`:

- `GET /api/risk-export` → JSON document.
- `GET /api/risk-export.csv` / `.pdf` / `.docx` → file responses with
  `Content-Disposition` attachment; filename `risk_register.csv` or
  `risk_register_assessment{N}.csv` when filtered (mirrors the SoA naming style,
  no date stamp in HTTP filenames).

Behaviour:

- Filter semantics: export only rows whose `assessment_id` equals the param.
  An assessment with no linked risks yields an empty (but valid) document —
  the summary shows `total: 0`; that is honest, not an error.
- Unknown `assessment_id` → **404** "Assessment {id} not found" (consistent
  with every other assessment endpoint; silently exporting an empty register
  for a typo'd id would misrepresent the record).
- No framework gate: the register is framework-agnostic by design (v0.7.0 §5),
  so exports work for any assessment's linked risks.

## 7. CLI (`src/cli.py`)

```
grc-automator risk-export [--assessment ID] [--format csv|pdf|docx] [--out PATH] [--summary]
```

Mirrors `soa_command` exactly:

- Default (no `--format`): JSON document on stdout (pipe-friendly).
- `--summary`: rich table of summary counts only (total, band counts, treatment
  counts incl. undecided, linked, residual unscored); no render.
- `--format`: render; default output path `risk_register_<YYYYMMDD>.<ext>`, or
  `risk_register_<slug(assessment name)>_<YYYYMMDD>.<ext>` when `--assessment`
  is given (mirrors the SoA filename convention). CSV written with
  `newline=""`, binary formats with `write_bytes`.
- Unknown `--assessment` → ClickException, exit 1 (same as `risks --assessment`).

The existing `risks` and `risk-candidates` commands are unchanged.

## 8. Frontend (`src/web/static/`)

Register panel head gains an export row (dependency-free vanilla JS, same
helpers):

- `#export-assessment` select: "— whole register —" plus one option per loaded
  assessment; changing it re-points the download links (`?assessment_id=`).
- Three `<a class="btn small" download>` links (CSV/PDF/DOCX) pointing at the
  export endpoints, hrefs refreshed whenever register data changes.
- Hint line under the panel head: working-draft note + "undecided treatments are
  included and labelled". No new KPI block — the existing summary hint already
  carries the counts.

## 9. Tests (`tests/test_risk_export.py`)

Follows test_soa.py / test_risk_register.py conventions: module-scoped API
fixture clearing `src.web.app._state` before and after, `GRC_DB_PATH` env
isolation, CLI via CliRunner + monkeypatched env, `COLUMNS=1000`.

- Engine: document shape (generated_at Z stamp, scope provenance both ways,
  disclaimer present); row projection (band from payload, residual None stays
  None, undecided treatment stays None in rows — labelling is the renderer's
  job); summary equals `risk_register.summarize` output; empty register yields
  `total: 0` document.
- CSV: header exact; empty cells for missing description/owner/residual/rationale;
  literal `undecided` for NULL treatment; round-trip via `csv.DictReader`.
- PDF: `%PDF` magic; long description renders without truncation (assert the
  full text survives `_latin1` in the sub-row path — check via a fixture with a
  >200-char description and page-break behaviour on many rows).
- DOCX: zipfile opens; `word/document.xml` contains disclaimer, "undecided",
  "(not scored)" markers for the right fixture rows.
- API: JSON document shape; csv/pdf/docx content types + Content-Disposition;
  assessment filter returns only linked rows; unknown assessment_id → 404 on
  all four endpoints; empty-filter export is 200 with `total: 0`.
- CLI: default JSON stdout; `--summary` table; `--format csv/pdf/docx` writes
  files (magic bytes / parseable CSV); `--out` honoured; unknown assessment
  exit 1.

## 10. Release checklist (v0.8.0)

1. Feature commit (engine, renderer, API, CLI, frontend, tests, README, this spec).
2. Version bump commit (`src/__init__.py` → 0.8.0) + CHANGELOG entry.
3. Tag `v0.8.0`, push main + tag, `gh release create --notes-file`.
4. NAS: `git pull`, `sudo -n docker compose up -d --build` from the repo dir,
   health check must return **0.8.0**; verify a live export against the demo
   register (whole-register CSV contains the undecided marker; filtered export
   for assessment 3 returns only linked rows).