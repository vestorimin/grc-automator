"""Tests for the treatment-decision → corrective-action linkage (v0.10.0).

Covers the derived `mitigate_untracked` counter on /api/risk-summary (spec §3):
computed at read time, never stored; only mitigate rows are eligible; attaching
or deleting an action moves the count immediately. Spec: docs/specs/treatment-link.md.

Honesty rules under test: the counter is derived from recorded state only — it
never fabricates treatments or actions, and undecided risks are never counted.
"""

import os
import tempfile
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# API fixture (spec §7): isolated DB per test; _state cleared so module order
# cannot leak engines and every test starts from an empty register. Function
# scope keeps the "empty register" assertion honest without ordering tricks.
# ---------------------------------------------------------------------------

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture()
def link_api():
    from fastapi.testclient import TestClient

    from src.web import app as web_app

    tmp_dir = tempfile.mkdtemp(prefix="grc_treatment_link_")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(Path(tmp_dir) / "treatment_link_test.db")
    os.environ["GRC_BASALT_HOST"] = "127.0.0.1"
    os.environ["GRC_BASALT_PORT"] = "1"
    web_app._state.clear()  # force lazy init against THIS test's DB
    try:
        yield TestClient(web_app.app)
    finally:
        web_app._state.clear()  # never leak this engine to later modules
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _create_risk(api, title, **fields):
    payload = {
        "title": title,
        "inherent_likelihood": 3,
        "inherent_impact": 3,
        **fields,
    }
    resp = api.post("/api/risks", json=payload)
    assert resp.status_code == 201
    return resp.json()


def _summary(api):
    resp = api.get("/api/risk-summary")
    assert resp.status_code == 200
    return resp.json()


# ---------------------------------------------------------------------------
# §7 test plan
# ---------------------------------------------------------------------------

def test_empty_register_counter_present(link_api):
    """Test 1: empty register → key present with value 0; existing keys intact."""
    summary = _summary(link_api)
    assert summary["total"] == 0
    assert summary["mitigate_untracked"] == 0  # always present, even when empty
    for key in ("by_inherent_band", "by_treatment", "linked_to_assessment", "residual_unscored"):
        assert key in summary  # additive change only — nothing removed


def test_mitigate_without_action_counted(link_api):
    """Test 2: a mitigate decision with zero attached actions is counted."""
    _create_risk(link_api, "Untracked mitigation", treatment="mitigate")
    assert _summary(link_api)["mitigate_untracked"] == 1


def test_non_mitigate_treatments_never_counted(link_api):
    """Test 3: transfer / avoid / accept / undecided are never counted (§2 vocabulary)."""
    for treatment in ("transfer", "avoid", "accept"):
        _create_risk(link_api, f"Non-mitigate {treatment}", treatment=treatment)
    _create_risk(link_api, "Undecided risk")  # no treatment field at all
    assert _summary(link_api)["mitigate_untracked"] == 0


def test_counter_tracks_action_attach_and_delete(link_api):
    """Test 4: read-time derivation — attach drops the count, delete raises it."""
    risk = _create_risk(link_api, "Mitigation needing tracking", treatment="mitigate")
    assert _summary(link_api)["mitigate_untracked"] == 1

    action = link_api.post(f"/api/risks/{risk['id']}/actions", json={
        "title": "Roll out MFA on the treasury desk",
        "status": "open",
    })
    assert action.status_code == 201
    # Read-time derivation: attaching drops the count immediately; nothing stored.
    assert _summary(link_api)["mitigate_untracked"] == 0

    resp = link_api.delete(f"/api/actions/{action.json()['id']}")
    assert resp.status_code == 204
    # Deleting the action raises the count again — proof it was never persisted.
    assert _summary(link_api)["mitigate_untracked"] == 1


def test_patch_treatment_reflected_in_counter(link_api):
    """Test 5: a decision made via the API-level PATCH is counted too (§2)."""
    risk = _create_risk(link_api, "Decision recorded via PATCH")
    assert _summary(link_api)["mitigate_untracked"] == 0

    resp = link_api.patch(f"/api/risks/{risk['id']}", json={
        "title": "Decision recorded via PATCH",
        "inherent_likelihood": 3,
        "inherent_impact": 3,
        "treatment": "mitigate",
    })
    assert resp.status_code == 200
    assert _summary(link_api)["mitigate_untracked"] == 1