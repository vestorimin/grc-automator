# Changelog

All notable changes to this project are documented here. Versions follow
semantic versioning; each release is tagged and published on GitHub.

## [0.24.0] — 2026-12-25

UI polish pass from a first-time-user review of all fifteen tabs at desktop and
mobile widths (`docs/specs/ui-honesty-captions.md`,
`docs/specs/dashboard-chart-polish.md`, `docs/specs/mobile-forms-screenshots.md`).
Frontend-only: zero engine, API or data changes.

### Fixed
- **Connection badge honesty** (spec A): the Connections KPI no longer folds
  structural links into one verified figure — the verified/candidate sums count
  crosswalk pairs only and the structural edge total is shown separately; the
  Coverage KPI drops its green/red ≥70% colouring for a neutral chip with an
  explanatory tooltip, plus a caption stating that undecided controls are
  excluded from coverage until assessed.
- **Dashboard chart honesty** (spec B): group-bar y-ticks wrap at 30 characters
  instead of truncating mid-word; the maturity radar draws only when at least
  three scored domains exist, otherwise an explicit empty note replaces the
  degenerate single-axis chart; the Trend panel shows an honest empty note
  instead of a framed empty canvas.
- **Clickable-row affordance** (spec B): table rows that navigate tint on hover
  so clickability is visible before the first click.
- **Mobile form overflow** (spec C): the dashboard assessment select and the
  risk Status select fit at 390px — inline labels gain `min-width: 0` shrink
  rules, and Status is wrapped in a `<label>` like every other field.

### Added
- **Chat example chips** (spec B): one catalog-grounded question per framework
  on the AI Assistant empty state; clicking a chip fills the input and focuses
  it, never auto-submits, so the user still chooses what to ask.
- **Screenshot coverage** (spec C): the capture script gains five populated
  shots (compliance, unified, connections, evidence, audit) gated on
  loader-rendered ready markers, and a `--mobile` 390×844 pass (dashboard,
  compliance, risk, unified) that writes `-mobile.png` names so desktop shots
  are never overwritten; the README gallery is refreshed against the live
  instance at this version.

### Notes
- Suite: **586 passed** unchanged (temp DB). Zero new dependencies; dashboard
  stays offline and CSP-safe; blank-mode capture still refuses a populated
  workspace, so clean-slate shots keep coming from a genuinely empty database.

## [0.23.0] — 2026-12-25

Crosswalk expansion — seven candidate framework pairs with validation tooling
(`docs/specs/crosswalk-expansion.md`). Data-only: zero engine/API/UI changes.

### Added
- **Seven curated crosswalk files** (114 new candidate pairs), growing coverage
  from 2 pairs / 23 entries to 9 pairs / 137 entries: iso42001 → iso27001 (24),
  mas-trm → bnm-rmit (22), iso27001 → cis-controls (16), nist-ai-rmf →
  iso42001 (16), iso27001 → nist-csf (15), iso27001 → nist-sp800-53 (14),
  pdpa → mas-trm (7). ISO 27001 becomes the hub of the map; two chains form —
  AI governance nist-ai-rmf → iso42001 → iso27001, and the Malaysia stack
  pdpa → mas-trm → bnm-rmit.
- **`scripts/validate_crosswalks.py`** dev tool (stdlib + existing deps): schema
  and ID resolution against all ten catalogs; the A.5.7/bnm-rmit pins; comment
  honesty (exclusion notes may cite only real catalog IDs); and the
  verification-refs invariant (candidate ⇒ no `verified_against`; verified ⇒
  refs present), durable across future SME review flips.

### Notes
- All 114 new entries are `verification: candidate` with **no**
  `verified_against` — a file without a review record claims none; the UI shows
  an explicit candidate badge. The only equivalence claims are the three
  strongest overlaps (A.5.15 → AC-3, A.8.13 → CP-9, A.8.13 → PR.DS-11);
  everything else is `partial`. Rationales are original prose; no verbatim
  statutory or standard text anywhere.
- Drafting checks caught and fixed a dead entry (`'9.3'` → `'9.3.1'`; the
  iso42001 catalog uses sub-clause granularity) and exclusion comments citing
  nonexistent IDs (`9.2`, `10.5`) — repointed to real ones.
- Suite: **586 passed** unchanged (temp DB). Pins preserved: A.5.7 unmapped,
  bnm-rmit source only in the shipped file, nothing targets bnm-rmit 8.1,
  `links[0] = 8.1 → A.5.4`. SoA generation stays ISO 27001-only; the unified
  maturity view stays a labeled keyword-theme heuristic, not equivalence. Zero
  new dependencies; dashboard stays offline and CSP-safe.

## [0.22.0] — 2026-12-25

Policy hub — human-recorded policy register with honest review state
(`docs/specs/policy-hub.md`). Completes the six-feature roadmap.

### Added
- **Policy register**: standalone records of ISMS documents (`Policy` model,
  `grc policies` CLI + `--json`, `/api/policies` GET/POST/PATCH/DELETE, Policy
  Hub dashboard tab in the Work group). Title required; status
  `draft|approved|retired` with NULL = *unrecorded* (never defaulted);
  optional owner / `control_ref` (free-text factual pointer like `A.5.1`, not
  catalog-validated) / approved_on / last_reviewed_on / review_cadence.
- **Honest overdue**: new `calendar.advance_once` steps one whole cadence
  forward with no today comparison, so a missed policy review stays overdue
  until a human records a new one — contrast obligations, whose arbitrary
  anchor always steps forward (never overdue). Derivation gate: review state
  is computed only when status is approved AND last-reviewed date + cadence
  are recorded; due == today is not overdue (strict `<`). `next_due` was
  refactored over `advance_once` (month-clamp arithmetic in one place).
- **Demo seed** gains three fictional policies; row 1's review date matches
  the demo obligation "Information security policy review" anchor — the same
  recorded act visible in two modules. Every row carries the DEMO_NOTE label.
- Audit entity vocabulary grows nine → ten (`policy`); dashboard badges mark
  derived values as computed, unrecorded status renders dashed.

### Notes
- Suite: **586 passed** (baseline 551 + 32 policy-hub + 3 demo-seed). The
  refactor regression test caught that `next_due` must validate cadence
  upfront even when the anchor needs no stepping — fixed.
- No assessment linkage, no writes to `control_states`, no policy text
  generation or templates — records only. Zero new dependencies; dashboard
  stays offline and CSP-safe. Also adds the missing `[0.21.0]` changelog link.

## [0.21.0] — 2026-12-25

QA hardening pass — all eight findings from the independent v0.16 audit closed
(`docs/QA_AUDIT_v0.16.md`, `docs/QA_FIX_LIST_v0.16.md`).

### Fixed
- **Default web bind is now `127.0.0.1`** (was all-interfaces with no auth). A
  prominent startup warning prints when binding non-loopback; the Docker
  deployment keeps LAN reachability via explicit `GRC_WEB_HOST=0.0.0.0` in the
  committed compose file.
- **Env-only ServiceNow setup works as documented**: `GRC_SN_ENABLED` joins
  `_ENV_OVERRIDES`, so setting `GRC_SN_BASE_URL`/`GRC_SN_USERNAME`/`GRC_SN_PASSWORD`
  alone enables and runs the sync (regression test added; sync engine untouched).
- **Quick Start no longer errors on a fresh database**: `demo-seed` now runs before
  `risk-candidates`/`soa`, and venv creation + activation steps precede pip install.
  Fresh-DB re-run: 18/18 documented steps exit 0.
- **Licensing disclosure completed**: README carries per-publisher bullets — CIS
  Controls are reproduced verbatim under CC BY-NC-ND 4.0 (non-commercial, no
  derivatives); a repo-level `NOTICE` separates the code license (MIT) from
  framework-content licenses.

### Added
- **Provenance attribution footers on generated documents**: assessment-scoped
  PDF/DOCX exports of the SoA, risk register and corrective-action tracker carry a
  footer line — framework name · version · publisher · license · catalog verified
  date — pulled from the catalog loader. Whole-register exports cite no single
  framework and correctly carry no footer; CSV stays strictly tabular (no banner
  row), disclosed in the README. The calendar has no file export, so nothing to
  stamp there.

### Notes
- Suite: **551 passed** (baseline 549 + new bind/warning, config-gate, env-only-sync
  and footer tests). ServiceNow sync engine/mapping/CLI semantics untouched per QA
  ground rules; security posture preserved (pydantic caps, slug sanitization,
  security-headers middleware, lazy DB init).

## [0.20.0] — 2026-12-25

### Added
- **PDPA breach-notification module** (roadmap feature #5, spec
  `docs/specs/breach-notification.md`): a register of breach-notification duties
  under the Personal Data Protection Act 2010 s12B. Breaches and notification acts
  are human-recorded; per-channel working state is derived at read time — the tool
  never invents deadlines, determinations or actors.
- `incidents` table (fresh via `create_all`, no migration): title/description/
  occurred_on/became_aware_on/harm_assessment/data_subjects_affected/
  notified_commissioner_on/notified_subjects_on/owner/notes; no status column —
  recorded acts are the state, per-channel state is derived at read time.
  `harm_assessment` is a tri-state vocabulary (`significant_harm` /
  `no_significant_harm` / NULL = undecided); undecided is never defaulted.
- `src/engines/incidents.py`: pure functions — the Commissioner channel is computed
  whenever an awareness date is recorded (the s12B(1) text has no significant-harm
  gate), the data-subject channel is gated by a recorded harm assessment but a
  recorded notification act always wins; guideline windows (+3 days Commissioner,
  +7 days subjects per guideline §9.1) are labelled guideline-derived everywhere
  they appear; the significant-scale flag fires only from a recorded affected-subject
  count above 1,000 (guideline §5.2/§5.3); rows sort by urgency (overdue first); six
  honesty notes are always present and a seventh is appended when the register is
  empty ("an empty list is not a statement that no breaches have occurred").
- CLI: `grc incidents [--json]` — urgency-ordered table with per-channel chips, harm
  labels and a significant-scale marker; empty state says "No incidents recorded."
  plus the empty-list caveat.
- API: `GET /api/incidents` + `POST`/`PATCH`/`DELETE /api/incidents/{id}` —
  full-replacement PATCH semantics, engine validation before the existence check
  (400), Pydantic caps mirroring column widths (standard 422); audit entity-type
  vocabulary grows to nine (`incident` added).
- Dashboard: Incidents tab in the Work group — KPI strip (total / overdue / pending /
  harm undecided), urgency-ordered table with per-channel chips and harm badges,
  engine honesty notes rendered verbatim, create/edit/delete form with a tri-state
  harm select.
- `demo-seed` grows three fictional incidents — a complete notified case (significant
  scale via a recorded count), an intentionally permanently overdue undecided case,
  and an unanchored case — with a title-existence guard that aborts before any write;
  the NAS workspace is not re-seeded.

### Tests
- Suite grown to **528 passed**: engine vocabulary/date strictness/state-machine
  branches/scale boundary at exactly 1,000/summary counts/urgency sort, honesty-note
  pins (all six + the empty-case note), CLI tokens/ordering/empty state/`--json`
  shape, API round-trip with audit entries and validation ordering, demo-seed
  incidents + guard.

## [0.19.0] — 2026-12-25

### Added
- **Compliance calendar** (roadmap feature #4, spec `docs/specs/compliance-calendar.md`):
  track human-recorded recurring obligations — policy reviews, privileged-access
  reviews, vendor reassessments — with next-due dates computed at read time from a
  recorded anchor date + cadence. Nothing is stored as "next due", nothing is ever
  shown as overdue without evidence, and no statutory-deadline catalog ships with
  the tool.
- `obligations` table (fresh via `create_all`, no migration): title/description/
  framework/cadence/anchor_date/owner/notes; `anchor_date` NOT NULL (a recorded act,
  never guessed); no status column — an obligation is recurring by definition and
  occurrence-level tracking belongs to corrective actions.
- `src/engines/calendar.py`: pure functions — five-cadence vocabulary (monthly/
  quarterly/semiannual/annual/biennial) with full-vocabulary rejection messages,
  strict ISO anchor parsing, day-clamping month arithmetic (leap-year safe, stdlib
  only), `next_due` stepping forward until >= today, and `calendar_document` with
  all five cadence counts present even when zero.
- CLI: `grc calendar [--json] [--window DAYS=90]` — the window filters table rows
  but `summary.total` counts every obligation; empty state says "No obligations
  recorded" (never "nothing due") plus the no-statutory-deadlines note; exit 0 in
  both states, BadParameter for a non-positive window.
- API: `GET /api/calendar` + `POST`/`PATCH`/`DELETE /api/calendar/obligations` —
  full-replacement PATCH semantics (same as risks/actions), engine validation runs
  before the existence check (bad payload on unknown id = 400, not 404), request
  models mirror column widths (`Field(max_length)` → standard 422). Audit-log
  entity-type vocabulary gains `obligation`; PATCH records only actual changes.
- Dashboard: Calendar tab in the Work group — summary strip (total, due-within-30,
  per-cadence counts), table sorted by computed next-due with <=30-day rows tinted
  via `.due-soon`, neutral "in Nd" chips (no urgency implied beyond the tint),
  create/edit form that includes description so full-replacement editing never
  silently clears it, delete per row; calendar data re-fetched on every tab
  activation, never cached. An explicit note explains why no overdue column exists.
- `demo-seed` grows three fictional obligations with fixed past anchors (deterministic
  next-due computation), a title-existence guard that aborts before any write, and one
  deliberately unset owner so the optional field stays visibly optional.

### Tests
- Suite grown to **477 passed**: engine vocabulary/clamping/leap-year/document shape,
  CLI table/json/window/empty-state, API create→patch→delete round-trip with audit
  entries, validation-before-existence ordering, no-op PATCH writes no audit,
  oversized-field 422s, demo-seed obligations + guard.

## [0.18.1] — 2026-12-25

### Fixed
- **Polish pass across engines, API, frontend and docs** (four parallel
  audits: frontend, CLI+engines, docs/tests/infra, web API).
- CLI `risk` direction labels are honest for same-band score moves — bands
  are monotonic in score, so a drop within one band (16→15, both High) now
  reads "improved", not "worsened"; half-set residual pairs are rejected
  with an explicit error instead of silently guessed.
- TPSA scoring fails loud when answer weights don't match the framework;
  concern threshold lifted to a shared constant used by both renderers.
- Compliance report labels are strict: only an explicit `scope_status ==
  "complete"` earns the unqualified "Compliance" label — hand-built entries
  without a scope block stay "Mapped-Scope Compliance".
- Web API: risk status/criticality vocabularies validated on every
  human-facing write path (sync passes remote statuses through literally by
  design); referenced-resource-missing returns 404 consistently; request
  models mirror column widths (`Field(max_length)` → standard 422); `/api/map`
  `top_k` clamped to 1–50; lazy DB-init failure returns 503 and retries next
  request. Half-set residual rows (sync-shaped) degrade per row with raw
  halves kept and an explicit `data_warning` — never zero-filled.
- Frontend: all 8 mutation sites guarded against double-submit (`withBusy`);
  nav exposes proper ARIA tab semantics (`role="tablist"`/`role="tab"` +
  synced `aria-selected`), toast is a polite live region, canvases carry
  honest `aria-label`s; charts say so when data fails to load instead of
  silently showing fewer bars; dead `.spinner` CSS removed.
- Shared `slug()` across cli/app/evidence_pack/tpsa (removes a divergent
  Unicode-preserving variant); report filenames stamped UTC to match API
  timestamps; dead `critical: 25` config key removed (top band is
  open-ended).
- Docker demo-seed no longer fails on missing inputs — example RMIT/PDPA
  states files are copied and seeded inside the container.
- Docs: README documents `export` + audit trail and `GRC_TLS_CERT`/`GRC_TLS_KEY`;
  CHANGELOG link definitions added for v0.13.0–v0.18.0; ARCHITECTURE test
  count refreshed (332 → 443).

### Tests
- Suite grown to **443 passed**: same-band direction pinned both ways,
  half-pair CLI rejection, vocabulary rejection + persist normalisation,
  vendor criticality, 404 paths, half-set degrade, `top_k` clamp, oversized
  inputs, init-db 503, CSV export body round-trip.

## [0.18.0] — 2026-12-24

### Added
- **Evidence pack export** (roadmap feature 3/6): `grc export` builds a single
  ZIP snapshot of the entire GRC workspace for audit preparation and handover.
  - Full-snapshot scope in v0.18.0: every assessment with its declarations and
    rendered gap analysis, the risk register, corrective actions, TPSA vendors
    with their answers, probe targets/runs/results, and the complete audit log —
    no filters; the manifest records per-section counts.
  - `manifest.json` + root `README.md` carry the working-snapshot disclaimer,
    timestamp conventions, honesty notes, and an explicit `not_included` list
    (ServiceNow sync data has its own event log; framework catalog texts ship
    with the tool). Counts are computed from the section data itself, so they
    cannot drift from the files beside them.
  - Honesty invariants: undecided risk treatment stays `null` (never guessed),
    vendors with incomplete answer sets carry `score_result: null` plus a
    factual arithmetic note — scoring is never partial or invented; probe
    values are stored observations parsed from JSON with verbatim fallback;
    no actors, owners, or dates are fabricated anywhere.
  - Pure engine (`src/engines/evidence_pack.py`, stdlib `zipfile` only) + CLI
    verb reusing the standalone risk/action export document shapes so pack
    vocabulary matches; `--summary` prints manifest counts and writes nothing;
    default output `evidence_pack_<YYYYMMDD>.zip` in cwd (UTC date stamp).
  - Spec: `docs/specs/evidence-pack.md`. 11 new tests (5 engine-purity, 6 CLI
    integration on isolated databases); suite now 433.

## [0.17.0] — 2026-12-24

### Added
- **Audit trail** (roadmap feature 2/6): append-only change history for every
  GRC state change made through the dashboard, committed atomically with the
  change itself.
  - New `audit_log` table records what changed and when (server UTC) — one
    entry per row that actually changed; bulk saves log only real diffs, so
    re-saving an unchanged form adds nothing. No actor attribution anywhere:
    the app has no accounts, and the log never fabricates one.
  - Covers assessments (field-level PATCH diffs), control declarations, risks,
    corrective actions, TPSA vendors and answers, probe targets, and evidence
    attachments from probe results. Probe runs and ServiceNow sync keep their
    own logs; CLI writes are a documented limitation.
  - `GET /api/audit` serves the log newest-first (limit clamped to 1–100);
    the API is append-only — PUT/PATCH/DELETE return 405.
  - Dashboard gains a twelfth tab (Reference group) with a scope disclaimer
    and a Change log table: UTC timestamps, mapped entity labels, and
    created/updated/deleted/attached badges.
  - Spec: `docs/specs/audit-trail.md`. 19 new tests (suite now 422);
    interactive behaviour verified end-to-end in a real browser (25/25 checks
    over CDP).

## [0.16.0] — 2026-12-24

### Added
- **Risk heatmap upgrade** (roadmap feature 1/6): residual/inherent view toggle,
  cell drill-down into the register, and server-derived band thresholds.
  - The heatmap toggles between inherent and residual scoring. Residual mode
    plots only risks with both residual scores set; an honest note states how
    many risks have no residual score yet and are not plotted in that view.
  - Clicking a counted cell filters the register to exactly that likelihood ×
    impact pair, with a banner stating shown-vs-total precisely; clicking again
    or Clear restores all rows. The filter is transient UI state — cleared on
    view switch and register reload, never persisted.
  - `/api/risk-summary` now exposes `matrix.thresholds`; the frontend derives
    cell colours, legend ranges and the register band hint from it, so every
    displayed band matches server-side classification (built-in 6/12/19
    fallback when the key is absent).
  - Spec: `docs/specs/risk-heatmap.md`. New test asserts the exposed thresholds
    and per-risk band consistency; suite now 403 tests. Interactive behaviour
    verified end-to-end in a real browser (35/35 checks over CDP).

## [0.15.1] — 2026-12-24

### Added
- **Clean-slate screenshots**: `scripts/capture_screenshots.py --blank` captures
  the dashboard and assessments empty states against a zero-assessment instance,
  waiting for each honest empty note to render before shooting. The tool refuses
  to run against an instance that has any assessments — blank visuals must come
  from a genuinely empty workspace, never a populated one with rows hidden.
  README's "Two scenarios side by side" now shows the populated-vs-clean-slate
  dashboard pair; spec: `docs/specs/clean-slate-visual.md`.

### Changed
- README deployment section gains a path note: the `/mnt/tank/...` paths assume
  a pool named `tank`; substitute your own pool/dataset mount point. The
  Screenshots section documents the new `--blank` flag.

## [0.15.0] — 2026-12-24

### Added
- **Two demo scenarios side by side**: `grc-automator demo-seed --org-name`
  seeds the fictional workspace under any organisation name (default stays
  "Demo Bank Berhad", so the NAS re-run guard is unchanged); assessment names
  derive from the org ("Company A - ISMS Assessment" and siblings) and the JSON
  payload gains `org_name`. Empty or whitespace-only names are rejected before
  any write; the vendor guard stays org-independent — seeding a second org into
  an already-seeded DB still aborts.
- **`scripts/demo_scenarios.py` launcher** (stdlib only): serves two isolated
  instances from fresh throwaway DBs under `%TEMP%\grc-automator-demo` —
  populated "Company A" on :8090 and a true clean slate on :8092. Flags:
  `--reset`, `--org`, `--port-a`, `--port-b`, `--no-browser`; already-serving
  ports are reused, and Ctrl+C stops only the launcher's own servers. No
  dashboard scenario toggle — one real workspace state per instance; the two
  URLs are the toggle.
- Spec: `docs/specs/demo-scenarios.md` (approved, implemented); README gains a
  "Two scenarios side by side" section under Try It With Demo Data.

### Fixed
- **Cold-start race in lazy web init**: concurrent first requests could observe
  a half-built state (`engine` set, `catalogs` not yet) and serve HTTP 500
  KeyError on `/api/health` — caught by the v0.15.0 smoke test against a fresh
  database (exactly the clean-slate path). Double-checked locking with a
  completion sentinel ("matrix", written last) makes a partial state impossible
  to observe or reuse; a failed init leaves no sentinel, so the next request
  retries instead of poisoning the process permanently.

### Honesty rules enforced
- Demo data stays fictional and labelled; the clean slate is genuinely empty —
  no seeding, no placeholder rows, nothing fabricated to fill screens.
- No in-dashboard demo/scenario switcher: each instance shows exactly one real
  workspace state.
- Test gate grew to 402 passing (org-name seeding trio + two lazy-init
  regression tests).

## [0.14.0] — 2026-12-24

### Added
- **PDPA framework (Malaysia's Personal Data Protection Act 2010, Act 709)**:
  the second pillar of Malaysian regulation alongside BNM RMiT. New verified
  catalog `frameworks/pdpa.yaml` with 11 units — the seven Personal Data
  Protection Principles at sections 6–12 (canonical numbering per the official
  bilingual reprint) plus four Amendment Act A1727 duties: breach notification
  (new s12B), DPO appointment (new s12A), processor security duties (s9 as
  amended) and sensitive/biometric handling (s4 as amended). All three A1727
  commencement phases are in force (latest 1 June 2025); the PDP Regulations
  2013 amendments remain in public consultation and are stated as such.
- Loader wiring: `pdpa` resolves from aliases including "Act 709", "Personal
  Data Protection Act 2010" and "Act A1727"; parsed through the shared
  mas-trm-shaped branch — engines never special-case a framework.
- **PDPA ↔ ISO 27001 crosswalk** (`crosswalks/pdpa_iso27001.yaml`): 9 curated
  pairs (Security Principle ↔ A.8.2, Disclosure ↔ A.8.12, Retention ↔ A.8.10,
  breach notification ↔ A.5.26, DPO ↔ A.5.2, processor duties ↔ A.5.20,
  sensitive/biometric ↔ A.5.12, General/Notice ↔ A.5.1), all `partial` and
  `candidate` pending SME review; honest exclusions documented (notice, access
  and lawful-basis duties have no Annex A counterpart).
- **Demo seed**: third assessment "Demo Bank Berhad - PDPA Assessment" with 6
  declarations spanning implemented/partial/not_implemented
  (`data/example_pdpa_states.yaml`); JSON payload gains `pdpa_assessment_id`
  and `pdpa_declarations`; validate-before-write and the re-run guard now cover
  three assessments.
- Dashboard: PDPA joins the "Malaysian regulation" domain group in the unified
  view and appears in the framework matrix as "PDPA (Act 709)".

### Honesty rules enforced
- No verbatim statutory text anywhere: section IDs and principle names are
  factual identifiers; every requirement statement is an original paraphrase.
- Catalog scope is `partial` and says what it does not cover (procedural
  detail, exemptions, cross-border transfer rules); compliance percentages
  reflect mapped scope only.
- Crosswalk pairs ship as `candidate`, never presented as verified mappings.
- No probe→PDPA mappings (probes observe infrastructure, not lawful-basis or
  notice practices) — deferred explicitly rather than forced.
- Spec: `docs/specs/pdpa-framework.md` (approved, implemented).

### Notes
- Test gate grew to 397 passing (loader count/alias/scope + PDPA structure
  test; demo-seed three-assessment assertions; unmapped-control tests moved to
  A.5.7 since A.5.2 is now a crosswalk target).

## [0.13.0] — 2026-12-24

### Added
- **ServiceNow Table API sync (demo integration)**: grc-automator can push its
  risk register and corrective actions to a ServiceNow instance over the Table
  API (`/api/now/table/*`, JSON REST) and pull remote changes back. Ships with
  a built-in mock simulator, so the whole flow runs offline — no credentials,
  nothing leaves the LAN; pointing at a real instance is opt-in via config only.
- CLI: `sync-servicenow [--direction push|pull|both] [--dry-run]
  [--on-conflict keep-local|keep-remote] [--json]` with per-record provenance
  events and stable exit codes (conflicts are handled, not failures).
- API: `GET /api/servicenow/status` (config state, mapping counts, last run,
  open conflicts), `POST /api/servicenow/sync` (409 with setup guidance when
  unconfigured; 400 on bad direction/on_conflict checked before the gate),
  `GET /api/servicenow/events` (limit clamped to 1..100).
- Dashboard: new **Integration** sidebar group with a ServiceNow Sync tab —
  config-state chip, base URL/auth hint, mapping + open-conflict stats, run
  controls (direction select, dry-run checkbox), last-run summary card and an
  event log table with amber-tinted conflict rows. Plain DOM/textContent only;
  CSP-safe.

### Honesty rules enforced
- Conflicts are logged, never auto-resolved: both sides changed → the run logs
  the conflict and changes nothing; resolving one is an explicit operator
  choice (`--on-conflict keep-local|keep-remote`). Without the flag the same
  conflict re-reports stably on every run.
- Dry-run makes no remote writes and no DB rows — plan-only events reuse the
  same event vocabulary ("would create/push/apply/import/resolve").
- Treatment stays literal (`undecided` passes through as recorded); owners,
  due dates and residual scores are never fabricated or zero-filled — records
  missing non-nullable inherent scores are refused on pull, not guessed.
- Delete does not propagate: a locally deleted record leaves the remote one
  orphaned and the next pull re-imports it — documented, logged, expected.
- Spec: `docs/specs/servicenow-sync.md` (approved, implemented).

## [0.12.0] — 2026-12-24

### Changed
- **Chart clarity pass (UI overhaul phase 3)**: long radar point labels and bar
  tick labels are truncated to fit the canvas, with full names kept in tooltip
  titles; the status donut shows a centre total and per-status counts in its
  legend; the maturity and unified radars share the compliance radar's dark-theme
  ticks, grid and angle lines.
- Risk heatmap gains a static band legend (Low 1–6 · Medium 7–12 · High 13–19 ·
  Critical 20–25). Swatch colours are assigned from the same `BAND_COLORS` tokens
  that colour the cells, via CSSOM writes at boot — no inline style attributes,
  so the strict `style-src 'self'` CSP stays intact.
- Empty chart panels carry actionable guidance ("declare statuses on an
  assessment…") instead of bare notes, so first-run screens tell the reader what
  to do next.

### Notes
- No API or data-model changes; all 332 tests pass unchanged. Verified with
  per-chart element screenshots (including tooltips forced through
  `Chart.getChart`) before release.

## [0.11.0] — 2026-12-24

### Changed
- **Dashboard navigation rebuilt as a sidebar shell**: the horizontal top bar
  became a grouped left sidebar — Overview · Work · Intelligence · Reference —
  with inline SVG icons and the version/health chips moved into it. Below
  ~980px the sidebar collapses to an icon rail (CSS-only, no JS). The old top
  bar is replaced by a sticky page head showing the active section's name.
- Visual system pass: refined color/shadow tokens, card and table polish,
  grouped-nav styling with an active-tab accent, and one form-grid rule so
  every labeled field stacks label-above-control consistently across all six
  forms.

### Fixed
- Native `date`/`number` inputs rendered white on the dark theme (the control
  selector covered only text/search/select/textarea). The selector now covers
  all form controls, and `color-scheme: dark` is set so native pickers,
  scrollbars and spinners match the theme.

### Notes
- No behavior changes: every tab keeps its `data-tab` value and every panel
  keeps its ID, so deep links (`#risk`, `#evidence`, …) are unaffected. The
  only JS change is that the page-head title follows the active tab. All 332
  tests pass unchanged; layout verified with local screenshots before release.

## [0.10.1] — 2026-12-23

### Fixed
- The treatment→action suggestion banner now visually hides when dismissed
  (Skip / Create action): the panel's `display: flex` rule overrode the UA
  stylesheet's `[hidden]` rule, so the banner stayed on screen after being
  acted on. Found by running the spec §8 manual checklist against the live
  deployment; fixed with an explicit `.suggest-banner[hidden] { display: none }`.

## [0.10.0] — 2026-12-23

### Added
- **Treatment-decision → corrective-action linkage**: the clause 6.1.3 → 10.2
  loop now lives in one flow. Creating a risk with treatment `mitigate` offers
  to prefill the corrective-action form (risk selected, title carried over as a
  draft); "Skip" dismisses it with zero residue.
- `/api/risk-summary` gains a derived `mitigate_untracked` counter — how many
  mitigate decisions still have zero tracked actions. The register summary hint
  line shows it alongside the existing counters; it refreshes when actions are
  created or deleted.

### Honesty rules enforced
- Suggestion, never automation: no code path (UI, API or CLI) creates an action
  without an explicit user submit. The prefill leaves owner, due date and
  description blank — human commitments, not tool-derived values.
- The counter is computed at read time from recorded state only (treatment
  values + attached action rows); never stored, never fabricated. Only `mitigate`
  decisions are eligible — `accept` explicitly requires no action, and undecided
  risks are never counted or prompted.
- Spec: `docs/specs/treatment-link.md`.

## [0.9.0] — 2026-12-23

### Added
- **Corrective-action tracking** (ISO/IEC 27001:2022 clause 10.2): the loop
  closes from gap to tracked remediation — a treatment decision says what will
  be done; an action records the work with owner, due date and status
  (`open` / `in_progress` / `completed` / `cancelled`). Actions attach only to
  registered risks, never to preview-only candidates.
- API: per-risk `GET/POST /api/risks/{id}/actions`, global
  `GET/PATCH/DELETE /api/actions/{id}`, plus `/api/corrective-actions` with
  `.csv`, `.pdf`, `.docx` and a JSON document endpoint; assessment filter on
  the exports. Risk deletion is guarded (HTTP 409) while actions are attached.
- CLI: `actions [--assessment ID] [--json] [--summary]` and `action-export`
  in CSV/PDF/DOCX/JSON with optional assessment scope.
- Dashboard: corrective-actions panel between the register and heatmap —
  create/edit inline, status badges, overdue flag, export row.

### Honesty rules enforced
- Overdue is computed at read time from recorded due dates and statuses —
  never stored, so a stale flag can never lie; only active statuses can be
  overdue. Actions without a due date are surfaced in summaries, never hidden.
- No invented owners, dates or completions: PATCH is full-replacement, so
  clearing owner/due_date is an honest recorded operation, not a gap to paper
  over. Every export is labelled working draft (ISMS-owner approval required).
- Spec: `docs/specs/corrective-actions.md`. Note: the 2013 edition numbered
  corrective action as clause 10.1; this repo cites the 2022 edition's 10.2.

## [0.8.0] — 2026-12-23

### Added
- **Risk-register export**: hand the register to an auditor or risk owner as a
  document, in three formats — CSV, PDF, DOCX — plus a JSON document endpoint.
  Whole register by default; optional assessment filter exports only the risks
  linked to one assessment (the audit-trail slice).
- API: `GET /api/risk-export` (+ `.csv`, `.pdf`, `.docx`) with optional
  `?assessment_id=` filter; unknown assessments are a hard 404, never a silent
  empty export. No framework gate — the register is framework-agnostic.
- CLI: `risk-export [--assessment ID] [--format csv|pdf|docx] [--out PATH]
  [--summary]`; default JSON to stdout, dated filenames by default.
- Dashboard: export row in the risk panel with a whole-register/assessment
  scope selector and one-click CSV/PDF/DOCX downloads.

### Honesty rules enforced
- Every non-CSV format carries the working-draft disclaimer (ISMS-owner
  approval required); every derived artifact is labelled provisional.
- Undecided treatments render as the literal recorded state `undecided` — a
  decision state, never hidden and never a placeholder; unscored residuals say
  `(not scored)` in PDF/DOCX and keep empty cells in CSV.
- Missing descriptions/rationales get explicit parenthesised markers only in
  human-readable formats; CSV stays strictly tabular.
- The export is a read-only projection: no scores, treatments, or rationales
  are ever invented; audit content is never truncated (full-width sub-row in
  PDF, native wrap in DOCX).
- Spec: `docs/specs/risk-export.md`.

## [0.7.1] — 2026-12-23

### Added
- **`demo-seed` command**: one-command demo workspace from the shipped example
  files — a fictional bank's ISO 27001 assessment (7 declarations), BNM RMiT
  assessment (4 clauses with rationale), risk register with treatment decisions
  (including one undecided and one standalone entry) and a scored TPSA vendor.
  Everything is validated against the catalogs before any write, labelled
  fictional in both database and output, and a second run refuses instead of
  duplicating data.
- `data/example_rmit_states.yaml`: four RMiT declarations (8.1, 9.3, 9.4, 10.1)
  grounded in the verified requirement text, used as the demo-seed source.
- **CHANGELOG.md** covering v0.1.0 onward; every tag now has a published
  GitHub release (v0.1.0 created retroactively).

## [0.7.0] — 2026-12-23

### Added
- **Risk register: assessment-linked risks with treatment decisions.** Risks can
  be linked to an assessment and a framework control (existence-checked against
  the assessment's own catalog), carry a treatment decision using the ISO/IEC
  27001 clause 6.1.3 vocabulary — mitigate / transfer / avoid / accept — plus a
  rationale field for the decision record. Undecided risks are surfaced, never
  hidden.
- **Provisional gap-derived risk candidates.** Declared control states produce
  preview-only candidates (labelled `derived`, no fabricated scores); one click
  pre-fills the register form. CLI: `risk-candidates <assessment-id>`.
- API: `GET /api/assessments/{id}/risk-candidates`, `GET /api/risk-summary`;
  assessment deletion is guarded (HTTP 409) while risks are linked.
- CLI: `risks [--assessment ID] [--json]` with treatment and source columns.
- Idempotent SQLite migration adds the four linkage columns to pre-v0.7
  databases; existing rows survive with NULL linkage fields.
- Spec: `docs/specs/risk-register.md`.

## [0.6.0] — 2026-12-23

### Added
- **Statement of Applicability generator** (ISO/IEC 27001 clause 6.1.3(d)):
  CSV/PDF/DOCX from assessment declarations, with pending-decision rows,
  justification-vs-evidence separation and working-draft labelling. CLI:
  `soa <assessment-id>`; API routes for JSON/CSV/PDF/DOCX; dashboard panel.
- HTTPS serving when `GRC_TLS_CERT`/`GRC_TLS_KEY` are set.
- Security response headers on every route.
- Per-target `verify_tls` opt-out for probes, recorded honestly in results.

### Fixed
- AI control-ID mentions survive sentence-ending periods.

## [0.5.0] — 2026-12-23

### Added
- **Evidence probe suite**: TLS expiry, security headers, reachability,
  declared-port exposure (no scanning) and backup freshness — timestamped
  snapshots with trend lines and an explicit, logged attach-to-assessment
  action. Evidence never changes a control's declared status.

## [0.4.0] — 2026-12-23

### Added
- **Compliance dashboard**: multi-standard selection, coverage donut, per-group
  gap bars, executive maturity radar with drill-down, PDF/DOCX/CSV exports.
- MAS TRM and NIST SP 800-53 catalogs (9 frameworks total).
- Curated cross-framework crosswalk: 14 verified BNM RMiT ↔ ISO 27001 pairs;
  coverage ripple view; provisional derived cross-framework postures (UICF
  Option A), clearly labelled as derived.
- Unified View and Connection Map tabs; per-standard filtering on Compliance.

## [0.3.0] — 2026-12-22

### Added
- AI governance catalogs: ISO/IEC 42001, NIST AI RMF 1.0, GenAI Profile.
- One-click compliance summary with grounded AI narrative (control-ID
  citations, `verified_against` provenance).

## [0.2.0] — 2026-12-21

### Added
- Web dashboard with maturity model; Docker deployment kit.
- Deep links for assessments and tabs; auto-select latest assessment.

### Fixed
- Compose environment validation; heatmap grid sizing; states table rendering.

## [0.1.0] — 2026-12-21

### Added
- Initial release: framework catalogs (ISO/IEC 27001:2022 Annex A, NIST CSF
  2.0, BNM RMiT, CIS Controls v8), gap analyzer, inherent/residual risk
  scorer, TPSA third-party assessment workflow, local-LLM AI assistant,
  CLI toolkit.

[0.23.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.23.0
[0.22.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.22.0
[0.21.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.21.0
[0.20.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.20.0
[0.19.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.19.0
[0.18.1]: https://github.com/vestorimin/grc-automator/releases/tag/v0.18.1
[0.18.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.18.0
[0.17.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.17.0
[0.16.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.16.0
[0.15.1]: https://github.com/vestorimin/grc-automator/releases/tag/v0.15.1
[0.15.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.15.0
[0.14.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.14.0
[0.13.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.13.0
[0.12.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.12.0
[0.11.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.11.0
[0.9.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.9.0
[0.10.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.10.0
[0.10.1]: https://github.com/vestorimin/grc-automator/releases/tag/v0.10.1
[0.8.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.8.0
[0.7.1]: https://github.com/vestorimin/grc-automator/releases/tag/v0.7.1
[0.7.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.7.0
[0.6.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.6.0
[0.5.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.5.0
[0.4.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.4.0
[0.3.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.3.0
[0.2.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.2.0
[0.1.0]: https://github.com/vestorimin/grc-automator/releases/tag/v0.1.0