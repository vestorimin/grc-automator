"""Cross-framework mapping suggestions via token overlap.

This is a *heuristic suggestion* engine, not an authoritative mapping table:
it scores how much vocabulary two controls share (Jaccard similarity over
tokenised title + statement) and surfaces the closest candidates in other
frameworks for human review. That is the honest way to support "assess once,
report many" without fabricating equivalence claims.
"""

from ..models.control import Control, FrameworkCatalog
from ..utils.textutil import tokenize


def _control_tokens(control: Control) -> set[str]:
    # Statement truncated so long clauses don't drown out the title signal.
    return tokenize(f"{control.id} {control.title} {control.statement[:300]}")


def suggest_mappings(
    control: Control,
    catalogs: dict[str, FrameworkCatalog],
    top_k: int = 5,
) -> list[dict]:
    """Return the closest controls in *other* frameworks for one control."""
    source_tokens = _control_tokens(control)
    if not source_tokens:
        return []

    scored: list[tuple[float, str, str, Control]] = []
    for key, catalog in catalogs.items():
        if key == control.framework:
            continue
        for candidate in catalog.controls:
            other_tokens = _control_tokens(candidate)
            if not other_tokens:
                continue
            union = source_tokens | other_tokens
            score = len(source_tokens & other_tokens) / len(union)
            if score > 0:
                scored.append((score, key, candidate.id, candidate))

    # Deterministic ordering: score desc, then framework, then ID.
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    return [
        {
            "framework": key,
            "id": candidate.id,
            "title": candidate.title,
            "score": round(score, 3),
        }
        for score, key, _cid, candidate in scored[:top_k]
    ]


def find_control(catalogs: dict[str, FrameworkCatalog], control_id: str) -> tuple[str, Control] | None:
    """Locate a control by ID across all catalogs. Returns (framework_key, control)."""
    for key, catalog in catalogs.items():
        control = catalog.get(control_id)
        if control is not None:
            return key, control
    return None