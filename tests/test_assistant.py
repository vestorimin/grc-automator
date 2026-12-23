"""Tests for AI retrieval/context building (no live server required) and client config."""

from src.ai.client import BasaltClient
from src.ai.grc_assistant import format_context, retrieve_context
from src.utils.framework_loader import load_all, load_framework


def test_client_reads_settings():
    client = BasaltClient.from_settings()
    assert client.base_url == "http://127.0.0.1:18081/v1"
    assert client.model == "qwen4-35b"


def test_retrieve_context_finds_relevant_controls():
    catalogs = load_all()
    matches = retrieve_context("How should we handle backup and recovery of data?", catalogs, top_k=8)
    assert matches, "expected retrieval hits for a backup/recovery question"
    overlaps = [overlap for _control, overlap in matches]
    assert all(overlap > 0 for overlap in overlaps)
    assert overlaps == sorted(overlaps, reverse=True)  # ranked by overlap


def test_format_context_includes_ids_and_frameworks():
    catalog = load_framework("iso27001")
    control = catalog.get("A.8.13")
    assert control is not None
    text = format_context([(control, 3)])
    assert "[iso27001] A.8.13" in text


def test_empty_question_returns_no_context():
    catalogs = load_all()
    assert retrieve_context("??", catalogs) == []


def test_explicit_control_id_is_surfaced_first():
    catalogs = load_all()
    matches = retrieve_context("What does A.5.15 require?", catalogs, top_k=6)
    assert matches, "expected hits for an explicit control ID"
    assert matches[0][0].id == "A.5.15"


def test_id_mention_does_not_match_longer_ids():
    # 'A.5.1' must not be treated as mentioned inside 'A.5.15'.
    from src.ai.grc_assistant import _id_mentioned

    a51 = load_framework("iso27001").get("A.5.1")
    assert _id_mentioned(a51, "tell me about A.5.1 ") is True
    assert _id_mentioned(a51, "tell me about A.5.15") is False


def test_id_mention_survives_sentence_period_but_not_id_segments():
    # Regression: 'A.5.1.' (sentence-ending period) must still count as a
    # mention, while 'A.8.2.1' must not match the shorter ID 'A.8.2'.
    from src.ai.grc_assistant import mentions_control_id

    assert mentions_control_id("A.5.1", "The policy is defined in A.5.1.") is True
    assert mentions_control_id("A.5.1", "Roles and responsibilities (see A.5.1), plus A.5.2.") is True
    assert mentions_control_id("A.8.2", "See A.8.2.1 for the segmentation detail.") is False


def test_framework_mention_boosts_that_catalog():
    catalogs = load_all()
    matches = retrieve_context("NIST CSF access control subcategories", catalogs, top_k=6)
    frameworks = {control.framework for control, _overlap in matches}
    assert "nist-csf" in frameworks


def test_rmf_subcategory_id_mention_wins():
    catalogs = load_all()
    matches = retrieve_context("What does NIST AI RMF subcategory GV-1.1 require?", catalogs, top_k=6)
    assert matches[0][0].id == "GV-1.1"
    assert matches[0][0].framework == "nist-ai-rmf"


def test_iso42001_clause_id_mention_wins():
    # '6.1.2' is unique to ISO 42001 (CIS has 6.1/6.2 but the boundary regex
    # prevents those from matching inside '6.1.2').
    catalogs = load_all()
    matches = retrieve_context("What must ISO 42001 clause 6.1.2 define?", catalogs, top_k=6)
    assert matches[0][0].id == "6.1.2"
    assert matches[0][0].framework == "iso42001"


def test_genai_action_id_mention_wins():
    catalogs = load_all()
    matches = retrieve_context("What does GV-1.1-001 require under the GenAI Profile?", catalogs, top_k=6)
    assert matches[0][0].id == "GV-1.1-001"
    assert matches[0][0].framework == "genai-profile"


class _FakeClient:
    """Stub BasaltClient so ask() can be tested without a live server."""

    def __init__(self):
        self.messages = None

    def chat(self, messages):
        self.messages = messages
        return "A.5.15 requires defining access control rules."


def test_ask_returns_answer_sources_and_context_flag():
    from src.ai.grc_assistant import GrcAssistant

    client = _FakeClient()
    result = GrcAssistant(client).ask("What does A.5.15 require?", load_all())

    assert result["answer"].startswith("A.5.15")
    assert "A.5.15" in result["sources"]
    assert result["context_used"] is True

    # Prompt shape: system prompt first, then excerpts + question in the user turn.
    roles = [message["role"] for message in client.messages]
    assert roles == ["system", "user"]
    assert "[iso27001] A.5.15" in client.messages[1]["content"]


def test_ask_without_context_skips_excerpts():
    from src.ai.grc_assistant import GrcAssistant

    client = _FakeClient()
    result = GrcAssistant(client).ask("hello", load_all(), use_context=False)

    assert result["context_used"] is False
    assert result["sources"] == []
    assert client.messages[1]["content"] == "hello"