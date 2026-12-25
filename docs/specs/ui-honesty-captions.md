# Honest captions — v0.24.0 specification

Status: approved design — implementation lands in v0.24.0.
Spec author: project owner + AI assistant. No verbatim standard or statutory
text is reproduced (licensing stance, same as the other specs).

## 1. Goal

The first-run UI review found two places where the dashboard states more than
the underlying numbers support:

1. The Connection Map headline badge sums SME-verified crosswalk pairs and
   catalog-declared structural links into a single "N verified pairs" figure.
2. The assessment-detail Coverage KPI colors a derived percentage green/red at
   a 70% threshold with no caption explaining its denominator.

Both violate the project's honesty invariants: derived numbers must carry their
denominator, captions must match what the visual shows, and no verdict may be
implied on a derived figure. This spec fixes both without touching engines or
API shapes.

## 2. Connection badge — split verified from structural (finding P1-1)

Current state: `renderConnections()` (`src/web/static/app.js`) builds the
`#conn-count` chip as `${nodes.length} frameworks · ${edges.length} documented
connections · ${verifiedPairs} verified pairs`, where `verifiedPairs` sums
`e.verified` across **all** edges.

Why that is wrong: `/api/connections` (`src/web/app.py`) emits two edge kinds
whose `verified` field means different things:

- `crosswalk` edges — curated, hand-checked control pairs. `verified` counts
  SME-reviewed pairs (today only bnm-rmit → iso27001, 14 of 137); `candidate`
  counts the rest.
- `structural` edges — catalog-declared structural links (e.g. NIST GenAI
  Profile actions whose parent IDs are NIST AI RMF subcategories). The backend
  sets `verified` to the declared link count — a catalog fact, not a human
  review outcome.

So the headline's single "verified pairs" number conflates 14 human-reviewed
pairs with roughly 200 catalog-declared links. The edge inventory table below
the graph (`renderConnEdgeTable`) already separates them correctly (kind column
plus Verified/Candidate columns); only the headline misleads.

Fix — compute three honest per-kind figures and render:

`N frameworks · M documented connections · V SME-verified pairs · C candidate
pairs · S structural links`

where V and C sum `verified` / `candidate` over `kind === "crosswalk"` edges
only, and S sums `pairs` over `kind === "structural"` edges. The word
"verified" in the headline now means SME review only; structural links are
labelled as structural links, never as verified.

## 3. Coverage KPI — caption + neutral styling (finding P1-2)

Current state: the assessment-detail KPI row (`#detail-kpis`,
`src/web/static/app.js`) renders Coverage as `${gap.summary.coverage_pct}%`
with class `green` at ≥70% and `red` otherwise.

Why that is wrong: `coverage_pct` (`src/engines/gap_analyzer.py`) is the
weighted status sum divided by the count of **declared** controls that are not
not-applicable. Undecided/unrecorded controls are excluded from both numerator
and denominator — they are not counted as gaps. A low percentage can therefore
mean "many controls unassessed" rather than "controls failing", and the
green/red split implies a pass/fail verdict on a derived number with no
caption.

Fix:

- Drop the ≥70% threshold coloring: render Coverage with the neutral KPI class
  (no green/red). The Gaps KPI keeps its count-based coloring — a factual
  count, not a derived verdict.
- Add a visible caption under the KPI row: a `<p class="hint">` after
  `#detail-kpis` in `src/web/static/index.html`, populated at render time with
  "Coverage is the weighted share of declared controls — undecided controls
  are excluded until assessed." The same text goes on the Coverage KPI as a
  `title` tooltip.
- The Compliance tab hint ("weighted coverage of declared controls") stays as
  is; this brings the detail view in line with it.

## 4. Honesty rules

- "Verified" in any headline means SME-reviewed crosswalk pairs only;
  catalog-declared structural links are never labelled verified.
- Derived percentages carry their denominator caption at the point of display.
- No verdict coloring on derived numbers; factual counts (Gaps) may keep
  count-based coloring.
- The edge inventory table wording is unchanged — it is already honest.

## 5. Out of scope

- No engine or API changes: `/api/connections` and
  `/api/assessments/{id}/gap` shapes are untouched; `gap_analyzer` semantics
  are untouched.
- No crosswalk data, verification workflow, or SoA generator changes.
- No new dependencies (the dashboard stays dependency-free).