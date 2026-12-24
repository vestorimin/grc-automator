"""Push/pull orchestration for ServiceNow sync (docs/specs/servicenow-sync.md §8).

Takes a client + SQLAlchemy session; no CLI/FastAPI imports. One run = one
`servicenow_sync_runs` row; direction `both` runs push then pull. Risks are
always processed before actions so parent mappings exist before children.

Honesty invariants (§11) are enforced here as well as in mapping.py:
- undecided treatment stays undecided (null <-> "" only),
- owner / due date / residual scores are never fabricated or zero-filled,
- statuses pass through literally — only an explicit operator conflict
  resolution can change a value on either side,
- every create/update/import/skip/conflict/resolution is logged.

Conflicts are logged and left diverged unless `on_conflict` says keep-local /
keep-remote; without it, the next run re-reports the same conflict stably.
"""

import json
from datetime import date

from ...models.db import (
    CorrectiveAction,
    RiskEntry,
    ServiceNowMapping,
    ServiceNowSyncEvent,
    ServiceNowSyncRun,
    utcnow_naive,
)
from .client import ServiceNowError
from .mapping import (
    ACTION_FIELDS,
    RISK_FIELDS,
    action_fields,
    canonical_hash,
    project,
    record_to_action,
    record_to_risk,
    risk_fields,
)

ENTITY_RISK = "risk"
ENTITY_ACTION = "action"

# Event vocabulary (§7). Plan-only entries in dry-run reuse the same names.
EVENT_CREATED = "created"
EVENT_UPDATED = "updated"
EVENT_IMPORTED = "imported"
EVENT_SKIPPED = "skipped"
EVENT_CONFLICT = "conflict"
EVENT_RESOLVED_LOCAL = "resolved_local"
EVENT_RESOLVED_REMOTE = "resolved_remote"
EVENT_ERROR = "error"


def _empty_summary() -> dict:
    return {
        "created": 0, "updated": 0, "imported": 0, "unchanged": 0,
        "conflicts": 0, "resolved_local": 0, "resolved_remote": 0,
        "skipped": 0, "errors": 0,
    }


# Event action -> summary counter key. Singular event names ("conflict",
# "error") map to plural counters so the CLI/web can report them consistently.
_SUMMARY_KEY = {
    EVENT_CREATED: "created",
    EVENT_UPDATED: "updated",
    EVENT_IMPORTED: "imported",
    EVENT_SKIPPED: "skipped",
    EVENT_CONFLICT: "conflicts",
    EVENT_RESOLVED_LOCAL: "resolved_local",
    EVENT_RESOLVED_REMOTE: "resolved_remote",
    EVENT_ERROR: "errors",
}


class SyncLog:
    """Collects events; persists them when the run is real (not dry-run)."""

    def __init__(self, dry_run: bool):
        self.dry_run = dry_run
        self.events: list[dict] = []
        self.summary = _empty_summary()

    def add(self, entity_type: str, action: str, detail: str, local_id=None, sys_id=None) -> None:
        self.events.append({
            "entity_type": entity_type,
            "local_id": local_id,
            "sys_id": sys_id,
            "action": action,
            "detail": detail,
        })
        key = _SUMMARY_KEY.get(action)
        if key is not None:
            self.summary[key] += 1


def _risk_payload(row: RiskEntry) -> dict:
    """ORM row -> plain dict in the shape mapping.py expects."""
    return {
        "title": row.title,
        "description": row.description,
        "inherent_likelihood": row.inherent_likelihood,
        "inherent_impact": row.inherent_impact,
        "residual_likelihood": row.residual_likelihood,
        "residual_impact": row.residual_impact,
        "owner": row.owner,
        "status": row.status,
        "control_id": row.control_id,
        "treatment": row.treatment,
        "treatment_rationale": row.treatment_rationale,
    }


def _action_payload(row: CorrectiveAction) -> dict:
    return {
        "title": row.title,
        "description": row.description,
        "owner": row.owner,
        "due_date": row.due_date,
        "status": row.status,
        "risk_id": row.risk_id,
    }


def _apply_remote_risk(row: RiskEntry, record: dict) -> None:
    """Apply a remote record onto a local risk row. Raises ValueError on garbage."""
    fields = record_to_risk(record)
    if fields["inherent_likelihood"] is None or fields["inherent_impact"] is None:
        # Non-nullable columns — refuse rather than zero-fill an invented score.
        raise ValueError("remote record has no inherent likelihood/impact")
    row.title = fields["title"]
    row.description = fields["description"]
    row.inherent_likelihood = fields["inherent_likelihood"]
    row.inherent_impact = fields["inherent_impact"]
    row.residual_likelihood = fields["residual_likelihood"]  # None stays None
    row.residual_impact = fields["residual_impact"]
    row.owner = fields["owner"]                              # None stays None
    row.status = fields["status"]                            # literal pass-through
    row.control_id = fields["control_id"]
    row.treatment = fields["treatment"]                      # "" -> None = undecided
    row.treatment_rationale = fields["treatment_rationale"]


def _apply_remote_action(row: CorrectiveAction, record: dict) -> None:
    fields = record_to_action(record)
    due_raw = fields["due_date"]
    if due_raw is not None:
        try:
            row.due_date = date.fromisoformat(due_raw)
        except ValueError:
            raise ValueError(f"remote due_date is not ISO YYYY-MM-DD: {due_raw!r}") from None
    else:
        row.due_date = None  # never invent a due date
    row.title = fields["title"]
    row.description = fields["description"]
    row.owner = fields["owner"]
    row.status = fields["status"]


class ServiceNowSync:
    """Runs one sync pass set against a client + session."""

    def __init__(self, client, session, tables: dict, dry_run: bool = False):
        self.client = client
        self.session = session
        self.tables = tables  # {"risk": "sn_risk_risk", "action": "task"}
        self.dry_run = dry_run
        self.log = SyncLog(dry_run)

    # -- public API ---------------------------------------------------------

    def run(self, direction: str, on_conflict: str | None = None) -> dict:
        """Execute the run; returns {"run_id", "direction", "status", "dry_run",
        "summary", "events"}. Hard failures return status="error" (CLI exits 1)."""
        # Placeholder summary so the early flush (needed for run_row.id ->
        # event FKs) satisfies the NOT NULL column; both terminal paths below
        # overwrite it with the real counts.
        run_row = None if self.dry_run else ServiceNowSyncRun(
            direction=direction, status="ok", summary=json.dumps(_empty_summary()),
        )
        if run_row is not None:
            self.session.add(run_row)
            self.session.flush()

        try:
            if direction in ("push", "both"):
                self._sweep_stale_mappings(ENTITY_RISK)
                self._sweep_stale_mappings(ENTITY_ACTION)
                self._push_entity(ENTITY_RISK, on_conflict)
                self._push_entity(ENTITY_ACTION, on_conflict)
            if direction in ("pull", "both"):
                self._pull_entity(ENTITY_RISK, on_conflict)
                self._pull_entity(ENTITY_ACTION, on_conflict)
        except ServiceNowError as exc:
            # Connection/config-level failure aborts the whole run (§8.4);
            # per-record failures were caught and logged as events instead.
            if run_row is not None:
                run_row.status = "error"
                run_row.finished_at = utcnow_naive()
                run_row.summary = json.dumps({**self.log.summary, "error": str(exc)})
                self._persist_events(run_row.id)
                self.session.commit()
            return {
                "run_id": run_row.id if run_row is not None else None,
                "direction": direction,
                "status": "error",
                "dry_run": self.dry_run,
                "summary": {**self.log.summary, "error": str(exc)},
                "events": self.log.events,
            }

        if run_row is not None:
            run_row.status = "ok"
            run_row.finished_at = utcnow_naive()
            run_row.summary = json.dumps(self.log.summary)
            self._persist_events(run_row.id)
            self.session.commit()

        return {
            "run_id": run_row.id if run_row is not None else None,
            "direction": direction,
            "status": "ok",
            "dry_run": self.dry_run,
            "summary": dict(self.log.summary),
            "events": self.log.events,
        }

    # -- push pass (§8.1) ----------------------------------------------------

    def _sweep_stale_mappings(self, entity_type: str) -> None:
        """Remove mappings whose local record is gone (§8.4). No delete
        propagation: the remote record stays orphaned and re-imports on pull."""
        model = RiskEntry if entity_type == ENTITY_RISK else CorrectiveAction
        alive_ids = {row.id for row in self.session.query(model.id).all()}
        stale = (
            self.session.query(ServiceNowMapping)
            .filter(ServiceNowMapping.entity_type == entity_type)
            .all()
        )
        for mapping in stale:
            if mapping.local_id not in alive_ids:
                verb = "would be removed" if self.dry_run else "removed"
                self.log.add(entity_type, EVENT_SKIPPED,
                            f"local record #{mapping.local_id} no longer exists — "
                            f"mapping {verb}; remote {mapping.sys_id} left orphaned "
                            "(no delete propagation)",
                            local_id=mapping.local_id, sys_id=mapping.sys_id)
                if not self.dry_run:
                    self.session.delete(mapping)
        if not self.dry_run:
            self.session.flush()

    def _push_entity(self, entity_type: str, on_conflict: str | None) -> None:
        table = self.tables[entity_type]
        if entity_type == ENTITY_RISK:
            rows = self.session.query(RiskEntry).order_by(RiskEntry.id).all()
        else:
            rows = self.session.query(CorrectiveAction).order_by(CorrectiveAction.id).all()

        for row in rows:
            try:
                self._push_one(entity_type, table, row, on_conflict)
            except ServiceNowError as exc:
                if exc.status is None:
                    raise  # connection-level: abort the run (§8.4)
                self._record_error(entity_type, row.id, str(exc))

    def _push_one(self, entity_type: str, table: str, row, on_conflict: str | None) -> None:
        payload = _risk_payload(row) if entity_type == ENTITY_RISK else _action_payload(row)
        if entity_type == ENTITY_ACTION:
            parent_sys_id = self._parent_sys_id(row.risk_id)
            if parent_sys_id is None:
                self.log.add(entity_type, EVENT_SKIPPED,
                            f"action #{row.id}: parent risk has no mapping — not sent parentless",
                            local_id=row.id)
                return
            fields = action_fields(payload, parent_sys_id=parent_sys_id)
            field_names = ACTION_FIELDS
        else:
            fields = risk_fields(payload)
            field_names = RISK_FIELDS

        local_hash = canonical_hash(fields)
        mapping = self._find_mapping(entity_type, row.id)

        if mapping is None:
            if self.dry_run:
                # Dry-run makes no remote writes (§8.4): plan only.
                self.log.add(entity_type, EVENT_CREATED,
                            f"would create a new {table} record for {entity_type} #{row.id}",
                            local_id=row.id)
                return
            record = self.client.create_record(table, fields)
            sys_id = record.get("sys_id", "")
            self.session.add(ServiceNowMapping(
                entity_type=entity_type, local_id=row.id,
                sys_id=sys_id, last_synced_hash=local_hash,
            ))
            self.session.flush()
            self.log.add(entity_type, EVENT_CREATED,
                        f"pushed new {table} record {record.get('number', sys_id)} for "
                        f"{entity_type} #{row.id}", local_id=row.id, sys_id=sys_id)
            return

        if mapping.last_synced_hash == local_hash:
            self.log.summary["unchanged"] += 1  # counted, not logged (§8.1)
            return

        remote = self.client.get_record(table, mapping.sys_id)
        if remote is None:
            # Record vanished externally — recreate and re-point the mapping.
            if self.dry_run:
                self.log.add(entity_type, EVENT_CREATED,
                            f"remote {mapping.sys_id} vanished — would recreate for "
                            f"{entity_type} #{row.id}", local_id=row.id)
                return
            record = self.client.create_record(table, fields)
            sys_id = record.get("sys_id", "")
            mapping.sys_id = sys_id
            mapping.last_synced_hash = local_hash
            self.session.flush()
            self.log.add(entity_type, EVENT_CREATED,
                        f"remote {mapping.sys_id} vanished — recreated as "
                        f"{record.get('number', sys_id)} for {entity_type} #{row.id}",
                        local_id=row.id, sys_id=sys_id)
            return

        remote_hash = canonical_hash(project(remote, field_names))
        if remote_hash == mapping.last_synced_hash:
            # Remote untouched since baseline — safe to push our values.
            if self.dry_run:
                self.log.add(entity_type, EVENT_UPDATED,
                            f"would push local changes for {entity_type} #{row.id} to "
                            f"{table} {mapping.sys_id}", local_id=row.id, sys_id=mapping.sys_id)
                return
            self.client.update_record(table, mapping.sys_id, fields)
            mapping.last_synced_hash = local_hash
            self.session.flush()
            self.log.add(entity_type, EVENT_UPDATED,
                        f"pushed local changes for {entity_type} #{row.id} to "
                        f"{table} {mapping.sys_id}", local_id=row.id, sys_id=mapping.sys_id)
            return

        # Both sides diverged (§8.3): log, and resolve only on explicit choice.
        self._handle_conflict(entity_type, table, row, mapping, fields, remote,
                              local_hash, remote_hash, on_conflict, side="push")

    def _parent_sys_id(self, risk_id: int) -> str | None:
        mapping = self.session.query(ServiceNowMapping).filter(
            ServiceNowMapping.entity_type == ENTITY_RISK,
            ServiceNowMapping.local_id == risk_id,
        ).one_or_none()
        return mapping.sys_id if mapping else None

    # -- pull pass (§8.2) ----------------------------------------------------

    def _pull_entity(self, entity_type: str, on_conflict: str | None) -> None:
        table = self.tables[entity_type]
        records = self.client.list_records(table)  # read-only; failures abort via raise
        for record in records:
            sys_id = record.get("sys_id", "")
            try:
                self._pull_one(entity_type, table, record, sys_id, on_conflict)
            except ServiceNowError as exc:
                if exc.status is None:
                    raise
                self._record_error(entity_type, None, str(exc), sys_id=sys_id)
            except ValueError as exc:
                # Garbage field (bad score/date) — logged per record, run continues.
                self._record_error(entity_type, None, f"{table} {sys_id}: {exc}", sys_id=sys_id)

    def _pull_one(self, entity_type: str, table: str, record: dict, sys_id: str,
                  on_conflict: str | None) -> None:
        field_names = RISK_FIELDS if entity_type == ENTITY_RISK else ACTION_FIELDS
        remote_hash = canonical_hash(project(record, field_names))
        mapping = self.session.query(ServiceNowMapping).filter(
            ServiceNowMapping.entity_type == entity_type,
            ServiceNowMapping.sys_id == sys_id,
        ).one_or_none()

        if mapping is None:
            self._import_record(entity_type, record, sys_id, remote_hash)
            return

        model = RiskEntry if entity_type == ENTITY_RISK else CorrectiveAction
        row = self.session.get(model, mapping.local_id)
        if row is None:
            # Local record deleted out from under the mapping — same orphan
            # semantics as the push sweep (§8.4): drop the mapping, log it.
            verb = "would be removed" if self.dry_run else "removed"
            self.log.add(entity_type, EVENT_SKIPPED,
                        f"local record #{mapping.local_id} no longer exists — "
                        f"remote change not applied; mapping {verb}",
                        local_id=mapping.local_id, sys_id=sys_id)
            if not self.dry_run:
                self.session.delete(mapping)
                self.session.flush()
            return

        if remote_hash == mapping.last_synced_hash:
            self.log.summary["unchanged"] += 1
            return

        # Remote changed — check whether local also diverged. Actions need the
        # parent's sys_id to be representable in remote shape; if the parent
        # mapping is gone (local risk deleted), we cannot compute an honest
        # local hash — skip with reason rather than invent one (§11).
        payload = _risk_payload(row) if entity_type == ENTITY_RISK else _action_payload(row)
        if entity_type == ENTITY_ACTION:
            parent_sys_id = self._parent_sys_id(row.risk_id)
            if parent_sys_id is None:
                self.log.add(entity_type, EVENT_SKIPPED,
                            f"remote change on {table} {sys_id} not applied — action "
                            f"#{row.id}'s parent risk has no mapping (deleted locally?); "
                            "re-sync the risk first", local_id=row.id, sys_id=sys_id)
                return
            fields = action_fields(payload, parent_sys_id=parent_sys_id)
        else:
            fields = risk_fields(payload)
        local_hash = canonical_hash(fields)

        if local_hash == mapping.last_synced_hash:
            # Local untouched — apply remote values.
            if self.dry_run:
                self.log.add(entity_type, EVENT_UPDATED,
                            f"would apply remote changes from {table} {sys_id} to "
                            f"{entity_type} #{row.id}", local_id=row.id, sys_id=sys_id)
                return
            if entity_type == ENTITY_RISK:
                _apply_remote_risk(row, record)
            else:
                _apply_remote_action(row, record)
            mapping.last_synced_hash = remote_hash
            self.session.flush()
            self.log.add(entity_type, EVENT_UPDATED,
                        f"applied remote changes from {table} {sys_id} to "
                        f"{entity_type} #{row.id}", local_id=row.id, sys_id=sys_id)
            return

        self._handle_conflict(entity_type, table, row, mapping, fields, record,
                              local_hash, remote_hash, on_conflict, side="pull")

    def _import_record(self, entity_type: str, record: dict, sys_id: str, remote_hash: str) -> None:
        if entity_type == ENTITY_RISK:
            fields = record_to_risk(record)  # may raise ValueError on garbage scores
            row = RiskEntry(
                title=fields["title"],
                description=fields["description"],
                inherent_likelihood=fields["inherent_likelihood"],
                inherent_impact=fields["inherent_impact"],
                residual_likelihood=fields["residual_likelihood"],  # None stays None
                residual_impact=fields["residual_impact"],
                owner=fields["owner"],                              # never fabricated
                status=fields["status"],
                control_id=fields["control_id"],
                treatment=fields["treatment"],                      # "" -> None = undecided
                treatment_rationale=fields["treatment_rationale"],
                # assessment_id stays NULL: not synced (§6.1). created_at defaults
                # to import time — when the record entered the register (§11.8).
            )
            if self.dry_run:
                self.log.add(entity_type, EVENT_IMPORTED,
                            f"would import {record.get('number', sys_id)} as a new local risk",
                            sys_id=sys_id)
                return
            self.session.add(row)
            self.session.flush()
            self.session.add(ServiceNowMapping(
                entity_type=entity_type, local_id=row.id,
                sys_id=sys_id, last_synced_hash=remote_hash,
            ))
            self.session.flush()
            self.log.add(entity_type, EVENT_IMPORTED,
                        f"imported {record.get('number', sys_id)} from ServiceNow as "
                        f"local risk #{row.id} (source sys_id {sys_id})",
                        local_id=row.id, sys_id=sys_id)
            return

        # Action import: parent must already be mapped (§6.2 orphan rule).
        parent_sys_id = record.get("parent_risk") or ""
        parent_mapping = self.session.query(ServiceNowMapping).filter(
            ServiceNowMapping.entity_type == ENTITY_RISK,
            ServiceNowMapping.sys_id == parent_sys_id,
        ).one_or_none() if parent_sys_id else None
        if parent_mapping is None:
            self.log.add(entity_type, EVENT_SKIPPED,
                        f"orphan action {record.get('number', sys_id)}: parent_risk "
                        f"{parent_sys_id or '(empty)'} has no local mapping — skipped, "
                        "re-evaluated next run",
                        sys_id=sys_id)
            return

        fields = record_to_action(record)  # may raise ValueError on bad due_date
        row = CorrectiveAction(
            risk_id=parent_mapping.local_id,
            title=fields["title"],
            description=fields["description"],
            owner=fields["owner"],
            due_date=date.fromisoformat(fields["due_date"]) if fields["due_date"] else None,
            status=fields["status"],
        )
        if self.dry_run:
            self.log.add(entity_type, EVENT_IMPORTED,
                        f"would import {record.get('number', sys_id)} as a new local action",
                        sys_id=sys_id)
            return
        self.session.add(row)
        self.session.flush()
        self.session.add(ServiceNowMapping(
            entity_type=entity_type, local_id=row.id,
            sys_id=sys_id, last_synced_hash=remote_hash,
        ))
        self.session.flush()
        self.log.add(entity_type, EVENT_IMPORTED,
                    f"imported {record.get('number', sys_id)} from ServiceNow as "
                    f"local action #{row.id} (source sys_id {sys_id})",
                    local_id=row.id, sys_id=sys_id)

    # -- conflicts (§8.3) ----------------------------------------------------

    def _handle_conflict(self, entity_type: str, table: str, row, mapping, fields,
                         remote: dict, local_hash: str, remote_hash: str,
                         on_conflict: str | None, side: str) -> None:
        detail = (
            f"{entity_type} #{row.id} vs {table} {mapping.sys_id}: local and remote "
            f"both changed since last sync (local {local_hash[:8]}, remote "
            f"{remote_hash[:8]}, baseline {mapping.last_synced_hash[:8]})"
        )
        if on_conflict is None:
            self.log.add(entity_type, EVENT_CONFLICT,
                        f"{detail} — nothing applied; resolve with --on-conflict "
                        "keep-local|keep-remote", local_id=row.id, sys_id=mapping.sys_id)
            return

        if self.dry_run:
            # Dry-run never applies resolutions (§8.4): the conflict is reported only.
            self.log.add(entity_type, EVENT_CONFLICT,
                        f"{detail} — dry run: resolution not applied "
                        f"(would resolve via {on_conflict})",
                        local_id=row.id, sys_id=mapping.sys_id)
            return

        if on_conflict == "keep-local":
            self.client.update_record(table, mapping.sys_id, fields)
            mapping.last_synced_hash = local_hash
            self.session.flush()
            self.log.add(entity_type, EVENT_CONFLICT, detail, local_id=row.id, sys_id=mapping.sys_id)
            self.log.add(entity_type, EVENT_RESOLVED_LOCAL,
                        f"operator chose keep-local — pushed local values for "
                        f"{entity_type} #{row.id}", local_id=row.id, sys_id=mapping.sys_id)
            return

        if on_conflict == "keep-remote":
            if entity_type == ENTITY_RISK:
                _apply_remote_risk(row, remote)
            else:
                _apply_remote_action(row, remote)
            mapping.last_synced_hash = remote_hash
            self.session.flush()
            self.log.add(entity_type, EVENT_CONFLICT, detail, local_id=row.id, sys_id=mapping.sys_id)
            self.log.add(entity_type, EVENT_RESOLVED_REMOTE,
                        f"operator chose keep-remote — applied remote values to "
                        f"{entity_type} #{row.id}", local_id=row.id, sys_id=mapping.sys_id)
            return

        raise ServiceNowError(f"unknown on_conflict choice: {on_conflict!r}")

    # -- helpers -------------------------------------------------------------

    def _find_mapping(self, entity_type: str, local_id: int):
        return self.session.query(ServiceNowMapping).filter(
            ServiceNowMapping.entity_type == entity_type,
            ServiceNowMapping.local_id == local_id,
        ).one_or_none()

    def _record_error(self, entity_type: str, local_id, message: str, sys_id=None) -> None:
        self.log.add(entity_type, EVENT_ERROR, message, local_id=local_id, sys_id=sys_id)

    def _persist_events(self, run_id: int) -> None:
        for event in self.log.events:
            self.session.add(ServiceNowSyncEvent(run_id=run_id, **event))


def run_sync(client, session, tables: dict, direction: str = "both",
             on_conflict: str | None = None, dry_run: bool = False) -> dict:
    """Entry point used by the CLI and the web API. See ServiceNowSync.run."""
    return ServiceNowSync(client, session, tables, dry_run=dry_run).run(direction, on_conflict)