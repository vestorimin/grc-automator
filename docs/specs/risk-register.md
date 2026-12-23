# Risk Register — v0.7.0 specification

Status: approved design, implemented in this release.
Spec author: project owner + AI assistant. Clause references are paraphrased;
no verbatim standard text is reproduced (licensing stance, same as the SoA spec).

## 1. Goal and positioning

The `risk_register` table today is a standalone list: title, inherent/residual
likelihood×impact, owner, lifecycle status. It has no link to an assessment,
no treatment decision, and no way to seed risks from identified control gaps.

v0.7.0 turns it into a register that supports the ISO/IEC 27001 risk-treatment
workflow end to end:

- Risks can be **linked** to an assessment and (optionally) to a specific
  framework control — the audit trail from "gap identified" to "risk treated".
- Each risk carries a **treatment decision** using the conventional four-option
  vocabulary aligned with clause 6.1.3: mitigate, transfer, avoid, accept —
  or `null` (undecided) until a human decides.
- **Gap-derived candidates**: every gap in an assessment's gap analysis can be
  previewed as a provisional risk candidate. Candidates are never persisted
  automatically and never carry fabricated scores; a risk owner reviews and
  scores each one before it enters the register.

Positioning: this is the companion artifact to the SoA generator (v0.6.0). The
SoA answers "which controls apply and why"; the register answers "what risks
remain, what did we decide to do about them, and where did they come from".

## 2. Scope

### In v0.7.0

1. Schema: four nullable columns on `risk_register` + idempotent migration.
2. Engine: `src/engines/risk_register.py` — treatment vocabulary, candidate
   derivation from gap analysis, register summary.
3. API: extended risk CRUD (new fields), `GET /api/assessments/{id}/risk-candidates`,
   `GET /api/risk-summary`, assessment-delete guard when risks are linked.
4. CLI: `risks` (list/register view) and `risk-candidates ASSESSMENT_ID`.
5. Frontend: treatment + linkage fields in the risk form, Treatment/Source
   columns in the register table, a "derive candidates" panel that prefills
   the form, summary hint line.
6. Tests: `tests/test_risk_register.py` (migration, engine, API, CLI).

### Explicitly out of v0.7.0 (backlog)

- Risk appetite / acceptance criteria thresholds per band (config-driven
  "this risk exceeds criteria" flags).
- Treatment plan export (PDF/DOCX) — the register is JSON/table-first this release.
- Automatic residual-score suggestions from control status (deliberately NOT
  done: residual scores are human judgement, never derived by the tool).
- Risk owner workflow / notifications.

## 3. Clause grounding — what 6.1.2 and 6.1.3 expect

Paraphrased from ISO/IEC 27001:2022 (clause IDs and titles are factual):

- **Clause 6.1.2 (information security risk assessment)**: the organisation
  defines the assessment process and its criteria, applies it consistently,
  and retains information as evidence that assessments were performed. The
  register's inherent/residual scoring with a documented matrix is the
  consistent application of such criteria; `created_at` and the stored scores
  are the retained evidence.
- **Clause 6.1.3 (information security risk treatment)**: for identified risks
  the organisation produces a treatment plan — it identifies treatment options,
  selects the appropriate ones against the assessment criteria, obtains risk
  ownership approval, and records the decisions. The conventional option
  vocabulary is: **mitigate** (apply controls to reduce likelihood/impact),
  **transfer** (shift some consequence to a third party), **avoid** (discontinue
  the activity that creates the risk), **accept** (retain the risk knowingly).

What this release does and does not claim:

- DOES: record the treatment decision per risk, keep it distinct from lifecycle
  `status`, surface undecided treatments in the summary, and preserve the
  gap→risk linkage as evidence.
- DOES NOT: claim the register *is* a compliant risk treatment plan, auto-decide
  treatments, or fabricate likelihood/impact for derived candidates. Every
  derived artifact is labelled provisional; formal assessment remains a human act.

## 4. Data model changes

### 4.1 `risk_register` — four new nullable columns

| Column | Type | Meaning |
|---|---|---|
| `assessment_id` | Integer, indexed | Link to `assessments.id`; set when the risk came from / belongs to an assessment. |
| `control_id` | String(50) | Framework control the risk relates to (e.g. a gap's ID). Requires `assessment_id`. |
| `treatment` | String(20) | One of `mitigate`, `transfer`, `avoid`, `accept`; NULL = undecided. |
| `treatment_rationale` | Text | Why this option was chosen — a decision record, distinct from evidence. |

No SQLAlchemy relationship/cascade is declared for `assessment_id`: linkage is
validated at the API layer and deletion is guarded (see §7), which keeps the
audit trail explicit rather than implicit.

### 4.2 Idempotent migration (`_migrate` in db.py)

Extended with the same PRAGMA-check pattern as `ControlState.rationale`:
for each of the four columns, `ALTER TABLE risk_register ADD COLUMN ...` only
when missing; no-op when the table is absent (fresh DBs get all columns from
`create_all`). Safe on every startup and CLI invocation.

### 4.3 Backward compatibility

All new columns are nullable with no defaults, so existing rows and existing
API clients are unaffected. `RiskIn` gains four optional fields; omitted fields
stay NULL. PATCH keeps its existing full-replacement semantics (documented in
§7): omitted new fields reset to NULL, same as residual scores do today.

## 5. Engine contract (`src/engines/risk_register.py`)

Pure functions, no DB access, no framework gate (gap analysis works for every
framework; ISO assessments are the headline use case, not a restriction).

### 5.1 Treatment vocabulary

```python
TREATMENT_OPTIONS = ("mitigate", "transfer", "avoid", "accept")

def validate_treatment(value: str | None) -> str | None:
    """Normalise (strip/lower) and validate; raise ValueError listing allowed values."""
```

### 5.2 Candidate derivation

```python
CANDIDATE_NOTE = ("Provisional candidates derived from declared control states "
                  "in the assessment's gap analysis — not a formal risk "
                  "assessment. A risk owner must review and score each candidate "
                  "before it enters the register.")

def derive_candidates(catalog: FrameworkCatalog, states: dict[str, dict]) -> list[dict]:
```

One candidate per gap (gap_analyzer order: severity then ID):

```python
{
    "control_id": gap["id"],
    "title": f"{gap['id']}: {gap['title']}",
    "description": f"Derived from assessment gap — control declared '{status}'.",  # + evidence line when present
    "group": gap["group"],
    "gap_status": gap["status"],
    "evidence": gap["evidence"],
    "derived": True,
}
```

Hard honesty rules:

- No `likelihood`/`impact`/score fields — the tool never fabricates scores.
- `derived: True` on every candidate; `CANDIDATE_NOTE` travels with the payload.
- Candidates are a preview only; nothing is persisted by this function.

### 5.3 Register summary

```python
def summarize(entries: list[dict]) -> dict:
```

Input: `_risk_payload` dicts (as returned by the API). Output:

```python
{
    "total": int,
    "by_inherent_band": {"Low": n, "Medium": n, "High": n, "Critical": n},
    "by_treatment": {"mitigate": n, "transfer": n, "avoid": n, "accept": n, "undecided": n},
    "by_status": {<status>: n},
    "linked_to_assessment": int,   # assessment_id is not None
    "residual_unscored": int,      # no residual likelihood/impact pair
}
```

`undecided` counts risks with `treatment is None` — surfaced, never hidden.

## 6. API (`src/web/app.py`)

### 6.1 Extended risk CRUD

- `RiskIn` gains `assessment_id`, `control_id`, `treatment`, `treatment_rationale`
  (all optional). POST/PATCH persist them; PATCH remains full-replacement.
- `_validate_risk_input` additions:
  - `treatment`: must be in `TREATMENT_OPTIONS` or NULL → else 400 listing allowed values.
  - `assessment_id` given but unknown → 400 "Assessment {id} not found".
  - `control_id` without `assessment_id` → 400 (linkage requires assessment context).
  - both given, control not in that assessment's catalog → 400.
- `_risk_payload` gains the four fields plus `derived: bool` (= `assessment_id is not None`).

### 6.2 New endpoints

- `GET /api/assessments/{assessment_id}/risk-candidates` → 404 unknown; else
  `{assessment_id, name, framework, framework_name, derived: true, note: CANDIDATE_NOTE, candidates: [...]}`.
- `GET /api/risk-summary` → `summarize()` over all register entries.

### 6.3 Assessment-delete guard

`DELETE /api/assessments/{id}` returns **409** when any risk references the
assessment ("unlink or delete the linked risks first"). Deleting an assessment
out from under linked risks would silently destroy the gap→risk audit trail.

## 7. CLI (`src/cli.py`)

- `grc-automator risks [--assessment ID] [--json]` — register table:
  ID | Title | Inherent | Residual | Treatment | Status | Source.
  Source shows `assessment #N · CONTROL_ID` when linked, else `—`.
  Unknown `--assessment` → ClickException exit 1. Default output is a rich table.
- `grc-automator risk-candidates ASSESSMENT_ID [--json]` — prints the provisional
  banner (CANDIDATE_NOTE) then the candidate table (or JSON with `--json`).
  Unknown assessment → ClickException exit 1.

The existing `risk` scoring command is unchanged.

## 8. Frontend (`src/web/static/`)

- Risk form: optional assessment select, treatment select (— undecided /
  mitigate / transfer / avoid / accept), treatment rationale input; a hidden
  control link set by the candidate flow, shown as a removable chip.
- Register table: Treatment column (badge; `undecided` styled distinctly) and
  Source column; empty-state colSpan updated.
- Summary hint line under the panel head, fed by `/api/risk-summary`.
- Candidate panel: assessment select → "Derive candidates" → candidate table
  with per-row "Add to register" that prefills the form (title/description/
  assessment/control link) and scrolls to it. The prefill toast states plainly
  that candidates carry no scores — the owner must choose likelihood/impact.

Dependency-free vanilla JS only (same `api()`, `cell()`, `badge()`, `toast()` helpers).

## 9. Tests (`tests/test_risk_register.py`)

Follows the test_soa.py conventions: module-scoped API fixture that clears
`src.web.app._state` before and after, env isolation via `GRC_DB_PATH`, CLI
tests via `monkeypatch.setenv` + CliRunner.

- Migration: legacy `risk_register` (raw SQL, pre-v0.7 columns) gains all four
  columns; idempotent on re-run; fresh DB has them from `create_all`.
- Engine: candidates carry `derived: True`, one per gap in severity order, no
  score fields, note constant present; `summarize` undecided/band/linked counts;
  `validate_treatment` accepts the four options + None, raises otherwise.
- API: round-trip of new fields; treatment vocabulary rejection (400);
  control_id-without-assessment (400); unknown assessment (400); control not in
  catalog (400); candidates endpoint shape + 404; risk-summary counts; PATCH
  full-replacement clears new fields; delete guard 409 then unlink → 204.
- CLI: `risks` table/JSON/filter; `risk-candidates` banner + JSON; unknown
  assessment exit 1.

## 10. Release checklist (v0.7.0)

1. Feature commit (engine, db, API, CLI, frontend, tests, README, this spec).
2. Version bump commit (`src/__init__.py` → 0.7.0).
3. Tag `v0.7.0`, push main + tag, `gh release create`.
4. NAS: `git pull`, `sudo -n docker compose up -d --build`, health check must
   return **0.7.0**; verify migration live (existing risk rows survive; new
   columns queryable; candidates endpoint 200 on the ISO demo assessment).