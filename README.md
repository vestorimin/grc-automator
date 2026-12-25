# GRC Automator

[![tests](https://github.com/vestorimin/grc-automator/actions/workflows/tests.yml/badge.svg)](https://github.com/vestorimin/grc-automator/actions/workflows/tests.yml)

**An ISMS automation workbench for GRC practitioners.** Declare control states once — the toolkit derives gap analyses, Statements of Applicability, risk registers with treatment decisions, vendor assessments and timestamped infrastructure evidence. Every generated document is labelled provisional until a human reviews it (CSV exports stay raw data tables); nothing is fabricated, nothing is silently decided.

- **Ten verified framework catalogs** — ISO/IEC 27001 & 42001, NIST CSF 2.0 / AI RMF / GenAI Profile / SP 800-53 Rev 5, BNM RMiT, MAS TRM, Malaysia's PDPA (Act 709, as amended), CIS Controls v8 — each verified against authoritative sources before use
- **Honesty by design** — pending decisions are counted, undecided treatments surfaced (never hidden), working-draft labels on every generated document
- **Sovereign AI** — the assistant runs against a local LLM on your own network; assessment data never leaves it
- **Self-auditing evidence** — scheduled probes record TLS expiry, security headers, declared-port exposure and backup freshness as dated, trendable snapshots

Design rationale and layering decisions: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

![Recorded pass through the workbench](docs/screenshots/demo.gif)

*Recorded against a live instance: dashboard KPIs and charts loading → assessments → framework catalog → risk register with undecided treatments surfaced → ISO 27001 Statement of Applicability → compliance calendar → policy hub → incident register → TPSA vendors → AI assistant → ServiceNow sync (unconfigured).*

## Why This Exists

Senior GRC professionals juggle multiple frameworks (ISO 27001, NIST CSF, BNM RMiT, Malaysia's PDPA, CIS Controls) with overlapping but differently-worded controls. This tool:

- **Maps controls** across frameworks so you assess once and report many
- **Scores risk** using a structured methodology (likelihood × impact)
- **Runs TPSA workflows** for vendor assessments with configurable questionnaires
- **Answers GRC questions** via a local LLM (no data leaves your machine)

## Features

| Module | Description |
|--------|-------------|
| `frameworks` | Control definitions for ten frameworks — see Framework Coverage below |
| `gap_analyzer` | Compare current state against any framework, output gap report |
| `soa` | ISO/IEC 27001 Statement of Applicability generator (clause 6.1.3(d)) — CSV/PDF/DOCX from assessment declarations |
| `risk_scorer` | Inherent/residual risk calculation with configurable matrices |
| `risk_register` | Assessment-linked register: cl. 6.1.3 treatment decisions (mitigate/transfer/avoid/accept) + provisional gap-derived candidates — never fabricated scores |
| `corrective_actions` | Cl. 10.2 tracking for register risks — owner/due-date/status per action, overdue computed at read time, CSV/PDF/DOCX exports of the working-draft tracker; mitigate decisions prompt follow-up work (suggestion-only) |
| `calendar` | Compliance calendar of human-recorded recurring obligations (policy reviews, access reviews, vendor reassessments) — next-due dates derived at read time from a recorded anchor + cadence, never stored or guessed; no statutory-deadline data, nothing ever shown as overdue without evidence |
| `incidents` | PDPA breach-notification register (Act 709 s12B) — human-recorded breaches and notification acts only; per-channel states (Commissioner / data subjects) derived at read time from recorded awareness dates, guideline windows labelled guideline-derived, undecided harm never defaulted to "no harm" |
| `policies` | Policy hub: standalone register of human-recorded policy documents — status/approval/review history recorded by people, next-review-due derived at read time with a single step forward; a missed review stays honestly overdue until a new one is recorded, and recording a policy never asserts control compliance |
| `tpsa` | Third-party security assessment workflow with vendor scoring |
| `ai_assistant` | Local LLM integration for policy drafting, control explanations, Q&A |
| `web` | Dashboard + JSON API: assessments, gap/maturity visualizations, risk register, TPSA, AI chat |
| `probes` | Scheduled infrastructure evidence probes — TLS expiry, security headers, reachability, declared-port exposure, backup freshness — with timestamped results and trend lines |
| `evidence_pack` | Audit-prep ZIP snapshot of the whole workspace (assessments, register, actions, TPSA, probes, audit log) — manifest counts computed from the data itself, honesty notes included |
| `audit_log` | Append-only change history for every dashboard state change — server UTC timestamps, real diffs only, no actor attribution; Change log tab + `GET /api/audit` |
| `servicenow` | Demo Table API sync: push risks/actions to ServiceNow, pull remote changes back; conflicts logged, never auto-resolved; built-in mock keeps the demo fully offline |
| `demo-seed` | One-command demo workspace: fictional ISO + RMiT + PDPA assessments, risk register with treatment decisions, scored TPSA vendor, compliance-calendar obligations, policy-hub documents, fictional breach-notification incidents — labelled fictional, never duplicates an existing run |

## Quick Start

Requires Python 3.10+ (the Docker image runs 3.12). All commands below run from
the repository root against a fresh database — no prior setup needed.

```bash
# Create an isolated virtual environment and activate it
python -m venv .venv
# Windows:        .venv\Scripts\activate
# macOS / Linux:  source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Initialize the database
python -m src.cli init-db

# List available frameworks
python -m src.cli list-frameworks

# Seed a demo workspace so the later steps have data to work with — creates
# assessments 1-3 (ISO/RMiT/PDPA), a risk register, a scored vendor, calendar
# obligations, policy documents and fictional incidents. Refuses to run twice;
# point GRC_DB_PATH at a fresh file to start over.
python -m src.cli demo-seed

# Run a gap analysis against ISO 27001 (example input included)
python -m src.cli gap-analysis --framework iso27001 --input data/example_control_states.yaml

# Score a risk (likelihood x impact, each 1-5); add residual values to compare control effect
python -m src.cli risk --likelihood 4 --impact 5 --residual-likelihood 2 --residual-impact 3

# List the risk register with treatment decisions and sources
python -m src.cli risks

# Preview provisional risk candidates from an assessment's gaps (nothing is persisted)
python -m src.cli risk-candidates 1

# List corrective actions with read-time overdue flags
python -m src.cli actions

# Export the action tracker as a working-draft document (CSV/PDF/DOCX)
python -m src.cli action-export --format pdf

# List recorded recurring obligations with read-time next-due dates (--window DAYS to widen the table)
python -m src.cli calendar

# List recorded breach incidents with derived notification deadlines (urgency order)
python -m src.cli incidents

# List recorded policy documents with derived review state
python -m src.cli policies

# Suggest cross-framework mappings for one control
python -m src.cli map A.8.5

# Generate a Statement of Applicability for an ISO 27001 assessment (JSON to stdout)
python -m src.cli soa 1 --summary

# Score a vendor's third-party security assessment responses
python -m src.cli tpsa --vendor "Acme Cloud Sdn Bhd" --answers data/example_tpsa_answers.yaml

# Build an evidence pack ZIP snapshot of the workspace for audit prep
# (--summary previews the manifest counts and writes nothing)
python -m src.cli export --summary
python -m src.cli export

# Declare an evidence probe target and run the suite once (exit code 1 if anything needs attention)
python -m src.cli probe add-target local-data --kind path --path data --max-age-hours 720
python -m src.cli probe run

# Optional: start the AI assistant (requires Basalt running on localhost:18081 —
# skip this step if you don't have a local inference server)
python -m src.cli ask "What are the key differences between NIST CSF and ISO 27001?"

# Start the web dashboard (Change log tab shows the audit trail), then open http://localhost:8090
python -m src.cli serve
```

## Try It With Demo Data

`demo-seed` builds a complete, realistic workspace in one command so every
visualization has something to show — no manual data entry needed:

```bash
python -m src.cli demo-seed     # seeds the demo workspace (refuses to run twice)
python -m src.cli serve         # open http://localhost:8090 and explore
```

What lands in the database, all sourced from the shipped example files under
`data/`:

- **Three assessments** — a fictional bank's ISO 27001 ISMS assessment (7 declared
  control states), BNM RMiT assessment (4 clauses, with rationale text) and PDPA
  (Act 709) assessment (6 declarations spanning implemented/partial/not-implemented),
  so gap analysis, coverage and maturity views are populated immediately.
- **A risk register with treatment decisions** — three risks linked to controls
  (two mitigated, one undecided), plus one standalone risk with a transfer
  decision; the undecided entry is surfaced, never hidden.
- **Compliance-calendar obligations** — three recurring reviews anchored to past
  dates (annual / quarterly / semiannual), so next-due figures derive honestly on
  any run date; one obligation deliberately has no owner recorded.
- **Policy-hub documents** — three recorded policies covering an overdue approved
  review, an upcoming approved one, and a draft with nothing recorded yet.
- **Breach-notification incidents** — three fictional PDPA records: one fully
  notified (both channels, significant scale via a recorded count), one
  intentionally overdue with an undecided harm assessment, one unanchored with no
  dates recorded.
- **A scored TPSA vendor** — "Acme Cloud Sdn Bhd" with all 15 questionnaire
  responses scored and weighted, including two low scores that trigger concerns.

Honesty guarantees: every seeded row is labelled as fictional (in the database
and in the command output), everything is validated against the shipped catalogs
before any write, and a second run refuses instead of duplicating data. To start
clean afterwards, point `GRC_DB_PATH` at a fresh database — the demo never
touches your real workspace unless you ask for it.

### Two scenarios side by side

For evaluation you can run a **populated** workspace and a **clean slate** at
the same time — same app, same catalogs, one org with everything declared vs.
one with nothing:

```bash
python scripts/demo_scenarios.py   # opens :8090 (Company A) and :8092 (blank); Ctrl+C stops both
```

The launcher keeps both databases under the system temp folder, seeds Company A
only if its database is missing, reuses servers that are already running, and
stops only the ones it started. `--reset` starts fresh, `--org "Your Org"`
renames the populated scenario, `--port-a/--port-b` move the ports.

The same two states by hand — note `--org-name` seeds the workspace under any
organisation (default stays "Demo Bank Berhad"):

```bash
# populated, under any org name
GRC_DB_PATH=/path/to/company_a.db python -m src.cli demo-seed --org-name "Company A"
GRC_DB_PATH=/path/to/company_a.db python -m src.cli serve        # http://localhost:8090

# clean slate — a fresh database is all it takes; nothing is seeded
GRC_WEB_PORT=8092 GRC_DB_PATH=/path/to/blank.db python -m src.cli serve   # http://localhost:8092
```

The two states side by side — same app, same catalogs; the left instance has a
seeded workspace, the right is a fresh database where nothing is declared yet:

| Populated workspace | Clean slate (fresh database) |
| --- | --- |
| ![Populated dashboard](docs/screenshots/dashboard.png) | ![Clean-slate dashboard](docs/screenshots/dashboard-blank.png) |

The clean-slate shot comes from a genuinely empty instance — every panel says so
plainly instead of showing invented numbers; unassessed stays unassessed.

## Architecture

Layering, design decisions and their rationale: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

```
grc-automator/
├── config/settings.yaml       # Configuration (DB path, API endpoints, risk weights)
├── frameworks/                # YAML control definitions per framework
├── crosswalks/                # Curated hand-verified mappings between frameworks
├── src/
│   ├── cli.py                 # CLI entry point
│   ├── models/                # Data models (Control, Assessment, Vendor)
│   ├── engines/               # Core logic (gap analysis, risk scoring, TPSA, maturity)
│   ├── ai/                    # LLM integration (Basalt client, assistant)
│   ├── web/                   # FastAPI backend + single-page dashboard frontend
│   └── utils/                 # Report generation, export utilities
├── data/                      # SQLite database + assessment outputs
├── docker/                    # Container entrypoint
├── Dockerfile                 # Web dashboard image (python:3.12-slim, non-root)
├── docker-compose.yml         # Single-service deployment (TrueNAS-friendly)
└── tests/                     # Unit tests + API smoke tests
```

## Framework Coverage

| Framework | Coverage | Source |
|-----------|----------|--------|
| ISO 27001:2022 | 93 Annex A controls (4 themes) | ISO/IEC 27001:2022 |
| NIST CSF 2.0 | 106 subcategories across 6 functions, 22 categories | NIST Cybersecurity Framework 2.0 |
| BNM RMiT | 121 clauses across 11 sections (111 mandatory, 10 guidance) | Bank Negara Malaysia RMiT (BNM/RH/PD 028-98) |
| CIS Controls v8 | 153 safeguards across 18 controls | Center for Internet Security |
| ISO/IEC 42001:2023 | 30 management-system clauses + 38 Annex A controls (10 objective groups) | ISO/IEC 42001:2023 |
| NIST AI RMF 1.0 | 72 subcategories across 4 functions, 19 categories | NIST AI Risk Management Framework 1.0 |
| NIST GenAI Profile | 212 actions across 49 subcategories (Generative AI and AI-enabled systems) | NIST Generative AI Profile companion to the AI RMF |
| NIST SP 800-53 Rev 5 | 300 active base controls across 20 families (enhancements excluded by design) | NIST SP 800-53 Rev 5, official OSCAL catalog Release 5.2.0 |
| MAS TRM (2021) | 64 clauses — 61 subsections (Sections 3–15) + Annexes A/B/C | Monetary Authority of Singapore Technology Risk Management Guidelines |
| PDPA (Act 709) | 11 units — 7 principles (ss6–12) + 4 Amendment Act A1727 duties (A.1–A.4), in force since 1 Jun 2025 | Personal Data Protection Act 2010 (Malaysia), as amended |

All catalogs were verified against authoritative sources before use; each YAML file
carries its publisher, version and verification date in the header. Licensing
stances differ per publisher:

- **NIST** (CSF 2.0, AI RMF, GenAI Profile, SP 800-53) — US Government work,
  public domain; statements reproduced verbatim from official sources.
- **CIS Controls v8** — safeguard and control statements are reproduced
  **verbatim** under CIS's CC BY-NC-ND 4.0 license (non-member terms):
  non-commercial use only, no derivative works, and commercial use requires
  prior approval from Center for Internet Security. Attribution travels with
  the catalog header (`frameworks/cis_controls.yaml`).
- **ISO/IEC** (27001, 42001) — clause IDs and titles are factual identifiers;
  descriptions are original paraphrases, never verbatim standard text.
- **BNM RMiT, MAS TRM** — paraphrased only; clause IDs and headings are
  factual identifiers.
- **PDPA (Act 709, Malaysia)** — statutory text paraphrased only; section
  numbers are factual identifiers. No verbatim quotation of the Act.

This repository's own code is MIT-licensed ([`LICENSE`](LICENSE)); the bundled
framework content keeps its publisher's terms — see [`NOTICE`](NOTICE) for the
full separation, and [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) (decision D1)
for per-publisher detail.

## AI Assistant

The AI assistant connects to a local LLM via the OpenAI-compatible API (e.g., Basalt-Ampere running Qwen4). It can:

- Explain any control in plain language
- Draft policy documents aligned to specific frameworks
- Compare controls across frameworks
- Generate audit preparation checklists

**Privacy:** All AI processing happens locally. No data is sent to external APIs.

## Web Dashboard

`python -m src.cli serve` starts a FastAPI backend plus a single-page frontend
(no build step, no external CDNs — Chart.js is vendored, so it works fully
offline on a LAN). Default address: **http://localhost:8090**.

The server binds to `127.0.0.1` by default and has **no authentication** — that
is deliberate for a local-first tool. Exposing it on a LAN is opt-in
(`GRC_WEB_HOST=0.0.0.0` or `web.host` in the config), prints a prominent startup
warning, and should always be paired with TLS (see Deployment below). The Docker
deployment sets `GRC_WEB_HOST=0.0.0.0` explicitly so the published container port
stays reachable from your LAN.

What you can do in the browser:

- **Pick a standard** (ISO 27001:2022, NIST CSF 2.0, BNM RMiT, CIS Controls v8)
  and browse/search its controls; mark each one implemented / partial / planned /
  not implemented with evidence notes.
- **Run multiple named assessments** — each is an independent workspace stored in
  SQLite, so you can track ISO now and RMiT later without mixing data.
- **See compliance at a glance**: coverage donut, per-group gap bars, maturity
  radar (current vs target level, 0–5 scale) with drill-down, plus a unified
  cross-framework theme view (clearly labelled as heuristic, not an authoritative
  crosswalk).
- **Coverage ripple & curated crosswalk**: declaring a control surfaces the
  requirements it also addresses in other frameworks — standard-sanctioned
  references within a catalog, plus hand-curated pairings (e.g. BNM RMiT ↔ ISO
  27001, PDPA principles ↔ ISO 27001 Annex A) with an original rationale and an
  explicit candidate/verified status, so SME-reviewed mappings are never confused
  with drafts.
- **Statement of Applicability**: for ISO 27001 assessments, an SoA panel shows
  the clause 6.1.3(d) decision per control (applied / excluded / pending) with
  one-click CSV/PDF/DOCX downloads; non-ISO assessments get an honest note
  instead of a fabricated document.
- **Risk register** with inherent/residual scoring and band movement; risks can be
  linked to an assessment and control, carry a treatment decision (cl. 6.1.3
  vocabulary) with rationale, and undecided ones are flagged — never hidden. A
  candidates panel derives provisional risk items from declared gaps: preview
  only, one click to pre-fill the register form, scores always yours.
- **Corrective-action tracking** (cl. 10.2): register risks carry owner /
  due-date / status actions with read-time overdue flags; recording a `mitigate`
  decision prompts follow-up work — suggestion-only, never auto-created.
- **Compliance calendar**: human-recorded recurring obligations whose next-due
  dates recompute forward from recorded anchors at read time — upcoming-only,
  and statutory deadlines are never inferred.
- **Policy hub**: recorded policy documents (status, approval, review history)
  with a single-step derived review state; a missed review stays honestly overdue
  until a new one is recorded.
- **Incident register**: PDPA breach records with per-channel notification states
  derived from recorded awareness dates; undecided harm is never defaulted to
  "no harm".
- **TPSA workflow**: vendors, the 15-question questionnaire, weighted scoring and
  a markdown report export.
- **AI chat** against your local Basalt model; if Basalt is unreachable the app
  says so plainly instead of failing silently.

"Load example" buttons pre-fill an ISO 27001 assessment and TPSA answers so you
can see every visualization working in two clicks.

## Screenshots

Captured at 1440×900 against a live instance with demo data. Refresh with
`python scripts/capture_screenshots.py` (drives headless Edge over CDP; use
`--base` to point at another instance, `--blank` for the clean-slate shots —
which refuse to run unless the instance is genuinely empty — or `--mobile`
for the 390×844 pass below).

| Dashboard | Assessments |
| --- | --- |
| ![Dashboard](docs/screenshots/dashboard.png) | ![Assessments](docs/screenshots/assessments.png) |

Dashboard KPIs and the status-mix donut for the selected assessment; the
maturity radar refuses to draw below three scored domains and shows an honest
empty note instead of a misleading shape. The Assessments tab lists named
workspaces with declared-control counts and UTC update timestamps.

| Frameworks | Risk register |
| --- | --- |
| ![Frameworks](docs/screenshots/frameworks.png) | ![Risk register](docs/screenshots/risk.png) |

Searchable framework catalog with per-control counts; risk register with
inherent/residual band badges, undecided treatments surfaced (never hidden),
and one-click CSV/PDF/DOCX exports of the working-draft register.

| Compliance dashboard | Unified control view |
| --- | --- |
| ![Compliance dashboard](docs/screenshots/compliance.png) | ![Unified view](docs/screenshots/unified.png) |

Per-standard compliance overview — one card and table row per assessment, with
per-standard toggles; partial catalogs are always labelled mapped-scope. The
unified view lays every catalog side by side; cross-framework links carry
their verification status and the panel states plainly that no shared taxonomy
is invented — never authoritative equivalence.

| Connection map | Evidence probes |
| --- | --- |
| ![Connection map](docs/screenshots/connections.png) | ![Evidence probes](docs/screenshots/evidence.png) |

Curated crosswalk pairs and catalog-declared structural links on one graph —
"verified" means SME-reviewed, candidates stay candidate. The evidence tab
declares probe targets and runs suites against them; numeric observations chart
over time for a selected target and probe, and with nothing declared or
recorded it shows an honest empty note instead of a framed blank canvas.

![Audit trail](docs/screenshots/audit.png)

The change log records every dashboard mutation by entity and action — one
entry per row that actually changed, no fabricated actor (the app has no
accounts), append-only.

| Compliance calendar | Policy hub |
| --- | --- |
| ![Compliance calendar](docs/screenshots/calendar.png) | ![Policy hub](docs/screenshots/policies.png) |

Recurring obligations whose next-due dates recompute forward from recorded
anchors at read time — upcoming-only, and a statutory deadline is only ever
what a human recorded; the policy hub records approval and review history by
hand and advances reviews one step at a time, so a missed review stays
honestly overdue until someone records a new one.

The PDPA breach register derives per-channel notification states from recorded
awareness dates — guideline windows labelled as guideline-derived, undecided
harm never defaulted to "no harm":

![Incident register](docs/screenshots/incidents.png)

| Statement of Applicability | Risk candidates from gaps |
| --- | --- |
| ![SoA panel](docs/screenshots/soa.png) | ![Risk candidates](docs/screenshots/risk-candidates.png) |

The SoA panel lists every Annex A control with its applied/excluded decision —
pending decisions and missing justifications are counted, never fabricated; the
candidates view derives provisional risks from declared gaps, preview-only and
never scored by the tool.

Corrective actions close the loop from treatment decision to tracked remediation
(clause 10.2): owner, due date and status per action; overdue is computed at
read time from recorded dates and statuses, never stored — so completed work
never carries a live overdue flag. The table starts with an honest empty state
until the first action is added:

![Corrective actions](docs/screenshots/actions.png)

Recording a risk with treatment `mitigate` prompts the follow-up — suggestion-only,
never auto-created; Skip dismisses it (v0.10.0):

![Treatment-to-action prompt](docs/screenshots/treatment-link.png)

ServiceNow sync (v0.13) pushes risks and corrective actions to your instance
and pulls changes back; conflicts are logged for a human, never auto-resolved,
dry-run writes nothing, and an unconfigured instance shows an honest disabled
state instead of fake data:

![ServiceNow sync](docs/screenshots/servicenow.png)

| TPSA workflow | AI assistant |
| --- | --- |
| ![TPSA](docs/screenshots/tpsa.png) | ![AI assistant](docs/screenshots/chat.png) |

Vendor third-party assessments with the 15-question questionnaire and weighted
scoring; the AI assistant asks your local model with optional catalog grounding,
and shows a clear offline chip when Basalt is unreachable.

Assessment detail views are deep-linkable (`/#assessment/<id>`), e.g.:

![Assessment detail](docs/screenshots/assessment-detail.png)

The same workspace at phone width (390×844, `--mobile`):

| Dashboard | Compliance |
| --- | --- |
| ![Dashboard mobile](docs/screenshots/dashboard-mobile.png) | ![Compliance mobile](docs/screenshots/compliance-mobile.png) |

| Risk register | Unified view |
| --- | --- |
| ![Risk register mobile](docs/screenshots/risk-mobile.png) | ![Unified view mobile](docs/screenshots/unified-mobile.png) |

Panels stack and forms stay usable at 390px — the honesty rules hold at every
width.

## Statement of Applicability (SoA)

For ISO/IEC 27001 assessments the toolkit generates a Statement of
Applicability — the clause 6.1.3(d) artifact listing every Annex A control with
an applied/excluded decision, implementation status and justification:

```bash
python -m src.cli soa 1                    # JSON document to stdout
python -m src.cli soa 1 --summary          # summary counts only
python -m src.cli soa 1 --format csv       # writes soa_<name>_<date>.csv in cwd
python -m src.cli soa 1 --format pdf --out soa.pdf
```

The same document is available from the dashboard (assessment detail → SoA
panel) and the JSON API (`/api/assessments/{id}/soa`, `.csv`, `.pdf`, `.docx`).

Design constraints that keep the artifact honest:

- **ISO-only.** Generating an "SoA" for another standard would misrepresent the
  artifact, so non-ISO assessments are rejected (CLI exit code 2, HTTP 400).
- **Pending, never fabricated.** Controls with no declared state appear as
  *pending decision* — the generator never invents implementation claims.
- **Justification ≠ evidence.** The justification column carries rationale only
  (why a control is applied or excluded); evidence notes stay out of SoA rows.
  Applied controls without a recorded rationale are counted as
  `justification_missing` in the summary so gaps are visible before review.
- **Working draft.** Every rendered document is labelled as a working draft
  requiring ISMS-owner approval — this tool prepares the artifact, it does not
  approve it.
- **Scope caveat.** The ISO 27001 catalog covers Annex A only (93 controls), so
  generated SoAs always carry an explicit partial-scope note.

## Risk Register & Treatment Decisions

The risk register connects scoring to the ISMS lifecycle: risks can be linked to
an assessment and a specific control, carry a treatment decision using the four
conventional options from ISO/IEC 27001 clause 6.1.3 — **mitigate, transfer,
avoid, accept** — plus a rationale field for the decision record:

```bash
python -m src.cli risks                              # full register with treatments and sources
python -m src.cli risks --assessment 1               # only risks linked to assessment 1
python -m src.cli risk-candidates 1                  # provisional candidates from gaps (preview)
python -m src.cli risk-candidates 1 --json           # machine-readable candidate payload
```

The dashboard's register panel adds a candidates view: declaring control states
produces **provisional risk candidates** derived from the gaps, one click to
pre-fill the register form. Design constraints that keep decisions honest:

- **Candidates are preview-only.** Derivation never persists anything and never
  fabricates likelihood/impact scores — every candidate is labelled `derived`
  and provisional; scoring the risk is always a human decision.
- **Framework-agnostic derivation.** Gap-based candidates work for any catalog
  (ISO is the headline case, not a gate); linkage validation checks the control
  exists in the assessment's own framework.
- **Undecided is surfaced, never hidden.** A risk without a treatment decision
  shows as *undecided* in the register and counts under `undecided` in
  `/api/risk-summary` — silence is not treated as acceptance.
- **Rationale ≠ evidence.** The treatment rationale records *why* a decision was
  taken; control evidence notes stay where they belong (the assessment).
- **No orphan links, no silent deletes.** A control link requires an assessment;
  deleting an assessment with linked risks is refused (HTTP 409) until they are
  unlinked.

### Corrective actions (clause 10.2)

Treatment decisions become tracked work: each register risk can carry corrective
actions with an owner, due date and status (`open` / `in_progress` / `completed` /
`cancelled`) — the ISO/IEC 27001:2022 clause 10.2 loop of gap → risk → decision →
remediation (the 2013 edition numbered this 10.1):

```bash
python -m src.cli actions                        # tracker with read-time overdue flags
python -m src.cli actions --risk 3               # one risk's actions
python -m src.cli action-export --format pdf     # working-draft document
```

Design constraints that keep tracking honest:

- **Actions attach only to registered risks** — never to preview-only candidates;
  a candidate becomes trackable work only after a human registers it.
- **Overdue is computed at read time, never stored.** Only active statuses can be
  overdue; completed or cancelled actions are never flagged however old their due
  date, so a stale flag can never contradict today's date.
- **Clearing a field is an honest operation.** Action edits are full-replacement:
  omitting owner or due date clears them, and the stored state reflects that.
- **No silent deletes.** Deleting a risk with attached actions is refused (HTTP
  409) until the actions are removed first.
- **Exports never invent.** The tracker export is a read-only projection of
  recorded state; human-readable formats mark missing fields explicitly (`(no
  owner recorded)`, `(no due date set)`), CSV keeps empty cells, and every
  non-CSV format carries the working-draft disclaimer.

### Treatment → action linkage (v0.10.0)

Recording a risk with `treatment = mitigate` in the dashboard prompts follow-up:
an amber banner names the risk and offers to prefill the corrective-action form.
The prompt is suggestion-only — nothing is created until you submit it, Skip
dismisses it, and no other treatment ever triggers it (`accept` requires no
action; `transfer`/`avoid` are strategic alternatives, not remediation). The
summary hint line surfaces **mitigate without tracked action: N** — risks whose
decision is mitigate but which carry no corrective action yet. Like every other
counter here, it is computed at read time from recorded state, never stored:
attach an action and the number drops immediately; nothing else about the risk
or the action changes.

## Evidence Probes

Probes turn infrastructure observation into **timestamped evidence**: each run
records what was actually seen — certificate expiry, response headers, port
states, backup age — so compliance claims rest on dated snapshots you can trend,
not on memory. Two rules keep the evidence honest:

- **Evidence ≠ assessment.** A probe result never changes a control's declared
  status. Attaching a result to an assessment is an explicit, logged action that
  appends a traceable snippet (`[probe <key> <timestamp> UTC] ...`) to the
  control's evidence note — you declare the status; the probe only documents it.
- **Observation, not scanning.** `port_exposure` checks only ports you declared
  as expected-open or expected-closed. It never scans. An unexpected listener on
  a must-be-closed port is reported as drift for human review (warn); an
  expected-open port that is closed fails.

### The probe catalog

| Probe | Target kind | Observes | Maps to (existence-checked against loaded catalogs) |
|---|---|---|---|
| `tls_expiry` | https | days until peer certificate expiry — trust verification is intentionally off (expiry probe, not a trust probe) | ISO 27001 A.8.24 / A.8.21 · NIST SP 800-53 SC-8 · BNM RMiT 10.22 / 10.23 |
| `security_headers` | https | presence of five expected security headers | ISO 27001 A.8.26 / A.8.21 · NIST SP 800-53 CM-6 |
| `http_reachability` | https | HTTP status + latency (detective-control evidence) | ISO 27001 A.8.14 / A.8.21 · NIST SP 800-53 SI-4 · BNM RMiT 10.30 |
| `port_exposure` | host_ports | declared ports open/closed vs expectation | ISO 27001 A.8.20 / A.8.22 · NIST SP 800-53 SC-7 · BNM RMiT 10.54 · CIS 13.9 |
| `backup_freshness` | path | newest file mtime under a path vs an age limit | ISO 27001 A.8.13 · NIST SP 800-53 CP-9 · BNM RMiT 10.44 · CIS 11.1 / 11.2 |

Every mapping is checked at load time against the shipped catalogs — a mapping
to a control that doesn't exist fails loudly instead of silently rotting. The
full design contract, including status thresholds and errata, lives in
[`docs/specs/evidence-probes.md`](docs/specs/evidence-probes.md).

### Declaring targets and running

Targets live in the database (not in config), so they survive container
rebuilds. Seed targets for the NAS deployment:

```bash
# The dashboard itself. Serve it over TLS (GRC_TLS_CERT/GRC_TLS_KEY) and use an
# https URL; with a self-signed certificate add --no-verify-tls so the probes
# skip trust verification — every result then records that honestly. Without
# TLS, tls_expiry reports an honest error until it is fronted; that error state
# is itself evidence.
python -m src.cli probe add-target dashboard --kind https --url https://192.168.50.32:8090 --no-verify-tls

# Basalt endpoint ports — declared ports only, no scanning. Point --host at
# wherever Basalt runs (the PC in this deployment).
python -m src.cli probe add-target nas-ports --kind host_ports --host 192.168.50.208 \
    --expect-open 18081

# Backup freshness inside the container's data mount (bind-mounted dataset).
# 48 h, not 24: each scheduled run rewrites the DB, so age at the next run is
# ~24 h — a 24 h threshold would oscillate pass/warn on second-level timing.
# 48 h passes with headroom and still alerts if the scheduler stops for 2+ days.
python -m src.cli probe add-target nas-backups --kind path --path /app/data --max-age-hours 48

python -m src.cli probe list-targets
python -m src.cli probe run              # all enabled targets; exit 1 on warn/fail/error
python -m src.cli probe run --target dashboard
python -m src.cli probe history --limit 20
```

Statuses are `pass / warn / fail / error`, and the exit code is the scheduler
hook: there is no in-app scheduler (dependency-free principle), so the schedule
lives where ops already look — TrueNAS SCALE cron running
`docker exec grc-automator python -m src.cli probe run`, or Windows Task
Scheduler running the same command against a local install. Alert on exit code 1.

The NAS deployment uses a TrueNAS cronjob (Tasks → Cron Jobs, or the API),
created once and persisted in the TrueNAS config:

```bash
midclt call cronjob.create '{
  "description": "GRC Automator daily evidence probe run",
  "user": "root",
  "command": "docker exec grc-automator python -m src.cli probe run",
  "schedule": {"minute": "30", "hour": "7", "dom": "*", "month": "*", "dow": "*"},
  "stdout": true, "stderr": true, "enabled": true}'
```

Daily at 07:30 NAS local time; output is captured in the TrueNAS task log.

The dashboard's **Evidence** tab exposes the same surface: declare targets with
per-kind forms, run now, inspect results with their detail strings, trend any
target × probe over time, browse run history, and attach a result to an
assessment control through the attach panel — which refuses until a status is
declared first (attaching evidence never fabricates a declaration).

Network-remote probes work from anywhere the container can reach; `path` targets
need the observed path visible inside the container, so bind-mount the dataset
you want watched.

## ServiceNow Sync

A **demo capability**, not a real-org integration (spec:
`docs/specs/servicenow-sync.md`). grc-automator acts as the GRC system of record
and syncs its risk register and corrective actions to a ServiceNow instance over
the Table API (`/api/now/table/*`, JSON REST). The build ships with a local mock
simulator, so the full push/pull flow runs offline — no credentials, nothing
leaves the LAN. Pointing at a real instance is opt-in via config only and
clearly labelled (cloud SaaS vs LAN posture; the IRM risk table needs the
Integrated Risk Management plugin on a real instance).

```bash
# Terminal 1: start the mock simulator
python -m src.integrations.servicenow.mock          # listens on 127.0.0.1:8095

# Terminal 2: point the connector at it and sync both ways — env vars only,
# no config-file edit needed (any username/password works against the mock)
GRC_SN_ENABLED=true \
GRC_SN_BASE_URL=http://127.0.0.1:8095 \
GRC_SN_USERNAME=demo \
GRC_SN_PASSWORD=demo \
python -m src.cli sync-servicenow --direction both
```

On Windows PowerShell, set the variables first instead of the inline form:
`$env:GRC_SN_ENABLED="true"; $env:GRC_SN_BASE_URL="http://127.0.0.1:8095"; ...`.
Alternatively edit `config/settings.yaml` (`servicenow.enabled: true`,
`servicenow.base_url: http://127.0.0.1:8095`) — both paths are equivalent.

- **Push** sends risks → `sn_risk_risk` and actions → `task` (table names are
  configurable); **pull** imports unmapped remote records back into the register.
- Idempotent via a `sys_id` mapping table with baseline hashes — unchanged
  records are skipped, not rewritten; every step is logged as an event.
- **Conflicts are logged, never auto-resolved.** When both sides changed, the run
  logs the conflict and changes nothing on either side; resolving one is an
  explicit operator choice: `--on-conflict keep-local|keep-remote`. Without the
  flag the same conflict re-reports on every run — nothing is silently merged.
- **Dry-run** (`--dry-run`) plans only: no remote writes, no DB rows; plan events
  reuse the same vocabulary ("would create/push/apply/import/resolve").
- Delete does not propagate: deleting a record locally leaves the remote one
  orphaned and the next pull re-imports it — documented, logged, expected.

The dashboard's **ServiceNow Sync** tab (Integration group) exposes the same
surface: config-state chip, mapping counts, last-run summary, open-conflict
count, run button with direction + dry-run, and the event log with visually
distinct conflict rows. Credentials come from `GRC_SN_*` env vars only, and
`GRC_SN_ENABLED=true` turns the integration on without any config-file edit;
the committed config carries empty defaults and `enabled: false`, so the rest
of the dashboard needs none of it.

## Configuration

Edit `config/settings.yaml`:

```yaml
database:
  path: data/grc.db

basalt_api:
  host: 127.0.0.1
  port: 18081
  model: qwen4-35b

risk_matrix:
  likelihood_scale: [1, 2, 3, 4, 5]
  impact_scale: [1, 2, 3, 4, 5]
```

Every deployment-relevant setting can be overridden with environment variables —
no file edits needed when moving between machines:

| Variable | Overrides | Default |
|----------|-----------|---------|
| `GRC_DB_PATH` | SQLite database location | `data/grc.db` |
| `GRC_BASALT_HOST` / `GRC_BASALT_PORT` | Local LLM endpoint | `127.0.0.1:18081` |
| `GRC_WEB_HOST` / `GRC_WEB_PORT` | Dashboard bind address (non-loopback binds print a no-auth startup warning) | `127.0.0.1:8090` |
| `GRC_TLS_CERT` / `GRC_TLS_KEY` | Serve the dashboard over HTTPS (paths to cert/key files; both must be set and readable, otherwise it logs a warning and stays on plain HTTP) | unset — plain HTTP |
| `GRC_SN_ENABLED`, `GRC_SN_BASE_URL`, `GRC_SN_USERNAME`, `GRC_SN_PASSWORD`, `GRC_SN_TOKEN_URL`, `GRC_SN_CLIENT_ID`, `GRC_SN_CLIENT_SECRET` | ServiceNow sync enable flag + endpoint + credentials (see ServiceNow Sync above) | integration disabled by default |

## Deployment on TrueNAS (Docker Compose)

The repo ships a `Dockerfile` and `docker-compose.yml` for running the dashboard
as a single container on a NAS (tested target: TrueNAS SCALE on a UGREEN unit).

### What privileges does it need?

**None beyond ordinary container rights.** The app only reads its own files,
writes SQLite into one mounted directory, and listens on one TCP port — no
`NET_ADMIN`, no `privileged: true`, no host devices, no Docker socket. It runs
as an unprivileged user (UID 1000) inside the image.

The one thing to avoid: running **Tailscale as a sidecar container** next to the
app. That variant needs `NET_ADMIN` plus `/dev/net/tun`, which is exactly the
kind of privilege escalation you don't want for a dashboard. TrueNAS SCALE has a
**native Tailscale app** in its catalog that handles the mesh at the system
level — use that instead, and the GRC container stays privilege-free.

### Steps

1. **Create a dataset** for persistent data, e.g. `tank/grc-automator`
   (Storage → Create Dataset). An empty directory is fine: the container seeds
   its template files and creates the database on first start.
2. **Make it writable by UID 1000** (the container's non-root user):
   ```bash
   sudo chown 1000:1000 /mnt/tank/grc-automator
   ```
3. **Get the repo onto the NAS** (`git clone` over SSH, or upload the zip).
4. **Edit `docker-compose.yml`**: set the volume path to your dataset. If
   Basalt runs on another machine (e.g. your PC), create a `.env` file next to
   the compose file containing `GRC_BASALT_HOST=<that machine's LAN or Tailscale
   IP>`; without it the app runs fine with AI Chat showing as offline.
5. **Start it** — either from an SSH shell:
   ```bash
   cd /mnt/tank/grc-automator-src && docker compose up -d --build
   ```
   or in the TrueNAS UI (Apps → your compose project, depending on SCALE
   version), then check the container shows *healthy*.
6. **Access it**:
   - LAN: `http://<nas-lan-ip>:8090` (or `https://` if you enable TLS below)
   - Anywhere: install the TrueNAS **Tailscale** app, join your tailnet, then
     `http://<nas-tailscale-ip>:8090`. No port forwarding, nothing exposed to
     the internet — the dashboard is only reachable from your devices.

> **Path note:** the `/mnt/tank/...` paths above assume a pool named `tank` —
> TrueNAS pools are named at creation, so substitute your own pool/dataset
> mount point wherever they appear.

### Optional: serve over HTTPS

TLS is opt-in. Mount a certificate and key into the container and set
`GRC_TLS_CERT` / `GRC_TLS_KEY` to their in-container paths; the dashboard then
serves TLS on the same port 8090. Once enabled, plain `http://` requests fail
with a connection reset — use `https://<host>:8090`. With a self-signed
certificate browsers show a one-time warning you can accept (or import the cert
into your OS trust store to silence it). Our own NAS deployment runs with TLS
enabled, so its dashboard is HTTPS-only.

### Upgrades and backups

- **Upgrade:** `git pull`, then `docker compose up -d --build`. Your database
  lives on the host dataset, so it survives rebuilds untouched.
- **Backup:** copy the dataset directory (one SQLite file + a few YAML files).

## License

The repository's code is MIT — use it, modify it, share it. The bundled
framework catalogs are **not** covered by that license: each keeps its
publisher's terms (CIS verbatim content is CC BY-NC-ND 4.0 — non-commercial,
no derivatives; NIST content is public domain; ISO/BNM/MAS/PDPA content is
original paraphrase). See [`NOTICE`](NOTICE) for the full breakdown before you
redistribute or build on top of the catalogs.