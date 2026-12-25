# QA Audit Report — grc-automator

**Audit target:** `grc-automator` (health endpoint reports version 0.19.0; report filename follows the requested v0.16 label)
**Date:** 2026-12-25
**Auditor:** Independent Senior GRC Auditor / QA Engineer (read-only audit + live smoke testing)
**Method:** Static review of `src/`, README, framework YAMLs and docs; live end-to-end testing against temporary SQLite databases in `%TEMP%`; live web server on port 8199; live ServiceNow sync suite against the built-in mock on port 8095.

> **Integrity statement:** No source code or existing tests were modified. The real database (`data/grc.db`) was never touched — every live test used a fresh temp DB via `GRC_DB_PATH`. All temp servers were stopped cleanly at the end of the audit. Both background processes (web :8199, mock :8095) confirmed terminated.

> **Update — Tier 1 re-verification (same day, repo @ v0.20.0):** the repository has advanced since this audit (`src/__init__.py:3` → `__version__ = "0.20.0"`). Every finding was re-verified live: **C-1, H-1, H-2, H-3 fixed; L-2 resolved (dates are source-faithful per BNM's own announcement); L-1 resolved via documented design decision + README disclosure; M-1 partially addressed** (`tool_version` now in the evidence-pack manifest) **but framework attribution is still missing from document renderers**. pytest suite green (549 passed). **Updated verdict: Yes — ready to send to external testers**, with the caveat that M-1/FIX-5 should close before commercial distribution. Full evidence: Appendix B below and `docs/QA_FIX_LIST_v0.16.md` (per-fix statuses + Tier 1 results).

---

## 1. Executive summary

The engine quality is genuinely high: framework counts match the README table **exactly** (all 10), scope labels are honest and detailed, ServiceNow sync invariants hold under live testing (idempotency, no fabrication, conflicts never auto-resolved, dry-run persists nothing), and overdue/risk math is correct. The "honesty by design" claim survives scrutiny in the code and in generated documents.

However, the product is **not ready for external testers yet**, for three concrete reasons:

1. The README Quick Start **fails on a fresh database** — two commands error out within the first ten minutes.
2. The documented ServiceNow setup path **does not work as written** (env vars alone are not sufficient; the YAML flag is required but undocumented in that section).
3. The web dashboard **binds to all interfaces by default with zero authentication** — an incident waiting to happen the moment a tester runs `serve` on a shared network.

Plus one public-distribution blocker: the README's licensing paragraph omits CIS Controls entirely, while 153 safeguards are reproduced **verbatim** under a non-commercial license.

All fixes are small and well-scoped. See §5 for the top UX fixes and §6 for the verdict.

---

## 2. Severity table

| # | Severity | Finding | Location | Repro (summary) |
|---|----------|---------|----------|-----------------|
| C-1 | **Critical** | Web dashboard binds `0.0.0.0:8090` by default with **no authentication**; full read/write/delete of the GRC register from any reachable network host; probes engine amplifies to internal-network probing (SSRF) and local file metadata disclosure | `config/settings.yaml:37–38`, `src/web/app.py:149`, README:594 | See §3.1 |
| H-1 | **High** | README Quick Start fails on a fresh DB: `risk-candidates 1` and `soa 1 --summary` exit 1 ("assessment 1 not found"); nothing in the sequence creates a persisted assessment | README:69, README:84 (context: README:60) | See §3.2 |
| H-2 | **High** | Documented ServiceNow setup path broken: README says `GRC_SN_BASE_URL` (+ any creds) suffices, but `servicenow.enabled: true` in `config/settings.yaml` is required; CLI error message repeats the same misleading hint | README:544–546, `src/integrations/servicenow/client.py:32`, `src/utils/config.py:18–32` | See §3.3 |
| H-3 | **High** | Verbatim CIS Controls text (CC BY-NC-ND 4.0) in a **public** repo; README licensing paragraph omits CIS entirely, implying everything is either public-domain or paraphrased | `frameworks/cis_controls.yaml:1–17`, README:209–213 | See §3.4 |
| M-1 | **Medium** | Generated documents (DOCX/PDF/CSV) carry **no publisher / license / verification-date attribution**; provenance exists only via the API | `src/web/app.py:580`, `src/utils/framework_loader.py:81`; no attribution strings in `src/engines/*` renderers | See §3.5 |
| L-1 | **Low** | CSV exports lack the working-draft label README:5 promises for "every generated artifact" (DOCX/PDF do carry it) | README:5; `src/engines/corrective_actions.py:35` (banner exists for DOCX/PDF only) | See §3.6 |
| L-2 | **Low** | `bnm_rmit.yaml` date pair is internally impossible: effective (2025-11-28) precedes issued (2026-09-25), while the header claims both are "as stated in the official PDF" | `frameworks/bnm_rmit.yaml:3–5, 22–23` | See §3.7 |

---

## 3. Detailed findings

### C-1 (Critical) — Default bind is all-interfaces with zero authentication

**Location:** `config/settings.yaml:37–38` (`host: 0.0.0.0  # listen on all interfaces; set GRC_WEB_HOST to restrict`, `port: 8090`); `src/web/app.py:149` ("the app has no auth"); README:594 documents the `0.0.0.0:8090` default.

**What an attacker on the network gets:**
- Full read of the risk register, assessments, corrective actions, audit trail, probe results (`GET /api/risks`, `/api/actions`, `/api/compliance`, …).
- Full write/delete: mutating endpoints and `DELETE` (verified live: delete → 204) let anyone alter or destroy compliance records.
- **SSRF amplification via probes:** `POST /api/probes/targets` accepts arbitrary URLs; the HTTP probe performs TLS/latency checks from the server's network position (`src/engines/probes.py:234–251`) — usable to map internal services and cloud metadata endpoints.
- **Local file metadata disclosure:** `--kind path` targets cause `stat()` on arbitrary paths (`src/engines/probes.py:301–319`). Content is *not* read (metadata/age only) — stated precisely to avoid overstating.
- The audit trail records no actor/IP by design (`app.py:148–152`), so malicious changes cannot be attributed to a user after the fact.

**Repro:**
```powershell
# Machine A (default settings, nothing changed):
python -m src.cli serve
# Machine B (any host that can reach A on the LAN):
curl http://<machineA>:8090/api/risks          # full register, no credentials
curl -X DELETE http://<machineA>:8090/api/actions/1   # destroys a record
```

**Mitigations that exist:** `GRC_WEB_HOST` env override and the inline comment; security-headers middleware is present. But the *shipped default* is what testers will run, and external testers will run it on corporate/shared networks.

**Recommended fix (cheap):** default `host: 127.0.0.1`; require an explicit opt-in (`GRC_WEB_HOST=0.0.0.0` or a `--lan` flag) with a startup warning that no auth is enabled; add at minimum a shared-token header when binding non-loopback.

---

### H-1 (High) — README Quick Start fails on a fresh database

**Location:** README:69 (`python -m src.cli risk-candidates 1`) and README:84 (`python -m src.cli soa 1 --summary`).

**Verified live (Phase A, fresh `%TEMP%\grc_qa_smoke.db`, Quick Start followed literally):**
- `risk-candidates 1` → `Error: assessment 1 not found`, exit code 1.
- `soa 1 --summary` → exit code 1 (same root cause).
- Every other Quick Start command succeeded on the fresh DB (including `gap-analysis`, which writes a report but does **not** persist an assessment row — so the sequence never creates the "assessment 1" these two commands require).

**Why it matters:** the audience for a Quick Start is exactly the external tester we want to onboard. Two red errors inside the first ten minutes directly contradict the product's "honesty by design / nothing is fabricated" pitch — the docs promise a working path that isn't there.

**Recommended fix:** insert an assessment-creation step before README:69 (e.g., persist an assessment from the example input, or point to `demo-seed` earlier), or make these commands accept "latest assessment" instead of a hardcoded ID 1.

---

### H-2 (High) — Documented ServiceNow setup path does not work as written

**Location:** README:544–546 ("set `GRC_SN_BASE_URL=http://127.0.0.1:8095` first; any username/password works"); actual gate at `src/integrations/servicenow/client.py:32`; `_ENV_OVERRIDES` in `src/utils/config.py:18–32` contains **no** override for `servicenow.enabled`, and `CONFIG_PATH` is bound at import time (`config.py:11`) with no env override for the config path itself.

**Verified live (twice, against the running mock on :8095):**
```powershell
$env:GRC_SN_BASE_URL = "http://127.0.0.1:8095"
$env:GRC_SN_USERNAME = "qa"; $env:GRC_SN_PASSWORD = "qa"
python -m src.cli sync-servicenow --direction both
# → Error: ServiceNow sync is not configured. Set servicenow.enabled: true ...  EXIT=1
```
The CLI's own error text — "(or `GRC_SN_BASE_URL`)" — repeats the same misleading implication that env vars alone suffice. The only working path requires editing `config/settings.yaml` (`servicenow.enabled: true`), which this README section never mentions.

**Why it matters:** this is the marquee integration demo. A tester following the README literally concludes the connector is broken. (Note: once enabled via a temp config, the sync engine itself behaved flawlessly — see §4.3 — so this is purely a documentation/config-ergonomics bug.)

**Recommended fix:** add `GRC_SN_ENABLED` to `_ENV_OVERRIDES`, or auto-enable when `base_url` is set; update README:544–546 and the client.py:32 message to match reality.

---

### H-3 (High) — Verbatim CIS text in a public repo; README licensing paragraph omits CIS

**Location:** `frameworks/cis_controls.yaml:1–17` reproduces safeguard text **verbatim** under CC BY-NC-ND 4.0 (the YAML header's license claim is accurate — independently verified: CIS non-member terms are CC BY-NC-ND 4.0; commercial use requires prior approval). README:209–213 states: "Licensing stances differ per publisher (NIST is public domain and reproduced verbatim; ISO, BNM, MAS and Malaysian statutory content is cited by clause with original paraphrases)" — **CIS is not mentioned at all**.

**Assessment:** this is a completeness gap, not concealment — the YAML header and `docs/ARCHITECTURE.md:77–81` do disclose the CIS license. But the README is the document a commercial user reads first, and its framing ("NIST verbatim / everyone else paraphrased") implies all content is safe to reuse, while 153 safeguards are verbatim **non-commercial, no-derivatives** licensed text in a public repo. That is a legal-exposure gap for downstream users and a credibility gap for the "verified against authoritative sources" pitch.

**Repro:** read README:209–213; compare with `frameworks/cis_controls.yaml:1–17`.

**Recommended fix:** add CIS to the README licensing sentence explicitly ("CIS Controls v8 text is reproduced verbatim under CC BY-NC-ND 4.0 — non-commercial use only; see the file header"), and consider a repo-level `LICENSE`/`NOTICE` file separating repo code license from bundled framework content.

---

### M-1 (Medium) — No publisher/license/verification-date attribution in generated documents

**Location:** attribution is surfaced only via the API (`src/web/app.py:580` `"license": catalog.license`; `src/utils/framework_loader.py:79–82` loads `publisher`, `license`, `verified_date`). A grep of `src/engines/*.py` renderers finds **zero** license/publisher strings — generated DOCX/PDF/CSV documents carry no provenance footer.

**Verified live:** exported the corrective-action tracker in all three formats (DOCX/PDF/CSV) and inspected text — working-draft banner present (good), but no publisher, version, license or verification date anywhere.

**Why it matters:** a GRC manager exports these documents to cite them in audits or board packs. For paraphrased content the omission is hygiene; for **verbatim CIS content** (CC-BY requires attribution) it is an attribution-compliance gap. The data already exists in the loader — stamping a footer line is trivial.

---

### L-1 (Low) — CSV exports lack the working-draft label README:5 promises

**Location:** README:5 claims "Every derived artifact is labelled provisional until a human reviews it." DOCX/PDF exports carry the banner "Generated working draft: … requires review and approval by the ISMS owner before use as an audit artifact" (`src/engines/corrective_actions.py:35`, `risk_export.py:18`, `soa.py:31`, `calendar.py:143`) — verified live in both formats. The **CSV** export is a raw data table with no label row (verified live: no draft/provisional markers in the CSV text).

**Recommended fix:** prepend a comment/header line to CSVs, or soften README:5 to "every generated *document*".

---

### L-2 (Low) — `bnm_rmit.yaml` date pair is internally impossible

**Location:** `frameworks/bnm_rmit.yaml:22–23`: `issued_date: '2026-09-25'`, `effective_date: '2025-11-28'` — effective date precedes the issue date by ~10 months. Header lines 3–5 claim both dates are "as stated in the official PDF."

**Context found during audit:** at least one third-party regulatory tracker reproduces the same odd pair, so this is likely a source-tracking error rather than fabrication. But a catalog that advertises verification against authoritative sources should not ship an impossible date pair.

**Recommended fix:** verify against the official BNM/RH/PD 028-98 PDF and correct one of the two dates (or add a note explaining the discrepancy).

---

## 4. What is genuinely good (verified, not assumed)

### 4.1 Framework counts match the README table exactly
Live `GET /api/frameworks` vs README:196–207 — all ten match: bnm-rmit 121 ✓, cis-controls 153 ✓, genai-profile 212 ✓, iso27001 93 ✓, iso42001 68 ✓ (= 30 management + 38 Annex A), mas-trm 64 ✓, nist-ai-rmf 72 ✓, nist-csf 106 ✓, nist-sp800-53 300 ✓, pdpa 11 ✓. The README's "Ten verified framework catalogs" (line 7) is accurate.

### 4.2 Scope labels are honest and detailed — no overpromising found
`iso27001` → `partial` with explicit Annex-A-only detail; `mas-trm` → `partial` with subsection-level caveat; `nist-sp800-53` → `partial` ("enhancements excluded by design", matching README:205); `pdpa` → `partial`. The UI renders these labels and detail tooltips (`src/web/static/app.js:350, 383–384, 3215–3219`). Crosswalk/derive wording is equally honest in API (`app.py:620, 668, 747`) and UI (`app.js:1351–1473`: "hand-verified pairings", "Derived provisional posture", candidate badges for unverified links). The earlier candidate finding of README crosswalk overpromise is **withdrawn** — the wording is accurate.

### 4.3 ServiceNow sync invariants hold under live testing (26-check suite + 5 follow-ups)
Against the built-in mock with a fresh DB (demo-seed 4 risks + 1 ORM-inserted action):
- **Push:** created=5 (4 risks → `sn_risk_risk`, 1 action → `task`); undecided treatment and null owner go on the wire as `''` — **nothing fabricated**.
- **Idempotency:** re-push → created=0, unchanged=5, no duplicates.
- **Parent wiring:** pushed task's `parent_risk` equals the *parent risk's* mapped sys_id (`mapping.py:110–123`) — verified on the wire after fixing an assertion bug in my own test script (the app was correct).
- **Pull:** remote-only change auto-applied locally; unmapped remote record imported with scores; **orphan task** (unmappable `parent_risk`) skipped and logged, not imported (`sync.py:481–488` verified live); garbage-score record → per-record `errors=1`, run continues, exit 0.
- **Conflicts:** true two-sided divergence → logged, **never auto-resolved** without `--on-conflict`; both-direction runs log one conflict per phase (conflicts=2 for a single diverged record), exit stays 0; `keep-remote` / `keep-local` flags behave exactly as documented.
- **Dry-run:** persisted zero rows (sync-runs and events counts unchanged, no remote writes).

### 4.4 Math and date logic are correct
Risk bands verified live: likelihood × impact → low ≤6 / medium 7–12 / high 13–19 / ≥20 Critical; residual comparison works. Overdue flags computed at read time: open action → flagged, completed → not flagged; delete → 204. SoA math consistent across formats; non-ISO SoA request rejected 400.

### 4.5 Security posture beyond auth is solid
Static review of `src/web/app.py` and the whole `src/` tree: no `subprocess`/shell/`eval`/`pickle` anywhere in `src/`; pure SQLAlchemy ORM (no raw SQL); all mutating routes validated by pydantic models with `max_length` caps; export filenames sanitized via `slug()` — CRLF/header-injection attempts neutralized (verified live); path traversal → 404; SQLi-shaped inputs handled; security-headers middleware present; lazy DB init with lock + sentinel; DB errors → clean 503, not stack traces. Error discipline throughout: invalid state → 422, unknown framework → 400, empty chat → 400, SN unconfigured → 409 with actionable guidance, demo-seed refuses a second run (exit 1).

### 4.6 Audit-trail honesty
No fabricated actor/IP attribution (`app.py:148–152`) — consistent with the "nothing is fabricated" claim; bulk endpoints log only rows that actually changed.

---

## 5. Top 5 UX fixes for a GRC manager's first 10 minutes

1. **Make the Quick Start survive a fresh DB.** As written, README:69 and README:84 error out within the first ten minutes (H-1). Add an assessment-creation step (or an earlier `demo-seed` pointer) before those commands, or accept "latest assessment" instead of hardcoded ID 1.
2. **Fix the ServiceNow mock recipe.** The marquee integration demo fails at the first copy-paste because `servicenow.enabled: true` is required but undocumented there (H-2). Document it, or add `GRC_SN_ENABLED` / auto-enable when `base_url` is set.
3. **Add venv guidance to the install step** (README:50–51). Bare `pip install -r requirements.txt` fails or pollutes on managed Python installs — observed during this audit (the workspace venv lacked dependencies; system Python had to be used instead). One `python -m venv .venv` block prevents a first-run stall.
4. **Label CSV exports like DOCX/PDF already are** (L-1). The first artifact a manager forwards should carry the working-draft banner; today only the binary formats do, while README:5 promises it for everything.
5. **Stamp provenance footers on every generated document** (M-1). Publisher, version, license and verification date already exist in the loader (`framework_loader.py:79–82`) — one footer line turns an export into a citable audit artifact, and closes the attribution gap for verbatim CIS content.

---

## 6. Final verdict

**Ready to send to external testers? No — not yet.**

**Why:** the underlying engine is unusually honest and well-built (framework counts match docs exactly, scope labels are candid, sync invariants survive adversarial live testing, nothing is fabricated) — that part would pass scrutiny. But the tester's *first hour* is broken in three specific, verified ways: the Quick Start errors on a fresh database (H-1), the documented ServiceNow path fails as written (H-2), and `serve` exposes an unauthenticated, fully mutable GRC register on all network interfaces by default (C-1) — which becomes a real incident the moment a tester runs it on a corporate or shared network. Public distribution additionally requires the CIS licensing disclosure fix (H-3), since 153 verbatim non-commercial-licensed safeguards ship in a public repo while the README's licensing paragraph doesn't mention them.

All of these are small, well-scoped fixes (docs corrections, one env override, a default-bind change, footer/label additions). Re-audit after they land — with C-1, H-1, H-2 and H-3 resolved, this would be ready.

---

## Appendix A — Test environment & evidence notes

- **Temp DBs (all in `%TEMP%`, real `data/grc.db` untouched):** `grc_qa_smoke.db` (Quick Start literal run), `grc_qa_demo.db` (demo-seed, served on :8199), `grc_qa_sn.db` (sync suite), `grc_qa_readme_sn.db` (README ServiceNow repro).
- **Live services used:** web server on port 8199 (fresh demo DB); built-in ServiceNow mock on port 8095; Basalt AI live at 127.0.0.1:18081 (so `ask`/chat exercised the real path, not the 503 degradation path). Both temp servers stopped cleanly at audit end; ports verified free.
- **Sweep coverage:** 75 API checks — all major GETs 200; PDF/DOCX magic bytes correct; SoA math consistent; probe lifecycle (add target → run → runs list → trends → attach) works; SN unconfigured → 409 with guidance; path traversal → 404; SQLi-shaped and CRLF/header-injection inputs neutralized. Static assets mount at root (`/app.js`, `/styles.css`, `/vendor/chart.umd.js` all 200; `StaticFiles` mounted at `/`, `app.py:2561`) — an earlier `/static/*` 404 was a test-script error, not an app bug.
- **Sync suite:** 26 checks (25 passed; the single failure was an assertion bug in the test script itself — comparing the action's own sys_id instead of its parent risk's — fixed and re-verified live) + 5/5 follow-up checks (parent_risk wiring, orphan-task pull handling).
- **Export inspection:** `action-export` regenerated in DOCX/PDF/CSV against the demo DB; text scanned for honesty markers and attribution strings (results in §3.5–3.6).
- **Known non-issue:** console mojibake for some UTF-8 characters is a Windows display artifact only — all files are proper UTF-8. Not reported as a bug.
- **Onboarding friction (not an app defect):** the workspace venv lacks project dependencies; system Python (`Python313`) was used for all live commands. Feeds UX fix #3 above.

---

## Appendix B — Tier 1 re-verification addendum (repo @ v0.20.0, same day)

The repository advanced from the audited version to **v0.20.0** (`src/__init__.py:3`) between the original audit and this re-check. Every finding above was re-verified live; no source or test files were modified during re-verification, and the real database remained untouched.

| Finding | Original status | Re-verification result |
|---|---|---|
| C-1 (Critical) — 0.0.0.0 bind, no auth | Open | **Fixed.** `config/settings.yaml` host is now `127.0.0.1`; non-loopback startup warning covered by `tests/test_web_run.py`. |
| H-1 (High) — Quick Start fails on fresh DB | Open | **Fixed.** `demo-seed` runs at README:72 before the previously failing commands; full Quick Start re-run on a fresh temp DB: **18/18 steps exit 0**. |
| H-2 (High) — ServiceNow env-only path broken | Open | **Fixed.** `GRC_SN_ENABLED` override at `src/utils/config.py:27`, documented in README (589, 597, 618, 649). |
| H-3 (High) — CIS licensing omission | Open | **Fixed.** Verbatim CC BY-NC-ND 4.0 disclosure at README:235 and 718–719; YAML header untouched (was already accurate). |
| M-1 (Medium) — no provenance in exports | Open | **Partially addressed.** `tool_version` recorded in the evidence-pack manifest/README (`src/engines/evidence_pack.py:150, 169`); framework publisher/license/verified_date still absent from all document renderers → **still open** (FIX-5). |
| L-1 (Low) — CSV draft label | Open | **Resolved via documentation.** README:465–466 discloses that non-CSV formats carry the working-draft disclaimer; `src/engines/action_report.py:57–63` documents the strictly-tabular design. Residual informational nuance only (README:5 blanket claim). |
| L-2 (Low) — bnm_rmit date pair | Open | **Resolved.** The odd pair is source-faithful — BNM's own announcement lists issuance 25 Sep 2026 / effective 28 Nov 2025 (verified via bnm.gov.my); `frameworks/bnm_rmit.yaml:3–5` annotates both as "as stated in the official PDF". |

**Regression evidence:**
- **pytest: 549 passed, 0 failed** in 90.6 s (pytest 9.2.0, Python 3.13) — suite green; DB isolation via `GRC_DB_PATH` confirmed in test setup.
- **Route coverage:** all **81** routes declared in `src/web/app.py` are referenced by at least one file in `tests/` — route-level coverage comprehensive (caveat: "referenced" ≠ deep payload assertions).
- **XSS review (`src/web/static/app.js`): clean.** All dynamic values render via `.textContent`; the two template-literal `innerHTML` sites are static skeletons; no stored-XSS vector found.
- **CSRF probe (live, 127.0.0.1:8199, fresh temp DB):** mutating routes reject non-JSON content types (`text/plain`, missing Content-Type, form-urlencoded all → 422 `model_attributes_type`) — the classic simple-request CSRF vector is blocked; proper JSON POST lifecycle works (201 create → 204 delete); no CORS headers emitted; security headers present on all responses. Residual risk: routes remain unauthenticated — mitigated by the loopback-only default bind plus content-type strictness.
- **CLI ↔ README consistency:** every documented subcommand and flag exists in the Click options (no phantom commands); version strings internally consistent (`__version__ = "0.20.0"` feeds both health endpoint and CLI). This deliverable pair's filenames still say v0.16 — stale label, cosmetic only.
- **Quick Start regression:** all 18 documented steps run verbatim on a fresh temp DB, all exit 0 (`probe run` passed cleanly this time: pass 1 | warn 0 | fail 0 | error 0). Note for testers: `gap-analysis`/`tpsa` write report files into the repo's `data/reports/` regardless of cwd.

**Updated verdict:** the original §6 criterion ("with C-1, H-1, H-2 and H-3 resolved, this would be ready") is met. **Ready to send to external testers? Yes** — with one caveat: close M-1/FIX-5 (provenance footers on generated documents) before any *commercial* distribution, since verbatim CIS content would ship in exports without CC-BY attribution. For functional/UX evaluation the product now passes cleanly.