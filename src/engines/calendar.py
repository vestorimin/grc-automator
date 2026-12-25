"""Compliance calendar: cadence vocabulary, next-due computation, document.

Spec docs/specs/compliance-calendar.md. Pure functions, no DB access - same
contract style as corrective_actions.py. The renderer lives in the CLI/API;
this module only validates vocabulary, computes next-due dates from recorded
fields, and projects stored obligations into a document dict.

Honesty rules (spec §6): obligations are human-recorded recurring duties -
the tool tracks them, never infers them. There is no shipped obligation
catalog and no statutory-deadline data; framework clause ids may appear in
descriptions as factual references, but the tool never attaches a date to
them. Next-due dates are computed at read time from (anchor_date, cadence)
and never stored. Because computation always steps forward from the anchor,
an obligation is never overdue - only upcoming; the document says so
explicitly rather than showing a misleading zero.
"""

import re
from datetime import date, datetime, timezone

CADENCES = ("monthly", "quarterly", "semiannual", "annual", "biennial")
MONTH_STEPS = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12, "biennial": 24}

# Strict YYYY-MM-DD shape, same convention as corrective_actions.parse_due_date.
_ANCHOR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_cadence(value: str | None) -> str:
    """Normalise (strip/lower) and validate a cadence; mirrors validate_action_status."""
    if value is None:
        raise ValueError(f"Cadence must be one of {', '.join(CADENCES)}, got null")
    normalised = value.strip().lower()
    if normalised not in CADENCES:
        raise ValueError(
            f"Cadence must be one of {', '.join(CADENCES)}, got '{value}'"
        )
    return normalised


def parse_anchor_date(value: str | None) -> date:
    """Parse a recorded anchor date; strict ISO YYYY-MM-DD, required (never NULL).

    Raises ValueError with a clear message so an unparseable or missing anchor
    is never silently stored - the column is NOT NULL by design (§2).
    """
    if value is None or not value.strip():
        raise ValueError("Anchor date is required (ISO format YYYY-MM-DD)")
    text = value.strip()
    if not _ANCHOR_RE.match(text):
        raise ValueError(f"Anchor date must be ISO format YYYY-MM-DD, got '{value}'")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"Anchor date is not a real calendar date: '{value}'") from None


def _add_months(anchor: date, months: int) -> date:
    """Add whole months to a date, clamping day-of-month (31 Jan + 1 -> Feb clamp).

    Stdlib only - no dateutil. Leap-year safe: 29 Feb + 12 months -> 28/29 Feb
    of the next year depending on that year's leap status.
    """
    total = anchor.month - 1 + months
    year = anchor.year + total // 12
    month = total % 12 + 1
    day = min(anchor.day, _days_in_month(year, month))
    return date(year, month, day)


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        return 31
    return (date(year, month + 1, 1) - date(year, month, 1)).days


def advance_once(anchor: date, cadence: str) -> date:
    """One whole-cadence step forward from the anchor (no today comparison).

    Additive public helper (v0.22.0, spec docs/specs/policy-hub.md §3.3): the
    policy engine derives next-review-due with a *single* step so a missed
    review stays honestly overdue. `next_due` below loops over this - same
    month-clamp arithmetic in one place, no duplication.
    """
    return _add_months(anchor, MONTH_STEPS[validate_cadence(cadence)])


def next_due(anchor: date, cadence: str, today: date) -> date:
    """Next due date >= today, stepping the anchor forward by whole cadence months.

    A future anchor is its own next due date (nothing is skipped - an obligation
    recorded for next month is upcoming, not overdue). The result is always
    >= today, so obligations are never overdue (§3.3). Unknown cadences raise
    ValueError even when the anchor needs no stepping.
    """
    validate_cadence(cadence)  # upfront: bad vocabulary fails even with zero steps
    candidate = anchor
    while candidate < today:
        candidate = advance_once(candidate, cadence)
    return candidate


def calendar_document(obligations: list[dict], today: date | None = None) -> dict:
    """Build the calendar document from obligation payloads.

    `obligations` are row dicts with at least id/title/cadence/anchor_date
    (ISO string or date). next_due/days_until_due/in_window are read-time
    derivations (§3.4); rows sorted by next_due then id for determinism.
    """
    today = today or datetime.now(timezone.utc).date()
    by_cadence: dict[str, int] = {option: 0 for option in CADENCES}
    rows = []

    for row in obligations:
        cadence = validate_cadence(row.get("cadence"))
        anchor_raw = row.get("anchor_date")
        anchor = anchor_raw if isinstance(anchor_raw, date) else date.fromisoformat(str(anchor_raw))
        due = next_due(anchor, cadence, today)
        days = (due - today).days
        by_cadence[cadence] += 1
        rows.append({
            "id": row.get("id"),
            "title": row.get("title"),
            "description": row.get("description"),
            "framework": row.get("framework"),
            "cadence": cadence,
            "anchor_date": anchor.isoformat(),
            "owner": row.get("owner"),
            "notes": row.get("notes"),
            "next_due": due.isoformat(),
            "days_until_due": days,
            "in_window": days <= 30,
        })

    rows.sort(key=lambda r: (r["next_due"], r["id"] if r["id"] is not None else 0))
    next_30 = sum(1 for r in rows if r["days_until_due"] <= 30)
    next_90 = sum(1 for r in rows if r["days_until_due"] <= 90)

    return {
        "generated_at": (
            datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        ),
        "summary": {
            "total": len(rows),
            "by_cadence": by_cadence,
            "overdue": 0,  # structurally impossible (§3.3) - stated, not hidden
            "overdue_note": (
                "Obligations recompute forward from their anchor; an obligation is "
                "never overdue, only upcoming."
            ),
            "next_30_days": next_30,
            "next_90_days": next_90,
        },
        "rows": rows,
        "disclaimer": (
            "Generated working draft: this document was produced automatically from the "
            "stored obligation records. It requires review and approval by the ISMS owner "
            "before use as an audit artifact. Obligations are recorded human acts; next-due "
            "dates are computed from recorded anchors and cadences, never inferred."
        ),
    }