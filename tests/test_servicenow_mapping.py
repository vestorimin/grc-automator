"""Field-mapping honesty tests (docs/specs/servicenow-sync.md §6, §14).

Pure functions — no DB, no network. These lock the null rules in both
directions: undecided stays undecided, owners/due dates/residual scores are
never fabricated or zero-filled, statuses pass through literally.
"""

from datetime import date

import pytest

from src.integrations.servicenow.mapping import (
    ACTION_FIELDS,
    RISK_FIELDS,
    action_fields,
    canonical_hash,
    project,
    record_to_action,
    record_to_risk,
    risk_fields,
)


def sparse_risk() -> dict:
    """A risk with nothing recorded beyond the required fields."""
    return {
        "title": "Unassigned exposure",
        "description": None,
        "inherent_likelihood": 3,
        "inherent_impact": 4,
        "residual_likelihood": None,
        "residual_impact": None,
        "owner": None,
        "status": "open",
        "control_id": None,
        "treatment": None,          # undecided
        "treatment_rationale": None,
    }


def full_risk() -> dict:
    return {
        "title": "Phishing exposure",
        "description": "Staff can be tricked into credential theft.",
        "inherent_likelihood": 4,
        "inherent_impact": 5,
        "residual_likelihood": 2,
        "residual_impact": 3,
        "owner": "Khesvin",
        "status": "treating",
        "control_id": "A.6.3",
        "treatment": "mitigate",
        "treatment_rationale": "Awareness programme reduces likelihood.",
    }


class TestRiskMapping:
    def test_nulls_become_empty_strings_on_push(self):
        fields = risk_fields(sparse_risk())
        assert fields["description"] == ""
        assert fields["owner"] == ""
        assert fields["treatment"] == ""       # undecided on the wire, still undecided
        assert fields["treatment_rationale"] == ""
        assert fields["control_id"] == ""

    def test_residual_nulls_are_never_zero_filled(self):
        fields = risk_fields(sparse_risk())
        assert fields["residual_likelihood"] is None
        assert fields["residual_impact"] is None

    def test_status_passes_through_literally(self):
        assert risk_fields(full_risk())["status"] == "treating"
        assert risk_fields({**full_risk(), "status": "accepted"})["status"] == "accepted"

    def test_pull_maps_empty_strings_back_to_none(self):
        record = {
            "short_description": "Imported",
            "description": "",
            "owner": "",
            "status": "open",
            "inherent_likelihood": "3",
            "inherent_impact": "4",
            "residual_likelihood": "",
            "residual_impact": "",
            "treatment": "",                    # undecided, literal
            "treatment_rationale": "",
            "control_id": "",
        }
        local = record_to_risk(record)
        assert local["treatment"] is None       # renders as "undecided" everywhere
        assert local["owner"] is None           # never fabricated
        assert local["residual_likelihood"] is None
        assert local["inherent_likelihood"] == 3   # wire strings coerce to int

    def test_round_trip_is_stable(self):
        for risk in (sparse_risk(), full_risk()):
            once = risk_fields(risk)
            twice = risk_fields(record_to_risk(once))
            assert twice == once

    def test_garbage_score_raises_instead_of_coercing(self):
        with pytest.raises(ValueError):
            record_to_risk({"short_description": "x", "inherent_likelihood": "four"})


class TestActionMapping:
    def test_due_date_none_stays_empty_never_invented(self):
        action = {"title": "Fix it", "description": None, "owner": None,
                  "due_date": None, "status": "open", "risk_id": 1}
        fields = action_fields(action, parent_sys_id="abc123")
        assert fields["due_date"] == ""
        assert fields["assigned_to"] == ""      # no owner fabricated
        assert fields["parent_risk"] == "abc123"

    def test_due_date_accepts_date_objects(self):
        action = {"title": "Fix it", "due_date": date(2026, 3, 1), "status": "open"}
        assert action_fields(action)["due_date"] == "2026-03-01"

    def test_pull_maps_empty_to_none_and_keeps_parent_sys_id(self):
        record = {
            "short_description": "Imported task",
            "description": "",
            "assigned_to": "",
            "due_date": "",
            "status": "in_progress",
            "parent_risk": "abc123",
        }
        local = record_to_action(record)
        assert local["owner"] is None
        assert local["due_date"] is None
        assert local["parent_risk"] == "abc123"   # sync resolves or skips (§6.2)

    def test_round_trip_is_stable(self):
        action = {"title": "T", "description": "D", "owner": "O",
                  "due_date": date(2026, 1, 15), "status": "open"}
        once = action_fields(action, parent_sys_id="sys1")
        twice = action_fields(record_to_action(once), parent_sys_id="sys1")
        assert twice == once


class TestCanonicalHash:
    def test_int_and_wire_string_hash_equal(self):
        # Real instances return numbers as strings; our push sends ints.
        assert canonical_hash({"inherent_likelihood": 4}) == canonical_hash({"inherent_likelihood": "4"})

    def test_null_and_empty_hash_equal(self):
        assert canonical_hash({"owner": None}) == canonical_hash({"owner": ""})

    def test_key_order_does_not_matter(self):
        assert canonical_hash({"a": "1", "b": "2"}) == canonical_hash({"b": "2", "a": "1"})

    def test_different_content_hashes_differ(self):
        assert canonical_hash({"status": "open"}) != canonical_hash({"status": "closed"})

    def test_project_selects_synced_fields_only(self):
        record = {"sys_id": "x", "number": "RISK0000001", "short_description": "T", "status": "open"}
        projected = project(record, RISK_FIELDS)
        assert set(projected) == set(RISK_FIELDS)  # every synced name present…
        assert "sys_id" not in projected and "number" not in projected  # …system fields excluded
        assert projected["short_description"] == "T"
        # Missing names project to None (hash-normalised to ""), keeping both
        # sides comparable even when a real instance omits a field.
        partial = project({"parent_risk": "p"}, ACTION_FIELDS)
        assert partial["parent_risk"] == "p"
        assert partial["assigned_to"] is None