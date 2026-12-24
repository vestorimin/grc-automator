# ServiceNow Sync — v0.13.0 specification

Status: approved, implemented (v0.13.0 — phases A–D shipped: mock + client +
mapping, sync engine + DB models + CLI, web endpoints + dashboard panel;
64 new tests, suite 396 passing).
Spec author: project owner + AI assistant. No verbatim standard or vendor text
is reproduced; ServiceNow table/field names below describe the Table API contract
we implement against the mock, not copied documentation.

## 1. Goal and positioning

A **demo capability**, not a real-org integration: grc-automator can act as a GRC
system of record that pushes its risk register and corrective actions to an
enterprise platform (ServiceNow) and pulls peer changes back — with every change
logged, conflicts surfaced but never auto-resolved, and honesty invariants intact
on both sides of the wire.

The demo runs **fully offline** against a built-in mock simulator of the
ServiceNow Table API (`/api/now/table/*`). No credentials, no cloud, data stays
on the LAN. Pointing the connector at a real instance is opt-in via config and
clearly labeled: real ServiceNow is cloud SaaS, which cuts against the project's
"data never leaves the LAN" posture — the mock default keeps that posture intact.

ServiceNow has no installable external plugins; integration is client-side. The
connector lives on grc-automator's side and speaks the Table API (JSON REST +
auth) exactly as an IntegrationHub spoke or any custom integration would, so the
same code can later target a real instance by changing config only.

## 2. Scope

**In scope for v0.13.0:**

- Bidirectional sync: risk register ↔ `sn_risk_risk`, corrective actions ↔ `task`.
- Idempotent create/update via a local↔remote sys_id mapping table.
- Conflict detection (both sides diverged since last sync) with logged outcomes;
  resolution only by explicit operator choice (`--on-conflict`), never automatic.
- Sync log (runs + events), queryable from the CLI and the dashboard.
- Local mock simulator (stdlib `http.server`) for the offline demo and tests.
- Dashboard sync panel: status, run button, event log, conflict highlighting.

**Out of scope (documented future work, §13):** control-state/assessment sync,
vendor/TPSA sync, delete propagation, webhook-driven sync, configurable field
mapping for real instances, OAuth beyond client-credentials.

Why risks + actions only: they are the two human-edited registries where
bidirectional editing (and therefore conflicts) is realistic. Control states are
per-assessment and numerous; syncing them as assessment records would flood the
demo without adding conflict story. Deferred deliberately, not forgotten.

## 3. Architecture

New package `src/integrations/servicenow/` (HTTP integration is a different
concern from `engines/`, which are pure DB logic):

| Module | Role |
|---|---|
| `client.py` | Table API client: stdlib `urllib.request`, JSON CRUD, basic auth + OAuth2 client-credentials with token caching. Raises `ServiceNowError` (status + detail) on any failure; connection refused yields a hint ("is the mock running? `python -m src.integrations.servicenow.mock`"). |
| `mapping.py` | Local model ↔ SN record field mapping and the honesty normalisation rules (§6). Pure functions, no I/O. |
| `sync.py` | Push/pull orchestration, conflict detection/resolution, sync-log writes. Takes a client + session; no CLI/FastAPI imports. |
| `mock.py` | Mock ServiceNow simulator (§5). Runnable standalone (`python -m src.integrations.servicenow.mock --port 8095`) and in-process for tests. |

No new dependencies: `urllib`, `http.server`, `uuid`, `hashlib` are stdlib.
The dependency-free constraint holds.

## 4. Configuration

New section in `config/settings.yaml` (committed, **no secrets ever**):

```yaml
servicenow:
  enabled: false          # explicit opt-in; sync refuses to run when false
  base_url: ""            # mock: http://127.0.0.1:8095 | real: https://<instance>.service-now.com
  auth_mode: basic        # basic | oauth2
  username: ""            # basic auth user (mock accepts any value)
  password: ""            # prefer GRC_SN_PASSWORD env var; never commit
  token_url: ""           # oauth2 client-credentials token endpoint
  client_id: ""
  client_secret: ""       # prefer GRC_SN_CLIENT_SECRET env var; never commit
  timeout_seconds: 10
  tables:
    risk: sn_risk_risk    # IRM risk table (real instance needs the IRM plugin)
    action: task          # universal table, exists on every instance
```

Env overrides follow the existing `_ENV_OVERRIDES` pattern in
`src/utils/config.py`: `GRC_SN_BASE_URL`, `GRC_SN_USERNAME`, `GRC_SN_PASSWORD`,
`GRC_SN_TOKEN_URL`, `GRC_SN_CLIENT_ID`, `GRC_SN_CLIENT_SECRET`. Secrets come
from env vars only; the committed YAML carries empty defaults, so nothing
sensitive is ever in git (the `.env`/compose pattern already covers deployment).

Gate: both `enabled: true` and a non-empty `base_url` are required. The CLI and
API refuse with a clear setup message otherwise — never a silent no-op.

## 5. Mock ServiceNow simulator

`mock.py`: `ThreadingHTTPServer` + in-memory dict `{table: {sys_id: record}}`.
Implements exactly what the connector uses:

| Endpoint | Behaviour |
|---|---|
| `GET /api/now/table/<table>` | List all records → `{"result": [...]}`. |
| `GET /api/now/table/<table>/<sys_id>` | One record, or 404. |
| `POST /api/now/table/<table>` | Create: assigns `sys_id` (uuid4 hex), table-prefixed `number` (`RISK0000001`, `TASK0000001` counters), `created_on`/`updated_on`; returns 201 + record. |
| `PATCH /api/now/table/<table>/<sys_id>` | Partial update of supplied fields; stamps `updated_on`; 404 if unknown sys_id. Unknown *field names* are accepted (schema-flexible, documented). |

Auth: every `/api/now/*` request must carry an `Authorization` header, else 401
`{"error": "missing credentials"}` — the mock exercises the connector's auth path
without validating real creds (any value accepted). `POST /oauth_token` accepts a
form-encoded client-credentials grant (`client_id` + `client_secret` required,
else 401) and returns `{"access_token": <hex>, "token_type": "Bearer",
"expires_in": 3600}` so the OAuth2 path is demoable too.

DELETE is intentionally not implemented: sync never deletes remotely (§8.4).

Standalone mode prints the bound URL and serves until Ctrl-C — the live-demo
entry point ("spin up the mock, point config at it, run the CLI sync").

## 6. Table and field mapping (the contract)

Mapping is explicit and lossless where possible; every null stays null/empty in
both directions. `None` ↔ empty string `""` on the wire.

### 6.1 RiskEntry → `sn_risk_risk`

| Local field | SN field | Honesty rule |
|---|---|---|
| `title` | `short_description` | required, passed through |
| `description` | `description` | null ↔ empty; never invented |
| `owner` | `owner` | null ↔ empty — **no owner is ever fabricated** (mock stores a plain string; a real instance would use a user reference) |
| `status` | `status` | literal pass-through of our vocabulary (`open/treating/accepted/closed`); sync never changes status on its own |
| `inherent_likelihood`, `inherent_impact` | same names | ints, required |
| `residual_likelihood`, `residual_impact` | same names | **null stays null — never zero-filled** |
| `treatment` | `treatment` | `mitigate/transfer/avoid/accept`; **null ↔ empty string; empty on pull → null = undecided, rendered literally as "undecided" everywhere** |
| `treatment_rationale` | `treatment_rationale` | null ↔ empty |
| `control_id` | `control_id` | null ↔ empty |

Not synced: `assessment_id` linkage (SN knows nothing of our assessments; the
gap-to-risk audit trail stays local), `created_at` (SN stamps its own; imported
records get local `created_at` = import time, which is when they entered the
register — honest, and the sync log records provenance).

### 6.2 CorrectiveAction → `task`

| Local field | SN field | Honesty rule |
|---|---|---|
| `title` | `short_description` | required |
| `description` | `description` | null ↔ empty |
| `owner` | `assigned_to` | null ↔ empty — **no owner fabricated** |
| `due_date` | `due_date` | ISO `YYYY-MM-DD`; **null ↔ empty — no due date invented** |
| `status` | `status` | literal pass-through (`open/in_progress/completed/cancelled`) |
| `risk_id` | `parent_risk` | sys_id of the mapped parent risk (push order: risks first, so parents are mapped before children) |

Pull-side orphan rule: an imported action whose `parent_risk` sys_id has no local
mapping is **skipped with a logged reason** — `CorrectiveAction.risk_id` is
non-nullable, and the register's guard (actions attach only to registered risks)
is not bypassed by sync.

## 7. Idempotency and sync state

Two new tables in `src/models/db.py` (fresh tables — `create_all` handles them;
no `_migrate` ALTERs needed):

- **`servicenow_mappings`**: `id`, `entity_type` (`risk|action`), `local_id`,
  `sys_id` (unique), `last_synced_hash`, `created_at`, `updated_at`. One row per
  synced pair; `last_synced_hash` is the baseline both sides agreed on at last
  sync.
- **`servicenow_sync_runs`**: `id`, `started_at`, `finished_at`, `direction`
  (`push|pull|both`), `status` (`ok|error`), `summary` (JSON counts). Mirrors the
  `probe_runs` precedent.
- **`servicenow_sync_events`**: `id`, `run_id` FK, `entity_type`, `local_id`,
  `sys_id`, `action`, `detail`. Event vocabulary: `created`, `updated`,
  `imported`, `skipped`, `conflict`, `resolved_local`, `resolved_remote`,
  `error`.

Hash = SHA-256 of the canonical JSON (sorted keys, nulls normalised) of the
synced field dict for a record. Divergence test: current-side hash ≠ baseline.

## 8. Sync algorithm

One run = one `servicenow_sync_runs` row; direction `both` runs push then pull.
Risks are always processed before actions (parent mapping first).

### 8.1 Push pass (local → remote)

For each local risk/action in id order:

- **No mapping** → POST create, store mapping + baseline hash, event `created`.
- **Mapping, local hash == baseline** → unchanged, skip (counted, not logged).
- **Mapping, local changed** → GET the remote record:
  - Remote hash == baseline → PATCH our values, update baseline, event `updated`.
  - Remote hash ≠ baseline → **both sides diverged → conflict** (§8.3).
  - Remote 404 (record vanished externally) → re-POST, update mapping sys_id,
    event `created` with detail noting recreation.

### 8.2 Pull pass (remote → local)

GET all records of each table; for each:

- **sys_id unmapped** → import as a new local record (honest null handling per
  §6), store mapping + baseline = remote hash, event `imported`. Orphan actions
  (§6.2) → event `skipped`, no mapping stored (re-evaluated next run).
- **sys_id mapped, remote hash == baseline** → skip (counted).
- **Remote changed, local unchanged** (local hash == baseline) → apply remote
  fields locally, update baseline, event `updated`.
- **Both diverged** → conflict (§8.3).

### 8.3 Conflicts — logged, never auto-resolved

Default behaviour: log event `conflict` with both sides' current hashes and a
detail line ("local and remote both changed since last sync — nothing applied");
**neither side is modified**. The record stays diverged until an operator acts.

Resolution is an explicit operator choice, never automatic:

- `--on-conflict keep-local` → push local values to remote, baseline = local
  hash, event `resolved_local`.
- `--on-conflict keep-remote` → apply remote values locally, baseline = remote
  hash, event `resolved_remote`.

Without the flag, a second run re-reports the same conflict — visible, stable,
and resolvable exactly once by a human decision.

### 8.4 Deletes and edge cases

- **No delete propagation** (out of scope). Deleting a risk locally leaves its
  remote record orphaned; the push pass sweeps mappings whose `local_id` no
  longer exists (event `skipped`, mapping row removed) and the next pull
  **re-imports** the remote record as a new local entry — documented, logged,
  expected. Operators who want it gone delete it in both systems.
- Per-record failures are caught → event `error`, run continues; the run's
  status is `ok` unless configuration/connection failure aborts the whole run.
- `--dry-run`: compute the full plan (would-create / would-update / would-import /
  conflicts), print it, write **nothing** — no DB rows, no SN calls beyond reads.

## 9. CLI

```
grc-automator sync-servicenow [--direction push|pull|both] [--on-conflict keep-local|keep-remote] [--dry-run] [--json]
```

- Default direction: `both` (full sync). Default on-conflict: log only.
- Prints a rich table of run events at the end (conflicts highlighted); exit 0
  even with conflicts (they are handled, not failures), exit 1 on hard failure
  (not configured / unreachable) with setup guidance.
- `--json` prints the run summary + events as JSON (scriptable demo).

## 10. Web API and dashboard

Endpoints in `src/web/app.py` (same lazy-init, payload-helper patterns):

- `GET /api/servicenow/status` → `{enabled, configured, base_url, auth_mode,
  mappings: {risk: n, action: n}, last_run: {...} | null, open_conflicts: n}`.
  Never exposes credentials; `base_url` shown as-is (it is not a secret).
- `POST /api/servicenow/sync` → body `{direction?, on_conflict?, dry_run?}`;
  runs synchronously (demo scale), returns run summary + events. 409 with setup
  message when not configured/enabled.
- `GET /api/servicenow/events?limit=20` → recent log entries for the panel.

Dashboard: a "ServiceNow sync" card in `app.js` — config-state chip, mapping
counts, last-run summary, open-conflict count, event log table (conflict rows
visually distinct via existing band/colour patterns), and a Run-sync button with
direction select + dry-run checkbox. Plain DOM/textContent only; CSP-safe
(`style-src 'self'`, no inline styles or handlers).

## 11. Honesty invariants through sync (checklist)

Every invariant that holds locally must hold after a round-trip:

1. `treatment` null ↔ empty; empty on pull → null; UI/CLI still render
   **undecided** literally. No sync path coerces undecided into a decision.
2. `owner` null ↔ empty — never fabricated, in either direction.
3. `due_date` null ↔ empty — never invented.
4. Residual likelihood/impact null stays null — never zero-filled into a score.
5. Status values pass through literally; sync never flips a status on its own
   (only applying an operator's explicit conflict resolution changes anything).
6. Probes remain evidence-only: sync never touches probe results or control
   states; probes still never touch control status.
7. Every create/update/import/skip/conflict/resolution is logged with timestamp
   — provenance is auditable from the sync log alone.
8. Imported records carry no fabricated metadata: local `created_at` = import
   time (when they entered the register), and the `imported` event names the
   source sys_id.

## 12. Security notes

- Mock accepts any Authorization value — it exercises the auth path, not real
  credentials. Clearly documented as demo-only.
- Secrets only via `GRC_SN_*` env vars; committed config carries empty defaults
  and `enabled: false`.
- The connector talks HTTP(S) to a configured base URL only; no telemetry, no
  fallback endpoints. Real-instance use is opt-in and labeled (cloud SaaS vs
  LAN posture — §1).
- Dashboard sync panel renders log text via textContent (no injection surface);
  CSP unchanged.

## 13. Future work (explicitly deferred)

Control-state/assessment sync; vendor/TPSA sync; delete propagation (with
tombstones or remote-delete API calls); webhook-driven incremental sync;
configurable field mapping for real instances (IRM plugin tables differ from the
mock schema); OAuth2 beyond client-credentials; multi-instance profiles.

## 14. Test plan

New modules, mirroring existing fixture patterns:

- `tests/test_servicenow_mock.py` — mock CRUD round-trip, numbering, auth 401,
  `/oauth_token` grant + 401, client basic/OAuth header behaviour, connection
  error message.
- `tests/test_servicenow_sync.py` — mapping honesty (§6 null rules both ways);
  push create → mapping stored; second push idempotent (unchanged count); local
  edit → push updates; conflict scenario → logged, neither side overwritten;
  `--on-conflict` resolution applies + logs; pull imports unmapped record;
  orphan action skipped with reason; dry-run writes nothing; delete-then-pull
  re-import semantics. Mock runs in-process on an ephemeral port; throwaway DB
  via `GRC_DB_PATH` (test_web.py fixture pattern).
- CLI tests via `CliRunner` (test_cli.py pattern): unconfigured refusal, dry-run
  output, `--json` shape.
- Web endpoint tests: status/sync/events, 409 when disabled.

Gate: existing suite stays green; new tests add on top of the current count.

## 15. Phasing and release

| Phase | Deliverable | Tests |
|---|---|---|
| A | `mock.py` + `client.py` + config section + `mapping.py` | mock/client/mapping unit tests |
| B | DB models + `sync.py` + CLI command | sync integration + CLI tests |
| C | Web endpoints + dashboard panel | endpoint tests + manual UI check |
| D | README section, spec status flip, version bump v0.13.0, CHANGELOG, tag, NAS deploy, GitHub release | full gate green before release |

Each phase lands as its own commit; the release follows the established pattern
(feature commits → version-bump commit + CHANGELOG → tag+push → CI green → NAS
deploy → verify health → `gh release create --notes-file`).