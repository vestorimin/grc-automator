"""Corrective-action tracking: status vocabulary, overdue computation, document.

ISO/IEC 27001 grounding (paraphrased - see docs/specs/corrective-actions.md §1):
clause 10 covers improvement; in the 2022 edition clause 10.2 is nonconformity
and corrective action (the 2013 edition numbered it 10.1). This repo's catalog
is the 2022 edition, so all citations use 10.2. Paraphrased, 10.2 requires the
organisation to react when a nonconformity occurs, take action to address its
causes, and retain documented information about the actions taken.

Pure functions, no DB access - same contract style as risk_register.py. The
renderer lives in action_report.py; this module only validates vocabulary,
computes the overdue flag from recorded fields, and projects stored actions
into a document dict.

Honesty rules (spec §3): owners, due dates and completion are recorded human
acts - the tool tracks them, never infers them. Overdue is computed at read
time from two recorded fields (due_date, status) and never stored; completed
and cancelled actions are never flagged overdue however old their due date.
"""

import re
from datetime import date, datetime, timezone

ACTION_STATUSES = ("open", "in_progress", "completed", "cancelled")
ACTIVE_STATUSES = ("open", "in_progress")  # the only statuses that can be overdue

ACTION_NOTE = (
    "Corrective actions are human-recorded remediation work attached to register "
    "risks. Owners, due dates and completion are recorded acts - the tool tracks "
    "them, never infers them. Overdue flags are computed from recorded due dates "
    "and statuses."
)

DISCLAIMER = (
    "Generated working draft: this document was produced automatically from the "
    "stored corrective-action records. It requires review and approval by the "
    "ISMS owner before use as an audit artifact. Owners, due dates and completion "
    "are recorded human acts; overdue flags are computed from recorded data."
)

# Strict YYYY-MM-DD shape: date.fromisoformat alone accepts other shapes on
# Python 3.11+ (e.g. 20261223), which would make stored dates ambiguous.
_DUE_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_action_status(value: str | None) -> str:
    """Normalise (strip/lower) and validate an action status; mirrors validate_treatment."""
    if value is None:
        raise ValueError(f"Status must be one of {', '.join(ACTION_STATUSES)}, got null")
    normalised = value.strip().lower()
    if normalised not in ACTION_STATUSES:
        raise ValueError(
            f"Status must be one of {', '.join(ACTION_STATUSES)}, got '{value}'"
        )
    return normalised


def parse_due_date(value: str | None) -> date | None:
    """Parse a recorded due date; None (or blank) means no due date set.

    Strict ISO YYYY-MM-DD only - anything else raises ValueError with a clear
    message, so an unparseable date is never silently stored as NULL.
    """
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if not _DUE_DATE_RE.match(text):
        raise ValueError(f"Due date must be ISO format YYYY-MM-DD, got '{value}'")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"Due date is not a real calendar date: '{value}'") from None


def is_overdue(due_date: date | None, status: str, today: date) -> bool:
    """Computed overdue flag (spec §3.3): past due date AND active status.

    Completed/cancelled actions are never overdue - the work is no longer
    pending, however old the recorded due date.
    """
    return due_date is not None and status in ACTIVE_STATUSES and due_date < today


def summarize(actions: list[dict]) -> dict:
    """Aggregate action payloads (API `_action_payload` shape) into summary counts.

    Overdue is recomputed here from recorded due dates and statuses (today = UTC
    date at summarize time), so the count never depends on a stale precomputed
    flag. Actions without a due date are surfaced separately - never hidden,
    same spirit as the register's undecided-treatment count.
    """
    today = datetime.now(timezone.utc).date()
    by_status: dict[str, int] = {option: 0 for option in ACTION_STATUSES}
    overdue = 0
    without_due_date = 0

    for action in actions:
        status = action.get("status") or "open"
        by_status[status] = by_status.get(status, 0) + 1

        due_raw = action.get("due_date")
        due = date.fromisoformat(due_raw) if due_raw else None
        if is_overdue(due, status, today):
            overdue += 1
        if due is None:
            without_due_date += 1

    return {
        "total": len(actions),
        "by_status": by_status,
        "overdue": overdue,
        "without_due_date": without_due_date,
    }


def action_document(actions: list[dict], scope_assessment_id: int | None = None) -> dict:
    """Build the export document from action payloads (mirrors register_document).

    `actions` are `_action_payload`-shaped dicts (already projected per spec
    §5.1, including the computed overdue flag); assessment filtering happens in
    the caller (API/CLI) before this call - `scope_assessment_id` only records
    provenance so a filtered document never looks like the whole set.
    """
    return {
        "generated_at": (
            datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        ),
        "scope": {"assessment_id": scope_assessment_id} if scope_assessment_id is not None else None,
        "summary": summarize(actions),
        "rows": list(actions),
        "disclaimer": DISCLAIMER,
    }