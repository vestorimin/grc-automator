# Compliance calendar — v0.19.0 specification

Feature #4 of the six-feature roadmap (risk heatmap → audit trail → evidence pack →
**compliance calendar** → PDPA breach module → policy hub). A human-recorded list of
recurring compliance obligations with computed upcoming-due dates, surfaced via a new
`grc calendar` CLI verb, `GET /api/calendar`, and a "Calendar" tab in the dashboard.

## 1. Goal

- Track recurring obligations (policy reviews, access reviews, DR tests, vendor
  reassessments, internal audits) with a recorded anchor date and cadence; the tool
  computes the next due date at read time.
- **Never fabricate dates.** The calendar shows only what humans recorded. There is no
  shipped obligation catalog — an empty calendar says "nothing recorded", never
  "nothing due". Framework catalogs carry no statutory deadlines, so none are inferred.
- Reuse established vocabulary: `corrective_actions.parse_due_date` (strict ISO
  YYYY-MM-DD), the overdue-computation spirit of `is_overdue`, and the audit-log
  pattern for change history.
- No new dependencies: stdlib `datetime` only; pure engine module, DB queries in the
  CLI/API layer (project pattern).

## 2. Data model — `obligations` table

New table in `src/models/db.py`; `create_all` handles it on every startup (fresh
table, no `_migrate` ALTER needed — same precedent as `servicenow_mappings`).

| Column | Type | Notes |
|---|---|---|
| `id` | Integer PK | |
| `title` | String(300), nullable=False | What the obligation is. |
| `description` | Text, nullable | Context; may cite a clause/section id factually. |
| `framework` | String(50), nullable | Free text (e.g. `iso27001`, `bnm-rmit`, `pdpa`) or NULL when not framework-specific. Not validated against the catalog — obligations are human records, not catalog entries. |
| `cadence` | String(20), nullable=False | `monthly` \| `quarterly` \| `semiannual` \| `annual` \| `biennial`. Validated at every write path. |
| `anchor_date` | Date, nullable=False | The recorded reference date from which cadence counts. Strict ISO via `parse_due_date`. NULL is impossible — an obligation without an anchor cannot compute anything, and inventing one would be fabrication. |
| `owner` | String(200), nullable | Recorded human act; never inferred. |
| `notes` | Text, nullable | Free text. |
| `created_at` / `updated_at` | DateTime | `utcnow_naive()` defaults, same as every other table. |

No status column: an obligation is recurring by definition — it does not "complete".
Completion of one occurrence is tracked as a corrective action if the org wants that;
the calendar itself has no lifecycle. (Documented in §6 honesty notes.)

## 3. Engine — `src/engines/calendar.py` (pure, no DB)

Same contract style as `corrective_actions.py`: vocabulary validation, date math,
projection into a document dict. All dates naive UTC (project convention).

### 3.1 Cadence vocabulary

```python
CADENCES = ("monthly", "quarterly", "semiannual", "annual", "biennial")
MONTH_STEPS = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12, "biennial": 24}
```

`validate_cadence(value)` — strip/lower, reject anything else with the full vocabulary
in the message (mirrors `validate_action_status`).

### 3.2 Next-due computation

`next_due(anchor: date, cadence: str, today: date) -> date`:

- Step the anchor forward by whole cadence months until the result is `>= today`.
- Month arithmetic clamps day-of-month (anchor 31 Jan + 1 month → 28/29 Feb; +12
  months → same day next year, clamped for leap years). Implemented with a small
  `_add_months` helper — no `dateutil`, stdlib only.
- If the anchor is already in the future, the anchor itself is the next due date
  (nothing is skipped; an obligation recorded for next month is upcoming, not overdue).

### 3.3 Overdue semantics

An obligation whose computed next-due is `< today` **cannot happen** — `next_due`
always returns a date `>= today`. This is the key honesty difference from corrective
actions: actions have recorded due dates that can pass; obligations recompute, so
they never silently go stale. The calendar therefore reports `overdue: 0` always, and
the payload says so explicitly (`"overdue_note": "obligations recompute forward; an
obligation is never overdue, only upcoming"`). No fabricated staleness.

### 3.4 Document shape

`calendar_document(obligations: list[dict], today: date) -> dict`:

```json
{
  "generated_at": "<UTC ISO seconds>",
  "summary": {
    "total": 5,
    "by_cadence": {"monthly": 1, "quarterly": 2, "semiannual": 0, "annual": 2, "biennial": 0},
    "overdue": 0,
    "next_30_days": 2,
    "next_90_days": 4
  },
  "rows": [ { "id", "title", "framework", "cadence", "anchor_date", "owner",
              "next_due", "days_until_due", "in_window" } ],
  "disclaimer": "<standard working-draft disclaimer>"
}
```

- `rows` sorted by `next_due` ascending, then `id` (deterministic).
- `days_until_due = (next_due - today).days`; `in_window` = true when
  `days_until_due <= 30` (the dashboard's "upcoming" highlight threshold).
- `by_cadence` always lists all five cadences with zero counts (same spirit as
  `summarize`'s `by_status`).

## 4. CLI — `grc calendar`

```
grc calendar [--json] [--window DAYS]
```

| Option | Behaviour |
|---|---|
| `--json` | Raw document JSON (same convention as `risks`/`actions`). |
| `--window` | Positive int, days ahead to include (default 90). Rows beyond the window are omitted from the table but still counted in `summary.total`. |

- Table columns: Due | Days | Title | Cadence | Framework | Owner. Overdue column is
  not shown — §3.3 makes it structurally always zero; the summary line states this.
- Empty calendar prints "No obligations recorded." plus the honesty note that the tool
  never infers statutory deadlines. Exit 0 either way.

## 5. Web API

| Method + path | Behaviour |
|---|---|
| `GET /api/calendar` | Full document (§3.4). No window param — the dashboard decides what to highlight. |
| `POST /api/calendar/obligations` | Create. Body: `title` (required, ≤300), `description`, `framework` (≤50), `cadence` (required, vocabulary), `anchor_date` (required, strict ISO), `owner` (≤200), `notes`. Audit-log entry `created` / entity_type `obligation`. |
| `PATCH /api/calendar/obligations/{id}` | Full-replacement semantics (same as risks/actions/vendors): omitted fields reset to null/default. Validation runs before the existence check (§API-audit precedent). 404 when missing. Audit-log `updated`. |
| `DELETE /api/calendar/obligations/{id}` | Delete; audit-log `deleted`. Idempotent-safe (404 on second delete, consistent with other deletes). |

Request models mirror column widths via `Field(max_length=...)` (F5 precedent);
over-long input → standard FastAPI 422. `cadence`/`anchor_date` validated by the
engine functions before persist; bad values → 400 with the vocabulary in the message.

Audit-log entity-type vocabulary gains `obligation` (documented in the audit-trail
spec's table and in `src/web/app.py`'s payload builder).

## 6. Honesty notes (pinned in tests)

1. **No shipped obligation catalog.** The calendar starts empty; nothing is inferred
   from frameworks. Statutory deadlines are never fabricated — PDPA/RMIT clause ids may
   appear in `description` as factual references, but no date is attached to them by
   the tool.
2. **Anchor dates are recorded acts.** Required at create time; the tool never guesses
   one. An obligation with no anchor cannot exist (column is NOT NULL).
3. **Next-due is computed, never stored.** `next_due`/`days_until_due` are read-time
   derivations; the DB holds only anchor + cadence. Same spirit as the overdue flag in
   corrective actions.
4. **No overdue state.** §3.3 — recomputation makes staleness structurally impossible;
   the payload says so rather than showing a misleading zero.
5. **Empty ≠ compliant.** An empty calendar is displayed as "nothing recorded", never
   as "no obligations" or "all clear".

## 7. Dashboard — "Calendar" tab

- New tab button after "Risk" (group: operations), `role="tab"` + `aria-selected` per
  the L-5 pattern; all mutation handlers wrapped in `withBusy`.
- Panel: summary strip (total, next-30-days count, cadence breakdown), then a table of
  obligations sorted by next due. Rows within 30 days get a highlight class; the
  "overdue" concept is not rendered — instead a one-line note explains §3.3.
- Create/edit form: title, description, framework, cadence (select with the five
  values), anchor date (date input), owner, notes — every API field travels in the
  body so full-replacement editing never silently clears description. Delete button
  per row (idempotent guard skipped per M-4 precedent).
- Empty state: "No obligations recorded — add one below." plus the §6.5 note. No
  fabricated sample rows in the live UI (demo seeding is separate, §8).

## 8. Demo seed

`demo-seed` gains three fictional obligations (labelled demo via `DEMO_NOTE`), all with
anchor dates in the past so they compute to upcoming dues:

1. "Information security policy review" — annual, framework `iso27001`.
2. "Privileged access review" — quarterly, framework NULL (internal practice).
3. "TPSA reassessment of critical vendors" — semiannual, framework `bnm-rmit`.

Seed guard follows the existing pattern: fails if the demo obligation titles already
exist; nothing written unless every input validates first. The NAS workspace is NOT
re-seeded (existing data preserved); the new obligations appear only on fresh seeds.

## 9. Tests

- Engine: cadence vocabulary rejection; `next_due` month-clamping (31 Jan + monthly →
  Feb clamp; leap-year annual); future anchor returns anchor; document shape (all five
  cadences in `by_cadence`, sorted rows, window counts).
- CLI: table render, `--json`, empty-calendar message, `--window` filtering.
- API: create/patch/delete round-trip with audit entries; vocabulary + date validation
  (400 before existence check); 404 on unknown id; max_length 422; full-replacement
  semantics (omitted owner resets to null).
- Demo seed: three obligations present after seed; guard fires on re-seed.

## 10. Out of scope (deliberate)

- No statutory-deadline catalog (would require fabricating or sourcing legal dates —
  the honesty invariant forbids it; PDPA breach duties are feature #5's domain).
- No recurrence completion tracking (occurrence-level tracking belongs to corrective
  actions, which already exist).
- No calendar export (evidence pack can add a section later if wanted; v0.19.0 keeps
  the pack untouched).
- No reminders/notifications — the app has no scheduler; `grc calendar` is meant to be
  run from cron/Task Scheduler by the operator (same stance as probe runs, cli.py:938).