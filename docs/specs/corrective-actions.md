# Corrective-action tracking — v0.9.0 specification

Status: approved design, implemented in this release.
Spec author: project owner + AI assistant. Clause references are paraphrased;
no verbatim standard text is reproduced (licensing stance, same as the SoA,
risk-register and risk-export specs).

## 1. Goal and positioning

v0.7.0 made treatment decisions first-class; v0.8.0 made the register exportable.
What is still missing is the loop that closes both: a decision says *what* we will
do about a risk, but nothing records *the work itself* — who is doing it, by when,
and whether it got done.

ISO/IEC 27001:2022 clause 10 (Improvement) covers this: **10.1 continual
improvement** and **10.2 nonconformity and corrective action**. Note the numbering:
in the 2013 edition, nonconformity and corrective action was clause 10.1; the 2022
edition reordered clause 10 so that 10.2 is the corrective-action clause. This repo's
catalog is the 2022 edition (93 Annex A controls), so all citations here use 10.2.
Paraphrased, 10.2 requires the organisation to react when a nonconformity occurs,
take action to address its causes, and retain documented information about the
nonconformity and the actions taken.

v0.9.0 adds corrective-action tracking on top of the register:

- Actions attach to **registered risks** (never to candidates — see §3.1), carry an
  owner, a due date and a status, and are tracked to completion.
- They export **alongside the risk register** as a companion document in the same
  three formats (CSV/PDF/DOCX) plus JSON, with the same honesty conventions.
- The dashboard gains a corrective-actions panel in the Risk Register tab.

Positioning: the mitigation half of the treatment story. A `mitigate` decision is a
promise; corrective actions are the tracked work that keeps it. Detection alone is
not an ISMS — tracked remediation with owners and dates is what an auditor reviews
under clause 10.2, and what separates a register slide-deck from a working ISMS.

## 2. Scope

### In v0.9.0

1. Model: `CorrectiveAction` table in `src/models/db.py` (new table — no column
   migration needed; see §4.1).
2. Engine: `src/engines/corrective_actions.py` — status vocabulary, due-date
   validation, overdue computation, summary, document builder. Pure functions, no
   DB access (same contract style as `risk_register.py`).
3. Renderer: `src/engines/action_report.py` — CSV/PDF/DOCX, mirroring
   `risk_report.py` conventions.
4. API: per-risk action endpoints under `/api/risks/{id}/actions`, global
   `/api/corrective-actions` (+ `.csv|.pdf|.docx`) with optional assessment filter,
   and a delete guard on risks that carry actions.
5. CLI: `actions [--risk ID] [--assessment ID] [--json]` and
   `action-export [--assessment ID] [--format csv|pdf|docx] [--out PATH] [--summary]`.
6. Frontend: "Corrective actions" panel in the Risk Register tab — add/edit form,
   table with overdue badges, export row.
7. Tests: `tests/test_corrective_actions.py` (engine, renderers, API, CLI).

### Explicitly out of v0.9.0 (backlog)

- Action counts on register rows / in the register export document. The v0.8.0
  register-export shape is frozen; the actions panel lists parent-risk titles, which
  is enough context for now.
- Effectiveness-review fields (clause 10.2's "review effectiveness" step) — a
  dedicated verification workflow would need its own vocabulary and UI; the status
  `completed` records the human act, nothing more.
- Auto-suggesting actions from gap candidates. Candidates stay preview-only; the
  human act of adding a risk is the gate (v0.7.0 invariant, unchanged).
- Recurring actions / reminders. No in-app scheduler (same stance as probes —
  TrueNAS cronjobs own scheduling).

## 3. Honesty constraints (binding)

Carried from the v0.7.0/v0.8.0 specs and extended for actions:

1. **Actions attach only to registered risks.** `risk_id` is required and validated
   at the API layer. Gap-derived candidates are preview-only and never persisted;
   an action on a candidate would bypass the "risk owner reviews and scores before
   it enters the register" gate. The invariant chain stays intact:
   gap → (human review) → risk → treatment decision → tracked action.
2. **No invented owners, dates, or completions.** `owner` and `due_date` are
   nullable and stay NULL when not recorded — surfaced as "(no owner recorded)" /
   "(no due date set)" in human formats, empty cells in CSV. Nothing is ever
   defaulted to a plausible value. Marking an action `completed` is a human act;
   the tool records it, never infers it (no auto-completion from probe results,
   evidence attachments, or control-state changes — same boundary as probes).
3. **Overdue is computed, never stored.** An action is overdue when its recorded
   `due_date` is in the past AND its status is active (`open`/`in_progress`). The
   flag is derived at read time from two recorded fields — deterministic and
   re-computable by any reviewer — and is labelled as such wherever it appears.
   Completed/cancelled actions are never flagged overdue, however old their due
   date: the work is no longer pending.
4. **Working draft, always labelled** (export documents): PDF/DOCX carry the
   disclaimer that the document was generated automatically from stored records and
   requires ISMS-owner review before use as an audit artifact. CSV is strictly
   tabular; provenance lives in the filename and dashboard hint (v0.8.0 rule).
5. **The export never mutates anything.** Read-only projection of stored rows; no
   status inference, no date derivation beyond the overdue flag.
6. **Audit content is never truncated.** Descriptions render in full-width wrapped
   cells (PDF sub-row, DOCX cell); measured clipping applies only to compact
   columns (v0.8.0 rule).

### 3.1 Why actions cannot attach to candidates

A candidate is a *provisional* derivation with no score and no owner — there is
nothing to assign work against until a human has reviewed it into the register.
Allowing actions on candidates would imply the tool considers derived gaps
remediation-worthy, which contradicts CANDIDATE_NOTE. The API enforces this
structurally: `risk_id` references `risk_register.id`, full stop.

## 4. Data model (`src/models/db.py`)

### 4.1 `CorrectiveAction`

```python
class CorrectiveAction(Base):
    """Tracked remediation work attached to a registered risk.

    v0.9.0: the clause 10.2 loop — a treatment decision says what will be done;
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
```

**Migration note (deliberate deviation from the v0.7.0 pattern):** `_migrate`'s
PRAGMA-check exists because `create_all()` never adds *columns* to existing tables.
This release adds a new *table*, which `create_all()` creates on every startup — so
there is nothing to ALTER and no `_migrate` entry. The NAS database (predating
v0.9.0) gets the table automatically on first boot after upgrade.

Status vocabulary: `open | in_progress | completed | cancelled`. Mirrors the
pragmatic shape of the 10.2 loop (react/plan → implement → done → abandoned) and
the register's own four-status style (`open/treating/accepted/closed`). No
`verified` state — effectiveness review is backlog (§2).

## 5. Engine (`src/engines/corrective_actions.py`)

Pure functions, no DB access — same contract style as `risk_register.py`.

```python
ACTION_STATUSES = ("open", "in_progress", "completed", "cancelled")
ACTIVE_STATUSES = ("open", "in_progress")   # the only statuses that can be overdue

ACTION_NOTE = (
    "Corrective actions are human-recorded remediation work attached to register "
    "risks. Owners, due dates and completion are recorded acts - the tool tracks "
    "them, never infers them. Overdue flags are computed from recorded due dates "
    "and statuses."
)

def validate_action_status(value: str | None) -> str: ...
    # strip/lower; ValueError outside ACTION_STATUSES (mirrors validate_treatment)

def parse_due_date(value: str | None) -> date | None: ...
    # None passes through; otherwise strict ISO YYYY-MM-DD via date.fromisoformat;
    # ValueError with a clear message on anything else

def is_overdue(due_date: date | None, status: str, today: date) -> bool: ...
    # due_date is not None and status in ACTIVE_STATUSES and due_date < today

def summarize(actions: list[dict]) -> dict: ...

def action_document(actions: list[dict], scope_assessment_id: int | None = None) -> dict: ...
```

`summarize` output (over the `_action_payload` shape):

```python
{
    "total": int,
    "by_status": {option: count for option in ACTION_STATUSES},  # all four, zero-filled
    "overdue": int,          # computed per §3.3 at summarize time (today = UTC date)
    "without_due_date": int, # surfaced, never hidden — same spirit as undecided counts
}
```

`action_document` output (mirrors `register_document`):

```python
DISCLAIMER = (
    "Generated working draft: this document was produced automatically from the "
    "stored corrective-action records. It requires review and approval by the "
    "ISMS owner before use as an audit artifact. Owners, due dates and completion "
    "are recorded human acts; overdue flags are computed from recorded data."
)

{
    "generated_at": "<iso8601 Z>",             # same stamp format as soa/risk docs
    "scope": {"assessment_id": N} | None,      # filter provenance; None = all actions
    "summary": summarize(actions),
    "rows": [ ... ],                           # projection, see §5.1
    "disclaimer": DISCLAIMER,
}
```

### 5.1 Row projection

One row per action; pure projection plus the computed overdue flag:

```python
{
    "id": int,
    "risk_id": int,
    "risk_title": str,                # parent risk title (join key for auditors)
    "title": str,
    "description": str | None,
    "owner": str | None,
    "due_date": str | None,           # ISO date string; None = not set
    "status": str,
    "overdue": bool,                  # computed (§3.3), never stored
    "source_assessment_id": int | None,  # parent risk's assessment linkage
    "source_control_id": str | None,     # parent risk's control linkage
    "created_at": str,                # ISO string
}
```

The projection carries parent-risk context so the actions document is usable
standalone: an auditor reading it can join every action back to its risk, its
treatment decision (in the register export) and its source assessment/control.

## 6. Renderer (`src/engines/action_report.py`)

Mirrors `risk_report.py`: shared `_latin1` / `_now_stamp` from
`compliance_report`, 14mm PDF margins (182mm usable), measured `_fit` clipping,
DOCX "Table Grid" + Pt(9) runs.

### 6.1 CSV — strictly tabular

Columns (order fixed; header row first, no preamble):

```
id,risk_id,risk_title,title,description,owner,due_date,status,overdue,
source_assessment_id,source_control_id,created_at
```

Cell rules:

- `None` → empty cell: description, owner, due_date, source_assessment_id,
  source_control_id.
- `overdue` → literal `true` / `false`. This is a **computed** field, not recorded
  data — but it is deterministic from two recorded fields (due_date, status), the
  same standing as `inherent_band` in the v0.8.0 register CSV (derived from
  likelihood × impact, included there too). The spec and disclaimer state the
  derivation; any reviewer can recompute it.
- No marker text in CSV — empty cells mean "nothing recorded" (v0.8.0 rule 5).

### 6.2 PDF

- Header block: title "Corrective Actions", scope line (all actions, or
  `Linked to assessment #N` via parent risks), generated stamp, summary line,
  disclaimer in italic — same layout as the SoA/risk-register headers.
- Summary line format:
  `Actions: N total | open n / in progress n / completed n / cancelled n | overdue n | no due date n`
- Table columns and widths (sum 180mm ≤ 182mm usable):

  | Column | Width | Content |
  |---|---|---|
  | ID | 10mm | row id |
  | Risk | 48mm | parent risk title, measured `_fit` clip |
  | Action | 50mm | action title, measured `_fit` clip |
  | Owner | 26mm | or empty |
  | Due | 22mm | ISO date, or `(none)`; overdue appends ` (overdue)` |
  | Status | 24mm | recorded status as-is (`in_progress` fits at Pt(8)) |

**Implementation note (deliberate deviation, measured):** the Due column is
implemented at **30mm**, not 22mm. Measured with fpdf2 Helvetica metrics at
Pt(8): `"YYYY-MM-DD (overdue)"` = 27.29mm, which exceeds a 22mm column's `_fit`
budget (20mm) - clipping would eat the honest overdue marker, violating §3.3
("surfaced, never hidden"). Due=30mm gives a 28mm budget >= 27.29mm; Risk
absorbs the difference (48 -> 40mm). Final widths `[10,40,50,26,30,24]` still
sum to 180mm <= 182mm usable. (`"in_progress"` measures 14.74mm and fits the
Status column's 22mm budget, confirming the original Pt(8) claim.)

- Per-row full-width sub-cell (never clipped): description with honest markers:
  - description missing → `(no description recorded)`
  - owner missing → shown in the Owner cell as empty; the sub-cell notes
    `(no owner recorded)` only when there is a description row to carry it —
    actually: owner/due markers render in the sub-cell alongside description,
    each only when missing, so the sub-cell reads e.g.
    `(no owner recorded) · (no due date set) · <description>` or just the
    description when both are present.
- Pagination mirrors the SoA/risk pattern: explicit `will_page_break` check before
  each data row, header repeated on continuation pages; sub-row multi_cell
  auto-breaks for long text.

### 6.3 DOCX

- Heading "Corrective Actions"; paragraphs: scope line, generated stamp, summary
  paragraph, disclaimer — same order as PDF.
- One "Table Grid" table, Pt(9) runs, bold header row; columns:
  `ID | Risk | Action | Owner | Due | Status | Description`. DOCX cells wrap
  natively; missing owner/due/description use the same honest markers as the PDF
  sub-cell.

## 7. API (`src/web/app.py`)

### 7.1 Payload and input model

```python
class ActionIn(BaseModel):
    title: str
    description: str | None = None
    owner: str | None = None
    due_date: str | None = None   # ISO YYYY-MM-DD; null = no due date set
    status: str = "open"          # open | in_progress | completed | cancelled
```

`_action_payload(action, risk)` → the §5.1 projection shape (parent-risk context
resolved from the action's risk; `overdue` computed with today = UTC date). One
shape everywhere — per-risk and global endpoints return identical payloads.

Validation (mirrors `_validate_risk_input` style): title required (400 if blank);
status via `validate_action_status` (400 on invalid, message lists the vocabulary);
due_date via `parse_due_date` (400 with a clear "ISO date YYYY-MM-DD" message).

### 7.2 Endpoints

Per-risk (under the Risk register section):

- `GET /api/risks/{risk_id}/actions` → list of action payloads, ordered
  `created_at` ascending (work order). Unknown risk → **404** "Risk {id} not found".
- `POST /api/risks/{risk_id}/actions` → **201** with the created payload. Unknown
  risk → 404. Validation errors → 400.

Global (new section, after the risk-export block):

- `GET /api/corrective-actions[?assessment_id=]` → plain list of payloads. Filter:
  actions whose parent risk's `assessment_id` equals the param. Unknown assessment
  → **404** "Assessment {id} not found" (consistent with every assessment endpoint;
  a typo'd id must never silently return an empty list).
- `GET /api/corrective-actions.csv|.pdf|.docx[?assessment_id=]` → file responses
  with `Content-Disposition`; filenames `corrective_actions.<ext>` or
  `corrective_actions_assessment{N}.<ext>` when filtered (mirrors risk-export
  naming). JSON document at the same paths minus extension:
  `GET /api/corrective-actions/document` → the `action_document` dict. (The bare
  list endpoint stays list-shaped for the frontend; the document shape lives at
  `/document` — no ambiguity between the two.)

### 7.3 Delete guard (change to existing endpoint)

`DELETE /api/risks/{risk_id}` gains a guard mirroring the assessment-deletion
guard: if corrective actions are attached, **409** with
"{n} corrective action(s) are attached to this risk — delete them first". The
audit trail stays explicit; nothing is cascaded away silently. Risk deletion with
no actions is unchanged (204).

`DELETE /api/actions/{action_id}` → 204; unknown → 404 "Corrective action {id} not found".

### 7.4 PATCH semantics

`PATCH /api/actions/{action_id}` uses **full-replacement** semantics, identical to
`RiskIn` (v0.6.x convention): omitted fields reset to null/default. Clearing owner
or due_date is therefore a supported, honest operation ("we no longer track an
owner/date for this") — not a gap to be papered over. Unknown action → 404.

## 8. CLI (`src/cli.py`)

### 8.1 `actions` — listing (mirrors `risks`)

```
grc-automator actions [--risk ID] [--assessment ID] [--json]
```

- Table columns: `ID | Risk | Action | Owner | Due | Status`. Due renders the ISO
  date, `(none)` when unset, and appends ` (overdue)` when computed overdue.
  Status renders as recorded.
- `--risk` filters to one risk's actions; `--assessment` filters to actions whose
  parent risk is linked to that assessment. Both unknown → ClickException, exit 1
  (same as `risks --assessment`).
- `--json` prints the payload list (including computed `overdue` and context keys).

### 8.2 `action-export` — document (mirrors `risk-export`)

```
grc-automator action-export [--assessment ID] [--format csv|pdf|docx] [--out PATH] [--summary]
```

Mirrors `risk_export_command` exactly: default JSON document on stdout;
`--summary` prints the summary counts table only (total, per-status, overdue,
without due date); `--format` renders with default output path
`corrective_actions_<YYYYMMDD>.<ext>`, or `corrective_actions_<slug(assessment
name)>_<YYYYMMDD>.<ext>` when `--assessment` is given. CSV written with
`newline=""`, binary formats with `write_bytes`. Unknown `--assessment` →
ClickException, exit 1.

## 9. Frontend (`src/web/static/`)

New panel **"Corrective actions"** in the Risk Register tab, between the register
panel and the heatmap (dependency-free vanilla JS, same helpers):

- **Add/edit form** (`#action-form`): risk select (populated from the loaded
  register — risks only, candidates never appear here), title input, owner input,
  due-date `<input type="date">` (empty = no due date set), status select with the
  four vocabulary options. Submit creates (POST) or updates (PATCH full-replacement)
  depending on mode; row "Edit" buttons prefill the form and switch to update mode
  (same pattern as the register's candidate copy-into-form flow).

  **Implementation note (deliberate deviation):** a description input is included
  in the form even though the field list above omits it. PATCH is full-replacement
  (§7.4): without a description field, editing an action would silently clear its
  stored description — data loss the honesty rules forbid. The form therefore sends
  every `ActionIn` field on both POST and PATCH. Additionally, the risk select is
  disabled in edit mode: `ActionIn` carries no `risk_id`, so reassignment is not an
  API operation and the UI must not suggest one.
- **Table** (`#action-table`): columns Risk | Action | Owner | Due | Status |
  (row buttons Edit/Delete). Due cell shows the date or "—"; when overdue, a
  `badge("overdue", "overdue")` renders next to it — new CSS class in the same
  amber/red family as existing badges. Status uses `ACTION_STATUS_LABELS` =
  {open: "Open", in_progress: "In progress", completed: "Completed",
  cancelled: "Cancelled"} via the existing `badge()` helper.
- **Export row**: scope select (`#action-export-assessment`, "— all actions —" +
  one option per loaded assessment) re-pointing three `<a class="btn small" download>`
  links at `/api/corrective-actions.csv|.pdf|.docx` — same mechanics as the
  register export row. Hint line: working-draft note + "overdue is computed from
  recorded due dates and statuses".
- Register table and its export row are **unchanged** (v0.8.0 surface frozen).

## 10. Tests (`tests/test_corrective_actions.py`)

Follows test_risk_export.py conventions: module-scoped API fixture clearing
`src.web.app._state`, `GRC_DB_PATH` env isolation, CLI via CliRunner + monkeypatched
env, `COLUMNS=1000`.

- Engine: status validation (normalisation strip/lower; invalid → ValueError listing
  the vocabulary); due-date parsing (valid ISO passes, `23-12-2026`/garbage →
  ValueError, None passes); overdue matrix (past+open → True, past+in_progress →
  True, past+completed/cancelled → False, no date → False, future → False);
  summarize (all four statuses zero-filled, overdue and without_due_date counts);
  document shape (generated_at Z stamp, scope provenance both ways, disclaimer,
  empty list → `total: 0`).
- CSV: header exact; empty cells for missing description/owner/due/source fields;
  literal `true`/`false` overdue; round-trip via `csv.DictReader`.
- PDF: `%PDF` magic; >200-char description survives untruncated; `(no owner
  recorded)` / `(no due date set)` markers on the right fixture rows; page-break
  behaviour on many rows.
- DOCX: zipfile opens; `word/document.xml` contains disclaimer and status labels.
- API: POST 201 with full payload shape (computed overdue, parent context keys);
  blank title → 400; invalid status → 400; bad due_date → 400; unknown risk → 404
  on GET/POST per-risk endpoints; PATCH full-replacement (omitted owner/due reset
  to null); DELETE 204/404; **risk-delete guard**: 409 with count message while an
  action is attached, 204 after it is deleted; global list filter by assessment;
  unknown assessment → 404 on all four global endpoints; export content types +
  Content-Disposition filenames (plain and `_assessment{N}`); `/document` JSON shape.
- CLI: `actions` table + `--json`; `--risk`/`--assessment` filters; unknown ids
  exit 1; `action-export` default JSON stdout; `--summary` table; `--format`
  writes files (magic bytes / parseable CSV); `--out` honoured.

## 11. Release checklist (v0.9.0)

1. Feature commit (model, engine, renderer, API, CLI, frontend, tests, README,
   CHANGELOG draft, this spec).
2. Version bump commit (`src/__init__.py` → 0.9.0) + CHANGELOG entry.
3. Tag `v0.9.0`, push main + tag, `gh release create --notes-file`.
4. NAS: `git pull`, `sudo -n docker compose up -d --build` from the repo dir,
   health check must return **0.9.0** (retry once if the first call 500s right
   after recreate).
5. Live verification against the NAS database:
   - Read-only: `GET /api/corrective-actions` → 200 list; `GET /api/risk-export.csv`
     still returns the v0.8.0 document unchanged (frozen surface check);
     `GET /api/corrective-actions.pdf` → `%PDF` magic.
   - Write-path smoke test with full cleanup: create a temp risk titled
     `[smoke-test] v0.9.0 verification`, attach one action, PATCH its status to
     `completed`, verify DELETE on the risk returns **409** (guard works), delete
     the action, then delete the risk (204). Leaves no rows behind; exercises the
     whole loop including the guard.