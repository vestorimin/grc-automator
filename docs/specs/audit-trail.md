# Audit trail — v0.17.0 specification

Feature #2 of the six-feature roadmap (risk heatmap → **audit trail** → evidence pack →
compliance calendar → PDPA breach module → policy hub). An append-only change history for
every GRC state change made through the dashboard API, exposed via `GET /api/audit` and a
new Reference-tab table in the dashboard.

## 1. Goal

- Every mutating CRUD endpoint writes one or more `audit_log` rows **in the same session
  and transaction** as the change it describes: the entry and the change commit together
  or not at all. Failed requests (400/404/409/422 guards) write nothing.
- Bulk endpoints log **only actual changes** (server-side diff), so re-saving an unchanged
  form produces zero noise — and zero false claims.
- The dashboard gets an "Audit Trail" tab (Reference group): newest-first table of entries
  with action badges, entity labels, and factual detail text.
- No new dependencies; stdlib + existing SQLAlchemy/FastAPI only.

## 2. Data model — `audit_log`

New table in `src/models/db.py`, after `ServiceNowSyncEvent` (the design precedent):

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | monotonic; also the newest-first ordering key |
| `created_at` | DateTime, indexed | naive UTC via `utcnow_naive` default — server clock only |
| `action` | String(16), indexed | fixed vocabulary (below) |
| `entity_type` | String(20), indexed | fixed vocabulary (below) |
| `entity_id` | Integer, nullable | id of the affected row; `None` where no single row applies |
| `detail` | Text, non-null | factual human-readable description of what changed |

Fresh table → `create_all` handles it on every startup; **no `_migrate()` ALTER needed**
(the NAS database predates the release, but a missing *table* is created with all columns —
`_migrate` docstring rule, db.py).

**Action vocabulary (exactly four):** `created`, `updated`, `deleted`, `attached`.
`attached` is reserved for evidence attachment (an append to a declared control's evidence —
not a status change, so it gets its own honest verb).

**Entity-type vocabulary (exactly nine):** `assessment`, `control_state`, `risk`,
`corrective_action`, `vendor`, `vendor_response`, `probe_target`, `obligation`,
`incident` (added v0.20.0).

## 3. Instrumentation

### 3.1 Endpoints logged (23)

| Endpoint | Action | entity_type | Detail rule |
|---|---|---|---|
| `POST /api/assessments` | created | assessment | `created assessment '{name}' ({framework})` |
| `PATCH /api/assessments/{id}` | updated | assessment | diff of changed fields (`name 'old' → 'new'`, notes); **no entry when nothing changed** (the endpoint's `updated_at` bookkeeping alone is not a content change) |
| `DELETE /api/assessments/{id}` | deleted | assessment | `deleted assessment '{name}' ({framework})` — captured before delete |
| `PUT /api/assessments/{id}/states` | created/updated | control_state | per-item diff (§3.2) |
| `DELETE /api/assessments/{id}/states/{cid}` | deleted | control_state | `removed declaration of {cid} (was {status})` — captured before delete |
| `POST /api/risks` | created | risk | `created risk '{title}'` |
| `PATCH /api/risks/{id}` | updated | risk | diff of changed fields (title, scores, owner, status, linkage, treatment…) |
| `DELETE /api/risks/{id}` | deleted | risk | `deleted risk '{title}'` — captured before delete |
| `POST /api/risks/{id}/actions` | created | corrective_action | `created action '{title}' for risk {risk_id}` |
| `PATCH /api/actions/{id}` | updated | corrective_action | diff of changed fields (title, description, owner, due_date, status) |
| `DELETE /api/actions/{id}` | deleted | corrective_action | `deleted action '{title}' (attached to risk {risk_id})` — captured before delete |
| `POST /api/tpsa/vendors` | created | vendor | `created vendor '{name}' ({service or 'no service listed'}, criticality {c})` |
| `DELETE /api/tpsa/vendors/{id}` | deleted | vendor | `deleted vendor '{name}' and its {n} questionnaire response(s)` — n counted before the cascade delete |
| `PUT /api/tpsa/vendors/{id}/responses` | created/updated | vendor_response | per-item diff (§3.2) |
| `POST /api/probes/targets` | created | probe_target | `declared probe target '{name}' ({kind})` |
| `PUT /api/probes/targets/{id}` | updated | probe_target | diff of changed fields (name, kind, config, enabled) |
| `DELETE /api/probes/targets/{id}` | deleted | probe_target | `removed probe target '{name}' ({kind}); past results kept as history` |
| `POST /api/calendar/obligations` | created | obligation | `recorded obligation '{title}' ({cadence} from {anchor})` |
| `PATCH /api/calendar/obligations/{id}` | updated | obligation | diff of changed fields (title, description, framework, cadence, anchor_date, owner, notes) |
| `DELETE /api/calendar/obligations/{id}` | deleted | obligation | `deleted obligation '{title}'` — captured before delete |
| `POST /api/incidents` | created | incident | `recorded incident '{title}'` (+ ` (aware {date})` when an awareness date is recorded) |
| `PATCH /api/incidents/{id}` | updated | incident | diff of changed fields (title, description, dates, harm assessment, count, owner, notes); **no entry when nothing changed** |
| `DELETE /api/incidents/{id}` | deleted | incident | `deleted incident '{title}'` — captured before delete |

Plus one special endpoint:

| Endpoint | Action | entity_type | Detail rule |
|---|---|---|---|
| `POST /api/probes/results/{id}/attach` | attached | control_state | `attached evidence from probe result {rid} ({probe_key}) to control {cid}`; entity_id = the ControlState row id (looked up in-session; `None` if absent — the engine then 400s and the rollback discards the entry) |

### 3.2 Bulk endpoints — diff-based, per changed item

The frontend saves **all** state rows / all answers in one request, so per-item entries for
unchanged rows would be noise that misrepresents what happened. Rule: compare each incoming
item against the stored row; log only items that actually differ.

- **States PUT**: new control → `created`, detail `declared {cid} as {status}` (entity_id via
  flush). Existing control whose status/evidence/rationale differ → `updated`, detail
  `{cid}: status {old} → {new}` plus `evidence updated` / `rationale updated` markers for
  text-only changes. Identical items → no entry. An unchanged "Save all edits" click logs
  nothing — correct, because nothing changed.
- **Responses PUT**: new answer → `created`, detail `answered question {qid}: score {s}`.
  Existing answer whose score/notes differ → `updated`, detail `question {qid}: score {old} → {new}`
  (+ `notes updated` for text-only changes). Identical items → no entry.

### 3.3 Endpoints deliberately NOT logged (with reasons)

| Endpoint | Reason |
|---|---|
| `POST /api/summary` | read-only aggregation; persists nothing |
| `POST /api/chat` | LLM Q&A; persists nothing to GRC state |
| `POST /api/servicenow/sync` | already logged in `servicenow_sync_events` (its own provenance log); double-logging would be redundant |
| `POST /api/probes/run` | writes `probe_runs`/`probe_results` — observations with their own history tables, not GRC state changes |
| `POST /api/tpsa/vendors/{id}/score` | verified read-only: `_vendor_score` only reads stored responses and computes; persists nothing |
| CLI write paths (seed, probe targets) | bypass the web API entirely; out of scope for v0.17.0 (§6 known limitation) |

### 3.4 Atomicity mechanics

- Audit rows are added to the **same session** before `session.commit()` — entry and change
  persist together or not at all. Endpoints with `IntegrityError` rollback paths discard both.
- Guard failures (404/400/409/422) raise before any mutation → nothing is written.
- Attach: the audit row is added **before** calling `probes.attach_evidence`, which commits
  internally — one transaction covers both. If the engine raises (unknown result, no declared
  state), the session closes and the pending entry is discarded.
- Deletes capture name/title/status **before** `session.delete()`; `entity_id` keeps the
  deleted row's id as a historical reference (the row is gone; the log is not).

## 4. API — `GET /api/audit`

Follows the `/api/servicenow/events` pattern (app.py):

- Query param `limit`, clamped to 1..100 (default 20).
- Newest-first by `id desc`.
- Envelope: `{"limit": <int>, "entries": [{id, created_at, action, entity_type, entity_id, detail}]}`
  with `created_at` as ISO seconds (naive UTC — rendered "… UTC" in the UI).
- No filter params in v0.17.0 (§6).

**Append-only guarantee:** the only routes touching `audit_log` are this GET and the
instrumented writes inside other endpoints. There is no update/delete route for entries;
tests assert 405 on `PUT`/`PATCH`/`DELETE /api/audit`.

## 5. Dashboard — Audit Trail tab

- **Placement:** Reference nav group (index.html), after Frameworks — it is a reference/
  provenance view, not work-in-progress. Twelfth tab; the nav comment "eleven views" is
  updated to twelve in the same commit.
- **Icon:** clock (feather-style, inline SVG like the other tabs).
- **Panel:** scope disclaimer first (what is logged, what is not, UTC-only, no-actor), then a
  `Change log` panel with hint (`N most recent entries` / `nothing logged yet`) and a
  `.table.compact`: **Time (UTC) | Entity | Action | Detail**.
- **JS:** `ensureTabData` branch → `loadAudit()` fetching `/api/audit?limit=50`, re-fetched on
  every tab activation (the log changes over time — unlike cached catalog tabs). Rendered with
  existing `cell()`/`badge()` helpers; entity labels mapped from the vocabulary
  (`control_state` → "Control state", etc.); action badges via new CSS classes.
- **CSS:** `.badge.created` (green), `.badge.updated` (blue), `.badge.deleted` (red),
  `.badge.attached` (amber) — same rgba pattern as existing badges. No inline styles; CSP-safe.

## 6. Honesty rules

1. **No actor attribution.** The app has no auth/users; entries record *what* changed and
   *when* (server UTC). No fabricated user/IP/actor field anywhere — schema, API, or UI.
2. **Timestamps are server UTC only**, labelled "UTC" in the table header and hint.
3. **Bulk saves log diffs, not requests.** The disclaimer must not claim "every saved row is
   logged"; it says entries appear for rows that actually changed.
4. **Detail text is factual**: old → new values read from the database; delete details captured
   before deletion; nothing inferred or reconstructed after the fact.
5. **Scope disclaimer lists what is NOT covered** (probe runs, sync events — own logs; CLI
   writes) so the tab never overclaims.
6. Empty/no-op PATCHes produce no entry — an audit log that logs "nothing happened" as an
   event would misrepresent activity volume.

## 7. Out of scope (v0.17.0)

- Actor/user attribution and any auth layer (deliberate: roadmap excludes SSO/RBAC).
- Retention policy, pruning, or archival of old entries.
- Export of the audit log (candidate for feature #3, evidence pack).
- Filter/search UI by entity type or action (API stays limit-only, like SN events).
- Tamper-evidence (hash chaining) — future hardening idea, not claimed here.
- Audit coverage of CLI write paths (seed/probe targets) — known limitation, stated in §3.3.
- Pagination beyond the 1..100 limit clamp.

## 8. Tests (`tests/test_audit_trail.py`)

Fixture style follows `test_risk_register.py` (fresh isolated DB via `GRC_DB_PATH`,
TestClient over the app). Coverage:

1. `audit_log` table exists after init; empty log → `{"limit": …, "entries": []}`.
2. Assessment create → one `created/assessment` entry with name in detail and entity_id set.
3. Duplicate-name POST (409) → **no** entries (atomicity).
4. Assessment PATCH: name change → `updated` with `'old' → 'new'`; no-op PATCH → no entry.
5. Assessment delete → `deleted` with name; delete blocked by linked risks (409) → no entry.
6. States PUT: unchanged bulk save → zero entries; status change → `updated` with old → new;
   new control → `created`; evidence-only change → `updated` "evidence updated".
7. State delete → `deleted` with control id and old status; unknown control (404) → nothing.
8. Risk create/update/delete entries; risk delete blocked by attached actions (409) → nothing.
9. Action create/update/delete entries (`corrective_action` entity type).
10. Vendor create entry; vendor delete entry includes response count.
11. Responses PUT diff: identical answer → nothing; new → `created`; score change → old → new;
    notes-only change → "notes updated".
12. Probe target create/update/delete entries; invalid config (422) → nothing.
13. Attach success → `attached/control_state` entry with probe key and control id in detail;
    attach without declared state (400) → nothing persisted.
14. Vendor score POST → **no** entries (read-only, §3.3).
15. `GET /api/audit`: envelope keys, limit clamping (0→1, 999→100), newest-first ordering.
16. Append-only: `PUT`/`PATCH`/`DELETE /api/audit` → 405.
17. UI wiring markers in index.html (`data-tab="audit"`, `id="tab-audit"`, disclaimer, table)
    following the existing marker-test pattern in test_web.py.

Suite gate: 403 → ~420 tests, all green before release.