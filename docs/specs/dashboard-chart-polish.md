# Dashboard chart and chat polish — v0.24.0 specification

Status: approved design — implementation lands in v0.24.0.
Spec author: project owner + AI assistant. No verbatim standard or statutory
text is reproduced (licensing stance, same as the other specs).

## 1. Goal

The first-run UI review found five presentation gaps on the Dashboard,
Assessments, Chat and Evidence tabs. None is an honesty violation; each makes
an honest number harder to read, or an empty panel look broken. This spec
polishes all five without touching engines, API shapes, or the vendored
Chart.js build.

## 2. Group-bar tick labels (finding P2-3)

`renderGroupBars` (`src/web/static/app.js`) truncates y-axis ticks with
`shortLabel(name, 24)` — mid-word cuts like "Amendment Act A1727 dut…". The
tooltip already carries the full name, but the axis itself reads as broken.

Fix: replace single-line truncation with a two-line wrap helper — split at word
boundaries near ~30 characters per line, maximum two lines; names longer than
that get an ellipsis on the second line. Chart.js tick callbacks accept arrays
for multi-line ticks, so no layout change is needed. The tooltip keeps showing
the full name. Radar point labels (`shortLabel(d.domain)`, default 16) are
unchanged — domain theme names are short.

## 3. Maturity radar degeneracy (finding P2-4)

`renderMaturityRadar` draws whenever at least one scored domain exists; with
one or two domains the radar collapses to a sliver — a visual that implies more
than it shows.

Fix: require ≥3 scored domains to draw. Otherwise hide the canvas and show
`#radar-empty` with case-specific text:

- 0 scored domains: the existing "Select an assessment with declared control
  states to see maturity by domain."
- 1–2 scored domains: "The radar needs at least three scored domains — declare
  more control states to draw it. The Domains table lists what is scored so
  far."

The Domains table keeps rendering in every case (honest drill-down, unaffected).
When switching from drawn to not-drawn, destroy the existing chart instance via
the `charts` registry so a stale figure cannot linger.

## 4. Clickable-row hover affordance (finding P2-5)

Assessment rows (and other `.clickable` rows) have `cursor: pointer` and click
handlers, but the generic row hover tint (`rgba(79, 142, 247, 0.05)`) is
identical for clickable and static rows — interactivity is not signalled.

Fix: add a stronger hover tint scoped to `.table tbody tr.clickable:hover td`
(same accent family, roughly double the alpha), so interactive rows visibly
differ from static ones. CSS only; no JS changes.

## 5. Chat example prompt chips (finding P2-6)

The Chat tab is sparse: one textarea and a placeholder, no guidance on what to
ask. The backend (`/api/chat`, `src/web/app.py`) is catalog-only and stateless
— it grounds answers in catalog excerpts, never in workspace data — so example
prompts must be questions answerable from catalog content.

Fix: render a row of example prompt chips under the chat form, one per loaded
framework (from `state.frameworks`), each phrased as a neutral catalog
question — e.g. "What does {framework name} say about access control?". Clicking
a chip fills `#chat-question` and focuses it; no auto-submit, so the user can
edit before asking. A hint line under the chips states plainly that examples
are answered from catalog excerpts, not from workspace data. Chip wording uses
neutral verbs ("say about") — no framework is described as issuing requirements
it does not issue.

## 6. Evidence Trend empty state (finding P2-7)

`loadEvTrend` draws the line chart even when the selected target+probe has zero
observations, leaving an empty framed canvas that looks broken. (It only
early-returns when no target/probe is selected.)

Fix: add `<p class="empty-note" id="ev-trend-empty" hidden>` inside the Trend
panel's `.chart-box` (`src/web/static/index.html`) — the same pattern as
`#donut-empty` / `#bars-empty`. When the point list is empty: hide the canvas,
show the note ("No observations yet for this target and probe — run the suite
to record data points."), and destroy any stale chart instance. Otherwise: show
the canvas, hide the note, draw as today.

The early-return case (nothing selected yet) gets the same treatment rather
than leaving a framed blank canvas: "No probe targets declared yet — declare
one above, then run the suite to record data points." when no targets are
declared, otherwise "No probes available for the selected target — pick another
target." (Added during v0.24.0 caption verification — the demo workspace
declares no targets, so the original fix alone left the blank canvas visible.)

## 7. Out of scope

- No backend or API changes; chat grounding stays catalog-only/stateless.
- No chart library changes (vendored Chart.js v4.4.4 stays); no new
  dependencies.
- Incident edit/delete button stacking, calendar form crampedness, and
  connection-graph node label collisions are deferred (P4 findings, not in this
  release).