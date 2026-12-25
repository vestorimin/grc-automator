# Mobile forms and screenshot coverage — v0.24.0 specification

Status: approved design — implementation lands in v0.24.0.
Spec author: project owner + AI assistant. No verbatim standard or statutory
text is reproduced (licensing stance, same as the other specs).

## 1. Goal

The first-run UI review checked the dashboard at a 390×844 mobile viewport and
found two form defects, plus a documentation gap: the screenshot script covers
only part of the tab set and has no mobile pass, so mobile regressions are
invisible to the docs pipeline. This spec fixes both forms and closes the
coverage gap.

## 2. Dashboard assessment select overflow (finding P3-8)

`#dash-assessment-select` sits inside a `label.inline-label` in the Compliance
overview `.panel-head` (`src/web/static/index.html`). The `.form-grid`
normalization rules (`width: 100%; min-width: 0` on direct children,
`src/web/static/styles.css`) do not apply here — an inline label is not a grid
child — so at 390px the select's intrinsic width (the longest assessment name)
overflows the viewport horizontally.

Fix (CSS only): let the inline label shrink and its select fit the container —
`label.inline-label { min-width: 0; }` plus
`label.inline-label select { min-width: 0; max-width: 100%; }`. The
`.panel-head` already wraps (`flex-wrap: wrap`), so on narrow screens the label
drops below the heading instead of overflowing. No markup changes; desktop
layout is unaffected (selects keep their intrinsic width when there is room).
The rule is scoped to `inline-label` generally, so every panel-head select
benefits, not just the dashboard one.

## 3. Risk status select unlabeled (finding P3-9)

In the Add risk form (`src/web/static/index.html`), every field is wrapped in a
`<label>` or carries a placeholder — except `#risk-status`, a bare `<select>`
whose meaning (Open / Treating / Accepted / Closed) is invisible until opened.

Fix: wrap it as `<label>Status <select id="risk-status">…</select></label>`,
matching the sibling pattern (e.g. "Inherent likelihood"). The `.form-grid >
label` normalization already styles wrapped labels, so no CSS change is needed.
Option values and the default ("open") are unchanged — no semantic change.

## 4. Screenshot coverage (finding P4-13)

`scripts/capture_screenshots.py` omits five tabs from its populated shot list —
Compliance, Unified view, Connection Map, Evidence, Audit trail — and
`launch()` pins a single 1440×900 desktop viewport.

Fix, part one — extend the populated shot list with the five missing tabs,
using the same ready-marker pattern as existing shots (a loader-rendered marker
means "loaded", honest whether rows exist or an empty state shows):

- `compliance.png` — `#compliance`; ready once the compliance loader has
  rendered its table or empty state.
- `unified.png` — `#unified`; ready on the `#uni-count` chip text.
- `connections.png` — `#connections`; ready on the `#conn-count` chip text.
- `evidence.png` — `#evidence`; ready once the probe-target table has rendered.
- `audit.png` — `#audit`; ready on the `#audit-hint` text being set.

Fix, part two — add a mobile pass. Parameterize the viewport instead of
hard-coding it in `launch()`: default stays 1440×900 desktop (existing shots
unchanged); a `--mobile` flag re-pins device metrics to 390×844 with
`mobile: true` and captures a small set — dashboard, compliance, risk, unified
— into `-mobile.png` names so desktop shots are never overwritten. The mobile
pass runs in populated mode against the same seeded demo workspace (no separate
seeding), and `cleanup_temp_risk` still runs once at the end exactly as today.

Fix, part three — document both in the README Screenshots section: the five new
desktop tabs and the mobile pass, with captions that match what the images show
(same rule as the clean-slate spec).

## 5. Honesty rules

- Mobile shots come from the same seeded demo workspace as desktop shots; no
  placeholder data, no hidden rows.
- Ready markers mean "loader finished", never "data present" — a shot is honest
  whether the tab shows rows or its empty state.
- Captions describe exactly what each image shows.

## 6. Out of scope

- No engine, API, catalog or crosswalk changes.
- The launcher and app stay dependency-free; the capture script keeps using its
  existing stdlib + CDP approach (no new tooling dependencies).
- Blank-mode shots are unchanged (`--blank` still requires a genuinely empty
  instance).
- Incident edit/delete button stacking, calendar form crampedness, and
  connection-graph node label collisions remain deferred (P4 findings).