# Architecture & Design Decisions

This document explains *why* GRC Automator is built the way it is. It is written
for two audiences: engineers who will extend it, and reviewers (audit leads,
hiring managers) who need to see that the design decisions are deliberate —
especially where the tool touches standards, evidence and derived artifacts.

## What this is — and what it isn't

GRC Automator is an **ISMS automation workbench**: it takes declared control
states as input and derives gap analyses, Statements of Applicability, risk
registers with treatment decisions, tracked corrective actions (cl. 10.2),
vendor assessments and timestamped infrastructure evidence as output.

It is deliberately **not** a formal assessment tool, and every derived artifact
says so:

- Generated documents (SoA, risk register exports, compliance reports) carry a
  **working-draft label requiring ISMS-owner approval**. The tool prepares the
  artifact; a human approves it.
- Gap-derived risk candidates are **provisional previews** — never auto-persisted,
  never scored by the tool. Scoring is always a human judgement.
- Undecided treatment decisions are **surfaced, never hidden**. Silence is not
  treated as acceptance.
- Probe results are **evidence, not assessments**: they never change a declared
  control status; attaching one is an explicit, logged action.

These invariants are enforced in code and covered by tests, not just documented.

## Layered structure

```
frameworks/*.yaml          verified catalogs (10 frameworks, clause-cited)
crosswalks/*.yaml          curated hand-verified cross-framework pairings
        │
        ▼
src/utils/framework_loader.py    normalises every native YAML shape into one
                                 Control model — engines never special-case a framework
        │
        ▼
src/engines/               pure logic: gap analysis, SoA, risk scoring/register,
                           derivation, TPSA, probes, maturity, coverage, exports
        │
        ├──► src/cli.py            argparse CLI (every engine reachable headlessly)
        ▼
src/models/db.py           single SQLite file — assessments, declarations, risks,
                           corrective actions, probe targets/results, TPSA vendors
        │
        ▼
src/web/app.py             FastAPI JSON API + static single-page frontend
src/ai/                    optional local-LLM layer (OpenAI-compatible client)
```

Two rules keep the layers honest:

1. **Engines are framework-agnostic.** `framework_loader` normalises ISO themes,
   CSF subcategories, RMiT clauses, CIS safeguards, SP 800-53 controls and TRM
   subsections into the same `Control` model, so an engine written for ISO works
   unchanged against BNM RMiT. Framework-specific behaviour lives only in the
   loader and in catalog metadata (scope labels, verification dates).
2. **The CLI and the API are thin wrappers over engines.** There is one
   implementation of every computation; the dashboard cannot drift from the CLI,
   because both call the same code.

## Design decisions

### D1 — Verified catalogs, cited clauses, original wording

Every catalog in `frameworks/` was verified against an authoritative source
before use, and each YAML header records publisher, version, verification date
and licensing stance. Control statements are **original practitioner-written
descriptions keyed to clause IDs** — never verbatim standard text where the
publisher holds copyright:

| Publisher | Stance |
|---|---|
| ISO/IEC (27001, 42001) | Clause IDs and titles are factual identifiers; descriptions in original words. No verbatim quotation. |
| NIST (CSF, AI RMF, GenAI Profile, SP 800-53) | US Government work — public domain; SP 800-53 statements reproduced verbatim from the official OSCAL catalog. |
| CIS Controls v8 | Verbatim with attribution per CIS terms. |
| BNM RMiT, MAS TRM | Paraphrased only; clause IDs and headings are factual identifiers. |
| PDPA (Act 709, Malaysia) | Statutory text paraphrased only; section numbers (ss6–12, A1727 duties) are factual identifiers. No verbatim quotation of the Act or its regulations. |

The loader asserts uniqueness of control IDs at load time, so a corrupted or
duplicated catalog fails loudly instead of silently rotting.

### D2 — No same-ID cross-framework matching

Two frameworks using the same ID (e.g. `A.8.5` in ISO and something unrelated
elsewhere) are **not** assumed to mean the same thing. The `/api/map` heuristic
is clearly labelled as a suggestion tool; the only authoritative pairings live
in `crosswalks/` — hand-curated, SME-reviewable mappings (currently 14 verified
BNM RMiT ↔ ISO 27001 pairs and 9 candidate PDPA ↔ ISO 27001 pairs) that carry an
explicit candidate-vs-verified status and an original rationale. Standard-sanctioned
cross-references *within* a catalog (e.g. ISO 42001's own clause links) are
preserved separately and used for the coverage-ripple view.

### D3 — Honesty as a first-class requirement

Derived artifacts must never masquerade as formal ones. Concretely, enforced in
code:

- **Provisional labelling** — every derived output (candidates, exports of
  undecided registers) is marked provisional/derived; the label survives into
  CSV/PDF/DOCX renderings.
- **No fabricated data** — the SoA generator reports *pending decision* for
  undeclared controls and counts missing justifications; it never invents
  implementation claims. Risk candidates carry no likelihood/impact scores.
  Exports render undecided treatments as the literal recorded state
  `undecided` and unscored residuals as `(not scored)` / empty cells.
- **Validate before write** — `demo-seed` validates every row against shipped
  catalogs before writing anything, labels all seeded content fictional, and
  refuses to run when demo names already exist.
- **Justification ≠ evidence** — SoA justification carries rationale only;
  evidence notes stay in the assessment. Same separation for treatment
  rationale vs control evidence.
- **Suggestion-only linkage** — a `mitigate` decision prompts corrective-action
  creation but never auto-creates anything (v0.10.0); risks whose mitigation is
  untracked surface via a read-time counter, so silence is not treated as
  coverage.

### D4 — Evidence ≠ assessment (probe design)

The probe suite (`src/engines/probes.py`) observes infrastructure and records
timestamped results; it never touches control status. Attaching a result to an
assessment is an explicit action that appends a traceable snippet
(`[probe <key> <timestamp> UTC] ...`) to the control's evidence note — the human
declares the status, the probe only documents it. `port_exposure` checks **only
declared ports** (no scanning), and every probe→control mapping is existence-
checked against loaded catalogs at load time. Full contract:
[`docs/specs/evidence-probes.md`](specs/evidence-probes.md).

### D5 — Dependency-free, offline-capable web stack

The frontend is a single-page vanilla app with **vendored Chart.js v4.4.4** — no
CDNs, no build step, no npm. Rationale: the deployment target is a LAN NAS that
must work with no internet egress, and a reproducible image built from a git
checkout. The backend is FastAPI; the probe suite uses only Python stdlib
(`ssl`, `socket`) plus the existing HTTP client. Tests are fully offline (fake
transports, `TestClient`), which is what makes the CI gate deterministic.

### D6 — Sovereign AI

The assistant talks to a local LLM (Basalt, OpenAI-compatible API) on the same
LAN; no assessment data or prompts leave the network. If the model is
unreachable the dashboard says so plainly instead of failing silently. For
regulated finance (BNM RMiT outsourcing rules, PDPA), keeping GRC data and AI
inference inside the perimeter is a feature, not an accident.

### D7 — Storage: one SQLite file, env-overridable

All mutable state lives in a single SQLite database (`GRC_DB_PATH`, default
`data/grc.db`). Probe targets live **in the database, not in config**, so they
survive container rebuilds. Deployment bind-mounts one dataset directory;
backup is copying that directory plus `git pull` for code.

### D8 — No in-app scheduler

There is deliberately no cron inside the app. The probe run exits with code 1 on
warn/fail/error, so the schedule hook lives where ops already look: a TrueNAS
SCALE cronjob or Windows Task Scheduler running `docker exec ... python -m
src.cli probe run`. Fewer moving parts, standard alerting paths, nothing to
keep alive.

### D9 — Container posture: privilege-free

The Dockerfile is `python:3.12-slim`, runs as non-root UID 1000, and needs no
capabilities beyond ordinary container rights (no `NET_ADMIN`, no host devices,
no Docker socket). TLS is opt-in via `GRC_TLS_CERT`/`GRC_TLS_KEY`. The README
documents why a Tailscale *sidecar* would be the wrong shape (it needs
`NET_ADMIN` + `/dev/net/tun`) and points to the NAS-native app instead.

### D10 — Tests as the quality gate

The suite (477 tests) covers engines, API endpoints and CLI wiring with fake
transports and in-memory/temp databases — no network, no LLM required. GitHub
Actions runs it on every push to `main` and on PRs; CI green is a release
prerequisite. There is no separate linter — the suite is the gate.

UI behaviour that cannot be asserted offline (focus flow, scroll-into-view,
banner visibility) gets a scripted browser checklist run against the live
deployment before each release. That loop earns its keep: it caught a real CSS
bug in v0.10.0 (an author `display:flex` rule overriding the UA `[hidden]` rule,
so the suggestion banner never visually hid), fixed and re-verified as v0.10.1.

## Data model (conceptual)

- **Assessment** — named workspace bound to one framework catalog; holds declared
  control states (status + evidence notes), so ISO and RMiT work never mix.
- **Control state** — a human declaration against a catalog control. The single
  source of truth for gap analysis, SoA decisions and candidate derivation.
- **Risk** — optional assessment/control linkage, inherent/residual scores
  (human-entered), treatment decision from the cl. 6.1.3 vocabulary with
  rationale; `undecided` is a first-class recorded state.
- **Risk candidate** — derived from declared gaps; ephemeral preview, never
  persisted automatically, never scored by the tool.
- **Corrective action** — cl. 10.2 tracked work attached to a registered risk
  (owner/due-date/status); overdue is computed at read time, never stored, and
  deleting a risk with attached actions is refused (HTTP 409) until they are
  removed first.
- **Probe target / result** — declared observation targets and timestamped run
  results with trend history; attach-to-assessment is logged.
- **TPSA vendor + answers** — questionnaire responses, weighted scoring,
  markdown report export.

## Extending it

- **Add a framework**: one YAML file in `frameworks/` (header: publisher,
  version, verification date, licensing stance) + one parser branch in
  `framework_loader.py`. Every engine picks it up automatically.
- **Add an engine**: pure module in `src/engines/`, wired into CLI and API as
  thin wrappers; cover it with offline tests.
- **Add a probe**: catalog entry with target kind, status thresholds and
  control mappings — mappings are existence-checked at load time, so a typo
  fails loudly.
- **Add a crosswalk pair**: `crosswalks/` YAML with rationale and candidate/
  verified status; never auto-derived from ID similarity.

## Known limits (stated plainly)

- The ISO 27001 catalog covers **Annex A only** (93 controls); generated SoAs
  always carry an explicit partial-scope note — clauses 4–10 are management-
  system requirements handled by the ISMS process, not this generator.
- The heuristic mapper is a suggestion tool; only curated crosswalks are
  authoritative.
- Demo content is fictional and labelled as such.
- Nothing here replaces a formal assessment or an auditor's judgement — the
  tool's job is to make the human's job faster and its evidence cleaner.