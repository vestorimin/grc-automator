"""Tests for the unified framework loader against the verified catalogs."""

import pytest

from src.utils.framework_loader import load_all, load_framework, resolve_framework_key

EXPECTED_COUNTS = {
    "iso27001": 93,
    "nist-csf": 106,
    "bnm-rmit": 121,
    "cis-controls": 153,
}


def test_resolve_aliases():
    assert resolve_framework_key("ISO 27001") == "iso27001"
    assert resolve_framework_key("csf2.0") == "nist-csf"
    assert resolve_framework_key("RMiT") == "bnm-rmit"
    assert resolve_framework_key("CIS v8") == "cis-controls"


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


def test_cis_safeguards_carry_metadata():
    cis = load_framework("cis-controls")
    for control in cis.controls:
        assert control.extra.get("implementation_groups"), control.id