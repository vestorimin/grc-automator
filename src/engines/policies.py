"""Policy hub: status vocabulary, review-state derivation, document.

Spec docs/specs/policy-hub.md. Pure functions, no DB access - same contract
style as calendar.py/incidents.py. The renderer lives in the CLI/API; this
module only validates vocabulary, parses recorded dates, derives review state
at read time, and projects stored policies into a document dict.

Factual anchor (no proprietary text quoted): ISO/IEC 27001:2022 Annex A
control A.5.1 - policies for information security are defined, maintained,
reviewed, and approved by management. The hub records what exists; it never
claims that recording a policy satisfies a control.

Honesty rules (spec §6): policies are human-recorded documents - the tool
never drafts or infers them (no shipped catalog, no template text). Status is
four-state: draft | approved | retired | NULL = unrecorded (literal NULL,
never defaulted to draft). Review state is derived at read time with a SINGLE
step forward from last_reviewed_on (calendar.advance_once): a missed review
stays honestly overdue until a human records a new one - stepping forward
would hide it (§3.3, the deliberate contrast with the compliance calendar,
where anchors are arbitrary and nothing is ever overdue).
"""

import re
from datetime import date, datetime, timezone

from src.engines.calendar import advance_once, validate_cadence

STATUSES = ("draft", "approved", "retired")

# Strict YYYY-MM-DD shape, same convention as calendar._ANCHOR_RE / incidents.
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_status(value: str | None) -> str | None:
    """Normalise (strip/lower) and validate a policy status; None = unrecorded.

    Mirrors incidents.validate_harm_assessment: blank/whitespace normalises to
    None (form-friendly - an empty select or an empty API field means "not
    recorded", landing as literal NULL). There is deliberately NO default:
    coercing unrecorded to `draft` would fabricate a lifecycle state nobody
    recorded. Pinned in tests.
    """
    if value is None:
        return None
    normalised = value.strip().lower()
    if not normalised:
        return None  # blank = unrecorded, never coerced to a status value
    if normalised not in STATUSES:
        raise ValueError(
            f"Status must be one of {', '.join(STATUSES)} or null, got '{value}'"
        )
    return normalised


def parse_optional_date(value: str | None, field: str) -> date | None:
    """Parse an optional recorded date; strict ISO YYYY-MM-DD. None/blank = not recorded.

    Approval and review dates are recorded acts (§2): a draft legitimately has
    no approval date yet, and the register surfaces that rather than estimating
    one. Blank is documented as "not recorded" - distinct from invalid input,
    which raises so bad values are never silently stored.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None  # blank = not recorded (documented; distinct from invalid input)
    if not _DATE_RE.match(text):
        raise ValueError(f"{field} must be ISO format YYYY-MM-DD, got '{value}'")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field} is not a real calendar date: '{value}'") from None


def validate_cadence_optional(value: str | None) -> str | None:
    """Normalise (strip/lower) and validate a review cadence; None = not recorded.

    Delegates to the calendar vocabulary - one source of truth for
    monthly|quarterly|semiannual|annual|biennial (§2), imported rather than
    duplicated. Blank normalises to None: no cadence recorded, which blocks
    review-state derivation (§3.3).
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None  # blank = not recorded (distinct from invalid input)
    return validate_cadence(text)


def _coerce_date(value, field: str) -> date | None:
    """Accept a date instance or an ISO string (engine input dicts carry both)."""
    if value is None:
        return None
    if isinstance(value, date):
        return value
    return parse_optional_date(str(value), field)


def review_state(status: str | None, last_reviewed_on: date | None,
                 cadence: str | None, today: date) -> dict:
    """Derive next-review-due / overdue at read time; the honest-overdue gate (§3.3).

    Computed only when status == approved AND last_reviewed_on AND cadence are
    all recorded - a draft has no approval to review against, and an unrecorded
    status means the tool cannot know whether review applies. The due date is a
    SINGLE step forward from the recorded review (advance_once), so a missed
    review stays overdue until a human records a new one; due == today is not
    overdue (strict <).
    """
    if status != "approved" or last_reviewed_on is None or cadence is None:
        return {"next_review_due": None, "review_overdue": False, "days_overdue": None}
    due = advance_once(last_reviewed_on, cadence)
    if due < today:
        return {
            "next_review_due": due.isoformat(),
            "review_overdue": True,
            "days_overdue": (today - due).days,
        }
    return {"next_review_due": due.isoformat(), "review_overdue": False, "days_overdue": None}


def _sort_key(row: dict) -> tuple:
    """Deterministic order (§3.4): overdue first (most days overdue), then upcoming
    by next_review_due, then non-derivable rows alphabetically by title; id tie-break."""
    row_id = row["id"] if row["id"] is not None else 0
    if row["review_overdue"]:
        return (0, -row["days_overdue"], row_id)
    if row["next_review_due"] is not None:
        return (1, row["next_review_due"], row_id)
    return (2, str(row.get("title") or "").lower(), row_id)


def policy_document(policies: list[dict], today: date | None = None) -> dict:
    """Build the policy-hub document from policy payloads.

    `policies` are row dicts with at least id/title plus the optional recorded
    fields (status/owner/control_ref/approved_on/last_reviewed_on/review_cadence
    as ISO strings or dates). next_review_due/review_overdue/days_overdue are
    read-time derivations (§3.3-3.4); rows sorted per _sort_key. Invalid status,
    cadence, or date values raise ValueError - bad input is never silently
    projected (same stance as calendar_document).
    """
    today = today or datetime.now(timezone.utc).date()
    by_status: dict[str, int] = {option: 0 for option in STATUSES}
    by_status["unrecorded"] = 0
    rows = []

    for row in policies:
        status = validate_status(row.get("status"))
        approved_on = _coerce_date(row.get("approved_on"), "Approved date")
        last_reviewed_on = _coerce_date(row.get("last_reviewed_on"), "Last-reviewed date")
        cadence = validate_cadence_optional(row.get("review_cadence"))

        if status is None:
            by_status["unrecorded"] += 1
        else:
            by_status[status] += 1

        derived = review_state(status, last_reviewed_on, cadence, today)
        rows.append({
            "id": row.get("id"),
            "title": row.get("title"),
            "description": row.get("description"),
            "status": status,
            "owner": row.get("owner"),
            "control_ref": row.get("control_ref"),
            "approved_on": approved_on.isoformat() if approved_on else None,
            "last_reviewed_on": last_reviewed_on.isoformat() if last_reviewed_on else None,
            "review_cadence": cadence,
            "notes": row.get("notes"),
            "next_review_due": derived["next_review_due"],
            "review_overdue": derived["review_overdue"],
            "days_overdue": derived["days_overdue"],
        })

    rows.sort(key=_sort_key)

    return {
        "generated_at": (
            datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        ),
        "summary": {
            "total": len(rows),
            "by_status": by_status,  # zero-filled incl. unrecorded (§3.4) - stated, not hidden
            "review_overdue": sum(1 for r in rows if r["review_overdue"]),
        },
        "rows": rows,
        "disclaimer": (
            "Generated working draft: this document was produced automatically from the "
            "stored policy records. It requires review and approval by the ISMS owner "
            "before use as an audit artifact. Policies are recorded human acts; review-due "
            "dates are computed from recorded review history and cadence, never inferred. "
            "Recording a policy here does not assert control compliance - assessment "
            "control states remain the authoritative record."
        ),
    }