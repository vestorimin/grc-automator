"""Third-Party Security Assessment (TPSA) workflow engine.

Scores a vendor's questionnaire answers (0-5 per question), aggregates them
into per-class averages (technical / organizational / compliance), combines
them with configurable weights into an overall score, and maps the result to
a rating band defined by the questionnaire. Low scores are flagged as concerns
requiring remediation before onboarding.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from ..utils.config import load_settings, resolve_path

CONCERN_THRESHOLD = 2  # scores at or below this are flagged as concerns

# Vendor criticality labels (the dashboard's vendor form offers exactly these;
# the DB default is "medium"). Validated on create so stored values stay honest.
CRITICALITY_LEVELS = ("low", "medium", "high")


def validate_criticality(value: str | None) -> str:
    """Normalise (strip/lower) and validate a vendor criticality label."""
    if value is None:
        raise ValueError(f"Criticality must be one of {', '.join(CRITICALITY_LEVELS)}, got null")
    normalised = value.strip().lower()
    if normalised not in CRITICALITY_LEVELS:
        raise ValueError(
            f"Criticality must be one of {', '.join(CRITICALITY_LEVELS)}, got '{value}'"
        )
    return normalised


def load_questionnaire(path: str | Path | None = None) -> dict:
    """Load the TPSA questionnaire (defaults to the one in settings)."""
    if path is None:
        settings = load_settings()
        path = resolve_path(settings["tpsa"]["default_questionnaire"])
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def _weights() -> dict[str, float]:
    return load_settings()["tpsa"]["risk_weights"]


def load_answers(path: str | Path) -> dict[str, dict]:
    """Read a YAML/JSON answers file into {question_id: {score, notes}}.

    Accepted shapes: top-level mapping of id -> int, id -> {score, notes},
    or a document with a top-level `responses:` key containing either form.
    """
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text) if path.suffix.lower() in (".yaml", ".yml") else json.loads(text)
    raw = data.get("responses", data) if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping of question ID -> score")

    answers: dict[str, dict] = {}
    for qid, value in raw.items():
        if isinstance(value, int):
            answers[str(qid)] = {"score": value, "notes": None}
        elif isinstance(value, dict) and "score" in value:
            answers[str(qid)] = {"score": int(value["score"]), "notes": value.get("notes")}
        else:
            raise ValueError(f"{path}: invalid entry for '{qid}' (expected int or {{score, notes}})")
    return answers


def score(responses: dict[str, dict], questionnaire: dict) -> dict:
    """Aggregate answers into class averages, an overall score and a rating."""
    questions = {q["id"]: q for q in questionnaire["questions"]}
    weights = _weights()

    unknown = sorted(set(responses) - set(questions))
    if unknown:
        raise ValueError(f"Unknown question IDs in answers: {unknown}")
    missing = sorted(set(questions) - set(responses))
    if missing:
        raise ValueError(f"Missing answers for questions: {missing}")

    # Weights must cover exactly the classes present in the questionnaire. A
    # mismatch would silently drop a class's contribution to the overall score,
    # so fail loudly instead of reporting a misleading figure.
    classes = sorted({q["class"] for q in questionnaire["questions"]})
    if sorted(weights) != classes:
        raise ValueError(
            f"TPSA risk weights {sorted(weights)} do not match questionnaire "
            f"classes {classes} (config/settings.yaml tpsa.risk_weights)"
        )

    for qid, answer in responses.items():
        score_value = answer["score"]
        if not 0 <= score_value <= 5:
            raise ValueError(f"{qid}: score must be 0-5, got {score_value}")

    by_class: dict[str, list[int]] = {}
    for qid, question in questions.items():
        by_class.setdefault(question["class"], []).append(responses[qid]["score"])

    class_averages = {cls: round(sum(scores) / len(scores), 2) for cls, scores in by_class.items()}

    overall = 0.0
    for cls, weight in weights.items():
        overall += weight * class_averages.get(cls, 0.0)
    overall = round(overall, 2)

    # Rating bands: questionnaire defines them; pick the highest band whose
    # minimum the overall score reaches (bands may be listed in any order).
    bands = sorted(questionnaire.get("rating_bands", []), key=lambda b: -b["min"])
    rating = next((b for b in bands if overall >= b["min"]), bands[-1] if bands else None)

    concerns = [
        {
            "id": qid,
            "class": questions[qid]["class"],
            "text": questions[qid]["text"],
            "score": responses[qid]["score"],
            "notes": responses[qid].get("notes"),
        }
        for qid in sorted(responses)
        if responses[qid]["score"] <= CONCERN_THRESHOLD
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "questionnaire": questionnaire.get("name", ""),
        "class_averages": class_averages,
        "weights": weights,
        "overall_score": overall,
        "rating": rating,
        "concerns": concerns,
    }


def render_markdown(vendor_name: str, result: dict, questionnaire: dict) -> str:
    """Render a TPSA result as a Markdown report."""
    rating = result["rating"] or {"label": "unrated", "action": ""}
    lines = [
        f"# Third-Party Security Assessment — {vendor_name}",
        "",
        f"- Questionnaire: {result['questionnaire']}",
        f"- Generated: {result['generated_at']}",
        f"- Overall score: **{result['overall_score']} / 5**",
        f"- Rating: **{rating['label']}** — {rating.get('action', '')}",
        "",
        "## Class averages",
        "",
        "| Class | Weight | Average |",
        "|-------|--------|---------|",
    ]
    for cls, weight in result["weights"].items():
        lines.append(f"| {cls} | {weight} | {result['class_averages'].get(cls, 0.0)} |")

    if result["concerns"]:
        lines += [
            "",
            f"## Concerns (score <= {CONCERN_THRESHOLD} — remediation required)",
            "",
            "| ID | Class | Question | Score | Notes |",
            "|----|-------|----------|-------|-------|",
        ]
        for concern in result["concerns"]:
            notes = (concern["notes"] or "").replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {concern['id']} | {concern['class']} | {concern['text']} | {concern['score']} | {notes} |"
            )

    lines.append("")
    return "\n".join(lines)


def assess_vendor(
    vendor_name: str,
    answers_path: str | Path,
    questionnaire_path: str | Path | None = None,
    out_dir: str | None = None,
    formats: list[str] | None = None,
) -> tuple[dict, dict, list[Path]]:
    """Score one vendor and write reports; returns (result, questionnaire, paths)."""
    from ..utils.reporter import report_stem, slug, write_reports

    questionnaire = load_questionnaire(questionnaire_path)
    answers = load_answers(answers_path)
    result = score(answers, questionnaire)
    result["vendor"] = vendor_name

    if out_dir is None:
        out_dir = resolve_path(load_settings()["reporting"]["output_dir"])
    if formats is None:
        formats = load_settings()["reporting"]["formats"]

    stem = report_stem(f"tpsa_{slug(vendor_name)}")
    paths = write_reports(result, render_markdown(vendor_name, result, questionnaire), out_dir, stem, formats)
    return result, questionnaire, paths