# Demo scenarios — v0.15.0 specification

Status: approved design, implemented in this release.
Spec author: project owner + AI assistant. No verbatim standard or statutory
text is reproduced (licensing stance, same as the other specs).

## 1. Goal and positioning

`demo-seed` (v0.7.x) made a populated workspace one command away. Evaluators
and new users also need the *other* half of the story: what the product looks
like **before** any data exists — the true day-one state, where gap coverage
is honestly "unassessed" rather than fabricated.

v0.15.0 makes both states first-class and side-by-side runnable:

- **Clean slate** — an empty database; the dashboard shows zero assessments,
  empty compliance overview, all catalogs loaded. This is what a fresh
  install looks like, and what onboarding starts from.
- **Populated** — the full demo workspace (three assessments, risk register
  with treatment decisions, scored TPSA vendor), now seedable under any
  organisation name via `--org-name`.

Positioning: an evaluation story, not a product feature toggle. The dashboard
never gains a "demo mode" switch — one instance always reflects exactly one
workspace state (see §5).

## 2. Scenarios

### 2.1 Clean slate

No code required: pointing `GRC_DB_PATH` at a fresh file and serving gives an
empty workspace. `init_db` runs on first request, so the schema exists with no
rows. Nothing is seeded, nothing is faked — unassessed stays unassessed.

### 2.2 Populated (org-name parameterised)

`demo-seed --org-name NAME` seeds the same fictional workspace under NAME:

- Assessment names derive as `"{org} - ISMS Assessment"`,
  `"{org} - RMiT Assessment"`, `"{org} - PDPA Assessment"`.
- Default remains `"Demo Bank Berhad"` — existing databases (including the
  NAS instance) keep working unchanged; no migration, no rename step.
- The JSON payload gains `org_name`; the human output names the org.
- Everything else is untouched: same example files, same validate-before-write
  order, same fictional labelling in notes and output.

## 3. CLI contract

```
demo-seed [--json] [--org-name NAME]
```

- `--org-name` is stripped; empty or whitespace-only is rejected with a clear
  error **before any write** (same guarantee as control-ID validation — the
  database file is not even created).
- Re-run guard: the three derived assessment names are checked as before. The
  vendor check (`Acme Cloud Sdn Bhd`) is **org-independent**: seeding a second
  org into an already-seeded database still aborts on the vendor collision,
  so two demo workspaces can never share one database by accident.

## 4. Launcher — `scripts/demo_scenarios.py`

Stdlib-only convenience wrapper (dev tooling, same rule as the screenshot/GIF
builders). Behaviour:

1. Databases live under `<system temp>/grc-automator-demo/`
   (`company_a.db`, `clean_slate.db`) — never inside the repo, never near a
   real workspace.
2. Seeds the populated scenario only when its database is missing; reuses an
   existing one (no destructive defaults).
3. Starts both servers on configurable ports (default 8090 / 8092); a port
   already serving is reused, not double-bound.
4. Opens both browser tabs once both health checks pass.
5. Ctrl+C stops only the servers this command started; processes it did not
   start are left alone.
6. `--reset` deletes both demo databases for a fresh start; `--org` renames
   the populated scenario's org; `--no-browser` skips tab opening.

## 5. Honesty rules

- Every seeded row stays labelled fictional (`DEMO_NOTE` in the database and
  in output), regardless of org name.
- The blank scenario is genuinely blank — no placeholder scores, no invented
  "0%" coverage; the UI's unassessed states do that work truthfully.
- Demo databases are isolated by construction (temp dir, explicit
  `GRC_DB_PATH`); the demo never touches a real workspace unless asked.
- No in-dashboard scenario toggle, by design: shipping a toy mode would cut
  against the product's honesty posture. The two-tab workflow is the toggle.

## 6. Out of scope

- No changes to engines, catalogs, crosswalks or API shapes beyond the added
  `org_name` payload key.
- The NAS instance keeps its existing seeded org ("Demo Bank Berhad"); this
  release does not re-seed or rename anything there.
- No automated screenshot/GIF regeneration for the blank scenario (the README
  GIF still shows the populated workspace).