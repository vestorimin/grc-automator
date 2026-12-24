"""Tests for the unified framework loader against the verified catalogs."""

import pytest

from src.utils.framework_loader import load_all, load_framework, resolve_framework_key

EXPECTED_COUNTS = {
    "iso27001": 93,
    "nist-csf": 106,
    "bnm-rmit": 121,
    "cis-controls": 153,
    "nist-ai-rmf": 72,
    "iso42001": 68,
    "genai-profile": 212,
    "nist-sp800-53": 300,
    "mas-trm": 64,
    "pdpa": 11,
}

# Frameworks whose catalog deliberately covers only part of the standard.
PARTIAL_SCOPE = {"iso27001", "nist-sp800-53", "mas-trm", "pdpa"}


def test_resolve_aliases():
    assert resolve_framework_key("ISO 27001") == "iso27001"
    assert resolve_framework_key("csf2.0") == "nist-csf"
    assert resolve_framework_key("RMiT") == "bnm-rmit"
    assert resolve_framework_key("CIS v8") == "cis-controls"
    assert resolve_framework_key("NIST AI RMF") == "nist-ai-rmf"
    assert resolve_framework_key("AI RMF 1.0") == "nist-ai-rmf"
    assert resolve_framework_key("RMF") == "nist-ai-rmf"
    assert resolve_framework_key("ISO/IEC 42001") == "iso42001"
    assert resolve_framework_key("42001") == "iso42001"
    assert resolve_framework_key("GenAI Profile") == "genai-profile"
    assert resolve_framework_key("NIST Generative AI Profile") == "genai-profile"
    assert resolve_framework_key("SP 800-53") == "nist-sp800-53"
    assert resolve_framework_key("NIST SP 800-53 Rev 5") == "nist-sp800-53"
    assert resolve_framework_key("MAS TRM") == "mas-trm"
    assert resolve_framework_key("TRM") == "mas-trm"
    assert resolve_framework_key("PDPA") == "pdpa"
    assert resolve_framework_key("Act 709") == "pdpa"
    assert resolve_framework_key("Personal Data Protection Act 2010") == "pdpa"
    assert resolve_framework_key("Act A1727") == "pdpa"


def test_unknown_framework_raises():
    with pytest.raises(ValueError):
        resolve_framework_key("pci-dss")


def test_catalog_counts_match_verified_totals():
    catalogs = load_all()
    for key, expected in EXPECTED_COUNTS.items():
        assert len(catalogs[key].controls) == expected, key


def test_ids_unique_and_every_control_has_text():
    for catalog in load_all().values():
        ids = [c.id for c in catalog.controls]
        assert len(ids) == len(set(ids)), catalog.framework
        assert all(c.statement.strip() for c in catalog.controls), catalog.framework


def test_rmit_mandatory_guidance_split():
    rmit = load_framework("bnm-rmit")
    types = [c.extra["type"] for c in rmit.controls]
    assert types.count("S") == 111
    assert types.count("G") == 10


def test_pdpa_principles_and_amendment_duties():
    """PDPA catalog: 7 principles at ss6-12 + 4 Amendment Act A1727 duties."""
    pdpa = load_framework("pdpa")
    principle_ids = [c.id for c in pdpa.controls if not c.id.startswith("A.")]
    duty_ids = [c.id for c in pdpa.controls if c.id.startswith("A.")]
    assert principle_ids == ["6", "7", "8", "9", "10", "11", "12"]
    assert duty_ids == ["A.1", "A.2", "A.3", "A.4"]
    for control in pdpa.controls:
        assert control.extra.get("parent_label"), control.id


def test_cis_safeguards_carry_metadata():
    cis = load_framework("cis-controls")
    for control in cis.controls:
        assert control.extra.get("implementation_groups"), control.id


def test_rmf_subcategories_grouped_by_function():
    rmf = load_framework("nist-ai-rmf")
    labels = {c.extra["parent_label"] for c in rmf.controls}
    assert labels == {"GOVERN", "MAP", "MEASURE", "MANAGE"}
    # Parent stays at category level (e.g. GV-1, no dots) even though browsing
    # groups by function; the subcategory id itself carries one dot (GV-1.1).
    for control in rmf.controls:
        assert control.parent.count(".") == 0, control.id
        assert control.id.count(".") == 1, control.id


def test_genai_actions_carry_risks_and_actor_tasks():
    genai = load_framework("genai-profile")
    for control in genai.controls:
        assert control.extra.get("risks"), control.id
        assert control.extra.get("actor_tasks"), control.id
        # Parent is the RMF subcategory the action belongs to (e.g. GV-1.1).
        assert control.parent.count(".") == 1, control.id


def test_iso42001_merges_leaf_clauses_and_annex_a():
    iso = load_framework("iso42001")
    clause_ids = [c.id for c in iso.controls if not c.id.startswith("A.")]
    annex_ids = [c.id for c in iso.controls if c.id.startswith("A.")]
    assert len(clause_ids) == 30
    assert len(annex_ids) == 38
    # Every unit is grouped: clauses by top-level clause title, Annex A controls
    # by objective-group title (A.6 subgroups carry their own titles).
    for control in iso.controls:
        assert control.extra.get("parent_label"), control.id

    # Standard-sanctioned cross-references are preserved for the coverage ripple.
    assert iso.get("6.1.2").extra["related"] == ["8.2"]
    assert iso.get("8.2").extra["related"] == ["6.1.2"]
    related_pairs = [c.id for c in iso.controls if c.extra.get("related")]
    assert sorted(related_pairs) == ["6.1.2", "6.1.3", "6.1.4", "8.2", "8.3", "8.4"]