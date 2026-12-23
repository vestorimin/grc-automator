# Evidence Probes — v0.5.0 specification

Status: **proposed** (awaiting go-ahead)
Author: spec drafted 2026-12-23, grounded in the codebase at `4c16046` (v0.4.0).

## 1. Goal and positioning

Commercial GRC platforms (Vanta, Drata) collect evidence continuously through
hundreds of cloud API integrations. We will not chase that catalog. Instead we
build the slice that matters for a self-hosted, sovereign deployment: **a small
set of deterministic probes that observe our own infrastructure over time and
write timestamped evidence snapshots into the existing SQLite database.**

Three principles carried over from the rest of the project:

1. **Evidence is not assessment.** A probe result never silently changes an
   assessment's control state. Probes produce observations; a human decides what
   they mean for a control. (Attach-to-evidence is an explicit, logged action —
   §7.)
2. **Deterministic and offline-friendly.** No new runtime dependencies (stdlib
   `ssl`/`socket` + existing `httpx`). Probes run inside the NAS container and
   need no internet beyond the targets themselves.
3. **Every mapping is checkable.** Each probe declares which framework controls
   it evidences; a test asserts every mapped ID exists in the verified catalogs,
   and the mapping set gets the same human verification pass the crosswalks got
   before shipping.

The strategic payoff: trend lines instead of snapshots ("TLS on this host had 42
days left three months ago; it has 12 now"), evidence that never leaves the LAN,
and a probe suite the NAS can see that cloud SaaS cannot.

## 2. Scope

### In v0.5.0

- Five probes (§3), three target kinds (§4).
- DB tables + engine + CLI (`grc-automator probe ...`) + REST API + new
  **Evidence** dashboard tab with trend charts (vendored Chart.js, offline).
- External scheduling documented for TrueNAS SCALE cron and Windows Task
  Scheduler (§8). No in-app scheduler — keeps the dependency-free principle.
- Mapping-existence test against all nine catalogs (§9).

### Explicitly out of v0.5.0 (phase 2 backlog, §10)

Host-local probes (SSH posture via mounted config), backup-marker integration
with `backup_grc.ps1`, AI trend narratives via Basalt, certificate-chain/issuer
tracking, probe→risk suggestions, TPVA artifact export.

## 3. Probe catalog

Each probe is a pure function: target config in → result out. Statuses are
`pass | warn | fail | error` (error = the probe itself couldn't run; it never
crashes the suite). Thresholds live in `config/settings.yaml` (§6) so they can
be tuned per deployment without code changes.

| probe_key | Target kind | What it observes | Status logic (defaults) | Value payload |
|---|---|---|---|---|
| `tls_expiry` | https | Peer certificate `notAfter` via stdlib `ssl` (no verification needed for expiry; verification stays off — this is an expiry probe, not a trust probe, and the result says so) | pass > 30 days · warn ≤ 30 · fail ≤ 7 or expired | `{not_after, days_left, issuer_cn}` |
| `security_headers` | https | Presence of HSTS, CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy on the fetched response | pass = all expected present · warn = some missing · fail = none present | `{headers: {name: bool}, score}` |
| `http_reachability` | https | GET status code + latency (ms) via existing `httpx` | pass = 2xx/3xx under timeout · warn = slow (> threshold) or 4xx · fail = 5xx/timeout/DNS error | `{status, latency_ms}` |
| `port_exposure` | host_ports | TCP connect to each declared port; compares against the target's expectation (`expect_open`, `expect_closed`) | pass = all match · warn = unexpected open · fail = expected-open closed or unexpected listener on a must-be-closed port | `{ports: {port: "open"\|"closed"}, unexpected: [...]}` |
| `backup_freshness` | path | Newest file mtime under a path (recursive, optional glob) vs `max_age_hours` | pass ≤ max_age · warn ≤ 1.5× max_age · fail > 1.5× or no files found | `{newest_file, age_hours, file_count}` |

**Port-scan ethics guard:** `port_exposure` only connects to ports the target
owner explicitly declared. There is no range scanning, no host discovery — the
tool observes declared infrastructure, it is not a scanner. This boundary is
stated in the UI and README (it matters for how an auditor reads the tool).

## 4. Targets

A target is a named observation point; its kind determines which probes apply.

| kind | config fields | probes run |
|---|---|---|
| `https` | `url` | tls_expiry, security_headers, http_reachability |
| `host_ports` | `host`, `expect_open: [ports]`, `expect_closed: [ports]` (either list may be empty) | port_exposure |
| `path` | `path`, `max_age_hours`, optional `glob` | backup_freshness |

Seed targets for the NAS deployment (documented, not hardcoded): the dashboard
itself (`https://192.168.50.32:8090` — plain HTTP today, so tls_expiry will
error until TLS is fronted; that honest error state is itself evidence), the
Basalt endpoint host ports, and `/app/data` backup freshness (works with the
existing bind mount).

## 5. Data model (`src/models/db.py`, SQLAlchemy 2.0 style)

```python
class ProbeTarget(Base):
    __tablename__ = "probe_targets"
    id            # PK
    name          # unique, String(100)
    kind          # "https" | "host_ports" | "path"
    config        # Text — JSON, validated against the kind at add time
    enabled       # Boolean, default True
    created_at / updated_at

class ProbeRun(Base):
    __tablename__ = "probe_runs"
    id            # PK
    started_at / finished_at
    triggered_by  # "cli" | "api"
    summary       # Text — JSON: {pass, warn, fail, error} counts

class ProbeResult(Base):
    __tablename__ = "probe_results"
    id            # PK
    run_id        # FK probe_runs.id, indexed
    target_id     # FK probe_targets.id, indexed
    probe_key     # String(40), indexed — the trend query key
    status        # "pass" | "warn" | "fail" | "error"
    value         # Text — JSON payload per §3
    detail        # Text — human-readable one-liner ("cert expires 2027-03-15 (42 days)")
    observed_at   # DateTime, default utcnow_naive
```

Trend query: `ProbeResult` filtered by `(target_id, probe_key)` ordered by
`observed_at` — that's all the charts need. No new engine, no migration tooling:
`init_db()`'s `create_all` adds the tables on first start (existing pattern).

## 6. Configuration (`config/settings.yaml`)

```yaml
probes:
  timeout_seconds: 10          # per-probe network timeout
  tls_warn_days: 30
  tls_fail_days: 7
  expected_headers: [Strict-Transport-Security, Content-Security-Policy,
                     X-Content-Type-Options, X-Frame-Options, Referrer-Policy]
  slow_latency_ms: 2000
  backup_warn_factor: 1.5      # warn at 1.5× max_age_hours
```

No env overrides needed for v0.5.0 (targets live in the DB, not config).

## 7. Engine (`src/engines/probes.py`)

- `PROBE_REGISTRY`: dict keyed by probe_key → metadata `{label, description,
  maps_to: [(framework, control_id), ...], run(target_cfg, settings, hooks)}`.
- **Injectable hooks for testability**: each network probe receives a small
  transport object (default = real `ssl`/`httpx`/`socket`; tests pass fakes).
  This keeps the suite deterministic and offline — no test ever touches the
  network.
- `run_suite(session, triggered_by, target_filter=None) -> ProbeRun`: iterates
  enabled targets in name order, runs applicable probes with per-probe timeout,
  catches every exception into an `error` result, commits one run + N results.
- `attach_evidence(session, result_id, assessment_id, control_id)`: appends a
  formatted snippet to `ControlState.evidence` — e.g.
  `[probe tls_expiry 2026-12-23] pass — cert valid until 2027-03-15 (82 days)`.
  Creates the ControlState row if absent (status untouched). Explicit action
  only; the snippet records probe key, timestamp, status and value so evidence
  stays traceable to its observation.

## 8. CLI (`grc-automator probe ...`)

```
probe add-target NAME --kind https|host_ports|path [--url|--host/--expect-open/...|--path/--max-age-hours]
probe list-targets
probe remove-target NAME
probe run [--target NAME]        # runs enabled targets (or one); rich table of results
probe history [--limit 20]       # recent runs + per-run summary counts
```

Consistent with existing CLI conventions (click group, rich tables, exit codes).
`probe run` is the scheduling entrypoint: `python -m src.cli probe run` works
inside the container (module guard exists; WORKDIR /app).

## 9. REST API (`src/web/app.py`)

| endpoint | method | purpose |
|---|---|---|
| `/api/probes/targets` | GET / POST | list / add (config validated per kind, 422 on bad config) |
| `/api/probes/targets/{id}` | PUT / DELETE | update (incl. `enabled`) / remove |
| `/api/probes/run` | POST | run enabled targets synchronously; returns `{run_id, summary, results}` |
| `/api/probes/runs` | GET | history with summaries |
| `/api/probes/trends?target_id=&probe_key=` | GET | time series `[{observed_at, status, value}]` for charts |
| `/api/probes/results/{id}/attach` | POST | attach to assessment+control (§7) |

Run is synchronous with a hard cap (targets × probes × timeout); for the seed
target set that's seconds. If it ever grows, phase 2 can add a background task —
not now.

## 10. UI — new "Evidence" tab

- **Targets panel**: table of targets with kind, enabled toggle, last-run status
  chips (green/amber/red per worst result), delete.
- **Run now** button → `POST /api/probes/run`, then refresh; results table below:
  probe key, target, status badge, detail one-liner, observed time.
- **Trend chart**: pick a target+probe → Chart.js line (vendored v4.4.4, offline)
  of the numeric value over time (days-left for TLS, latency for reachability,
  age-hours for backup freshness), status-colored points. Reuses the existing
  chart helpers/patterns from the Compliance tab.
- **Run history**: collapsible list of past runs with summary counts.
- **Attach button** per result row: choose assessment + control → append snippet.
  Confirmation dialog states plainly: "This adds an evidence note to the
  control's evidence field. It does not change its status."
- All probe output carries the standing disclaimer pattern used elsewhere:
  observations about declared targets, not a formal assessment.

## 11. Framework mappings (candidates — verification pass required)

Candidate IDs below were grepped from the verified catalogs; each must pass the
existence test (§12) and a human review pass before shipping, exactly like the
BNM↔ISO crosswalk. Mappings are presented in the UI as "evidences" links, never
as compliance claims.

**Verification pass COMPLETE (2026-12-23).** Every ID below was checked against
the loaded catalog statements; corrections are noted. Locked via the
mapping-existence gate test (§12).

| probe | iso27001 | nist-sp800-53 | bnm-rmit | cis-controls |
|---|---|---|---|---|
| tls_expiry | A.8.24 (Use of cryptography), A.8.21 (Security of network services) | SC-8 (Transmission Confidentiality and Integrity) — SC-12 dropped: key management, not certificate lifecycle | 10.22 (cryptographic protocols), 10.23 (certificates issued by a CA) — replaces draft 10.43/10.44 (segregation/backup clauses) | — *(CIS v8 has no TLS/certificate control)* |
| security_headers | A.8.26 (Application security requirements), A.8.21 | CM-6 (Configuration Settings) — SC-8 dropped: headers are server configuration, not transmission confidentiality | — *(no web-hardening clause in RMiT; left empty deliberately)* | — |
| http_reachability | A.8.14 (Redundancy of information processing facilities), A.8.21 | SI-4 (System Monitoring) — kept as detective-control evidence: unavailability surfaces as a monitored anomaly | 10.30 (real-time monitoring of capacity/performance of key services) — direct fit, replaces draft availability-design clauses | — |
| port_exposure | A.8.20 (Networks security), A.8.22 (Segregation of networks) | SC-7 (Boundary Protection) — exists in catalog; monitor/control communications at managed interfaces | 10.54 (default deny-all access control policy) — port probes verify the declared-port posture; replaces draft 10.43 | 13.9 (Deploy Port-Level Access Control) — replaces draft 4.2 |
| backup_freshness | A.8.13 (Information backup) | CP-9 (System Backup) | 10.44 (robust backup strategy) ✓ | 11.1, 11.2 ✓ |

Mappings are presented in the UI as "evidences" links, never as compliance
claims; an indirect link (SI-4 for reachability) is labelled accordingly where
the fit is detective rather than preventive.

## 12. Tests (`tests/test_probes.py` + extensions to `test_web.py`)

- **Per-probe unit tests** with fake transport hooks: TLS expiry math (expired /
  7-day / 30-day boundaries), header scoring, latency/status classification,
  port expectation matching, backup age thresholds. Fully deterministic.
- **Integration smoke (no external network)**: stdlib `http.server` on an
  ephemeral port for security_headers/http_reachability; bound listening socket
  for port_exposure; tmp files with `os.utime` for backup_freshness.
- **Runner test**: seeded targets, one fake probe registry entry, error capture
  (a probe that raises lands as `error`, run still commits), summary counts.
- **Mapping-existence gate**: every `(framework, control_id)` in PROBE_REGISTRY
  resolves via `load_framework(framework).get(control_id)` — fails loudly if a
  catalog rename ever breaks a mapping. This is the credibility test.
- **API tests** (TestClient): target CRUD validation (bad kind config → 422),
  run against local-only targets (port_exposure on a bound socket, backup on tmp
  path), trends shape, attach-appends-evidence-without-touching-status.
- **UI-wiring guards** extended: `id="ev-*"` markers, JS function names, CSS
  selectors — same pattern as the Unified View/Connection Map tests.

## 13. Scheduling and deployment

No in-app scheduler (dependency-free principle; a thread-based scheduler is
phase-2 territory if ever needed).

- **TrueNAS SCALE**: Cron job (UI: Tasks → Cron Jobs) running
  `docker exec grc-automator python -m src.cli probe run` daily or hourly.
- **Windows PC**: Task Scheduler action
  `python -m src.cli probe run` in the repo (probes whatever the PC can see).
- Container network position = NAS: LAN targets reachable; internet targets fine
  too. `backup_freshness` on `/app/data` works with the existing bind mount;
  probing other host paths requires extra bind mounts (documented in README).
- Dockerfile/compose unchanged except nothing — probes are pure app code.

## 14. Build order and effort

1. Models + `init_db` tables (~30 lines)
2. Engine: registry, five probes, runner, attach (~250 lines)
3. Config section + settings defaults (~15 lines)
4. CLI group (~90 lines)
5. API endpoints (~120 lines)
6. Evidence tab: HTML + JS + CSS (~350 lines, reusing chart/tab patterns)
7. Tests (~300 lines) + mapping verification pass
8. README section + seed-target docs + screenshot
9. NAS deploy, live probe (`verify_probes.py`), tag **v0.5.0**

Estimated: one focused working session, comparable to the Unified View round.

## 15. Phase 2 backlog (post-v0.5.0)

- `backup_grc.ps1` writes a timestamp marker after a successful backup; a
  `path` target reads it → closes the loop on our own backup strategy with real
  evidence.
- Host-local probes: SSH posture from a mounted `sshd_config`, disk usage.
- AI trend narrative via Basalt ("TLS expiry trending down on two hosts") —
  sovereign-AI story extended to probes; deterministic first, AI commentary
  clearly labelled.
- Certificate issuer/chain tracking (renewal detection across reissues).
- Probe → risk-register suggestion flow (human-approved, never automatic).
- Background run queue if synchronous runs ever outgrow the request window.

## 16. Erratum (recorded during build, before first commit)

Two clauses of this spec were found internally inconsistent or unsafe while
implementing §7; both are resolved here and the engine follows this section.

**E1 — port_exposure severity (§3).** §3 lists "unexpected open" under *warn*
but also puts "unexpected listener on a must-be-closed port" under *fail*. The
two rules contradict each other for exactly that case. **Resolution: WARN.**
Unexpected listeners are posture drift for human review — the declared baseline
may simply be stale, and auto-failing on drift trains operators to ignore red.
Expected-open ports that are closed remain *fail* (a declared service is down),
and a port that is both expected-open and unexpectedly-listening-by-a-second
service still fails on the closed side only if it is closed.

**E2 — attach_evidence row creation (§7).** §7 said attaching "creates the
ControlState row if absent (status untouched)". That is not implementable:
`ControlState.status` is NOT NULL, and `gap_analyzer.analyze()` counts every
row by status — a placeholder like `"not_assessed"` would KeyError-crash every
assessment endpoint. The model semantics are fixed elsewhere: "unassessed"
means *absence of a row*. **Resolution: attaching appends only to an existing
row.** If the control has no declared state in the assessment, attach is
refused with guidance ("declare a status first; attaching evidence never
fabricates a declaration"); the API returns 400. Evidence enriches a
declaration — it never invents one.

**E3 — verify_tls opt-out (§4, §7; added 2026-12-23 with TLS fronting).** The
spec predates serving the dashboard over TLS and assumed every https target's
certificate chain could be verified. Self-signed deployments (the NAS dashboard)
cannot be: strict verification would fail the connection outright, making the
probe suite useless for its primary target. **Resolution: per-target
`"verify_tls": false`** — a strict bool in the https target config; absent means
verified (the safe default), and only an explicit opt-out skips trust checks.
When opted out, `security_headers` and `http_reachability` still observe what
they can reach, but every result records `"tls_verified": false` in its value
and appends "(TLS trust not verified)" to the detail line; `tls_expiry` is
unchanged (it never verified trust — expiry probe, not trust probe). The opt-out
is explicit per target, never global, and the marker is permanent: a skipped
trust check stays visible in every artifact the probe produces. CLI surface:
`probe add-target --no-verify-tls`; `probe list-targets` renders the marker on
the config summary.

**E4 — scheduled runs and seed thresholds (§4, §13; added 2026-12-23 with the
NAS cron wiring).** The suite has no in-app scheduler (dependency-free
principle); scheduling is external. On the NAS deployment a TrueNAS SCALE
cronjob runs `docker exec grc-automator python -m src.cli probe run` daily;
the CLI's exit code — 0 when all results pass, 1 on any warn/fail/error — is
the alert hook (Windows Task Scheduler uses the same contract against a local
install). The seed `nas-backups` target uses `max_age_hours: 48`, not 24:
every scheduled run rewrites the SQLite DB under `/app/data`, so its age at
the next run is ~24 h; a 24 h threshold would oscillate pass/warn on
second-level timing. 48 h (2× the daily cadence) passes with headroom and
still alerts if the scheduler stops for 2+ days.