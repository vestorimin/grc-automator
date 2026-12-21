"""Maturity model derived from declared control states.

Methodology
-----------
Each declared status maps to a maturity weight (0.0-1.0). Unlike the gap
analyzer's coverage weights — where *planned* earns nothing because coverage
asks "how much is implemented" — maturity asks "how established is the
practice", so a documented plan earns partial credit (0.25).

    implemented      -> 1.0   practice exists and operates
    partial          -> 0.5   partially in place
    planned          -> 0.25  documented intent, not yet operational
    not_implemented  -> 0.0   nothing declared
    not_applicable   -> excluded from the denominator

The weighted average per domain (ISO theme / CSF category / RMiT section /
CIS control) maps onto a 6-level scale (0-5). This is a *heuristic* derived
from self-declared statuses — useful for direction and prioritisation, not a
substitute for an audit or certification assessment.

The unified cross-framework view aligns controls into functional themes via
token overlap (the same honest heuristic the mapper uses): it is NOT an
authoritative equivalence table. Themes with no keyword match fall into
"Other / Cross-cutting".
"""

from ..models.control import Control, FrameworkCatalog
from ..utils.textutil import tokenize

# Maturity weights (see module docstring for why planned != 0 here).
MATURITY_WEIGHTS = {
    "implemented": 1.0,
    "partial": 0.5,
    "planned": 0.25,
    "not_implemented": 0.0,
}

# Score bands: first threshold whose minimum the score reaches wins.
_BANDS = [(0.9, 5), (0.7, 4), (0.5, 3), (0.3, 2), (0.1, 1), (0.0, 0)]

LEVELS = {
    0: {"label": "Absent", "description": "No evidence of the practice"},
    1: {"label": "Ad hoc", "description": "Sporadic, informal efforts"},
    2: {"label": "Developing", "description": "Partially in place or planned"},
    3: {"label": "Defined", "description": "Documented and consistently applied"},
    4: {"label": "Managed", "description": "Measured, monitored and improved"},
    5: {"label": "Optimized", "description": "Embedded and continuously improving"},
}

# Functional themes for the unified view. Keywords are lowercase tokens of at
# least 4 characters (tokenize() drops shorter words). Generic words like
# "security", "management" or "information" are deliberately excluded — they
# appear in almost every control and would swamp the signal.
THEME_KEYWORDS: dict[str, set[str]] = {
    "Governance & Risk": {
        "governance", "govern", "risk", "risks", "policy", "policies",
        "compliance", "regulatory", "legal", "audit", "audits",
        "responsibilities", "roles", "interested", "parties",
    },
    "Asset Management": {"asset", "assets", "inventory", "hardware"},
    "Access Control": {
        "access", "authentication", "authorization", "authorisation",
        "identity", "password", "passwords", "privilege", "privileges",
        "logical", "credential", "credentials", "revocation", "revoke",
    },
    "Data Protection & Privacy": {
        "encrypt", "encryption", "cryptographic", "cryptography",
        "confidentiality", "privacy", "personal", "retention",
        "disposal", "classification", "anonymisation", "anonymization",
    },
    "Incident & Recovery": {
        "incident", "incidents", "breach", "recovery", "restore",
        "resilience", "continuity", "availability", "backup", "backups",
    },
    "Monitoring & Logging": {
        "logging", "logs", "monitor", "monitors", "monitoring",
        "anomaly", "alerts", "detection", "suspicious",
    },
    "Network Security": {
        "network", "networks", "wireless", "firewall", "segmentation",
        "communications", "boundary",
    },
    "Operational Security": {
        "malware", "patch", "patches", "vulnerability", "vulnerabilities",
        "configuration", "hardening", "endpoints", "antivirus",
    },
    "Awareness & Training": {
        "awareness", "training", "education", "personnel", "screening",
        "termination", "phishing", "literacy", "culture",
    },
    "Third-Party Risk": {
        "supplier", "suppliers", "vendor", "vendors", "provider",
        "providers", "outsourcing", "supply", "subcontractors",
    },
    "Secure Development": {"development", "software", "coding", "sdlc"},
}

OTHER_THEME = "Other / Cross-cutting"


def score_for_status(status: str) -> float | None:
    """Maturity weight for a declared status; None if not assessable."""
    return MATURITY_WEIGHTS.get(status)


def level_for_score(score: float) -> int:
    """Map a 0.0-1.0 weighted score onto the 0-5 level scale."""
    for threshold, level in _BANDS:
        if score >= threshold:
            return level
    return 0


def level_info(level: int | None) -> dict:
    """Label + description for a level (None -> not assessed)."""
    if level is None:
        return {"level": None, "label": "Not assessed", "description": "No declared states"}
    info = LEVELS[level]
    return {"level": level, "label": info["label"], "description": info["description"]}


def _aggregate(catalog: FrameworkCatalog, states: dict[str, dict], key_fn) -> dict:
    """Weighted maturity over the controls selected by key_fn(control)."""
    weighted = 0.0
    assessed = 0
    total = 0
    for control in catalog.controls:
        if not key_fn(control):
            continue
        total += 1
        state = states.get(control.id)
        if not state:
            continue
        weight = score_for_status(state["status"])
        if weight is None:  # not_applicable
            continue
        assessed += 1
        weighted += weight
    score = round(weighted / assessed, 3) if assessed else None
    level = level_for_score(score) if score is not None else None
    return {
        "total": total,
        "assessed": assessed,
        "score": score,
        **level_info(level),
    }


def domain_maturity(catalog: FrameworkCatalog, states: dict[str, dict]) -> list[dict]:
    """Maturity per native domain (theme / category / section / control)."""
    domains: dict[str, list[Control]] = {}
    for control in catalog.controls:
        label = control.extra.get("parent_label") or control.parent or "(ungrouped)"
        domains.setdefault(label, []).append(control)

    result = []
    for label, controls in sorted(domains.items()):
        ids = {c.id for c in controls}
        agg = _aggregate(catalog, states, lambda c: c.id in ids)
        result.append({"domain": label, **agg})
    return result


def overall_maturity(catalog: FrameworkCatalog, states: dict[str, dict]) -> dict:
    """Maturity across the whole catalog."""
    return _aggregate(catalog, states, lambda c: True)


def assign_theme(control: Control) -> str:
    """Heuristic functional theme for one control via keyword overlap."""
    tokens = tokenize(f"{control.id} {control.title} {control.statement[:300]}")
    if not tokens:
        return OTHER_THEME
    best_theme, best_score = OTHER_THEME, 0
    for theme, keywords in THEME_KEYWORDS.items():
        hits = len(tokens & keywords)
        if hits > best_score:
            best_theme, best_score = theme, hits
    return best_theme if best_score > 0 else OTHER_THEME


def unified_maturity(pairs: list[tuple[FrameworkCatalog, dict[str, dict]]]) -> dict:
    """Cross-framework maturity aligned onto functional themes.

    *pairs* is a list of (catalog, states) — typically one per assessment.
    Returns per-theme aggregates with a per-framework breakdown, plus the
    overall score across everything assessed. Heuristic alignment; review
    before quoting anywhere authoritative.
    """
    themes: dict[str, dict] = {}
    frameworks_seen: dict[str, str] = {}  # key -> display name

    for catalog, states in pairs:
        frameworks_seen[catalog.framework] = catalog.name
        for control in catalog.controls:
            theme = assign_theme(control)
            bucket = themes.setdefault(theme, {"weighted": 0.0, "assessed": 0})
            state = states.get(control.id)
            if not state:
                continue
            weight = score_for_status(state["status"])
            if weight is None:
                continue
            bucket["assessed"] += 1
            bucket["weighted"] += weight

    result_themes = []
    for theme in sorted(themes):
        bucket = themes[theme]
        score = round(bucket["weighted"] / bucket["assessed"], 3) if bucket["assessed"] else None
        level = level_for_score(score) if score is not None else None
        result_themes.append({"theme": theme, "score": score, **level_info(level),
                             "assessed": bucket["assessed"]})

    overall = _aggregate_from_theme_buckets(themes)
    return {"themes": result_themes, "overall": overall, "note": (
        "Heuristic functional alignment via token overlap — not an authoritative crosswalk."
    )}


def _aggregate_from_theme_buckets(themes: dict[str, dict]) -> dict:
    weighted = sum(b["weighted"] for b in themes.values())
    assessed = sum(b["assessed"] for b in themes.values())
    score = round(weighted / assessed, 3) if assessed else None
    level = level_for_score(score) if score is not None else None
    return {"score": score, "assessed": assessed, **level_info(level)}