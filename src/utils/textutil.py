"""Shared text-processing helpers used by the mapping engine and AI retrieval."""

import re

STOPWORDS = frozenset(
    {
        "that", "this", "these", "those", "with", "from", "have", "has", "are",
        "was", "were", "been", "being", "the", "and", "for", "not", "shall",
        "must", "should", "could", "would", "can", "may", "might", "its",
        "they", "them", "their", "which", "who", "whom", "when", "where",
        "while", "under", "over", "after", "before", "such", "each", "other",
        "also", "than", "then", "there", "any", "all", "some", "more", "most",
        "into", "onto", "out", "off", "our", "you", "your", "will", "just",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> set[str]:
    """Lowercase word tokens, dropping stopwords and words shorter than 4 chars."""
    return {t for t in _TOKEN_RE.findall(text.lower()) if len(t) >= 4 and t not in STOPWORDS}