# Evidence pack — v0.18.0 specification

Feature #3 of the six-feature roadmap (risk heatmap → audit trail → **evidence pack** →
compliance calendar → PDPA breach module → policy hub). A single portable ZIP snapshot of
the whole GRC workspace — declarations, gap analyses, risk register, corrective actions,
TPSA vendor assessments, probe observations and the audit log — produced by a new
`grc export` verb with stdlib `zipfile`.

## 1. Goal

- One command produces one ZIP an auditor or ISMS owner can open anywhere: no tool, no
  database, no network needed to read it (JSON + Markdown only).
- The pack is a **full snapshot of the database at generation time** — no scope filters in
  v0.18.0 (§7). The manifest states this explicitly so the pack never looks scoped when it
  isn't, and vice versa.
- Every section is always present, even when empty: an empty list with count 0 says "we
  looked, nothing recorded" — omission would be ambiguous.
- Reuses existing pure engines (`gap_analyzer`, `risk_export`, `corrective_actions`, `tpsa`)
  so the pack's vocabulary is identical to the CLI/API/documents already shipped.
- No new dependencies: stdlib `zipfile` + `json` only; assembly lives in a new pure engine
  module, DB queries and engine calls stay in the CLI (project pattern).

## 2. CLI — `grc export`

```
grc export [--out PATH] [--summary]
```

| Option | Behaviour |
|---|---|
| `--out` | Destination `.zip` path (default: `evidence_pack_<YYYYMMDD>.zip` in cwd, UTC date stamp — same convention as risk-export/action-export). Parent dirs are created if missing. |
| `--summary` | Print the manifest counts table only; **write nothing** (same semantics as the other commands' `--summary`). |

- Exit 0 on success; `click.ClickException` on failure (unwritable path, etc.).
- The command prints the written path in green (`Wrote <path>`) like every other export.
- No `--assessment` filter: probes, vendors and audit entries are not assessment-linked, so
  a mixed-scope pack would be misleading (§7).

## 3. Pack layout

```
manifest.json                       ← §5
README.md                           ← what/when/counts/honesty notes (§6)
assessments/<slug>/declarations.json
assessments/<slug>/gap_analysis.md
risks.json                          ← risk_export.register_document() output, verbatim
actions.json                        ← corrective_actions.action_document() output, verbatim
tpsa/vendors.json                   ← §4.3 shape
probes/targets.json
probes/runs.json                    ← runs with nested results (§4.4)
audit/audit_log.json                ← all entries, id ascending (chronological)
```

- `<slug>` uses the existing `_slug()` helper; assessment/vendor names are unique in the DB
  but slugs may collide — on collision the directory/file gets a `-<id>` suffix
  (`q1-2026` and `q1-2026` → `q1-2026`, `q1-2026-4`). Deterministic, never silent.
- Files are written in sorted path order; `zipfile.ZIP_DEFLATED`; UTF-8 text throughout.
- `audit_log.json` ordering is **id ascending** (chronological reading order for a log),
  documented in the file itself — note this differs from `GET /api/audit` (newest-first,
  clamped 1..100); the pack includes *all* entries, unclamped.

## 4. Content sources (CLI → engine)

The CLI queries the DB, projects ORM rows into plain dicts, calls the existing pure engines,
then hands everything to `src/engines/evidence_pack.py::build_files(sections)` which is a
pure assembler (no DB, no I/O — same contract style as every other engine).

### 4.1 Assessments

Per assessment: meta (`name`, `framework`, `notes`, `created_at`, `updated_at`) plus
`declarations` — one entry per ControlState row with `control_id`, `status`, `evidence`,
`rationale`, `updated_at`. **Evidence and rationale stay distinct fields** (the SoA spec's
core distinction); never merged, never renamed.

`gap_analysis.md` = `gap_analyzer.render_markdown(gap_analyzer.analyze(catalog, states))`
where `states` is `{control_id: {"status", "evidence"}}` — exactly the shape the CLI already
builds for `risk-candidates`/SoA. Catalog loaded via `load_framework(assessment.framework)`.

### 4.2 Risks and actions

- `risks.json` = `risk_export.register_document(entries)` with entries projected exactly as
  the risk-export command does (RiskMatrix bands, residual None when unscored). Undecided
  treatments stay `null` in rows — the document's own disclaimer travels with it.
- `actions.json` = `corrective_actions.action_document(actions)` with the action-export
  projection including the computed `overdue` flag.

### 4.3 TPSA vendors

`tpsa/vendors.json` is a list; per vendor: `name`, `service`, `criticality`, `created_at`,
`answers` (raw stored rows: `question_id`, `score`, `notes` — verbatim), and:

- **Complete answer set** → `score_result`: the `tpsa.score(responses, questionnaire)` dict,
  plus `score_note: null`.
- **Missing or unknown question IDs** (computed directly against the questionnaire's id set —
  not by catching the engine exception) → `score_result: null` and a factual `score_note`:
  `"N of M questions answered — scoring requires a complete answer set"` (M = questionnaire
  length). **Never partial-score, never invent a rating.**
- **Complete set that still fails scoring validation** (e.g. a hand-edited out-of-range score;
  the API rejects those at write time, so this only occurs on direct DB edits) →
  `score_result: null` and `score_note: "stored answers failed scoring validation: <engine
  message>"`. The failure is surfaced verbatim, never papered over.

The Markdown report renderer is not used in v0.18.0 (the score dict carries everything);
per-vendor `.md` files are a candidate for later (§7).

### 4.4 Probes

- `targets.json`: all ProbeTarget rows (`name`, `kind`, parsed `config` JSON, `enabled`,
  timestamps) — including disabled targets (history is honest about what was declared).
- `runs.json`: all ProbeRun rows with nested `results` (`probe_key`, `status`, `detail`,
  `observed_at`, and `value` = the stored JSON **parsed** into an object; if parsing fails
  the raw string is kept verbatim — no lossy coercion). Run `summary` parsed the same way.

### 4.5 Audit log

All AuditLog rows (`id`, `created_at`, `action`, `entity_type`, `entity_id`, `detail`),
id ascending. This delivers the export flagged as a feature-#3 candidate in the audit-trail
spec §7. The file carries `"ordering": "id ascending (chronological)"`.

## 5. Manifest schema (`manifest.json`)

```json
{
  "pack": "grc-evidence-pack",
  "pack_version": 1,
  "tool_version": "<src.__version__>",
  "generated_at": "<UTC ISO-8601 with Z suffix>",
  "scope": {"type": "full_snapshot", "note": "Entire database at generation time; no filters applied."},
  "timestamp_note": "Record timestamps are server UTC stored naive (ISO-8601, no offset); generated_at fields are UTC with a Z suffix.",
  "counts": {
    "assessments": 0, "declarations": 0, "risks": 0, "actions": 0,
    "vendors": 0, "probe_targets": 0, "probe_runs": 0, "probe_results": 0,
    "audit_entries": 0
  },
  "not_included": [
    "ServiceNow sync data (demo-only feature with its own event log)",
    "framework catalog texts (shipped with the tool; version recorded in tool_version)"
  ],
  "disclaimer": "<DISCLAIMER constant, §6.1>"
}
```

Counts are computed by `build_files` from the actual section data — never passed in, so they
cannot drift from the files beside them.

## 6. Honesty rules

1. **Working-snapshot disclaimer** (manifest + README): the pack was produced automatically
   from the stored workspace; it requires review and approval by the ISMS owner before use
   as an audit artifact. It never claims audit-readiness or certification readiness.
2. **Undecided = null.** Treatment `null` means undecided (risk-export vocabulary); the
   README states the convention so no reader misreads nulls as missing data bugs.
3. **Probes are observations, not assessments.** README says statuses describe what was
   observed on declared targets at `observed_at`; nothing feeds control status automatically
   (probes.py contract). Attaching evidence to a control remains an explicit logged action.
4. **Evidence ≠ rationale.** Declarations keep both fields with their stored names; no
   conflation, no synthesis.
5. **No fabricated scores for partial TPSA answers** (§4.3) — the note is factual arithmetic.
6. **No fabricated actors/owners/dates.** Empty owner/notes fields stay null; all timestamps
   are server UTC and labelled (`timestamp_note`). Demo-labelled data passes through verbatim
   (assessment `notes` included as stored — no relabelling, no removal).
7. **Empty sections export as empty lists with count 0** — never omitted (§1).
8. **The pack never over-claims coverage**: `not_included` is explicit; the README's section
   list mirrors the manifest counts exactly (a test asserts this).

## 7. Out of scope (v0.18.0)

- Scoped packs (`--assessment` filter) — mixed-scope problem (§2); candidate for later.
- Web endpoint / dashboard download button — CLI-only verb in v0.18.0.
- ServiceNow mappings/sync runs/events in the pack (demo feature, own provenance log).
- Per-vendor Markdown files inside the pack (score dicts suffice; renderer reuse later).
- Password protection / encryption / signing of the ZIP; tamper-evidence hash chaining.
- Incremental or scheduled packs; retention policy for old packs.
- Catalog texts inside the pack (they ship with the release; `tool_version` pins them).

## 8. Tests (`tests/test_evidence_pack.py`)

Engine purity (no DB):

1. `build_files({})` → every expected path present (§3), all manifest counts zero, README
   contains the disclaimer and the `not_included` list.
2. Manifest schema: keys per §5; `tool_version` equals `src.__version__`; `generated_at`
   ends with `Z`.
3. Slug collision → `-<id>` disambiguation, both directories present.
4. Vendor with `score_result: null` keeps its note and verbatim answers.
5. Probe `value`: valid JSON string → object; invalid → raw string preserved.

CLI integration (isolated DB via `GRC_DB_PATH`, CliRunner — test_audit_trail fixture style):

6. Empty database: `grc export --out <tmp>.zip` → exit 0, ZIP opens (`testzip()` None),
   all files present, counts zero.
7. Seeded workspace (assessment + declarations, risk with undecided treatment, action,
   vendor with partial answers, probe target/run/result, audit entries via API writes):
   unzip in memory and assert — declarations verbatim (status/evidence/rationale);
   `risks.json` row keeps `treatment: null`; `gap_analysis.md` mentions the framework;
   `tpsa/vendors.json` score null + factual note; probe result value parsed; audit entries
   count matches the log.
8. Manifest counts cross-check against actual file contents (declarations, risks, entries).
9. README section list mirrors manifest counts (rule 6.8).
10. `--summary` prints counts and writes no file.
11. Default output name is `evidence_pack_<YYYYMMDD>.zip` in cwd (isolated filesystem).

Suite gate: 422 → ~433 tests, all green before release.