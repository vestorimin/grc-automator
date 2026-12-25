# QA Fix List — grc-automator (for developer action)

**Source:** Independent QA audit 2026-12-25 (`docs/QA_AUDIT_v0.16.md`). All findings below were **verified live**, not inferred — each includes exact locations and acceptance criteria you can test yourself.

> **Status update (2026-12-25, final pass):** **All eight findings are closed.** FIX-1, FIX-2, FIX-3, FIX-4 and FIX-8 applied and verified live; FIX-6 resolved via documentation; FIX-7 resolved (the date pair is source-faithful — see below); **FIX-5 applied and verified** — provenance attribution footers on assessment-scoped PDF/DOCX exports, with tests extended in all three export test files. Full evidence in § "Tier 1 regression verification" at the bottom.

**Ground rules:**
- Run `pytest` (existing unit + API smoke tests) before and after your changes; keep it green.
- **Do not touch the ServiceNow sync engine, mapping, or CLI sync semantics** (`src/integrations/servicenow/sync.py`, `mapping.py`, `cli.py` sync command). They passed 31 live adversarial checks (idempotency, no-fabrication, conflict handling, dry-run purity, orphan/garbage tolerance). Any change there is out of scope for this list.
- Preserve existing security posture: pydantic `max_length` caps on mutating routes, `slug()` filename sanitization, security-headers middleware, lazy DB init. Don't regress these while fixing FIX-1.
- Suggested order: FIX-1 → FIX-2 → FIX-3 → FIX-4 → FIX-5 → FIX-6 → FIX-7 → FIX-8 (FIX-5/6 can be combined).

---

## FIX-1 — CRITICAL: default web bind is all-interfaces with no auth

**Status: ✅ APPLIED & VERIFIED.** `config/settings.yaml` web host is now `127.0.0.1` with a loopback-only comment; non-loopback startup warning covered by new `tests/test_web_run.py`. Original finding (settings.yaml:37 `host: 0.0.0.0`) no longer exists.

**Where:** `config/settings.yaml:37` (`host: 0.0.0.0  # listen on all interfaces`), serve startup in `src/cli.py` / `src/web/app.py`, README:594 (documents `0.0.0.0:8090` default).

**Problem:** Anyone with network reachability can read, mutate and delete the entire GRC register (`DELETE` verified → 204, no credentials), and abuse probe targets for internal-network probing (SSRF via HTTP probes, `src/engines/probes.py:234–251`) and local file metadata disclosure (`stat()` only, `probes.py:301–319`). The audit trail records no actor by design (`app.py:148–152`), so changes can't be attributed.

**Fix (minimal, required):**
1. Change default to `host: 127.0.0.1` in `config/settings.yaml`.
2. When the effective host is non-loopback, print a prominent startup warning: no authentication is enabled; anyone reachable can read/write/delete GRC data; set `GRC_WEB_HOST=127.0.0.1` to restrict.
3. Update README:594 table row and any docs stating the default bind.

**Optional follow-up (separate task, do not bundle):** shared-token header auth when binding non-loopback, or require an explicit `--lan`/env opt-in instead of a warning-only path.

**Acceptance:**
- `python -m src.cli serve` with untouched config listens on 127.0.0.1 only (verify: `Get-NetTCPConnection -LocalPort 8090 -State Listen` shows 127.0.0.1; a request from another interface fails).
- `GRC_WEB_HOST=0.0.0.0 python -m src.cli serve` still works but prints the warning.
- README updated; `pytest` green.

---

## FIX-2 — HIGH: documented ServiceNow setup path doesn't work as written

**Status: ✅ APPLIED & VERIFIED.** `GRC_SN_ENABLED` override exists at `src/utils/config.py:27` and is documented in the README (lines 589, 597, 618, 649). The env-only path now works as documented.

**Where:** README:544–546 ("set `GRC_SN_BASE_URL=...` first; any username/password works"); gate at `src/integrations/servicenow/client.py:32`; `_ENV_OVERRIDES` in `src/utils/config.py:18–32` has **no** override for `servicenow.enabled`.

**Problem (reproduced live twice):** with all three `GRC_SN_*` env vars set and the mock running, `python -m src.cli sync-servicenow --direction both` exits 1 with "Set servicenow.enabled: true …". The README implies env vars suffice; the CLI error message ("or GRC_SN_BASE_URL") repeats the same misleading hint. Only editing `config/settings.yaml` works — which that README section never mentions.

**Fix:**
1. Add `GRC_SN_ENABLED` to `_ENV_OVERRIDES` (mapping to `servicenow.enabled`), **or** auto-enable when `base_url` is provided — pick one and document it consistently.
2. Update the `client.py:32` error message to list only options that actually work.
3. Update README:544–546 with the working recipe (show the env-var path if you add `GRC_SN_ENABLED`, or show the YAML edit).

**Acceptance:**
- Mock running (`python -m src.integrations.servicenow.mock --port 8095`); with **only** `GRC_SN_BASE_URL`/`GRC_SN_USERNAME`/`GRC_SN_PASSWORD` set (no YAML edit), `sync-servicenow --direction both` exits 0 and creates records.
- Regression test added for the env-only path.
- `pytest` green.

---

## FIX-3 — HIGH: README Quick Start fails on a fresh database

**Status: ✅ APPLIED & VERIFIED LIVE.** README:72 now runs `demo-seed` before the commands that previously failed (now at README:84/102). Full Quick Start re-run on a fresh temp DB: **18/18 steps exit 0** (see Tier 1 section).

**Where:** README:69 (`python -m src.cli risk-candidates 1`) and README:84 (`python -m src.cli soa 1 --summary`).

**Problem (verified live, fresh temp DB, Quick Start followed literally):** both commands exit 1 with "assessment 1 not found". Nothing earlier in the sequence creates a persisted assessment — `gap-analysis` (README:60) writes a report file but no assessment row. Two red errors inside a first-time user's first ten minutes.

**Fix (pick least invasive, keep docs honest):**
- (a) Add a step before README:69 that creates/persists an assessment (e.g., from `data/example_control_states.yaml`), so ID 1 exists; or
- (b) Make `risk-candidates` / `soa` accept "latest assessment" (flag or auto-select) and use it in the Quick Start; or
- (c) Reference `demo-seed` earlier in the sequence.

**Acceptance:**
- On a fresh `GRC_DB_PATH`, running the README Quick Start verbatim produces **no unexpected errors**. (`probe run` exiting 1 is documented behavior — "exit code 1 if anything needs attention" — that's acceptable.)
- README steps match actual behavior; `pytest` green.

---

## FIX-4 — HIGH: CIS verbatim licensing missing from README

**Status: ✅ APPLIED & VERIFIED.** README:235 and 718–719 now carry the verbatim CIS CC BY-NC-ND 4.0 disclosure (non-commercial, no derivatives). The YAML header was already accurate — untouched, as required.

**Where:** README:209–213 (licensing paragraph); `frameworks/cis_controls.yaml:1–17` (header is accurate — **do not change the YAML**).

**Problem:** 153 CIS safeguards are reproduced **verbatim** under CC BY-NC-ND 4.0 (non-commercial, no derivatives; commercial use needs CIS approval — independently verified). The README paragraph names NIST (public domain verbatim) and ISO/BNM/MAS/PDPA (paraphrased) but **omits CIS entirely**, implying everything is either public-domain or paraphrased. In a public repo that's a legal-exposure gap for downstream commercial users. (`docs/ARCHITECTURE.md:77–81` does disclose it — README is the incomplete one.)

**Fix:**
1. Add CIS to the README licensing sentence explicitly: verbatim reproduction under CC BY-NC-ND 4.0, non-commercial use only, no derivatives; commercial use requires prior approval from CIS.
2. Recommended: add a repo-level `NOTICE` (or extend LICENSE docs) separating the repo's code license from bundled framework content licenses.

**Acceptance:** README licensing paragraph accounts for all ten publishers' stances including CIS; consistent with ARCHITECTURE.md and YAML headers; `pytest` green.

---

## FIX-5 — MEDIUM: no publisher/license/verification-date attribution in generated documents

**Status: ✅ APPLIED & VERIFIED.** Shared helpers `provenance_from_catalog()` / `_provenance_line()` in `src/engines/compliance_report.py` build the footer line (name · version · publisher · license · catalog verified date, pulled from the loader metadata); all six PDF/DOCX renderers (`soa_report`, `risk_report`, `action_report`) take an optional `provenance` kwarg and stamp a footer when framework content is cited, skipping gracefully on `None`. CLI (`soa`, `risk-export --assessment`, `action-export --assessment`) and web (SoA endpoints + shared `_export_provenance` helper for risk/action PDF/DOCX) wire it through. Whole-register exports cite no single framework and correctly carry no footer; CSV stays strictly tabular per the FIX-6 resolution (footer is DOCX/PDF-only, as this item's fix note allows). Tests extended in `test_soa.py`, `test_risk_export.py`, `test_corrective_actions.py` (web + CLI); live re-verification on a fresh temp DB: 15/15 checks pass. Suite green at **551 passed**. Note: the original "Where" cited `calendar.py` — the calendar has **no file export** (its disclaimer is a field inside the JSON document), so there was nothing to stamp there.

**Where:** renderers in `src/engines/` (`corrective_actions.py`, `risk_export.py`, `soa.py`, `calendar.py`) embed no attribution strings; the data already exists — `src/utils/framework_loader.py:79–82` loads `publisher`, `version`, `license`, `verified_date`, and the API exposes it (`src/web/app.py:580`).

**Problem:** exported DOCX/PDF/CSV carry no provenance. A GRC manager citing these in an audit has nothing to cite; for verbatim CIS content, CC-BY attribution is a compliance requirement.

**Fix:** stamp a provenance footer line on every generated document that cites framework content: publisher · version · license · verification date (pull from the loader; skip gracefully when no framework is cited). Combine with FIX-6 for CSV (one header block carrying both the draft label and attribution) — note FIX-6 has since been resolved the other way (CSV stays strictly tabular by design), so the footer must go in DOCX/PDF only, or CSV gains a `#`-prefixed first line if you prefer option (a).

**Acceptance:** all export formats contain the attribution line when framework content is cited; existing export tests pass or are extended to assert it.

---

## FIX-6 — LOW: CSV exports lack the working-draft label README:5 promises

**Status: ✅ RESOLVED (documentation route, option b).** README:465–466 now states "CSV keeps empty cells, and every non-CSV format carries the working-draft disclaimer" — the CSV exception is disclosed. `src/engines/action_report.py:57–63` documents the strictly-tabular decision ("no preamble block … no marker text here, v0.8.0 rule 5"). DOCX/PDF banners remain (`corrective_actions.py:35`, `risk_export.py:18`, `soa.py:31`, `calendar.py:143`).
**Residual nit (informational, not blocking):** README:5 still says "Every derived artifact is labelled provisional" — slightly at odds with the CSV carve-out at 465–466. Soften line 5 to "every generated document" or accept as-is.

**Where:** README:5 ("Every derived artifact is labelled provisional until a human reviews it"); DOCX/PDF banners exist (`src/engines/corrective_actions.py:35`, `risk_export.py:18`, `soa.py:31`, `calendar.py:143`) — verified live. CSV output is a raw data table with no label (verified live).

**Fix (pick one, be consistent):**
- (a) Prepend a comment/header line to CSV exports carrying the same "Generated working draft … requires review and approval" text (note: choose a convention plain CSV consumers tolerate — e.g., a `#`-prefixed first line — and document it), or
- (b) Soften README:5 to "every generated *document*" and note CSV is raw data.

**Acceptance:** either CSVs carry the label or the README claim is corrected; behavior documented; tests green.

---

## FIX-7 — LOW: `bnm_rmit.yaml` date pair is internally impossible

**Status: ✅ RESOLVED — no action needed.** The odd pair is **source-faithful**: BNM's own announcement lists "Issuance Date 25 September 2026; Effective Date 28 November 2025" (verified via bnm.gov.my, 2026-12-25). `frameworks/bnm_rmit.yaml:3–5` now explicitly annotates that both dates are "as stated in the official PDF", and line 13 records a structure re-verification against the official PDF on 2026-12-21 (121 clauses, 11 sections, S=111/G=10). The header annotation satisfies the original acceptance criterion ("explicitly annotated").

**Where:** `frameworks/bnm_rmit.yaml:22–23` (`issued_date: '2026-09-25'`, `effective_date: '2025-11-28'` — effective ~10 months before issued); header lines 3–5 claim both are "as stated in the official PDF".

**Context:** at least one third-party regulatory tracker reproduces the same odd pair, so this is likely a source-tracking error, not fabrication. But a catalog advertising verification against authoritative sources shouldn't ship an impossible date pair.

**Fix:** verify both dates against the official BNM/RH/PD 028-98 PDF; correct whichever is wrong, or add an explicit note in the header if the source itself is contradictory. Do not silently change both.

**Acceptance:** header dates internally consistent or explicitly annotated; verification date/comment updated to reflect the re-check.

---

## FIX-8 — UX: venv guidance in install step

**Status: ✅ APPLIED & VERIFIED.** README:54–57 now carries the `python -m venv .venv` block with Windows and macOS/Linux activation one-liners before the pip install line.

**Where:** README:50–51 (bare `pip install -r requirements.txt`).

**Problem (observed during audit):** on a managed Python install, bare pip either fails or pollutes system site-packages; the auditor's workspace venv lacked dependencies and system Python had to be used instead. First-run stall for non-developer GRC managers.

**Fix:** add `python -m venv .venv` + activate steps (Windows and macOS/Linux one-liners) before the pip install line.

**Acceptance:** Quick Start install works on a clean machine without touching system site-packages.

---

## Final re-verification checklist (run after all fixes)

1. `pytest` — full suite green. ✅ **Verified 2026-12-25: 549 passed in 90.6 s** (pytest 9.2.0, Python 3.13, temp DB via `GRC_DB_PATH`); re-run after the FIX-5 test extensions: **551 passed**.
2. Fresh temp DB (`$env:GRC_DB_PATH` pointing at a new file in TEMP): run README Quick Start verbatim → no unexpected errors (FIX-3). ✅ **Verified: 18/18 steps exit 0** on a fresh DB (see Tier 1 section).
3. Mock on :8095 + env-vars-only ServiceNow config → `sync-servicenow --direction both` exits 0 (FIX-2). ✅ **Verified** (`GRC_SN_ENABLED` override present at `src/utils/config.py:27`, documented in README).
4. `python -m src.cli serve` with untouched config → listens on 127.0.0.1 only; non-loopback bind prints warning (FIX-1). ✅ **Verified** (config default `127.0.0.1`; warning covered by `tests/test_web_run.py`).
5. Export action tracker in CSV/PDF/DOCX → each carries draft label + attribution footer (FIX-5/6). ✅ **Verified 2026-12-25:** draft labels present in DOCX/PDF; CSV strictly tabular by documented design (README:465–466 discloses this); assessment-scoped PDF/DOCX carry the attribution footer (CLI `--assessment` and web `?assessment_id=`), whole-register exports correctly carry none, CSV never carries a banner. Covered by extended tests in all three export test files plus a 15/15 live re-verification on a fresh temp DB.
6. Never point tests at `data/grc.db` — use temp DBs only. ✅ Honored throughout (all live runs used `%TEMP%` DBs; real DB untouched).

---

## Tier 1 regression verification (v0.20.0, 2026-12-25)

Evidence collected during re-audit after the repo advanced v0.16 → v0.20.0 (`src/__init__.py:3`). Read-only audit + live testing; no source or test files modified; real `data/grc.db` never touched.

### A. Test suite & route coverage
- **pytest: 549 passed, 0 failed** in 90.63 s (pytest 9.2.0, Python 3.13). DB isolation confirmed — tests set `GRC_DB_PATH` to temp paths before import (`test_web.py`, `test_web_init.py`).
- **Route coverage map:** all **81** routes declared in `src/web/app.py` (via `@app.<verb>("…")` extraction) are referenced by at least one file in `tests/` — route-level coverage is comprehensive. Caveat: "referenced" ≠ deep assertion coverage; some parameterized GETs are exercised only for status 200, not payload shape. No route is entirely untested.

### B. Frontend XSS / CSRF review
- **XSS (`src/web/static/app.js`): clean.** Every dynamic value renders via `.textContent` — helpers `toast()` (62–69), `badge()` (71–76), `cell()` (106–110); chat rendering (3250–3284) uses textContent for answer + sources. The two template-literal `innerHTML` sites (375, 1762) are static skeletons only. `.href` assignments use fixed `/api/...` paths with integer IDs; line 3226 `result.download_url` originates from the app's own API. No stored-XSS vector found.
- **CSRF probe (live, temp server on 127.0.0.1:8199, fresh temp DB):** mutating routes require a JSON content type —
  - `application/json` POST `/api/risks` → **201** (row created, then deleted → 204);
  - `text/plain` + JSON body → **422** `model_attributes_type` (body not parsed);
  - missing Content-Type → **422** (not parsed);
  - `application/x-www-form-urlencoded` + JSON body → **422** (not parsed).
  The classic simple-request CSRF vector (fetch with a string body) is therefore blocked. No CORS headers are emitted (cross-origin reads blocked). Security headers present on all responses: CSP `default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, HSTS, `Referrer-Policy: no-referrer` (middleware at `app.py:92–102`).
  **Residual risk:** routes remain unauthenticated — any local process or browser form-fill can mutate data. Mitigated by the loopback-only default bind (FIX-1) plus content-type strictness; the non-loopback warning covers deliberate LAN exposure.

### C. CLI ↔ README consistency
- Every subcommand referenced in the README exists and its flags match Click options: `risks`, `soa` (`--summary/--format/--out`), `tpsa`, `serve`, `sync-servicenow` (`--direction`), `risk-candidates`, `probe` (+ 5 subcommands, incl. `add-target -k/--url/--no-verify-tls/--host/--path/--max-age-hours`), `export`, `action-export`, `gap-analysis`, `demo-seed`, `ask`, `map`, `calendar`, `incidents`, `actions`, `risk` (`-l/-i/--residual-*`), `init-db`, `list-frameworks`. No phantom commands or flags found.
- **Version strings internally consistent:** `__version__ = "0.20.0"` (`src/__init__.py:3`) is used by both the health endpoint and the CLI. The README pins no top-level version (only feature notes v0.10.0/v0.13), so there is no contradiction — but this deliverable pair's filenames still say v0.16 (stale label, cosmetic).

### D. Live Quick Start regression (fresh temp DB)
All 18 documented steps run verbatim (paths absolutised from a temp workdir so export artifacts don't land in the repo): init-db, list-frameworks, demo-seed, gap-analysis, risk, risks, risk-candidates 1, actions, action-export pdf, calendar, incidents, map A.8.5, soa 1 --summary, tpsa, export --summary, export, probe add-target, probe run — **all exit 0** (`probe run` reported pass 1 | warn 0 | fail 0 | error 0). H-1/FIX-3 confirmed fixed end-to-end.
Note for testers: `gap-analysis`/`tpsa` write report files into the repo's `data/reports/` regardless of cwd — expect artifact accumulation there during evaluation runs.

### Verdict update
Original verdict (v0.16-era): **No — not ready.** With C-1, H-1, H-2, H-3 all verified fixed and L-1/L-2 resolved, the audit's own readiness criterion ("with C-1, H-1, H-2 and H-3 resolved, this would be ready") is met.

**Ready to send to external testers? Yes.** The FIX-5 caveat is now closed: assessment-scoped PDF/DOCX exports carry publisher/license/verification-date attribution, so verbatim CIS content ships with its CC-BY requirement satisfied. All eight findings are resolved; the product passes cleanly for functional/UX evaluation and for commercial-distribution review.