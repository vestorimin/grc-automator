# Policy hub - v0.22.0 specification

Feature #6 of 6 on the roadmap (named in `docs/specs/audit-trail.md`,
`evidence-pack.md`, and `compliance-calendar.md`). A register of the
organisation's information-security policy documents with lifecycle tracking:
recorded status, approval, review history, and read-time derived review state.

The hub complements the compliance calendar: obligations track recurring
*duties* ("review the policy set annually"); policies track the *documents*
those duties govern. The factual anchor is ISO/IEC 27001:2022 Annex A control
A.5.1 (policies for information security - defined, maintained, reviewed,
approved by management). The hub records what exists; it never claims that
recording a policy satisfies a control.

Design stance (same as obligations and incidents): a standalone register, not
assessment-scoped; every field is a human-recorded act; derivations happen at
read time and are labelled as derived. No new dependencies - stdlib engine,
existing SQLAlchemy/FastAPI/pydantic wiring, dependency-free dashboard tab.

## 1. Goal

- Track policy documents as records: title, scope summary, status, owner,
  approval date, review history, optional review cadence, and an optional
  free-text control reference (e.g. `A.5.1`) as a factual pointer.
- Derive per-policy review state at read time: next review due, overdue flag,
  days overdue - computed from recorded review history, never stored.
- Surface the register in the CLI (`grc policies`), the web API, and a new
  dashboard tab; seed three fictional demo documents.
- Extend the audit-trail entity vocabulary with `policy` (ten entity types).

## 2. Data model - `policies` table

New table in `src/models/db.py`, created by `create_all` with all columns - no
`_migrate` entry needed (column migrations exist only for tables that predate
a release; this table is new in v0.22.0).

```python
class Policy(Base):
    """A human-recorded information-security policy document (v0.22.0)."""

    __tablename__ = "policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)      # scope/purpose summary
    status: Mapped[str | None] = mapped_column(String(20))     # draft|approved|retired|NULL=unrecorded
    owner: Mapped[str | None] = mapped_column(String(200))     # role name, recorded
    control_ref: Mapped[str | None] = mapped_column(String(50))  # free-text pointer; not catalog-validated
    approved_on: Mapped[date | None] = mapped_column(Date)     # recorded act
    last_reviewed_on: Mapped[date | None] = mapped_column(Date)  # recorded act; review anchor
    review_cadence: Mapped[str | None] = mapped_column(String(20))  # calendar vocabulary or NULL
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)
```

Field rationale and honesty notes:

- `title` NOT NULL - required on every write, same as obligations/incidents.
- `status` is four-state: `draft | approved | retired`, plus literal NULL =
  *unrecorded*. There is no default: coercing an unrecorded status to `draft`
  would fabricate a lifecycle state nobody recorded. Blank/whitespace input
  normalises to NULL (form-friendly), mirroring `validate_harm_assessment`.
- `control_ref` is free text, never validated against the framework catalogs
  (same stance as obligations' `framework`). It is a factual pointer only -
  no cross-framework matching, no enforcement, no compliance claim.
- `approved_on` and `last_reviewed_on` are recorded acts; both may be NULL.
  A draft legitimately has no approval date yet; the register surfaces that
  rather than estimating one.
- `review_cadence` reuses the calendar vocabulary (`monthly|quarterly|
  semiannual|annual|biennial`) or NULL = no cadence recorded. The vocabulary
  lives in one place: `src/engines/calendar.py` exports it; the policy engine
  imports it rather than duplicating the tuple.

## 3. Engine - `src/engines/policies.py` (pure, no DB)

Same contract style as `calendar.py`/`incidents.py`: validate vocabulary,
parse recorded dates, derive review state at read time, project rows into a
document dict. The renderer lives in the CLI/API.

### 3.1 Status vocabulary

```python
STATUSES = ("draft", "approved", "retired")

def validate_status(value: str | None) -> str | None:
    ...
```

Mirrors `incidents.validate_harm_assessment`: `None` -> `None`; blank/
whitespace -> `None` (unrecorded, never defaulted); strip/lower; invalid ->
`ValueError` naming the vocabulary. Pinned in tests.

### 3.2 Dates and cadence

- `parse_optional_date(value, field) -> date | None`: strict ISO YYYY-MM-DD
  (own `_DATE_RE`, same convention as `calendar._ANCHOR_RE` /
  `incidents._DATE_RE` - engines stay independent); `None`/blank -> `None`
  (not recorded, distinct from invalid input); unparseable -> `ValueError`.
- Cadence validation: `validate_cadence_optional(value) -> str | None` -
  `None`/blank -> `None`; otherwise delegates to the same vocabulary as the
  calendar (`CADENCES` imported from `calendar.py`), invalid -> `ValueError`.

### 3.3 Review-state derivation - honest overdue (contrast with the calendar)

The key design decision, and the reason this module is not just another
calendar view:

- An obligation's anchor is an arbitrary reference date, so the calendar
  steps forward until the due date is in the future - obligations are never
  overdue (§3.3 of compliance-calendar.md).
- A policy's `last_reviewed_on` is a *meaningful recorded act* - the day the
  review actually happened. So the next review due is a **single step**
  forward: `advance_once(last_reviewed_on, review_cadence)`. If that date is
  in the past, the review is honestly overdue until a human records a new
  review (which updates `last_reviewed_on`). Stepping forward would hide a
  missed review - dishonest for document lifecycle. Pinned in tests.

To avoid duplicating the month-clamp arithmetic, `calendar.py` gains one
additive public helper:

```python
def advance_once(anchor: date, cadence: str) -> date:
    """One whole-cadence step forward from the anchor (no today comparison)."""
```

`next_due` is refactored to loop over `advance_once` - identical semantics,
existing calendar tests pin the behaviour.

Derivation rule for one policy row (all inputs recorded acts):

| Condition | `next_review_due` | `review_overdue` | `days_overdue` |
|---|---|---|---|
| status == `approved` AND `last_reviewed_on` AND `review_cadence` all recorded, due < today | ISO date of due | `True` | `(today - due).days` |
| same but due >= today | ISO date of due | `False` | `None` |
| any of the three inputs missing, or status not `approved` | `None` | `False` | `None` |

The gate on `status == "approved"` is a documented derivation rule, not a
fabrication: a draft has no approval to review against, and an unrecorded
status means the tool cannot know whether review applies. Retired policies
keep their recorded data visible; the dashboard shows status and review state
as separate badges so nothing is conflated.

### 3.4 Document shape

```python
def policy_document(policies: list[dict], today: date | None = None) -> dict:
```

Rows accept `date` instances or ISO strings (coerced like incidents). Each row
carries its recorded fields plus the derived `next_review_due`,
`review_overdue`, `days_overdue`. Sort order (deterministic): overdue first
(most days overdue), then upcoming by `next_review_due`, then rows without a
derivable review state alphabetically by title, tie-break on id.

```python
{
    "generated_at": "...Z",            # UTC, Z suffix - engine convention
    "summary": {
        "total": int,
        "by_status": {"draft": n, "approved": n, "retired": n, "unrecorded": n},  # zero-filled
        "review_overdue": n,
    },
    "rows": [...],
    "disclaimer": (
        "Generated working draft: ... Policies are recorded human acts; review-due "
        "dates are computed from recorded review history and cadence, never inferred. "
        "Recording a policy here does not assert control compliance - assessment "
        "control states remain the authoritative record."
    ),
}
```

## 4. CLI - `grc policies [--json]`

Mirrors `incidents_command`: `init_db()` (idempotent create_all), query all
policies ordered by id, build payloads, run the engine with today's UTC date,
render.

- Table columns: Title, Status, Owner, Approved, Last reviewed, Cadence,
  Next review due, Review state. Derived cells are marked as computed in the
  column headers/captions (captions match visuals).
- Empty state: "No policies recorded." plus a line stating the tool records
  policy documents as they are approved and reviewed - it never drafts or
  infers them.
- `--json` prints the full engine document.

## 5. Web API

Pydantic input model, reused for PATCH with full-replacement semantics:

```python
class PolicyIn(BaseModel):
    title: str = Field(max_length=300)          # required on every write
    description: str | None = None
    status: str | None = None                   # draft|approved|retired|null/blank=unrecorded
    owner: str | None = Field(default=None, max_length=200)
    control_ref: str | None = Field(default=None, max_length=50)
    approved_on: str | None = None              # ISO YYYY-MM-DD or null
    last_reviewed_on: str | None = None         # ISO YYYY-MM-DD or null
    review_cadence: str | None = None           # calendar vocabulary or null/blank
    notes: str | None = None
```

Omitted optional fields reset to null on PATCH (same as RiskIn/ObligationIn/
IncidentIn). Oversized title/control_ref hit Pydantic caps -> standard 422.

`_validate_policy_input(payload) -> dict`: blank title -> 400; engine-validates
status, cadence, and both dates before any DB work (`ValueError` -> 400 with
the vocabulary in the message). Runs **before** the existence check on PATCH
(§API-audit precedent): a bad payload is rejected even for an unknown id.

Endpoints:

| Method | Path | Behaviour |
|---|---|---|
| GET | `/api/policies` | Engine document (today = UTC date) |
| POST | `/api/policies` | 201; audit `created`, entity_type `policy` |
| PATCH | `/api/policies/{id}` | Full replacement; validation before 404; no-op writes write no audit; audit `updated` with `_fmt_change` diff |
| DELETE | `/api/policies/{id}` | 204; audit `deleted` |

Audit-trail entity vocabulary extends from nine to ten: assessment,
control_state, risk, corrective_action, vendor, vendor_response, probe_target,
obligation, incident, **policy**. The `AuditLog` docstring is updated; the
vocabulary pin lives in `tests/test_policy_hub.py` (each feature pins its own
entity_type in its own test file, per precedent).

## 6. Honesty notes (pinned in tests)

1. **No shipped policy catalog or template text.** The tool records documents;
   it never drafts policy content. There is no `frameworks/policies.yaml` and
   the empty-state message says "record", not "seed". Pinned via the empty-DB
   CLI test and DEMO_NOTE on every seeded row.
2. **NULL stays NULL.** Unrecorded status displays as unrecorded (never
   defaulted to draft); missing approval/review dates display as not recorded,
   never estimated. Pinned in engine + API tests.
3. **Review-overdue is derived and labelled.** Computed from recorded
   `last_reviewed_on` + cadence with a single step (a missed review stays
   missed until a human records a new one); the document disclaimer states the
   derivation. Pinned: 2024-01-15 + annual viewed on 2026-12-25 yields due
   2025-01-15 and overdue - not a stepped-forward 2027 date.
4. **`control_ref` is a factual pointer only** - no catalog validation, no
   cross-framework matching, no claim that recording a policy satisfies a
   control.
5. **No automatic linkage to assessment control states.** The hub never writes
   to `control_states`; assessments remain the authoritative compliance record.
6. **Timestamp conventions.** DB uses `utcnow_naive()`; API serialises
   `.isoformat(timespec="seconds")` (no tz suffix); engine `generated_at`
   uses the `Z` suffix.

## 7. Dashboard - "Policy Hub" tab

- Sidebar button in the Work group, after Calendar and before Incidents
  (policies sit next to the policy-review obligations they relate to). Icon:
  document variant matching the existing inline-SVG style. Label "Policy Hub".
- Table columns mirror the CLI; status badge (`draft` neutral, `approved`
  green, `retired` grey, unrecorded dashed) and a separate review-state badge
  ("Review overdue - N days", "Due YYYY-MM-DD", or em-dash when not
  derivable). Derived values carry a tooltip/caption marking them computed -
  captions match visuals.
- Add/edit modal following the incidents pattern: same fields and caps; the
  status select includes an empty option labelled "Not recorded".
- `ensureTabData` re-fetches on every activation (review state depends on
  today's date, so a cached view would misrepresent urgency) - same rationale
  as calendar/incidents.
- Reuses existing badge/table/modal CSS; no new dependencies; CSP-safe (class
  toggles only, no inline style writes).

## 8. Demo seed

`_demo_policy_rows()` in `src/cli.py`, three fictional documents (DEMO_NOTE in
every row's notes), deterministic states for any run date after mid-2026:

1. **Information security policy** - `approved`, owner "Security Team",
   control_ref `A.5.1` (the factual policies control), approved_on 2025-03-01,
   last_reviewed_on 2025-04-20, cadence annual. Next due 2026-04-20 ->
   **overdue** whenever run after that date. The review date deliberately
   matches the demo obligation "Information security policy review" anchor -
   the same recorded act visible in two modules (fictional demo data).
2. **Acceptable use policy** - `approved`, owner "Head of IT Operations",
   control_ref NULL (no mapping invented), last_reviewed_on 2026-06-15,
   cadence annual -> due 2027-06-15, **upcoming**.
3. **Data classification standard** - `draft`, owner NULL, all dates/cadence
   NULL -> demonstrates the draft state and the derivation gate (no review
   state computed).

Seeding validates every row through the engine functions before insert (same
as incidents validating harm assessments). The `demo-seed` docstring gains
"three policy-hub documents".

## 9. Tests

`tests/test_policy_hub.py` (new), plus additive blocks in existing files:

- **Engine**: status vocabulary (incl. blank -> None, invalid -> ValueError);
  optional-date parsing (blank -> None, invalid -> ValueError); cadence
  optional validation; derivation gate (approved + all inputs -> derived;
  draft/unrecorded/missing input -> None); single-step overdue math (the §6.3
  pin); due == today is not overdue (strict `<`); document shape (zero-filled
  `by_status` incl. `unrecorded`, sort order, disclaimer, Z-suffix).
- **Calendar additive**: `advance_once` unit tests (single step, month clamp,
  leap-year) - the helper is new public surface in a shipped module.
- **CLI**: empty-state message; table renders derived badges; `--json` valid.
- **API**: CRUD happy paths; validation-before-404 (bad status on unknown id
  -> 400, not 404); full-replacement reset (omitted fields -> null); no-op
  PATCH writes no audit; audit entries with entity_type `policy` for
  created/updated/deleted; 422 on oversized title/control_ref; blank status
  persists as NULL.
- **Demo seed**: three policies with exact statuses/dates; row 1 overdue and
  row 3 gate-blocked deterministically under a fixed UTC test date; DEMO_NOTE
  present on all rows.
- **Honesty pins**: §6 items 2, 3, 5 (NULL stays NULL; single-step overdue;
  hub never writes control_states).

Baseline: 551 passed; the new file and additive blocks keep the suite green.

## 10. Out of scope (deliberate)

- Policy document storage, upload, or attachment - records only, like every
  other module here.
- Policy text generation, templates, or a shipped starter corpus.
- Automatic linkage to assessment control states or per-assessment scoping.
- Approval workflows, multi-step sign-off, or version history/diffing.
- Retention, archival, or pruning of policy records (same stance as the audit
  trail and evidence pack).
- RBAC/multi-user attribution - no auth in the app; audit entries record what
  changed and when, never a fabricated actor.