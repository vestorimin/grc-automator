"""Derivation engine tests: containment-based credit tiers, direction awareness,
candidate/NA handling, multi-source winner selection, mapped-scope labelling and
rollup math.

Semantic tests use inline crosswalk files so they are fully deterministic; the
shipped-file test stays structural so SME review progress (candidate <-> verified)
can never break it — same durability stance as test_crosswalk.py.
"""

from src.engines import crosswalk, derive
from src.utils.config import CROSSWALKS_DIR
from src.utils.framework_loader import load_all


def _catalogs():
    return load_all()


def _file(source="bnm-rmit", target="iso27001", entries=None):
    return {"source_framework": source, "target_framework": target, "entries": entries or []}


def _entry(source, target, relationship, verification="verified"):
    return {
        "source": source,
        "target": target,
        "relationship": relationship,
        "rationale": "test rationale",
        "verified_against": [],
        "verification": verification,
    }


def _states(*pairs):
    return {cid: {"status": status, "evidence": None} for cid, status in pairs}


# ---------------------------------------------------------------------------
# Credit tiers and direction awareness (relationship describes SOURCE vs TARGET)
# ---------------------------------------------------------------------------

def test_outbound_source_declared_superset_earns_full_credit():
    catalogs = _catalogs()
    files = [_file(entries=[_entry("10.48", "A.5.20", "superset")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("10.48", "implemented")), files, catalogs
    )
    deriv = payload["derivations"][0]
    assert deriv["direction"] == "outbound"
    assert deriv["derived_framework"] == "iso27001"
    row = deriv["derived_states"][0]
    assert row["id"] == "A.5.20"
    assert row["status"] == "implemented"
    assert row["credit"] == "full"


def test_outbound_subset_declaration_caps_at_partial():
    # rel subset: the source is contained in the target, so declaring the SOURCE
    # does not contain the derived control's scope — implemented evidence is capped.
    catalogs = _catalogs()
    files = [_file(entries=[_entry("11.18", "A.5.31", "subset")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("11.18", "implemented")), files, catalogs
    )
    row = payload["derivations"][0]["derived_states"][0]
    assert row["id"] == "A.5.31"
    assert row["status"] == "partial"
    assert row["credit"] == "partial"


def test_outbound_partial_overlap_caps_implemented_at_partial():
    catalogs = _catalogs()
    files = [_file(entries=[_entry("8.1", "A.5.4", "partial")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "implemented")), files, catalogs
    )
    row = payload["derivations"][0]["derived_states"][0]
    assert row["id"] == "A.5.4"
    assert row["status"] == "partial"
    assert row["credit"] == "partial"


def test_inbound_target_declared_subset_earns_full_credit():
    # rel subset: source scope is contained in the target; declaring the TARGET
    # side therefore evidences the whole derived (source) control.
    catalogs = _catalogs()
    files = [_file(entries=[_entry("11.18", "A.5.31", "subset")])]
    payload = derive.build_derived_postures(
        catalogs["iso27001"], _states(("A.5.31", "implemented")), files, catalogs
    )
    deriv = payload["derivations"][0]
    assert deriv["direction"] == "inbound"
    assert deriv["derived_framework"] == "bnm-rmit"
    row = deriv["derived_states"][0]
    assert row["id"] == "11.18"
    assert row["status"] == "implemented"
    assert row["credit"] == "full"


def test_inbound_target_declared_superset_caps_at_partial():
    # rel superset: the source covers MORE than the target; declaring the target
    # side does not contain the derived control's scope — downgrade.
    catalogs = _catalogs()
    files = [_file(entries=[_entry("10.48", "A.5.20", "superset")])]
    payload = derive.build_derived_postures(
        catalogs["iso27001"], _states(("A.5.20", "implemented")), files, catalogs
    )
    row = payload["derivations"][0]["derived_states"][0]
    assert row["id"] == "10.48"
    assert row["status"] == "partial"
    assert row["credit"] == "partial"


def test_equivalent_earns_full_credit_in_both_directions():
    catalogs = _catalogs()
    files = [_file(entries=[_entry("8.1", "A.5.4", "equivalent")])]
    outbound = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "implemented")), files, catalogs
    )
    assert outbound["derivations"][0]["derived_states"][0]["credit"] == "full"
    inbound = derive.build_derived_postures(
        catalogs["iso27001"], _states(("A.5.4", "implemented")), files, catalogs
    )
    assert inbound["derivations"][0]["derived_states"][0]["credit"] == "full"


def test_declared_partial_always_caps_at_partial():
    # Even an equivalent pair: a partial declaration only ever evidences part.
    catalogs = _catalogs()
    files = [_file(entries=[_entry("8.1", "A.5.4", "equivalent")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "partial")), files, catalogs
    )
    row = payload["derivations"][0]["derived_states"][0]
    assert row["status"] == "partial"
    assert row["credit"] == "partial"


def test_zero_weight_declarations_mirror_unchanged():
    # planned / not_implemented carry no evidence either way; containment is moot.
    catalogs = _catalogs()
    files = [_file(entries=[_entry("8.1", "A.5.4", "partial")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "planned")), files, catalogs
    )
    row = payload["derivations"][0]["derived_states"][0]
    assert row["status"] == "planned"
    assert row["credit"] == "none"


# ---------------------------------------------------------------------------
# Candidate and not_applicable handling
# ---------------------------------------------------------------------------

def test_candidate_entries_are_ignored_and_counted():
    catalogs = _catalogs()
    files = [_file(entries=[_entry("8.1", "A.5.4", "partial", verification="candidate")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "implemented")), files, catalogs
    )
    assert payload["derivations"] == []
    assert payload["summary"]["candidate_entries_ignored"] == 1
    assert payload["summary"]["verified_entries_used"] == 0


def test_not_applicable_sources_are_skipped():
    # Applicability does not transfer across frameworks.
    catalogs = _catalogs()
    files = [_file(entries=[_entry("8.1", "A.5.4", "partial")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "not_applicable")), files, catalogs
    )
    assert payload["derivations"] == []
    assert payload["summary"]["not_applicable_skipped"] == 1
    assert payload["summary"]["declared_controls_with_verified_mapping"] == 0


# ---------------------------------------------------------------------------
# Multi-source winner selection + provenance
# ---------------------------------------------------------------------------

def test_highest_credit_contribution_wins_and_provenance_lists_all():
    catalogs = _catalogs()
    files = [_file(entries=[
        _entry("9.2", "A.5.4", "partial"),      # declared partial -> partial credit
        _entry("8.1", "A.5.4", "equivalent"),   # declared implemented -> full credit
    ])]
    states = _states(("9.2", "partial"), ("8.1", "implemented"))
    payload = derive.build_derived_postures(catalogs["bnm-rmit"], states, files, catalogs)
    row = payload["derivations"][0]["derived_states"][0]
    assert row["id"] == "A.5.4"
    assert row["status"] == "implemented"  # the full-credit source wins
    assert row["credit"] == "full"
    assert len(row["provenance"]) == 2
    assert row["provenance"][0]["control_id"] == "8.1"
    assert {p["control_id"] for p in row["provenance"]} == {"8.1", "9.2"}


def test_equal_credit_ties_broken_by_control_id():
    catalogs = _catalogs()
    files = [_file(entries=[
        _entry("9.2", "A.5.4", "partial"),
        _entry("8.1", "A.5.4", "partial"),
    ])]
    states = _states(("9.2", "partial"), ("8.1", "partial"))
    payload = derive.build_derived_postures(catalogs["bnm-rmit"], states, files, catalogs)
    row = payload["derivations"][0]["derived_states"][0]
    assert row["provenance"][0]["control_id"] == "8.1"  # deterministic tie-break


# ---------------------------------------------------------------------------
# Rollup math + mapped-scope labelling
# ---------------------------------------------------------------------------

def test_rollup_coverage_is_over_mapped_scope_only():
    catalogs = _catalogs()
    files = [_file(entries=[_entry("8.1", "A.5.4", "partial")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "implemented")), files, catalogs
    )
    deriv = payload["derivations"][0]
    summary = deriv["rollup"]["summary"]
    assert summary["assessable"] == 1  # denominator is mapped scope, not the whole catalog
    assert summary["coverage_pct"] == 50.0  # implemented -> partial = 0.5 weight
    assert summary["total_controls"] == len(catalogs["iso27001"].controls)
    assert summary["unassessed"] == summary["total_controls"] - 1
    scope = deriv["mapped_scope"]
    assert scope["target_total"] == summary["total_controls"]
    assert scope["derived"] == 1
    assert scope["no_mapped_evidence"] == summary["total_controls"] - 1


def test_maturity_reflects_derived_states():
    catalogs = _catalogs()
    files = [_file(entries=[_entry("8.1", "A.5.4", "equivalent")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "implemented")), files, catalogs
    )
    maturity = payload["derivations"][0]["rollup"]["maturity"]
    assert maturity["assessed"] == 1
    assert maturity["score"] == 1.0


def test_planned_derivation_earns_maturity_credit_but_no_coverage():
    catalogs = _catalogs()
    files = [_file(entries=[_entry("8.1", "A.5.4", "partial")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "planned")), files, catalogs
    )
    deriv = payload["derivations"][0]
    assert deriv["rollup"]["summary"]["coverage_pct"] == 0.0
    assert deriv["rollup"]["maturity"]["score"] == 0.25  # planned earns maturity credit


# ---------------------------------------------------------------------------
# Payload shape + shipped files (structural only)
# ---------------------------------------------------------------------------

def test_payload_is_labelled_derived_and_provisional():
    catalogs = _catalogs()
    files = [_file(entries=[_entry("8.1", "A.5.4", "partial")])]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "implemented")), files, catalogs
    )
    assert payload["label"] == "Derived provisional posture"
    # The disclaimer must always frame output as a review aid, never formal.
    assert "review aid" in payload["disclaimer"]
    assert "not a formal assessment" in payload["disclaimer"]
    assert payload["framework"] == "bnm-rmit"
    assert ("bnm-rmit", "iso27001") in payload["available_pairs"]
    assert payload["relationship_labels"] == crosswalk.RELATIONSHIP_LABELS


def test_pair_not_involving_framework_yields_no_derivations():
    catalogs = _catalogs()
    files = [_file(source="cis-controls", target="nist-csf")]
    payload = derive.build_derived_postures(
        catalogs["bnm-rmit"], _states(("8.1", "implemented")), files, catalogs
    )
    assert payload["derivations"] == []


def test_shipped_pair_derives_without_crashing():
    """End-to-end on the shipped crosswalk — structure only, no pinned counts."""
    catalogs = _catalogs()
    files = crosswalk.load_crosswalks(CROSSWALKS_DIR)
    states = {
        e["source"]: {"status": "implemented", "evidence": None}
        for f in files if f["source_framework"] == "bnm-rmit"
        for e in f["entries"]
    }
    payload = derive.build_derived_postures(catalogs["bnm-rmit"], states, files, catalogs)
    assert payload["framework"] == "bnm-rmit"
    # Every derived row must be honest: provenance-backed, labelled, and never
    # claiming more credit than the containment rule allows.
    for deriv in payload["derivations"]:
        assert deriv["direction"] in {"outbound", "inbound"}
        for row in deriv["derived_states"]:
            assert row["credit"] in {"full", "partial"}  # implemented never derives 'none'
            assert row["status"] in {"implemented", "partial"}
            assert row["provenance"]
            assert row["provenance"][0]["relationship_label"] in crosswalk.RELATIONSHIP_LABELS.values()