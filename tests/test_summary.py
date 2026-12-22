"""Unit tests for the compliance-summary modules (no model required).

The summary pipeline is deterministic by design: every number in the report
comes from the engines, and AI citations are verified against the catalog.
These tests exercise both halves without a Basalt server.
"""

import pytest

from src.ai.summary_writer import (
    build_data_block,
    strip_leading_headings,
    verified_citations,
    write_executive_summary,
)
from src.engines import gap_analyzer, maturity as maturity_engine, summary_report
from src.utils.framework_loader import load_framework

STATES = {
    "A.5.1": {"status": "implemented", "evidence": None},
    "A.5.2": {"status": "partial", "evidence": None},
    "A.6.5": {"status": "not_implemented", "evidence": None},
}


def _payloads(states=STATES):
    catalog = load_framework("iso27001")
    gap = gap_analyzer.analyze(catalog, states)
    maturity = maturity_engine.overall_maturity(catalog, states)
    return catalog, gap, maturity


def test_render_summary_contains_engine_numbers():
    catalog, gap, maturity = _payloads()
    md = summary_report.render_summary_markdown("FY27 ISMS", catalog.name, gap, maturity)
    assert "Compliance Summary — FY27 ISMS" in md
    assert f"{gap['summary']['coverage_pct']}%" in md
    assert "A.6.5" in md  # priority-gaps table cites a real control ID
    assert "Recommended focus areas" in md  # deterministic fallback section


def test_narrative_replaces_deterministic_focus_areas():
    catalog, gap, maturity = _payloads()
    md = summary_report.render_summary_markdown(
        "FY27 ISMS", catalog.name, gap, maturity, narrative="Executive text here."
    )
    assert "## Executive summary" in md
    assert "Executive text here." in md
    assert "Recommended focus areas" not in md


def test_ai_note_shown_when_narrative_missing():
    catalog, gap, maturity = _payloads()
    md = summary_report.render_summary_markdown(
        "FY27 ISMS", catalog.name, gap, maturity, ai_note="model offline"
    )
    assert "> Note: model offline" in md


def test_unassessed_renders_without_crash():
    catalog, gap, maturity = _payloads(states={})
    assert maturity["level"] is None
    md = summary_report.render_summary_markdown("Empty", catalog.name, gap, maturity)
    assert "not assessed" in md


def test_verified_citations_only_real_ids():
    catalog = load_framework("iso27001")
    text = "We must address A.5.1 and A.5.15, plus invented A.9.99."
    cited = verified_citations(text, catalog)
    assert "A.5.1" in cited
    assert "A.5.15" in cited
    assert "A.9.99" not in cited


def test_build_data_block_handles_unassessed_maturity():
    _, gap, maturity = _payloads(states={})
    block = build_data_block("Empty", gap, maturity)
    assert "Maturity: not assessed" in block
    assert "Coverage:" in block


class _StubClient:
    """Minimal deterministic stand-in for BasaltClient.chat (no server)."""

    def __init__(self, reply):
        self.reply = reply

    def chat(self, messages):
        return self.reply


def test_strip_leading_headings():
    # Leading title removed; mid-document subheadings kept as structure.
    assert strip_leading_headings("# Executive Compliance Summary\n\nBody text.") == "Body text."
    mixed = "## Posture\nWeak posture.\n\n## Risks\n- A.5.1"
    assert strip_leading_headings(mixed) == "Weak posture.\n\n## Risks\n- A.5.1"
    # No headings: unchanged apart from surrounding whitespace.
    assert strip_leading_headings("  Plain text.  ") == "Plain text."
    # Headings/blank lines only: empty result.
    assert strip_leading_headings("# Title\n## Subtitle\n\n") == ""


def test_write_executive_summary_strips_model_title():
    catalog, gap, maturity = _payloads()
    result = write_executive_summary(
        _StubClient("# Executive Compliance Summary\n\nCoverage is weak; prioritize A.5.1 and A.6.5"),
        catalog, "FY27 ISMS", gap, maturity,
    )
    assert not result["narrative"].startswith("#")
    assert result["narrative"] == "Coverage is weak; prioritize A.5.1 and A.6.5"
    assert "A.5.1" in result["cited_ids"]
    assert "A.6.5" in result["cited_ids"]


def test_write_executive_summary_rejects_heading_only_narrative():
    catalog, gap, maturity = _payloads()
    with pytest.raises(ValueError):
        write_executive_summary(
            _StubClient("# Only a title\n## And a subtitle"),
            catalog, "FY27 ISMS", gap, maturity,
        )