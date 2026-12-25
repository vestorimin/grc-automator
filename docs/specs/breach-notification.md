# PDPA breach notification — v0.20.0 specification

Feature #5: record personal-data-breach incidents, track the two notification
duties under PDPA 2010 s12B (Commissioner and data subjects), and compute
guideline-derived deadlines at read time. Spec-first, like every prior feature.

Grounding (paraphrased — section/paragraph IDs are factual; no verbatim
statutory text):

- **Statute**: Personal Data Protection Act 2010 (Act 709), s12B (inserted by
  A1727; in force 1 Jun 2025 per P.U.(B) 522/2024). s12B(1): a controller with
  reason to believe a personal data breach occurred must notify the Commissioner
  **as soon as practicable**, in the manner and form determined by the
  Commissioner. s12B(2): where the breach causes or is likely to cause
  significant harm to data subjects, the controller must notify them **without
  unnecessary delay**. s12B(3): contravention of s12B(1) is an offence — fine
  not exceeding RM250,000 and/or imprisonment not exceeding 2 years. (The
  RM1,000,000 / 3-year figures apply to personal-data-protection-principle
  contraventions under s5(2), **not** to s12B — the module must never conflate
  them.)
- **Guideline**: JPDP *Personal Data Protection Guideline DBN (Data Breach
  Notification)* v1.0, issued 25 Feb 2025. §6.1: notify the Commissioner as
  soon as practicable and **no later than 72 hours**; §6.2 examples run the
  clock from when the controller is informed/detects/confirms (awareness).
  §9.1: notify data subjects **no later than 7 days** after the initial
  Commissioner notification. §7.5: incomplete information may be phased within
  **30 days**. §5.2–5.3: significant-harm criteria; "significant scale" = more
  than 1,000 affected data subjects.

The statute contains **no numeric deadlines**; the numbers come from the
guideline. Every deadline this module shows is labelled *guideline-derived* and
never presented as statutory text. That distinction is the feature's core
honesty contract (§6).

## 1. Goal

Give an operator a single place to record breach incidents and see, per
incident: which notification duties are outstanding, what the guideline-derived
deadlines are (computed from recorded awareness/notification acts), what is
overdue, and where a decision (harm assessment) has not yet been made. The tool
tracks and computes; it never notifies, never classifies severity automatically,
and never fabricates dates, counts, or outcomes.

## 2. Data model — `incidents` table

Fresh table via `create_all` (no migration precedent needed, same as
`obligations`). Columns:

| Column | Type | Notes |
|---|---|---|
| `id` | Integer PK | |
| `title` | String(300) NOT NULL | short summary of the incident |
| `description` | Text nullable | free-form record of what happened |
| `occurred_on` | Date nullable | recorded act — date of the breach itself; often approximate, may be unknown |
| `became_aware_on` | Date nullable | recorded act — when the controller was informed/detected/confirmed (guideline §6.2 examples). **The computation anchor.** |
| `harm_assessment` | String(20) nullable | `significant_harm` \| `no_significant_harm` \| NULL = undecided (tri-state, literal NULL — never defaulted) |
| `data_subjects_affected` | Integer nullable | recorded count only; never estimated or fabricated |
| `notified_commissioner_on` | Date nullable | recorded act — date the Commissioner notification was made |
| `notified_subjects_on` | Date nullable | recorded act — date data subjects were notified |
| `owner` | String(200) nullable | who is handling it (role or org; no fabricated individuals) |
| `notes` | Text nullable | |
| `created_at` / `updated_at` | DateTime | `utcnow_naive()` defaults, as everywhere else |

**No status column** (same reasoning as `obligations`): recorded notification
acts *are* the state; per-channel state is derived at read time by the engine.
An incident does not "complete" — its duties are met or they are not, and the
recorded dates say which.

All four date columns store `date` (day granularity). Rationale in §3.2: the
guideline's 72-hour and 7-day windows land on a deterministic calendar day
regardless of time-of-day, so date granularity is exact, not an approximation.

## 3. Engine — `src/engines/incidents.py` (pure, no DB)

Pure functions only; mirrors `calendar.py` structure.

### 3.1 Harm vocabulary

```python
HARM_ASSESSMENTS = ("significant_harm", "no_significant_harm")

def validate_harm_assessment(value: str | None) -> str | None:
    # None -> None (undecided). Blank/whitespace -> None (form-friendly;
    # documented, pinned in tests). Otherwise strip/lower; must be in the
    # vocabulary or raise ValueError with the vocabulary in the message
    # (mirrors risk_register.validate_treatment).
```

Tri-state honesty: NULL means **undecided** — the assessment has not been made.
It is never coerced to `no_significant_harm`, and downstream logic treats it as
"decision pending", not as "no duty".

### 3.2 Date parsing and the day-granularity argument

`parse_date(value, field)` — strict ISO `YYYY-MM-DD` via `date.fromisoformat`
plus a format guard (rejects non-ISO strings that `fromisoformat` would accept);
`None` passes through as `None`. Bad input raises `ValueError` naming the field.

**Why dates suffice for hour-based windows**: 72 hours from any moment on day D
always falls on day D+3 (00:00 + 72h = 00:00 on D+3; 23:59 + 72h = 23:59 on
D+3). Same for 7 days → D+7. So `aware_date + timedelta(days=3)` is the exact
deadline *date* under either reading of time-of-day, and the module can show
"no later than <date>" without storing times it does not have.

### 3.3 Per-channel state machine (derived at read time, never stored)

**Commissioner channel** — computed whenever `became_aware_on` is recorded,
*regardless of harm assessment*: the s12B(1) statutory text contains no
significant-harm gate (the guideline's §5.1 framing is context, not a computed
rule — see §6 note 3).

| Condition | State | Extra fields |
|---|---|---|
| `notified_commissioner_on` recorded | `notified` | `due_date: None`, shows the recorded date |
| aware recorded, not notified, `aware + 3d < today` | `overdue` | `due_date`, `days_overdue` |
| aware recorded, not notified, deadline ≥ today | `pending` | `due_date`, `days_left` |
| awareness not recorded | `unanchored` | note: window cannot be computed — record awareness |

**Subjects channel** — gated by the recorded harm assessment (matches s12B(2)),
but a recorded act always wins: if subjects were notified, the state is
`notified` regardless of the assessment (precautionary notification is possible):

| Condition | State | Extra fields |
|---|---|---|
| `notified_subjects_on` recorded | `notified` | shows recorded date — act wins over assessment state |
| `harm_assessment` is NULL | `undecided` | "assessment not made" — duty cannot be evaluated yet |
| `no_significant_harm` | `not_required` | per the recorded assessment (guideline §8.1 gate) |
| `significant_harm`, Commissioner notified, not yet notified subjects | `pending`/`overdue` | due = `notified_commissioner_on + 7d` (§9.1) |
| `significant_harm`, Commissioner **not** notified | `awaiting_commissioner` | the §9.1 window opens only after the initial notification |

**Significant-scale flag**: if `data_subjects_affected` is recorded and > 1000,
the row carries `significant_scale: True` plus a note referencing the guideline
§5.2/§5.3 threshold (>1,000 subjects) — labelled guideline-derived, computed
only from a recorded count, never inferred.

### 3.4 Document shape

```python
def incident_document(incidents: list[dict], today: date | None = None) -> dict:
    # today defaults to datetime.now(timezone.utc).date() (project convention)
    return {
        "generated_at": ...,          # UTC, "Z" suffix (engine convention)
        "rows": [ ... ],              # stored fields + derived per-channel state
                                       # ("rows" key matches calendar/soa documents)
        "summary": {
            "total": int,
            "overdue_notifications": int,   # incidents with ≥1 overdue channel
            "pending_notifications": int,
            "harm_undecided": int,
        },
        "notes": [ ... ],             # honesty notes (§6) — always present,
                                      # even for an empty list
    }
```

Empty list → `incidents: []`, zeroed summary, and the notes still state:
*nothing recorded — this is not a statement that no breaches have occurred.*

## 4. CLI — `grc incidents [--json]`

- Table columns: `Title | Harm | Commissioner | Subjects | Aware`. States render
  as short text (`notified 2025-10-04`, `overdue by 5d`, `due in 2d`,
  `unanchored`, `assessment not made`, …); overdue rows are marked with an
  `OVERDUE` text token (no colour in CLI).
- Sorted like the dashboard: overdue first (most overdue first), then pending
  (soonest deadline first), then unanchored/undecided last.
- Empty → prints `No incidents recorded.` plus the honesty note; exit 0 either
  way (same contract as `grc calendar`).
- `--json` dumps the engine document verbatim.
- No window/filter flags in v0.20.0 — the list is small by nature; the
  dashboard handles sorting and emphasis.

## 5. Web API

Input model `IncidentIn` (reused for PATCH, full-replacement semantics):

```python
class IncidentIn(BaseModel):
    title: str = Field(max_length=300)                      # required
    description: str | None = None
    occurred_on: str | None = None                          # ISO date or null
    became_aware_on: str | None = None                      # ISO date or null
    harm_assessment: str | None = None                      # vocabulary or null/blank
    data_subjects_affected: int | None = Field(default=None, ge=0)
    notified_commissioner_on: str | None = None
    notified_subjects_on: str | None = None
    owner: str | None = Field(default=None, max_length=200)
    notes: str | None = None
```

Endpoints (four, following the calendar pattern):

| Endpoint | Behaviour |
|---|---|
| `GET /api/incidents` | engine document over all rows |
| `POST /api/incidents` (201) | validate harm vocabulary + dates via engine **before** persist (bad values → 400 with vocabulary/format in message, mirroring obligation cadence validation); audit `created` / entity_type `incident`: `recorded incident '{title}'` (+ awareness date when present) |
| `PATCH /api/incidents/{id}` | full replacement — required/omitted-field semantics identical to obligations: omitted optional fields reset to null; validation runs **before** the 404 existence check; `_fmt_change` diffs so a no-op PATCH writes no audit row |
| `DELETE /api/incidents/{id}` | audit `deleted`: `deleted incident '{title}'`; second delete → 404 |

Validation error paths: oversized title / negative count → standard FastAPI 422
(`Field(max_length=...)`, `ge=0`); bad harm value or bad date string → 400 from
the engine validator (same split as obligations).

Audit-log entity-type vocabulary grows to **nine**: assessment, control_state,
risk, corrective_action, vendor, vendor_response, probe_target, obligation,
**incident**. Update both `docs/specs/audit-trail.md` §vocabulary and the
`AuditLog` docstring in `src/models/db.py` — note the docstring currently omits
`obligation` (a v0.19.0 documentation gap); fix it in this feature's commit.

## 6. Honesty notes (pinned in tests)

The document's `notes` array always carries these statements (paraphrased, IDs
factual):

1. **Statutory vs guideline labelling.** The statutory standard is qualitative —
   "as soon as practicable" (s12B(1)) and "without unnecessary delay" (s12B(2));
   the numeric deadlines (72 hours §6.1, 7 days §9.1, 30-day phasing §7.5) are
   **guideline-derived** (JPDP DBN v1.0) and are labelled as such everywhere
   they appear. No guideline number is ever presented as statutory text.
2. **Undecided is literal.** `harm_assessment` NULL means the assessment has not
   been made; it is never defaulted to "no significant harm", and the subjects
   channel shows "assessment not made" until a human decides.
3. **No gate on the Commissioner channel.** The s12B(1) text conditions nothing
   on harm significance, so the Commissioner window is computed whenever
   awareness is recorded, even when the recorded assessment is
   `no_significant_harm`. The guideline's §5.1 framing (notification required
   only where significant harm is caused or likely) is shown as context, not as
   a computed suppression rule.
4. **Recorded acts only.** Awareness, occurrence, and both notification dates
   are recorded acts — the tool never guesses when anything happened.
   `data_subjects_affected` appears only when recorded; the significant-scale
   flag fires only from a recorded count > 1,000.
5. **Empty ≠ no breaches.** An empty incident list means nothing recorded, never
   "no breaches have occurred" and never "nothing is due".
6. **Penalty figures stay un-conflated.** The note states the s12B(3) penalty
   (fine ≤ RM250,000 and/or imprisonment ≤ 2 years for contravening s12B(1))
   and keeps it distinct from the s5(2) principle-contravention penalties
   (RM1,000,000 / 3 years). Tests pin that both figures appear with their
   correct section attributions.
7. **Overdue is derived.** Overdue/pending states are computed against today
   (UTC date) from recorded anchors and labelled as derived; `days_overdue` may
   be any positive integer — the tool does not cap or soften it.

## 7. Dashboard — "Incidents" tab

- New tab in the **Work** group, after Calendar: `data-tab="incidents"`,
  `role="tab"` + `aria-selected`, icon + label "Incidents".
- Data re-fetched on every tab activation via `ensureTabData` (never cached),
  same as calendar.
- **Summary strip**: total / overdue notifications / pending / harm undecided.
- **Table** sorted by urgency (overdue first, then pending by soonest deadline,
  then unanchored/undecided). Columns: title, harm badge, commissioner chip,
  subjects chip, aware date, owner, edit/delete actions.
  - Harm badges: `.badge.harm-significant` (red tint), `.badge.harm-none`
    (neutral), undecided renders a neutral "Undecided" badge — never blank.
  - Channel chips reuse the neutral `badge()` style; overdue rows get a new
    `.overdue-row` CSS class (red tint) as the only attention cue, mirroring
    calendar's `.due-soon` restraint. Pending chips show `due in Nd` /
    `overdue by Nd` text — no colour beyond the row tint.
  - Significant-scale rows carry a small "guideline §5.3" marker next to the
    recorded count.
- **Notes block** under the table: the statutory-vs-guideline distinction and
  the empty-state meaning, in plain language.
- **Create/edit form**: title, description, occurred date, aware date, harm
  select (options: *Undecided* (value null) / *Significant harm* / *No
  significant harm*), affected-subjects number, both notification dates, owner,
  notes. Every field is present in the edit form so full-replacement PATCH never
  silently clears anything (same discipline as the calendar form). Mutations
  wrapped in `withBusy`.
- Empty state: "No incidents recorded — add one below." plus the honesty note.
- CSP-safe: CSSOM style writes only, no inline style attributes; all new styles
  live in `styles.css`.

## 8. Demo seed

Three fictional incidents appended to `grc demo-seed`, each carrying `DEMO_NOTE`
in `notes`; title-existence guard aborts before any write (same pattern as
obligations). Fixed past dates — deterministic, and #2 is intentionally overdue
whenever it is run (it demonstrates the overdue state; the DEMO_NOTE labels it
fictional):

1. **"Customer records exposed via misconfigured cloud bucket"** — occurred
   2025-10-02, aware 2025-10-03, harm `significant_harm`, 1,200 subjects
   affected (fires the significant-scale flag), Commissioner notified
   2025-10-04, subjects notified 2025-10-08. Owner None. *Complete case: both
   channels notified.*
2. **"Unencrypted laptop with staff records lost in transit"** — occurred
   2026-01-14, aware 2026-01-15, harm NULL (undecided), no notifications, owner
   `DEMO_ORG_DEFAULT`. *Demonstrates overdue Commissioner window + undecided
   harm.*
3. **"Suspected phishing compromise — under investigation"** — all dates NULL,
   harm NULL, owner None. *Demonstrates the unanchored state: nothing can be
   computed until awareness is recorded.*

NAS workspace is **not** re-seeded (obligations precedent: the live workspace
stays as-is).

## 9. Tests

`tests/test_pdpa_incidents.py` (~+30) plus demo-seed additions in
`tests/test_demo_seed.py` (~+5):

- **Engine**: vocabulary validation (valid / invalid / None / blank → None);
  `parse_date` strictness (rejects `2025-1-2`, non-ISO, garbage); deadline math
  (+3d / +7d exactness incl. the day-granularity argument); every state-machine
  branch (notified / pending / overdue / unanchored; undecided / not_required /
  awaiting_commissioner / notified subjects); significant-scale flag on/off at
  the 1,000 boundary; summary counts; notes present for empty and non-empty.
- **Honesty pins**: note 1 (both "as soon as practicable" *and* "72 hours" with
  distinct guideline labelling), note 6 (RM250,000/2-years attributed to s12B(3);
  RM1,000,000/3-years attributed to s5(2) — never swapped), note 2 (NULL harm →
  "assessment not made", never "not required"), note 5 (empty-list wording).
- **CLI**: empty state text + exit 0; table renders states and OVERDUE token;
  `--json` shape matches the engine document.
- **API**: GET document; POST 201 + audit `created`/`incident`; 400 on bad harm
  value and bad date string; 422 on negative count and oversized title; PATCH
  full-replacement (omitted → null), no-op writes no audit, validation before
  404; DELETE audit + second-delete 404.
- **Demo seed**: three incidents present with DEMO_NOTE; guard aborts when a
  title already exists; #2 computes overdue against TODAY; #1 shows both
  channels notified and the significant-scale flag.

Version test stays dynamic (`== __version__`) — adapts automatically.

## 10. Out of scope (deliberate)

- **No automated notification.** The module tracks and computes; it never sends
  anything. Filing is manual via the JPDP portal form, Annex B email, or hard
  copy (guideline §7.1), and §7.3's confirmation-notice rule is why a recorded
  `notified_commissioner_on` date is a human act, not an API call result.
- **No severity auto-classification.** The tool never infers harm significance
  from description text; the assessment is always a human decision.
- **No linkage** to risks, assessments, or TPSA vendors in v0.20.0 (a future
  "incident → risk" promotion could reuse the candidate pattern, but not now).
- **No ServiceNow sync** for incidents — the sync vocabulary is unchanged;
  incidents stay local-only like obligations were at release.
- **No evidence-pack inclusion** and no calendar interplay in v0.20.0.
- **No reminders/notifications** — the operator runs `grc incidents` from cron /
  Task Scheduler, same stance as the calendar.