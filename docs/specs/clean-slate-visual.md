# Clean-slate visual — v0.15.1 specification

Status: approved design, implemented in this release.
Spec author: project owner + AI assistant. No verbatim standard or statutory
text is reproduced (licensing stance, same as the other specs).

## 1. Goal

v0.15.0 shipped the two-scenario demo workflow but deferred the blank-scenario
visuals (§6 of `demo-scenarios.md`): every README screenshot shows a populated
workspace, so an evaluator never sees the true day-one state in the docs. This
release closes that gap with clean-slate screenshots and a README deploy-path
note.

## 2. Blank shot set

`scripts/capture_screenshots.py --blank` captures against a zero-assessment
instance:

- `dashboard-blank.png` — dashboard with its real empty states visible: zero
  KPIs and the "No declared control states yet…" / "Select an assessment…"
  notes in the compliance overview and maturity model. Capture waits until
  those notes are rendered, so the image never shows a half-loaded view.
- `assessments-blank.png` — Assessments tab with its empty row ("No
  assessments yet — create one above, or load the example states.").

## 3. Honesty rules

- The tool refuses to run `--blank` against an instance that has any
  assessments: blank visuals must come from a genuinely empty workspace, never
  a populated one with rows hidden.
- No placeholder scores, no invented "0%" coverage — the UI's unassessed states
  do that work truthfully (same rule as the v0.15.0 clean slate).
- README captions describe exactly what the images show: a seeded workspace vs
  a fresh database where nothing is declared.

## 4. README changes

- "Two scenarios side by side" gains a populated-vs-clean-slate dashboard pair
  with an honest caption.
- The Screenshots section documents `--blank`.
- The Deployment section gains a path note: `/mnt/tank/...` assumes a pool
  named `tank`; substitute your own pool/dataset mount point.

## 5. Out of scope

- No changes to engines, catalogs, crosswalks, API shapes or the dashboard.
- The README GIF still shows the populated workspace (regeneration remains
  deferred, as in v0.15.0 §6).
- Populated screenshots are not recaptured; the existing ones stay current.