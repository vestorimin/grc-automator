"""PDPA breach notification: harm vocabulary, per-channel state, document.

Spec docs/specs/breach-notification.md. Pure functions, no DB access - same
contract style as calendar.py. The renderer lives in the CLI/API; this module
only validates vocabulary, computes guideline-derived deadlines from recorded
acts, and projects stored incidents into a document dict.

Grounding (paraphrased - section IDs factual, no verbatim statutory text):
PDPA 2010 (Act 709) s12B - notify the Commissioner as soon as practicable
(s12B(1)); notify data subjects without unnecessary delay where significant
harm is caused or likely (s12B(2)). The statute has NO numeric deadlines; the
numbers are guideline-derived from JPDP DBN Guideline v1.0: 72 hours (§6.1,
clock runs from awareness per §6.2 examples), 7 days after the initial
Commissioner notification for subjects (§9.1), 30-day phasing for incomplete
information (§7.5). Every deadline computed here is labelled guideline-derived.

Honesty rules (spec §6): all dates are recorded acts - the tool never guesses
when anything happened. Harm assessment NULL means undecided, never defaulted
to "no significant harm". The Commissioner window is computed whenever an
awareness date is recorded, regardless of the harm assessment (s12B(1) has no
significant-harm gate). Day granularity is exact for hour-based windows: 72h
from any moment on day D lands on day D+3, so aware_date + 3 days is the
deadline date under either reading of time-of-day.
"""

import re
from datetime import date, datetime, timedelta, timezone

HARM_ASSESSMENTS = ("significant_harm", "no_significant_harm")

# Guideline-derived windows (JPDP DBN v1.0) - NOT statutory text (§6 note 1).
COMMISSIONER_WINDOW_DAYS = 3   # 72 hours from awareness (§6.1, §6.2 examples)
SUBJECT_WINDOW_DAYS = 7        # 7 days after initial Commissioner notification (§9.1)
SIGNIFICANT_SCALE_THRESHOLD = 1000  # "significant scale" = more than 1,000 subjects (§5.3)

# Strict YYYY-MM-DD shape, same convention as calendar._ANCHOR_RE.
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_harm_assessment(value: str | None) -> str | None:
    """Normalise (strip/lower) and validate a harm assessment; None = undecided.

    Mirrors risk_register.validate_treatment, with one documented addition:
    blank/whitespace normalises to None (form-friendly - an empty select or an
    empty API field means "not decided", landing as literal NULL). Pinned in tests.
    """
    if value is None:
        return None
    normalised = value.strip().lower()
    if not normalised:
        return None  # blank = undecided, never coerced to an assessment value
    if normalised not in HARM_ASSESSMENTS:
        raise ValueError(
            f"Harm assessment must be one of {', '.join(HARM_ASSESSMENTS)} or null, got '{value}'"
        )
    return normalised


def parse_date(value: str | None, field: str) -> date | None:
    """Parse an optional recorded date; strict ISO YYYY-MM-DD. None/blank = not recorded.

    All incident dates are optional by design (spec §2): an incident under
    investigation may legitimately have no awareness date yet, and the engine
    then reports why no deadline can be computed rather than inventing one.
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


def _coerce_date(value) -> date | None:
    """Accept a date instance or an ISO string (engine input dicts carry both)."""
    if value is None:
        return None
    if isinstance(value, date):
        return value
    return parse_date(str(value), "date")


def _window_state(due: date, today: date) -> dict:
    """Pending/overdue state for a computed deadline; derived against today (§6 note 7)."""
    delta = (today - due).days
    if delta > 0:
        return {"state": "overdue", "due_date": due.isoformat(),
                "days_left": None, "days_overdue": delta}
    return {"state": "pending", "due_date": due.isoformat(),
            "days_left": -delta, "days_overdue": None}


def commissioner_channel(aware: date | None, notified: date | None, today: date) -> dict:
    """Commissioner duty state (s12B(1)): recorded act wins; else 72h window from awareness.

    Computed whenever an awareness date is recorded, REGARDLESS of the harm
    assessment - the s12B(1) statutory text contains no significant-harm gate
    (§6 note 3). Without awareness there is nothing to anchor the window to,
    so the state is `unanchored` and the document says why.
    """
    if notified is not None:
        return {"state": "notified", "due_date": None, "days_left": None, "days_overdue": None}
    if aware is None:
        return {"state": "unanchored", "due_date": None, "days_left": None, "days_overdue": None}
    return _window_state(aware + timedelta(days=COMMISSIONER_WINDOW_DAYS), today)


def subjects_channel(harm: str | None, notified_commissioner: date | None,
                     notified_subjects: date | None, today: date) -> dict:
    """Data-subject duty state (s12B(2)): recorded act wins; else gated by harm assessment.

    The §9.1 7-day window opens only after the initial Commissioner
    notification, so `awaiting_commissioner` is a distinct state - not pending,
    not overdue. NULL harm means the decision has not been made (`undecided`),
    never "not required" (§6 note 2).
    """
    if notified_subjects is not None:
        return {"state": "notified", "due_date": None, "days_left": None, "days_overdue": None}
    if harm is None:
        return {"state": "undecided", "due_date": None, "days_left": None, "days_overdue": None}
    if harm == "no_significant_harm":
        return {"state": "not_required", "due_date": None, "days_left": None, "days_overdue": None}
    # significant_harm: window anchored on the initial Commissioner notification (§9.1)
    if notified_commissioner is None:
        return {"state": "awaiting_commissioner", "due_date": None, "days_left": None, "days_overdue": None}
    return _window_state(notified_commissioner + timedelta(days=SUBJECT_WINDOW_DAYS), today)


def _urgency_key(row: dict) -> tuple:
    """Sort key: overdue first (most overdue first), then pending (soonest first), rest last."""
    channels = (row["commissioner"], row["subjects"])
    overdue_days = [c["days_overdue"] for c in channels if c["state"] == "overdue"]
    if overdue_days:
        return (0, -max(overdue_days), row["id"] if row["id"] is not None else 0)
    pending_days = [c["days_left"] for c in channels if c["state"] == "pending"]
    if pending_days:
        return (1, min(pending_days), row["id"] if row["id"] is not None else 0)
    return (2, 0, row["id"] if row["id"] is not None else 0)


def incident_document(incidents: list[dict], today: date | None = None) -> dict:
    """Build the breach-notification document from incident payloads.

    `incidents` are row dicts with at least id/title plus the optional recorded
    acts (occurred_on/became_aware_on/notified_commissioner_on/
    notified_subjects_on as ISO strings or dates), harm_assessment and
    data_subjects_affected. Per-channel states, due dates and day counts are
    read-time derivations (§3.3-3.4); rows sorted by urgency then id.
    """
    today = today or datetime.now(timezone.utc).date()
    rows = []

    for row in incidents:
        harm = validate_harm_assessment(row.get("harm_assessment"))
        occurred = _coerce_date(row.get("occurred_on"))
        aware = _coerce_date(row.get("became_aware_on"))
        notified_c = _coerce_date(row.get("notified_commissioner_on"))
        notified_s = _coerce_date(row.get("notified_subjects_on"))
        count = row.get("data_subjects_affected")
        significant_scale = count is not None and count > SIGNIFICANT_SCALE_THRESHOLD

        commissioner = commissioner_channel(aware, notified_c, today)
        subjects = subjects_channel(harm, notified_c, notified_s, today)

        rows.append({
            "id": row.get("id"),
            "title": row.get("title"),
            "description": row.get("description"),
            "occurred_on": occurred.isoformat() if occurred else None,
            "became_aware_on": aware.isoformat() if aware else None,
            "harm_assessment": harm,
            "data_subjects_affected": count,
            "significant_scale": significant_scale,
            "significant_scale_note": (
                f"Recorded affected-subject count exceeds {SIGNIFICANT_SCALE_THRESHOLD:,} - "
                "guideline §5.2/§5.3 significant-scale criterion (guideline-derived)."
                if significant_scale else None
            ),
            "notified_commissioner_on": notified_c.isoformat() if notified_c else None,
            "notified_subjects_on": notified_s.isoformat() if notified_s else None,
            "owner": row.get("owner"),
            "notes": row.get("notes"),
            "commissioner": commissioner,
            "subjects": subjects,
        })

    rows.sort(key=_urgency_key)

    summary = {
        "total": len(rows),
        "overdue_notifications": sum(
            1 for r in rows
            if r["commissioner"]["state"] == "overdue" or r["subjects"]["state"] == "overdue"
        ),
        "pending_notifications": sum(
            1 for r in rows
            if r["commissioner"]["state"] == "pending" or r["subjects"]["state"] == "pending"
        ),
        "harm_undecided": sum(1 for r in rows if r["harm_assessment"] is None),
    }

    notes = [
        "Statutory standard (PDPA 2010 s12B, paraphrased): notify the Commissioner as soon "
        "as practicable (s12B(1)); notify affected data subjects without unnecessary delay "
        "where significant harm is caused or likely (s12B(2)). The statute contains no "
        "numeric deadlines - the 72-hour and 7-day figures are guideline-derived (JPDP DBN "
        "Guideline v1.0 §6.1, §9.1) and are labelled as such everywhere they appear.",
        "An undecided harm assessment (null) means the decision has not been made - it is "
        "never treated as 'no significant harm'. The data-subject channel shows 'assessment "
        "not made' until a human records an assessment.",
        "The Commissioner window is computed whenever an awareness date is recorded, "
        "regardless of the harm assessment: the s12B(1) text contains no significant-harm "
        "gate. The guideline's framing (§5.1 - notification required where significant harm "
        "is caused or likely) is context, not a computed rule.",
        "All dates are recorded acts (occurrence, awareness, notifications); the tool never "
        "guesses when anything happened. Affected-subject counts appear only when recorded; "
        "the significant-scale marker (>1,000 subjects, guideline §5.2-§5.3) fires only from "
        "a recorded count.",
        "Penalties (paraphrased): contravention of s12B(1) is an offence under s12B(3) - fine "
        "not exceeding RM250,000 and/or imprisonment not exceeding 2 years. This is distinct "
        "from the penalties for contravening the personal-data-protection principles (s5(2)): "
        "fine not exceeding RM1,000,000 and/or imprisonment not exceeding 3 years.",
        "Overdue and pending states are computed at read time against today's UTC date from "
        "recorded anchors; they are derived working state, not statutory determinations.",
    ]
    if not rows:
        notes.append(
            "No incidents recorded - an empty list is not a statement that no breaches have "
            "occurred."
        )

    return {
        "generated_at": (
            datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        ),
        "summary": summary,
        "rows": rows,
        "notes": notes,
    }