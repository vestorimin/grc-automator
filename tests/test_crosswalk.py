"""Tests for the curated cross-framework crosswalk (loader + report engine).

Two layers:
1. Schema validation — bad mapping data must never load silently.
2. Report building — bidirectional lookup keyed by (framework, control id),
   with summary counts split by verification status.

The shipped ``crosswalks/`` files are also exercised directly so that a typo in
a framework key or control ID fails the suite instead of shipping quietly.
"""

import pytest

from src.engines import crosswalk
from src.utils.config import CROSSWALKS_DIR
from src.utils.framework_loader import load_all


def _write_file(tmp_path, body: str) -> None:
    (tmp_path / "cw.yaml").write_text(body, encoding="utf-8")


VALID_ENTRY = """\
source_framework: bnm-rmit
target_framework: iso27001
entries:
  - source: '8.1'
    target: A.5.4
    relationship: partial
    rationale: Both address senior leadership accountability for security.
    verified_against:
      - 'BNM/RH/PD 028-98 para 8.1'
      - 'ISO/IEC 27001:2022 Annex A control A.5.4'
    verification: candidate
"""


# ---------------------------------------------------------------------------
# Loader: schema validation
# ---------------------------------------------------------------------------

def test_load_valid_file(tmp_path):
    _write_file(tmp_path, VALID_ENTRY)
    files = crosswalk.load_crosswalks(tmp_path)
    assert len(files) == 1
    entry = files[0]["entries"][0]
    assert entry["source"] == "8.1"
    assert entry["target"] == "A.5.4"
    assert entry["relationship"] == "partial"
    assert entry["verification"] == "candidate"
    assert len(entry["verified_against"]) == 2


def test_verified_against_string_coerced_to_list(tmp_path):
    _write_file(
        tmp_path,
        VALID_ENTRY.replace(
            "    verified_against:\n      - 'BNM/RH/PD 028-98 para 8.1'\n"
            "      - 'ISO/IEC 27001:2022 Annex A control A.5.4'\n",
            "    verified_against: 'BNM/RH/PD 028-98 para 8.1'\n",
        ),
    )
    entry = crosswalk.load_crosswalks(tmp_path)[0]["entries"][0]
    assert entry["verified_against"] == ["BNM/RH/PD 028-98 para 8.1"]


def test_missing_field_rejected(tmp_path):
    _write_file(
        tmp_path,
        VALID_ENTRY.replace("    rationale: Both address senior leadership accountability for security.\n", ""),
    )
    with pytest.raises(crosswalk.CrosswalkError, match="cw.yaml entry #1"):
        crosswalk.load_crosswalks(tmp_path)


def test_bad_relationship_rejected(tmp_path):
    _write_file(tmp_path, VALID_ENTRY.replace("relationship: partial", "relationship: maybe"))
    with pytest.raises(crosswalk.CrosswalkError, match="relationship 'maybe'"):
        crosswalk.load_crosswalks(tmp_path)


def test_bad_verification_rejected(tmp_path):
    _write_file(tmp_path, VALID_ENTRY.replace("verification: candidate", "verification: approved"))
    with pytest.raises(crosswalk.CrosswalkError, match="verification 'approved'"):
        crosswalk.load_crosswalks(tmp_path)


def test_empty_entries_rejected(tmp_path):
    _write_file(
        tmp_path,
        "source_framework: bnm-rmit\ntarget_framework: iso27001\nentries: []\n",
    )
    with pytest.raises(crosswalk.CrosswalkError, match="non-empty list"):
        crosswalk.load_crosswalks(tmp_path)


def test_missing_directory_returns_empty(tmp_path):
    assert crosswalk.load_crosswalks(tmp_path / "no-such-dir") == []


# ---------------------------------------------------------------------------
# Shipped files: framework keys and control IDs must resolve
# ---------------------------------------------------------------------------

def test_shipped_files_reference_real_frameworks_and_ids():
    catalogs = load_all()
    files = crosswalk.load_crosswalks(CROSSWALKS_DIR)
    assert files, "expected at least the shipped BNM RMiT <-> ISO 27001 file"

    for f in files:
        src_cat = catalogs.get(f["source_framework"])
        tgt_cat = catalogs.get(f["target_framework"])
        assert src_cat is not None, f"unknown source framework {f['source_framework']!r}"
        assert tgt_cat is not None, f"unknown target framework {f['target_framework']!r}"
        for entry in f["entries"]:
            assert src_cat.get(entry["source"]) is not None, (
                f"source id {entry['source']} not in {f['source_framework']}"
            )
            assert tgt_cat.get(entry["target"]) is not None, (
                f"target id {entry['target']} not in {f['target_framework']}"
            )
            assert entry["verification"] in crosswalk.VALID_VERIFICATION


# ---------------------------------------------------------------------------
# Engine: bidirectional lookup + summary counts
# ---------------------------------------------------------------------------

def _catalogs():
    return load_all()


def test_outbound_direction_from_rmit_clause():
    catalogs = _catalogs()
    files = [{
        "source_framework": "bnm-rmit",
        "target_framework": "iso27001",
        "entries": [{
            "source": "8.1",
            "target": "A.5.4",
            "relationship": "partial",
            "rationale": "test rationale",
            "verified_against": [],
            "verification": "candidate",
        }],
    }]
    states = {"8.1": {"status": "implemented", "evidence": None}}
    report = crosswalk.build_crosswalk_report(catalogs["bnm-rmit"], states, files, catalogs)

    assert report["summary"]["declared_with_matches"] == 1
    entry = report["matches"][0]
    assert entry["control"]["id"] == "8.1"
    link = entry["links"][0]
    assert link["direction"] == "outbound"
    assert link["framework"] == "iso27001"
    assert link["id"] == "A.5.4"
    assert link["title"]  # counterpart title resolved from the ISO catalog
    assert report["summary"]["candidate_links"] == 1
    assert report["summary"]["verified_links"] == 0


def test_inbound_direction_to_iso_control():
    catalogs = _catalogs()
    files = [{
        "source_framework": "bnm-rmit",
        "target_framework": "iso27001",
        "entries": [{
            "source": "8.1",
            "target": "A.5.4",
            "relationship": "partial",
            "rationale": "test rationale",
            "verified_against": [],
            "verification": "candidate",
        }],
    }]
    states = {"A.5.4": {"status": "partial", "evidence": None}}
    report = crosswalk.build_crosswalk_report(catalogs["iso27001"], states, files, catalogs)

    link = report["matches"][0]["links"][0]
    assert link["direction"] == "inbound"
    assert link["framework"] == "bnm-rmit"
    assert link["id"] == "8.1"


def test_unmapped_control_absent_from_matches():
    catalogs = _catalogs()
    files = [{
        "source_framework": "bnm-rmit",
        "target_framework": "iso27001",
        "entries": [{
            "source": "8.1",
            "target": "A.5.4",
            "relationship": "partial",
            "rationale": "test rationale",
            "verified_against": [],
            "verification": "candidate",
        }],
    }]
    states = {"A.5.9": {"status": "implemented", "evidence": None}}  # not in the file
    report = crosswalk.build_crosswalk_report(catalogs["iso27001"], states, files, catalogs)
    assert report["matches"] == []
    assert report["summary"]["declared_with_matches"] == 0


def test_summary_splits_verification_status():
    catalogs = _catalogs()
    entry_tmpl = {
        "source": "8.1",
        "relationship": "partial",
        "rationale": "test rationale",
        "verified_against": [],
    }
    files = [{
        "source_framework": "bnm-rmit",
        "target_framework": "iso27001",
        "entries": [
            {**entry_tmpl, "target": "A.5.4", "verification": "verified"},
            {**entry_tmpl, "source": "8.2", "target": "A.5.1", "verification": "candidate"},
        ],
    }]
    states = {
        "8.1": {"status": "implemented", "evidence": None},
        "8.2": {"status": "partial", "evidence": None},
    }
    report = crosswalk.build_crosswalk_report(catalogs["bnm-rmit"], states, files, catalogs)
    assert report["summary"]["declared_with_matches"] == 2
    assert report["summary"]["verified_links"] == 1
    assert report["summary"]["candidate_links"] == 1
    assert report["summary"]["total_links"] == 2


def test_empty_states_produce_empty_report():
    catalogs = _catalogs()
    files = crosswalk.load_crosswalks(CROSSWALKS_DIR)
    report = crosswalk.build_crosswalk_report(catalogs["bnm-rmit"], {}, files, catalogs)
    assert report["matches"] == []
    assert report["summary"]["total_links"] == 0
    assert ("bnm-rmit", "iso27001") in report["available_pairs"]


def test_stale_state_id_skipped_not_fatal():
    """A declared state whose ID no longer exists in the catalog is skipped."""
    catalogs = _catalogs()
    files = [{
        "source_framework": "bnm-rmit",
        "target_framework": "iso27001",
        "entries": [{
            "source": "8.1",
            "target": "A.5.4",
            "relationship": "partial",
            "rationale": "test rationale",
            "verified_against": [],
            "verification": "candidate",
        }],
    }]
    # '99.99' is not a real RMiT clause; the engine must not crash on it.
    states = {"99.99": {"status": "implemented", "evidence": None}}
    report = crosswalk.build_crosswalk_report(catalogs["bnm-rmit"], states, files, catalogs)
    assert report["matches"] == []