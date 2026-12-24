# Risk heatmap v2 — v0.16.0 specification

Status: approved design, implemented in this release.
Spec author: project owner + AI assistant. No verbatim standard or statutory
text is reproduced (licensing stance, same as the other specs).

## 1. Goal

The inherent-risk heatmap (5×5 likelihood × impact grid with band colours and
per-cell counts) has existed since the risk-register work. What commercial GRC
tools add on top of a bare grid is twofold: a **residual view** (the same grid
plotted on post-treatment scores) and **drill-down** (clicking a cell filters
the register to exactly the risks in that cell). This release adds both, and
fixes a latent inconsistency found while scoping: band thresholds were
duplicated in three client-side places (cell colours in `app.js`, legend ranges
and the register-panel hint in `index.html`) while the server computes bands
from configurable `settings.yaml` thresholds. A customised matrix would have
coloured cells differently from the badges the API returns.

## 2. View toggle — inherent / residual

- Two buttons above the grid switch the plotted scores: **Inherent** (default,
  unchanged behaviour) or **Residual**.
- Residual mode plots only risks that carry *both* residual likelihood and
  impact. A risk without a residual score is never placed in a cell — there is
  no inferred position for it.
- When residual mode has unscored risks, a note states the count plainly:
  "N of M risks have no residual score yet — not plotted in this view." The
  same number the register summary already reports as `residual_unscored`.
- View mode is transient UI state; it is not persisted and resets to Inherent
  on reload.

## 3. Cell drill-down

- Cells with a count > 0 are clickable. Clicking one filters the risk-register
  table to exactly the risks whose plotted scores (per the current view) match
  that cell's likelihood × impact pair.
- A banner above the register table states what is shown — "Showing X of Y
  registered risks — inherent L4 × I3" — with a Clear-filter button. The
  selected cell keeps an outline while the filter is active.
- Clicking the selected cell again, clicking Clear, or switching the view mode
  clears the filter and restores every row.
- The filter is transient: reloading the register (add/edit/delete) clears it,
  so a stale coordinate never silently hides rows after the data changed.
- Filtering is client-side over the already-loaded register; no new endpoint,
  no server-side filtering, nothing written to the database.

## 4. Band thresholds — single source of truth

- `/api/risk-summary` gains a `matrix` key:
  `{"thresholds": {"low": int, "medium": int, "high": int}}`, taken from the
  same `RiskMatrix` the API uses to band every risk payload.
- The frontend derives all three threshold-dependent displays from it: cell
  colours, legend ranges ("Low 1–6", "Medium 7–12", …), and the register-panel
  hint. With default settings these render exactly as before (low ≤ 6, medium
  ≤ 12, high ≤ 19, critical ≥ 20).
- If the summary fetch fails, the frontend keeps its built-in defaults — the
  same values it hardcoded before, so behaviour degrades to today's, never to
  something invented.

## 5. Honesty rules

- Cell numbers are exact counts of stored scores in the current view; no
  inference, no interpolation, no projected residuals.
- Residual mode never fabricates a position for an unscored risk; the note
  states how many are missing rather than hiding them.
- The filter banner always states both numbers (shown / total) so a filtered
  view can never be mistaken for the whole register.
- Band boundaries come from the server matrix; the client no longer duplicates
  threshold logic as its own source of truth.

## 6. Out of scope

- The grid remains 5×5: custom likelihood/impact *scales* in `settings.yaml`
  are not reflected in the grid geometry (thresholds are, scales are not —
  scale support would need grid dimensions and axis labels driven by config).
- No persistence of view mode or filter across reloads.
- No server-side filtering endpoint; drill-down is a pure view over loaded data.
- Risk-export documents are unchanged — exports keep their own honest shapes.

## 7. Tests

- `test_risk_summary_exposes_matrix_thresholds` (tests/test_risk_register.py):
  the summary exposes the configured default thresholds, so the frontend's
  banding matches the server's.
- Frontend behaviour (§2–§3) is verified manually against a seeded instance:
  residual counts match `residual_unscored` arithmetic, drill-down shows/hides
  exactly the matching rows, and clearing restores all rows.