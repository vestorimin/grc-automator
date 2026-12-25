# Five-Minute LAN Demo

A walkthrough for presenting GRC Automator on your own network — e.g. a team
demo against the deployment at `https://<nas-host>:8090` (self-signed cert:
accept the warning once). Everything below is visible in the shipped dashboard;
no slides required.

## Before you start

- The container is running and reachable from the presenting machine.
- Optional: a local LLM (Basalt) on the LAN so the AI assistant answers live.
  If it is unreachable the app says so plainly — that honesty is part of the
  demo, not a failure of it.
- Open the dashboard in a normal window so the sidebar renders at full width.

## The beats (~30 s each)

1. **Dashboard** — KPIs, status-mix donut, coverage-by-domain bars, maturity
   panel. Point at the version chip: every number on this page is derived from
   declarations a human recorded; nothing is fabricated or silently decided.
2. **Assessments → open an ISO 27001 workspace** — control declarations drive
   the gap analysis; the SoA panel lists every Annex A control with its
   applied/excluded decision, and pending decisions are counted, never guessed.
3. **Risk register** — inherent/residual bands, and *undecided* treatments
   surfaced rather than hidden. This is the honesty wedge: the tool refuses to
   invent a decision you have not made.
4. **Compliance calendar** — next-due dates recompute forward from recorded
   anchors at read time; upcoming-only, never overdue without evidence, and no
   statutory deadline is ever inferred.
5. **Policy hub** — approval and review history recorded by people; a missed
   review stays honestly overdue until someone records a new one.
6. **Incidents** — the PDPA breach register: per-channel notification states
   derived from recorded awareness dates, guideline windows labelled as
   guideline-derived, undecided harm never defaulted to "no harm".
7. **TPSA** — vendor questionnaire, weighted scoring, markdown report export.
8. **AI assistant** — ask a GRC question; the model runs on your own LAN and
   the data never leaves it. If the model is down, the offline chip says so.
9. **ServiceNow sync** — disabled by default; dry-run writes nothing and
   conflicts are logged for a human, never auto-resolved.

## Closing line

> "Declare once, report many. Every artifact is provisional until a human
> reviews it — nothing fabricated, nothing silently decided."

Then point at the repo: the tests badge, the CHANGELOG, and `docs/specs/`
(every feature shipped spec-first).

## Likely questions (short answers)

- **Why SQLite?** Single-file, self-hosted, zero-ops — right-sized for a team
  workbench running on a NAS.
- **Why no SSO/RBAC yet?** Deliberate scope call: this is a practitioner
  workbench, not a multi-tenant platform; auth at the LAN level is enough here.
- **Is the PDPA text verbatim?** No — statutory notes are paraphrased; the Act
  itself is not reproduced. ISO control IDs/titles are factual references only.
- **Where does AI data go?** Nowhere off-network: the assistant calls a local
  model on your LAN; unreachable means an honest offline chip, not a fallback.