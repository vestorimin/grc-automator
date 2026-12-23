"""GRC assistant: grounds local-LLM answers in the verified framework catalogs.

Retrieval is deliberately simple and transparent — token overlap between the
question and each control's ID/title/statement, plus two explicit-mention
boosts (a control ID named in the question, or a framework name), top-k
results injected into the prompt. With 65k tokens of context this keeps
prompts small, and every answer can cite the control IDs that were actually
supplied (no hidden RAG stack to mistrust).
"""

import re

from ..models.control import Control, FrameworkCatalog
from ..utils.textutil import tokenize
from .client import BasaltClient

SYSTEM_PROMPT = """You are a governance, risk and compliance (GRC) assistant helping \
security professionals with control frameworks (ISO/IEC 27001:2022, NIST CSF 2.0, \
BNM RMiT, CIS Controls v8, ISO/IEC 42001:2023, NIST AI RMF 1.0 and the NIST \
Generative AI Profile), gap analysis, third-party assessments and audit preparation.

Rules:
- When framework excerpts are provided, base your answer on them and cite the control \
IDs (e.g. A.5.1, GV.OC-01, 11.6, GV-1.1, GV-1.1-001, 6.1.2).
- Never invent clause numbers, control titles or regulatory deadlines that are not in \
the provided context; if the context is insufficient, say so plainly.
- Be concise and practical: practitioners want actionable guidance, not essays.
- Flag when a question touches mandatory ("must"/"shall") versus guidance-level \
requirements where relevant."""

MAX_CHARS_PER_CONTROL = 600

# Whole-word patterns for framework mentions in a question; matching one boosts
# every control of that catalog so named frameworks actually surface.
_FRAMEWORK_PATTERNS: dict[str, tuple[re.Pattern, ...]] = {
    "iso27001": tuple(re.compile(p) for p in (r"\biso\b", r"\b27001\b")),
    "nist-csf": tuple(re.compile(p) for p in (r"\bnist\b", r"\bcsf\b")),
    "bnm-rmit": tuple(re.compile(p) for p in (r"\brmit\b", r"\bbnm\b", r"\bbank negara\b")),
    "cis-controls": (re.compile(r"\bcis\b"),),
    "nist-ai-rmf": tuple(re.compile(p) for p in (r"\brmf\b", r"\bairmf\b", r"\bnist\b.*\brmf\b")),
    "iso42001": (re.compile(r"\b42001\b"),),
    "genai-profile": tuple(
        re.compile(p) for p in (r"\bgenai\b", r"\bgai\b", r"\bgenerative\b.*\bprofile\b")
    ),
}

_ID_MENTION_BOOST = 100
_FRAMEWORK_MENTION_BOOST = 8


def mentions_control_id(control_id: str, text: str) -> bool:
    """True when *text* explicitly names this control ID (e.g. 'A.5.15').

    Boundaries prevent 'A.5.1' from matching inside 'A.5.15' (trailing word
    char) or inside a longer ID like 'A.8.2.1' (trailing dot+digit segment).
    A sentence-ending period IS allowed: 'Policy A.5.1.' names the control.
    Shared by retrieval (question mentions) and summary grounding (citations).
    """
    pattern = rf"(?<![\w.]){re.escape(control_id.lower())}(?!\w)(?!\.\d)"
    return re.search(pattern, text.lower()) is not None


def _id_mentioned(control: Control, question: str) -> bool:
    return mentions_control_id(control.id, question)


def retrieve_context(
    question: str,
    catalogs: dict[str, FrameworkCatalog],
    top_k: int = 6,
) -> list[tuple[Control, int]]:
    """Return the top-k controls most relevant to the question.

    Score = token overlap + explicit-mention boosts (control ID named in the
    question, framework named in the question). Deterministic tie-breaking.
    """
    q_tokens = tokenize(question)
    question_lower = question.lower()

    scored: list[tuple[Control, int]] = []
    for catalog in catalogs.values():
        framework_boost = 0
        for pattern in _FRAMEWORK_PATTERNS.get(catalog.framework, ()):
            if pattern.search(question_lower):
                framework_boost = _FRAMEWORK_MENTION_BOOST
                break

        for control in catalog.controls:
            overlap = len(q_tokens & tokenize(f"{control.id} {control.title} {control.statement}"))
            score = overlap + framework_boost
            if _id_mentioned(control, question):
                score += _ID_MENTION_BOOST
            if score > 0:
                scored.append((control, score))

    # Deterministic: score desc, then framework, then ID.
    scored.sort(key=lambda item: (-item[1], item[0].framework, item[0].id))
    return scored[:top_k]


def format_context(matches: list[tuple[Control, int]]) -> str:
    """Format retrieved controls as prompt-ready excerpts."""
    lines = []
    for control, _overlap in matches:
        statement = control.statement
        if len(statement) > MAX_CHARS_PER_CONTROL:
            statement = statement[:MAX_CHARS_PER_CONTROL].rsplit(" ", 1)[0] + " ..."
        title = f" — {control.title}" if control.title else ""
        lines.append(f"[{control.framework}] {control.id}{title}: {statement}")
    return "\n".join(lines)


class GrcAssistant:
    """Answers GRC questions using the local Basalt model, grounded in catalogs."""

    def __init__(self, client: BasaltClient):
        self.client = client

    def ask(
        self,
        question: str,
        catalogs: dict[str, FrameworkCatalog] | None = None,
        use_context: bool = True,
        top_k: int = 6,
    ) -> dict:
        """Ask a question; returns {"answer", "sources", "context_used"}."""
        matches = retrieve_context(question, catalogs, top_k) if (use_context and catalogs) else []

        user_prompt = question
        if matches:
            user_prompt = (
                "Framework excerpts (verified catalog data):\n"
                f"{format_context(matches)}\n\nQuestion: {question}"
            )

        answer = self.client.chat(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ]
        )
        return {
            "answer": answer,
            "sources": [control.id for control, _overlap in matches],
            "context_used": bool(matches),
        }