"""Local model <-> ServiceNow record field mapping (docs/specs/servicenow-sync.md §6).

Pure functions — no I/O, no DB. They operate on plain dicts in the API payload
shape (`_risk_payload` keys for risks; title/description/owner/due_date/status/
risk_id for actions), so they are testable without a database.

Honesty rules encoded here (spec §6, §11):
- None <-> "" on the wire. Empty treatment on pull -> None = undecided, which
  renders literally as "undecided" everywhere — no sync path coerces undecided
  into a decision.
- owner / due_date / residual scores: null stays null in both directions —
  never fabricated, never zero-filled into a score.
- status passes through literally; mapping never invents or flips a value.
- Garbage where an integer is required raises ValueError — sync logs it as a
  per-record error instead of silently coercing (spec §8.4).
"""

import hashlib
import json
from datetime import date, datetime

# Canonical synced field names per entity (the hash input contract, spec §7).
RISK_FIELDS = (
    "short_description", "description", "owner", "status",
    "inherent_likelihood", "inherent_impact",
    "residual_likelihood", "residual_impact",
    "treatment", "treatment_rationale", "control_id",
)

ACTION_FIELDS = (
    "short_description", "description", "assigned_to", "due_date", "status", "parent_risk",
)


def _text(value) -> str:
    """None -> '' ; everything else -> str. Never invents content."""
    return "" if value is None else str(value)


def _nullable(value):
    """'' or None -> None; otherwise str. Empty means 'not recorded', never a value."""
    if value is None:
        return None
    text = str(value)
    return text if text != "" else None


def _to_int(value, field: str) -> int | None:
    """Wire value -> int or None (empty). Garbage raises — sync logs it as an error."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field}: expected an integer score, got {value!r}") from None


def _iso_date(value) -> str:
    """date/datetime/str -> ISO 'YYYY-MM-DD'; None/'' -> '' (never invents a date)."""
    if value is None or value == "":
        return ""
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    return str(value)


def project(record: dict, names: tuple[str, ...]) -> dict:
    """Project a ServiceNow record onto the synced field names (hash input).

    Real instances may return numbers as strings and omit fields; projection +
    canonical_hash normalise both sides to the same comparable form.
    """
    return {name: record.get(name) for name in names}


def risk_fields(risk: dict) -> dict:
    """Local risk dict -> canonical ServiceNow field dict (push payload + hash input)."""
    return {
        "short_description": _text(risk.get("title")),
        "description": _text(risk.get("description")),
        "owner": _text(risk.get("owner")),          # null stays null — no owner fabricated
        "status": _text(risk.get("status")),        # literal pass-through
        "inherent_likelihood": risk.get("inherent_likelihood"),
        "inherent_impact": risk.get("inherent_impact"),
        "residual_likelihood": risk.get("residual_likelihood"),  # None stays None — never zero-filled
        "residual_impact": risk.get("residual_impact"),
        "treatment": _text(risk.get("treatment")),  # None -> "" = undecided on the wire
        "treatment_rationale": _text(risk.get("treatment_rationale")),
        "control_id": _text(risk.get("control_id")),
    }


def record_to_risk(record: dict) -> dict:
    """ServiceNow record -> local field dict (pull; '' -> None everywhere)."""
    return {
        "title": _text(record.get("short_description")),
        "description": _nullable(record.get("description")),
        "owner": _nullable(record.get("owner")),
        "status": _text(record.get("status")),
        "inherent_likelihood": _to_int(record.get("inherent_likelihood"), "inherent_likelihood"),
        "inherent_impact": _to_int(record.get("inherent_impact"), "inherent_impact"),
        "residual_likelihood": _to_int(record.get("residual_likelihood"), "residual_likelihood"),
        "residual_impact": _to_int(record.get("residual_impact"), "residual_impact"),
        "treatment": _nullable(record.get("treatment")),  # "" -> None = undecided, literal
        "treatment_rationale": _nullable(record.get("treatment_rationale")),
        "control_id": _nullable(record.get("control_id")),
    }


def action_fields(action: dict, parent_sys_id: str | None = None) -> dict:
    """Local action dict -> canonical ServiceNow field dict.

    `parent_sys_id` is the mapped sys_id of the local parent risk (push order:
    risks first, so parents are mapped before children). None -> "" — an action
    whose parent has no mapping is skipped by sync, never sent parentless.
    """
    return {
        "short_description": _text(action.get("title")),
        "description": _text(action.get("description")),
        "assigned_to": _text(action.get("owner")),      # null stays null — no owner fabricated
        "due_date": _iso_date(action.get("due_date")),  # None -> "" — no due date invented
        "status": _text(action.get("status")),          # literal pass-through
        "parent_risk": _text(parent_sys_id),
    }


def record_to_action(record: dict) -> dict:
    """ServiceNow record -> local field dict (pull). `parent_risk` stays the sys_id string;
    sync resolves it to a local risk id and skips orphans (spec §6.2)."""
    return {
        "title": _text(record.get("short_description")),
        "description": _nullable(record.get("description")),
        "owner": _nullable(record.get("assigned_to")),
        "due_date": _nullable(record.get("due_date")),  # ISO string or None; sync converts to date
        "status": _text(record.get("status")),
        "parent_risk": _nullable(record.get("parent_risk")),
    }


def canonical_hash(fields: dict) -> str:
    """SHA-256 of canonical JSON (sorted keys, nulls normalised, values as strings).

    Stringifying every value makes an int 4 and a wire string "4" hash equal —
    required because real ServiceNow returns numbers as strings while our push
    sends ints. The baseline stored at sync time is comparable on both sides.
    """
    normalized = {key: ("" if value is None else str(value)) for key, value in fields.items()}
    return hashlib.sha256(json.dumps(normalized, sort_keys=True).encode("utf-8")).hexdigest()