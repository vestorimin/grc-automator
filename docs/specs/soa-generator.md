# Statement of Applicability Generator — v0.6.0 specification

Status: **approved** (roadmap task 3; design grounded in the codebase at `6b5fd80`, v0.5.0).
Clause grounding verified 2026-12-23 against independent lead-auditor and
consultancy sources (see §3); no verbatim standard text is reproduced anywhere
in this project, consistent with the ISO licensing stance in `frameworks/iso27001.yaml`.

## 1. Goal and positioning

ISO/IEC 27001 clause 6.1.3(d) requires a **Statement of Applicability (SoA)**:
for every Annex A control the organisation must state whether it is applied,
give the justification for including or excluding it, and record implementation
status. Producing and maintaining that document by hand in a spreadsheet is
exactly the kind of artifact that goes stale between audits.

This release generates the SoA **from declared control states** that assessors
already record in the tool — one honest document per assessment, exportable as
CSV / PDF / DOCX, regenerable in one CLI call (scheduleable like the probes).

Three principles carried over from the rest of the project:

1. **Never fabricate a decision.** A control with no declared state is reported
   as a *pending decision*, not silently included or excluded. The summary
   counts pending decisions and missing justifications so the document's own
   completeness is visible to the reviewer.
2. **Justification ≠ evidence.** Clause 6.1.3(d) asks *why* a control is applied
   or excluded — that is the new `rationale` field on control states. Evidence
   ("proof it is implemented") stays a separate field and is deliberately NOT
   carried into SoA rows; conflating the two would be sloppy GRC.
3. **Generated ≠ approved.** Every export carries a disclaimer that the document
   is a generated working draft requiring review and approval by the ISMS owner
   before it is used as a certification artifact.

## 2. Scope

### In v0.6.0

- `ControlState.rationale` column + idempotent SQLite migration (§5).
- SoA engine: decision mapping, per-control rows, summary counts (§6).
- ISO-only gate: SoA is an ISO/IEC 27001 clause 6.1.3(d) artifact; other
  frameworks are rejected with a clear message, never given a fake SoA (§6.1).
- CSV / PDF / DOCX renderers mirroring `compliance_report.py` (§7).
- REST API: JSON document + three export endpoints (§8).
- CLI: `grc-automator soa` (§9).
- Frontend: justification field in the states table, SoA section in the
  assessment detail panel with preview + downloads (§10).
- Example states carry rationale; `parse_input_file` passes it through (§5.3).

### Explicitly out of v0.6.0 (backlog)

SoA-style documents for other Annex-A-shaped catalogs (ISO 42001), clause 6.1.2
risk-treatment linkage (that is v0.7.0, the risk register), SoA versioning /
diff-between-revisions, per-theme filtering in exports.

## 3. Clause grounding — what 6.1.3(d) requires

Paraphrased from verified secondary sources (lead-auditor guides, Advisera,
Enactia, ITIS — all four corroborate the same item list); the standard text is
copyrighted and is not quoted:

For each Annex A control identified as necessary by the risk treatment, the SoA
must state:

1. whether the control **is included** (applied) or **excluded** (not applied);
2. the **justification for inclusion**;
3. the **justification for exclusion**;
4. **implementation status** — whether the control is implemented or not.

The standard separates *applicability* (in/out of scope) from *implementation
status* (how far along). Our declared-status vocabulary encodes exactly that
distinction, which is why the mapping in §6.2 is lossless.

Scope caveat carried into every export: our ISO 27001 catalog maps the 93 Annex A
reference controls only (`scope_status: partial`, label "Annex A reference
controls only"). Management-system clauses (Sections 4–10) are satisfied by the
ISMS documentation itself, not by Annex A control declarations — the SoA header
states this explicitly so no reader mistakes the document for whole-standard
coverage.

## 4. Data model changes

### 4.1 `ControlState.rationale` (new nullable Text column)

```python
rationale: Mapped[str | None] = mapped_column(Text)  # SoA justification, cl. 6.1.3(d)
```

Semantics: the assessor's reason for the applicability decision — e.g. "risk
treatment requires segregation of duties in the payments platform" or "no
physical media is processed; control excluded per risk assessment". It is
recorded per control state, alongside status and evidence.

### 4.2 Idempotent migration

`create_all()` never adds columns to existing tables, and the NAS database
predates this release. `init_db()` therefore runs a `_migrate(engine)` step:
if `control_states` exists but lacks `rationale`, execute
`ALTER TABLE control_states ADD COLUMN rationale TEXT`. Safe to run on every
startup and every CLI invocation (PRAGMA check first; no-op when the column is
present). No data is rewritten; existing rows get NULL.

### 4.3 Input plumbing

- `StateItem` (PUT /states) gains `rationale: str | None = None`; upsert writes
  it on both insert and update branches.
- `_states_dict` and `_assessment_payload` include `rationale`.
- `gap_analyzer.parse_input_file` accepts an optional `rationale` key in the
  `{status, evidence}` dict form; `data/example_control_states.yaml` demonstrates
  it on two entries so the "Load example states" button produces a SoA with
  real justifications.

## 5. Engine contract (`src/engines/soa.py`)

Pure functions, no DB access — callers pass catalog + states dict:

```python
build_soa(catalog, states) -> dict        # document body (no assessment identity)
soa_document(assessment, catalog, states) -> dict  # + assessment id/name/version + generated_at
```

### 5.1 ISO-only gate

`build_soa` raises `ValueError` when `catalog.framework != "iso27001"`. The API
maps that to HTTP 400; the CLI maps it to a `ClickException`. Rationale: an SoA
is defined by clause 6.1.3(d) for ISO/IEC 27001; generating one for another
standard and calling it an SoA would misrepresent the artifact.

### 5.2 Decision mapping (lossless from declared status)

| Declared status | applied | implementation_status | Justification slot |
|---|---|---|---|
| `implemented` | yes | implemented | inclusion justification |
| `partial` | yes | partial | inclusion justification |
| `planned` | yes | planned (not yet implemented) | inclusion justification |
| `not_implemented` | yes | not implemented | inclusion justification |
| `not_applicable` | no | *(none — n/a)* | exclusion justification |
| *(no declared state)* | **pending** | *(none)* | decision pending — never fabricated |

### 5.3 Row shape (one per catalog control, catalog order)

```python
{
  "control_id": "A.5.1",
  "title": "...",
  "theme": "A.5",                  # parent theme id
  "theme_name": "Organizational",  # from Control.extra["parent_label"]
  "applied": "yes" | "no" | "pending",
  "implementation_status": "implemented" | "partial" | "planned" | "not implemented" | None,
  "justification": str | None,     # rationale, or None when not recorded
  "justification_recorded": bool,
}
```

### 5.4 Summary + disclaimer

```python
summary = {
  "total_controls": 93,
  "applied": n, "excluded": n, "pending_decision": n,
  "justification_missing": n,      # applied rows with no rationale recorded
  "by_status": {status: count},    # declared states only
}
```

`DISCLAIMER` (verbatim string in code, rendered in every format): the document
is generated from declared control states as a working draft; it requires review
and approval by the ISMS owner before use as a certification artifact; pending
decisions and missing justifications must be resolved first.

## 6. Renderers (`src/engines/soa_report.py`)

Mirror `compliance_report.py` conventions: `_latin1`/`_clip` helpers imported
from it, fpdf2 margins 14mm (usable 182mm), DOCX "Table Grid" style, Pt(9) body.

- **CSV** — strictly tabular, no header block (spreadsheet-friendly):
  `control_id,title,theme,theme_name,applied,implementation_status,justification`.
  Empty justification → empty cell (never a placeholder that could be mistaken
  for recorded text). Document context lives in the filename.
- **PDF** — header block (assessment name, framework + version, generated stamp,
  scope note, disclaimer), summary line, then per-control rendering:
  row 1 = cells `ID(15mm) | Title(57mm) | Applied(18mm) | Implementation(24mm)`;
  row 2 = full-width `multi_cell` with the justification (untruncated — audit
  content is never clipped). Missing justification renders as
  "(justification pending)". Pending rows show "pending" in the Applied column.
- **DOCX** — proper table, columns Control | Title | Applied | Implementation
  status | Justification; python-docx wraps natively, no truncation. Header
  paragraphs carry the same scope note + disclaimer as PDF.

## 7. API (`src/web/app.py`)

| Endpoint | Behaviour |
|---|---|
| `GET /api/assessments/{id}/soa` | JSON document (§5) — 404 unknown assessment, 400 non-ISO framework |
| `GET /api/assessments/{id}/soa/export.csv` | CSV download, `Content-Disposition` filename `soa_<slug>_<date>.csv` |
| `GET /api/assessments/{id}/soa/export.pdf` | PDF download |
| `GET /api/assessments/{id}/soa/export.docx` | DOCX download |

Slug = assessment name lowercased, non-alphanumerics → `-`, truncated to 40 chars.
All four share one `_soa_document(session, assessment_id)` helper that loads the
assessment, gates the framework, and assembles via `soa.soa_document(...)`.

## 8. CLI (`src/cli.py`)

```
grc-automator soa ASSESSMENT_ID [--format csv|pdf|docx] [--out PATH] [--summary]
```

- Loads catalog + states from the DB (same session pattern as probe commands,
  `init_db()` idempotent — migration runs here too).
- Default: print the JSON document to stdout (pipe-friendly for scripting).
- `--format` renders CSV/PDF/DOCX bytes; without `--out`, writes to
  `soa_<slug>_<date>.<ext>` in the current directory; with `--out`, that path.
- `--summary` prints just the summary counts as a rich table (fast completeness
  check without rendering).
- Non-ISO framework → `ClickException` with the §5.1 message, exit code 2.

## 9. Frontend (`src/web/static/`)

- **States table**: new "Justification (SoA)" column — textarea keyed by
  `dataset.controlId`, same pattern as evidence; header hint that it feeds the
  SoA and is distinct from evidence.
- **Add-state form**: optional justification input alongside status/evidence.
- **`saveStates`** payload gains `rationale` per row (empty string → None).
- **Example-states loader** carries rationale through (depends on §4.3 plumbing).
- **Assessment detail panel**: new "Statement of Applicability" section with a
  summary strip (applied / excluded / pending / missing justifications), a
  preview table of the first rows, and download buttons for CSV/PDF/DOCX hitting
  the export endpoints. Non-ISO assessments show an honest note instead of the
  section (SoA is an ISO 27001 artifact).

## 10. Tests (`tests/test_soa.py` + additions)

- Engine semantics: each status maps correctly; undeclared → pending; missing
  rationale flagged; summary counts consistent with rows; non-ISO catalog raises.
- Migration idempotency: `init_db()` twice on a DB created without the column
  (simulate by dropping the column via raw SQL), column present after, data intact.
- Renderers smoke: CSV row count == catalog size + header; PDF bytes start with
  `%PDF`; DOCX is a valid zip containing the disclaimer text.
- API via TestClient: JSON document shape, 404 unknown assessment, 400 non-ISO
  framework, export endpoints return correct content types and filenames; PUT
  states round-trips rationale through `_states_dict`.
- `parse_input_file` passes `rationale` through; invalid status still rejected.

## 11. Release checklist (v0.6.0)

1. All tests green (`python -m pytest`).
2. Version bump `src/__init__.py` → 0.6.0; README SoA section + seed example.
3. Commit, tag `v0.6.0`, push, GitHub release notes.
4. NAS: pull, rebuild, health check must return **0.6.0** — this is also the
   first real-world exercise of the migration on the existing NAS database.

## Errata

**E1 (PDF row widths).** §6 originally specified `ID(15mm) | Title(57mm) |
Applied(18mm) | Implementation(24mm)` — sums to 114mm, leaving a visible gap on
the 182mm usable width. Implementation uses `Control(20) | Title(96) | Applied(24)
| Implementation status(32)` = 172mm so the table fills the page. No semantic
change; justification cells remain full-width and untruncated.