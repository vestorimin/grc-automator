# v0.10.0 Spec — Treatment Decision → Corrective Action Linkage

Status: binding (§1–§9). Implements the ISO/IEC 27001:2022 loop from clause
6.1.3 (risk treatment decisions) to clause 10.2 (nonconformity and corrective
action). The 2013 edition numbered corrective action as 10.1; this repo's
catalog is the 2022 edition, so all references cite 10.2.

Two surfaces, one vocabulary:

- **§4 suggestion prompt** — at decision time, in the UI: creating a risk with
  treatment `mitigate` offers to prefill the corrective-action form.
- **§3 derived counter** — after the fact: `/api/risk-summary` reports how many
  `mitigate` decisions still have zero tracked actions.

## §1 Purpose and clause grounding

Clause 6.1.3 lets a human decide how to treat each risk (mitigate / transfer /
avoid / accept); clause 10.2 is where decided remediation becomes tracked work.
v0.9.0 built the tracking half; v0.10.0 connects the two so the decision and the
remediation live in one flow instead of two disconnected panels.

The connection must stay a **suggestion**, never an automation: the tool records
what a human decided and offers to help record the follow-up work — it never
creates actions on its own, because an action's owner, due date and description
are human commitments (§4.3).

## §2 Trigger vocabulary — mitigate only

The prompt fires **only** when a risk is created with `treatment == "mitigate"`.
The counter uses the same vocabulary: only `mitigate` rows are eligible.

Rationale (consistent with the talking-points story):

- `mitigate` commits the organisation to applying controls — the clause 6.1.3
  treatment-plan / SoA path — so tracked remediation is the natural follow-up.
- `accept` explicitly requires no action; prompting would contradict the decision.
- `transfer` / `avoid` are strategic alternatives where corrective-action
  tracking is not the natural next step; they are never prompted or counted.

The UI has no risk-edit path (create + delete only), so creation is the only
decision moment the prompt can observe. The counter, however, reflects treatment
changes made through the API-level PATCH endpoint regardless of origin — the
derived truth does not depend on which surface recorded the decision.

## §3 Backend — `mitigate_untracked` counter

**Definition.** Count of register rows where `treatment == "mitigate"` AND zero
`CorrectiveAction` rows are attached (matched by `risk_id`).

**Rules:**

1. Computed at **read time** inside `/api/risk-summary`; never stored; recomputed
   on every request. Same principle as overdue (corrective-actions spec §3.3):
   a derived flag can never contradict today's recorded state.
2. Implemented at the endpoint level in `src/web/app.py` (both tables are
   visible there). `risk_register.summarize()` is **unchanged** — it stays a pure
   function over risk payloads with no knowledge of the actions table.
3. Additive payload key: existing summary keys (`total`, `by_inherent_band`,
   `by_treatment`, `by_status`, `linked_to_assessment`, `residual_unscored`) are
   untouched. Tests assert individual keys, so additive changes are safe.
4. Empty register → key present with value `0`. The key is always present.
5. Honesty: derived from recorded state only (treatment values + action rows).
   Never fabricates actions, treatments or scores; never infers a treatment for
   an undecided risk.

## §4 Frontend — suggestion prompt

### §4.1 Trigger and placement

- Fires when `POST /api/risks` succeeds **and** the submitted `treatment` was
  `mitigate`. A failed create shows the existing error toast; no banner.
- The banner (`#mitigate-suggest`) lives inside the corrective-actions panel,
  above the action form, hidden by default. It names the risk in its text so a
  lingering banner is self-explanatory.
- After `loadRisks()` completes (so the new risk exists in the action risk
  select), the corrective-actions panel scrolls into view and the banner's
  "Create action" button receives focus — the nudge must be noticed, not buried
  below the register. Focus lands on the title input only after prefill (§4.2);
  focusing the empty form first would invite a submit with no risk selected.

### §4.2 Behaviour

- **"Create action"** prefills the action form: risk select = the created risk's
  id; title = the risk title verbatim (a draft the user edits before saving);
  status stays `open`. Then the banner hides and focus moves to the title input.
- **"Skip"** hides the banner; nothing else happens.
- The banner hides only on Skip / Create-action click or page load. It is **not**
  auto-hidden by unrelated action submits — the nudge refers to a specific risk
  and stays valid until acted on.

### §4.3 Honesty invariants

- **Nothing persists until the user submits the action form.** The prefill is a
  draft in the form only; dismissing or reloading leaves zero residue.
- **Never fabricated:** description, owner and due date stay blank in the
  prefill — they are human commitments, not tool-derived values.
- **Suggestion, not automation:** no code path creates an action without an
  explicit user submit. The counter (§3) likewise never creates anything.

## §5 Summary hint line

`#risk-summary-hint` appends ` · mitigate without tracked action: N` to the
existing one-line overview, unconditionally (consistent with every other
counter on that line). The label states the derived fact plainly; it is not a
verdict about the register's health.

## §6 Out of scope / boundaries

- No CLI changes; no new endpoints; no engine signature changes.
- No auto-creation of actions anywhere (UI, API or CLI).
- Risk-candidate prefill never triggers the prompt: candidates carry no
  treatment field, so there is no decision to link from (§2 vocabulary applies
  at creation only).
- Demo-seed data is not prompted (it does not flow through the UI form), but its
  `mitigate` risks without actions are honestly counted by §3.
- Frontend behaviour has no automated tests (the repo has no JS test
  infrastructure); §8 is the manual verification checklist, run against the live
  NAS deployment after release, with full cleanup (smoke-test precedent).

## §7 Test plan — `tests/test_treatment_link.py`

Self-contained file (repo convention: no conftest, no cross-module fixtures),
module-scoped TestClient fixture following the `test_corrective_actions.py`
pattern (isolated `GRC_DB_PATH`, `_state.clear()` before and after).

| # | Test | Asserts |
|---|------|---------|
| 1 | empty register | key present, value `0`; existing keys intact |
| 2 | mitigate without action | counted (`1`) |
| 3 | transfer / avoid / accept / undecided | never counted (`0`) |
| 4 | attach action → count drops; delete action → count rises again | read-time derivation, never stored |
| 5 | PATCH treatment to `mitigate` | reflected in the counter (API-origin path) |

## §8 Manual verification checklist (live NAS, post-deploy)

1. Create a risk via the UI with treatment `mitigate` → banner appears naming
   the risk; panel scrolled into view; the banner's "Create action" button is
   focused (§4.1 — title focus comes only after prefill, §4.2).
2. "Create action" → form prefilled (risk selected, title = risk title, owner /
   due / description blank); submit → action created; register summary counter
   drops by 1.
3. Repeat with a fresh mitigate risk, click "Skip" → banner hides; zero residue
   (no action created).
4. Create a risk with treatment `accept` (or undecided) → no banner.
5. Summary hint line shows `mitigate without tracked action: N`.
6. Cleanup: delete every test action and risk; verify `/api/corrective-actions`
   and the register return to their pre-test state.

## §9 Release checklist

1. Feature commit (backend counter + frontend prompt + tests + spec).
2. Version bump (`src/__init__.py` → `0.10.0`) + CHANGELOG entry (separate commit).
3. Tag `v0.10.0` + push; `gh release create --notes-file <file>`.
4. NAS: `git pull` + `sudo -n docker compose up -d --build` from the repo dir.
5. Health check (`/api/health` → version 0.10.0, basalt reachable).
6. Run §8 checklist against the live deployment; clean up all test data.

## §10 Errata

- **v0.10.1 (2026-12-23)** — running §8 against the live deployment found that
  dismissing the banner (Skip / Create action) set `hidden` but did not visually
  hide it: the panel's author-origin `display: flex` rule overrode the UA
  stylesheet's `[hidden] { display: none }`. Fixed with an explicit
  `.suggest-banner[hidden] { display: none }` rule; §8 re-run passed 25/25 with
  zero residue. No specified behaviour changed — this was a rendering bug in
  already-specified behaviour, patched per the release checklist above.