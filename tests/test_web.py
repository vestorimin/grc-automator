"""End-to-end API tests for the web dashboard (FastAPI TestClient).

The app initialises lazily on first request, so GRC_DB_PATH must be set before
the first call. We point it at a throwaway database and force the Basalt probe
to fail (port 1 is never listening) so chat behaviour is deterministic.
"""

import csv
import io
import os
import tempfile
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.engines import compliance_report
from src.web.app import app

EXPECTED_FRAMEWORKS = {
    "iso27001", "nist-csf", "cis-controls", "bnm-rmit",
    "nist-ai-rmf", "iso42001", "genai-profile",
    "nist-sp800-53", "mas-trm",
}
EXPECTED_COUNTS = {
    "iso27001": 93, "nist-csf": 106, "cis-controls": 153, "bnm-rmit": 121,
    "nist-ai-rmf": 72, "iso42001": 68, "genai-profile": 212,
    "nist-sp800-53": 300, "mas-trm": 64,
}

_ENV_KEYS = ("GRC_DB_PATH", "GRC_BASALT_HOST", "GRC_BASALT_PORT")


@pytest.fixture(scope="module")
def api():
    """Isolated environment for this module: throwaway DB + forced-unreachable Basalt.

    The app's lazy initialiser runs on first request, so the overrides only need
    to be in place before the first call - not at import time. They are restored
    afterwards so other test modules (e.g. the assistant settings test) always
    see the real configuration.
    """
    tmp_dir = tempfile.mkdtemp(prefix="grc_web_test_")
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["GRC_DB_PATH"] = str(Path(tmp_dir) / "web_test.db")
    os.environ["GRC_BASALT_HOST"] = "127.0.0.1"
    os.environ["GRC_BASALT_PORT"] = "1"  # closed port -> deterministic 503 on chat
    try:
        yield TestClient(app)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


# ---------------------------------------------------------------------------
# Meta endpoints
# ---------------------------------------------------------------------------

def test_health(api):
    body = api.get("/api/health").json()
    assert body["status"] == "ok"
    assert set(body["frameworks"]) == EXPECTED_FRAMEWORKS
    # Port 1 is forced closed by the env override above.
    assert body["basalt"]["reachable"] is False


def test_list_frameworks(api):
    body = api.get("/api/frameworks").json()
    assert {f["key"] for f in body} == EXPECTED_FRAMEWORKS
    for entry in body:
        assert entry["control_count"] == EXPECTED_COUNTS[entry["key"]]
        assert entry["name"] and entry["version"]


def test_browse_controls(api):
    items = api.get("/api/frameworks/iso27001/controls").json()
    assert len(items) == 93
    assert all({"id", "title", "statement", "group"} <= set(i) for i in items)

    filtered = api.get("/api/frameworks/iso27001/controls", params={"q": "access control"}).json()
    assert 0 < len(filtered) < len(items)

    group = items[0]["group"]
    grouped = api.get(
        "/api/frameworks/iso27001/controls", params={"group": group}
    ).json()
    assert grouped and all(i["group"] == group for i in grouped)

    # Unknown framework is a client error, not a crash.
    assert api.get("/api/frameworks/not-a-framework/controls").status_code == 400


def test_example_endpoints(api):
    states = api.get("/api/example/states").json()
    assert states["framework"] == "iso27001"
    assert states["states"]["A.5.1"]["status"] == "implemented"

    responses = api.get("/api/example/tpsa-answers").json()["responses"]
    assert len(responses) == 15
    assert all(isinstance(v, dict) and "score" in v for v in responses.values())


# ---------------------------------------------------------------------------
# Assessments + control states
# ---------------------------------------------------------------------------

def _create_assessment(api, name, framework="iso27001"):
    resp = api.post("/api/assessments", json={"name": name, "framework": framework})
    assert resp.status_code == 201
    return resp.json()


def test_assessment_crud(api):
    created = _create_assessment(api, "CRUD smoke assessment")
    assert created["id"] and created["framework_name"]

    listed = api.get("/api/assessments").json()
    assert any(a["id"] == created["id"] for a in listed)

    patched = api.patch(f"/api/assessments/{created['id']}", json={"name": "Renamed"}).json()
    assert patched["name"] == "Renamed"

    assert api.delete(f"/api/assessments/{created['id']}").status_code == 204
    assert api.get(f"/api/assessments/{created['id']}").status_code == 404


def test_create_assessment_rejects_unknown_framework(api):
    resp = api.post("/api/assessments", json={"name": "x", "framework": "pci-dss"})
    assert resp.status_code == 400


def test_states_upsert_and_delete(api):
    assessment = _create_assessment(api, "States workflow")
    aid = assessment["id"]

    # Unknown control IDs are rejected.
    bad = api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.9.9.9", "status": "implemented"}
    ])
    assert bad.status_code == 400

    # Invalid statuses are rejected.
    bad = api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.1", "status": "sort-of"}
    ])
    assert bad.status_code == 400

    # Valid bulk upsert using the shipped example states.
    example = api.get("/api/example/states").json()["states"]
    items = [
        {"control_id": cid, "status": v["status"], "evidence": v.get("evidence")}
        for cid, v in example.items()
    ]
    result = api.put(f"/api/assessments/{aid}/states", json=items).json()
    assert result["updated"] == len(items)
    assert result["states"]["A.5.1"]["status"] == "implemented"

    # Delete one state, then confirm it is gone and re-delete 404s.
    assert api.delete(f"/api/assessments/{aid}/states/A.5.1").status_code == 204
    assert api.delete(f"/api/assessments/{aid}/states/A.5.1").status_code == 404


# ---------------------------------------------------------------------------
# Gap analysis + maturity
# ---------------------------------------------------------------------------

def test_gap_report(api):
    assessment = _create_assessment(api, "Gap report check")
    aid = assessment["id"]
    example = api.get("/api/example/states").json()["states"]
    api.put(
        f"/api/assessments/{aid}/states",
        json=[{"control_id": c, "status": v["status"], "evidence": v.get("evidence")}
              for c, v in example.items()],
    )

    report = api.get(f"/api/assessments/{aid}/gap").json()
    assert report["summary"]["total_controls"] == 93
    assert report["summary"]["declared"] == len(example)
    gap_ids = {g["id"] for g in report["gaps"]}
    assert "A.6.5" in gap_ids  # not_implemented example entry

    md = api.get(f"/api/assessments/{aid}/gap/report.md")
    assert md.status_code == 200
    assert md.headers["content-type"].startswith("text/markdown")
    assert len(md.text) > 100


def test_maturity_reports(api):
    assessment = _create_assessment(api, "Maturity check")
    aid = assessment["id"]
    example = api.get("/api/example/states").json()["states"]
    api.put(
        f"/api/assessments/{aid}/states",
        json=[{"control_id": c, "status": v["status"], "evidence": v.get("evidence")}
              for c, v in example.items()],
    )

    report = api.get(f"/api/assessments/{aid}/maturity").json()
    assert report["framework"] == "iso27001"
    assert "score" in report["overall"] and "level" in report["overall"]
    assert report["domains"]  # at least one native domain scored

    unified = api.get("/api/maturity/unified").json()
    assert "themes" in unified and "overall" in unified
    assert "iso27001" in unified["frameworks"]


def test_summary_endpoint(api):
    assessment = _create_assessment(api, "Summary check")
    aid = assessment["id"]
    example = api.get("/api/example/states").json()["states"]
    api.put(
        f"/api/assessments/{aid}/states",
        json=[{"control_id": c, "status": v["status"], "evidence": v.get("evidence")}
              for c, v in example.items()],
    )

    # Basalt is forced offline by the module fixture: deterministic report only.
    result = api.post(f"/api/assessments/{aid}/summary")
    assert result.status_code == 200
    body = result.json()
    assert body["ai_generated"] is False
    assert body["cited_ids"] == []
    assert body["framework"] == "iso27001"
    assert body["download_url"] == f"/api/assessments/{aid}/summary.md"

    md = body["markdown"]
    assert "Compliance Summary" in md
    gap = api.get(f"/api/assessments/{aid}/gap").json()
    assert f"{gap['summary']['coverage_pct']}%" in md  # engine numbers, not model text
    assert "A.6.5" in md  # priority gaps cite real control IDs
    assert "Recommended focus areas" in md

    download = api.get(f"/api/assessments/{aid}/summary.md")
    assert download.status_code == 200
    assert download.headers["content-type"].startswith("text/markdown")
    assert "Compliance Summary" in download.text


def test_summary_unknown_assessment(api):
    assert api.post("/api/assessments/999999/summary").status_code == 404
    assert api.get("/api/assessments/999999/summary.md").status_code == 404


# ---------------------------------------------------------------------------
# Risk register
# ---------------------------------------------------------------------------

def test_risk_crud(api):
    created = api.post("/api/risks", json={
        "title": "Unpatched edge firewall",
        "inherent_likelihood": 4,
        "inherent_impact": 3,
        "residual_likelihood": 2,
        "residual_impact": 2,
        "owner": "IT Ops",
    }).json()
    assert created["inherent"]["band"] == "Medium"   # 4x3 = 12
    assert created["residual"]["band"] == "Low"      # 2x2 = 4
    assert created["comparison"]["score_delta"] == -8
    assert created["comparison"]["band_move"] == -1  # Medium -> Low

    # Out-of-scale likelihood is rejected.
    bad = api.post("/api/risks", json={
        "title": "bad", "inherent_likelihood": 9, "inherent_impact": 3
    })
    assert bad.status_code == 400

    # Residual needs both halves.
    bad = api.post("/api/risks", json={
        "title": "bad", "inherent_likelihood": 3, "inherent_impact": 3,
        "residual_likelihood": 2,
    })
    assert bad.status_code == 400

    patched = api.patch(f"/api/risks/{created['id']}", json={
        "title": "Unpatched edge firewall (remediating)",
        "inherent_likelihood": 4, "inherent_impact": 3,
    }).json()
    assert "remediating" in patched["title"]
    assert patched["residual"] is None

    assert api.delete(f"/api/risks/{created['id']}").status_code == 204
    assert all(r["id"] != created["id"] for r in api.get("/api/risks").json())


# ---------------------------------------------------------------------------
# TPSA workflow
# ---------------------------------------------------------------------------

def test_tpsa_workflow(api):
    questionnaire = api.get("/api/tpsa/questionnaire").json()
    questions = questionnaire["questions"]
    assert len(questions) == 15
    assert all({"id", "class", "text"} <= set(q) for q in questions)

    vendor = api.post("/api/tpsa/vendors", json={
        "name": "Test Vendor Sdn Bhd", "service": "Hosted SIEM", "criticality": "high"
    }).json()
    vid = vendor["id"]

    # Duplicate vendor name is a conflict, not a 500.
    dup = api.post("/api/tpsa/vendors", json={"name": "Test Vendor Sdn Bhd"})
    assert dup.status_code == 409

    # Partial answers are fine; scoring is not possible yet.
    partial = api.put(f"/api/tpsa/vendors/{vid}/responses", json=[
        {"question_id": "T-01", "score": 4},
        {"question_id": "T-02", "score": 5},
    ]).json()
    assert partial["answered"] == 2
    assert api.post(f"/api/tpsa/vendors/{vid}/score").status_code == 400

    # Unknown question IDs and out-of-range scores are rejected.
    assert api.put(f"/api/tpsa/vendors/{vid}/responses", json=[
        {"question_id": "X-99", "score": 3}
    ]).status_code == 400
    assert api.put(f"/api/tpsa/vendors/{vid}/responses", json=[
        {"question_id": "T-01", "score": 7}
    ]).status_code == 400

    # Complete the questionnaire from the shipped example answers.
    example = api.get("/api/example/tpsa-answers").json()["responses"]
    items = [
        {"question_id": qid, "score": v["score"], "notes": v.get("notes")}
        for qid, v in example.items()
    ]
    done = api.put(f"/api/tpsa/vendors/{vid}/responses", json=items).json()
    assert done["answered"] == 15

    result = api.post(f"/api/tpsa/vendors/{vid}/score").json()
    assert isinstance(result["overall_score"], float)
    assert "label" in result["rating"]
    assert isinstance(result["concerns"], list)
    assert set(result["class_averages"]) == {"technical", "organizational", "compliance"}

    md = api.get(f"/api/tpsa/vendors/{vid}/report.md")
    assert md.status_code == 200
    assert md.headers["content-type"].startswith("text/markdown")

    assert api.delete(f"/api/tpsa/vendors/{vid}").status_code == 204


# ---------------------------------------------------------------------------
# Mapping + AI chat degradation
# ---------------------------------------------------------------------------

def test_map_endpoint(api):
    body = api.get("/api/map", params={"framework": "iso27001", "control_id": "A.5.1"}).json()
    assert body["source"]["id"] == "A.5.1"
    assert isinstance(body["suggestions"], list)
    assert "not an authoritative crosswalk" in body["note"]

    assert api.get("/api/map", params={
        "framework": "iso27001", "control_id": "A.9.9.9"
    }).status_code == 404


def test_chat_degrades_without_basalt(api):
    empty = api.post("/api/chat", json={"question": "   "})
    assert empty.status_code == 400

    resp = api.post("/api/chat", json={"question": "What is ISO 27001?"})
    assert resp.status_code == 503
    assert "GRC_BASALT_HOST" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Static frontend
# ---------------------------------------------------------------------------

def test_static_frontend_served(api):
    page = api.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "<title>" in page.text

    for asset in ("/styles.css", "/app.js", "/vendor/chart.umd.js"):
        assert api.get(asset).status_code == 200


# ---------------------------------------------------------------------------
# Coverage ripple (verified mapping)
# ---------------------------------------------------------------------------

def test_mapping_iso42001_cross_reference(api):
    assessment = _create_assessment(api, "Ripple: ISO 42001", framework="iso42001")
    aid = assessment["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "8.2", "status": "implemented"}
    ])

    body = api.get(f"/api/assessments/{aid}/mapping").json()
    assert body["framework"] == "iso42001"
    assert body["summary"]["declared_with_links"] == 1
    assert body["summary"]["total_links"] == 1
    assert body["summary"]["undeclared_related"] == 1

    entry = body["links"][0]
    assert entry["control"]["id"] == "8.2"
    related = entry["related"][0]
    assert related["id"] == "6.1.2"
    assert related["basis"] == "standard_cross_reference"
    # Counterpart is not declared in this assessment, so no status is claimed.
    assert related["status"] is None


def test_mapping_genai_action_links_parent_subcategory(api):
    assessment = _create_assessment(
        api, "Ripple: GenAI action", framework="genai-profile"
    )
    aid = assessment["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "GV-1.1-001", "status": "implemented"}
    ])

    body = api.get(f"/api/assessments/{aid}/mapping").json()
    related = body["links"][0]["related"][0]
    assert related["id"] == "GV-1.1"
    assert related["framework"] == "nist-ai-rmf"
    assert related["basis"] == "structural_parent"
    assert related["status"] is None


def test_mapping_rmf_subcategory_lists_child_actions(api):
    assessment = _create_assessment(
        api, "Ripple: RMF subcategory", framework="nist-ai-rmf"
    )
    aid = assessment["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "GV-1.1", "status": "partial"}
    ])

    body = api.get(f"/api/assessments/{aid}/mapping").json()
    related = body["links"][0]["related"]
    # GV-1.1 has exactly one GenAI Profile action in the shipped catalog.
    assert len(related) == 1
    assert related[0]["id"] == "GV-1.1-001"
    assert related[0]["framework"] == "genai-profile"
    assert related[0]["basis"] == "structural_parent"


def test_mapping_empty_for_framework_without_links(api):
    assessment = _create_assessment(api, "Ripple: no links", framework="iso27001")
    aid = assessment["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.1", "status": "implemented"}
    ])

    body = api.get(f"/api/assessments/{aid}/mapping").json()
    assert body["links"] == []
    assert body["summary"]["declared_with_links"] == 0
    assert body["summary"]["total_links"] == 0


# ---------------------------------------------------------------------------
# Curated cross-framework crosswalk
# ---------------------------------------------------------------------------

def test_crosswalk_rmit_outbound(api):
    """Declaring an RMiT clause surfaces its ISO 27001 counterpart(s)."""
    assessment = _create_assessment(api, "Crosswalk: RMiT", framework="bnm-rmit")
    aid = assessment["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "8.1", "status": "implemented"}
    ])

    body = api.get(f"/api/assessments/{aid}/crosswalk").json()
    assert body["framework"] == "bnm-rmit"
    # JSON turns the tuple pairs into lists.
    assert ["bnm-rmit", "iso27001"] in body["available_pairs"]
    assert body["summary"]["declared_with_matches"] == 1

    entry = body["matches"][0]
    assert entry["control"]["id"] == "8.1"
    link = entry["links"][0]
    assert link["direction"] == "outbound"
    assert link["framework"] == "iso27001"
    assert link["id"] == "A.5.4"
    assert link["rationale"] and link["relationship"] in body["relationship_labels"]
    # Verification status must always be one of the two honest labels; which one
    # applies depends on SME review progress, so we don't pin it here.
    assert link["verification"] in {"candidate", "verified"}


def test_crosswalk_iso_inbound(api):
    """Declaring an ISO control surfaces what RMiT requirement it addresses."""
    assessment = _create_assessment(api, "Crosswalk: ISO inbound", framework="iso27001")
    aid = assessment["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.4", "status": "implemented"}
    ])

    body = api.get(f"/api/assessments/{aid}/crosswalk").json()
    inbound = [l for m in body["matches"] for l in m["links"] if l["direction"] == "inbound"]
    assert any(l["framework"] == "bnm-rmit" and l["id"] == "8.1" for l in inbound)


def test_crosswalk_empty_for_unmapped_control(api):
    assessment = _create_assessment(api, "Crosswalk: unmapped", framework="iso27001")
    aid = assessment["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.2", "status": "implemented"}  # no curated mapping
    ])

    body = api.get(f"/api/assessments/{aid}/crosswalk").json()
    assert body["matches"] == []
    assert body["summary"]["declared_with_matches"] == 0
    assert body["summary"]["total_links"] == 0


# ---------------------------------------------------------------------------
# Derived provisional postures (UICF-style assess-once on a verified pair)
# ---------------------------------------------------------------------------

def test_derive_endpoint_rmit_outbound(api):
    """Declaring an RMiT clause derives its ISO 27001 counterpart posture."""
    assessment = _create_assessment(api, "Derive: RMiT", framework="bnm-rmit")
    aid = assessment["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "8.1", "status": "implemented"}
    ])

    body = api.get(f"/api/assessments/{aid}/derive").json()
    assert body["framework"] == "bnm-rmit"
    assert body["label"] == "Derived provisional posture"
    assert body["disclaimer"]
    deriv = body["derivations"][0]
    assert deriv["direction"] == "outbound"
    assert deriv["derived_framework"] == "iso27001"
    row = next(r for r in deriv["derived_states"] if r["id"] == "A.5.4")
    # 8.1 -> A.5.4 is a partial overlap: implemented without containment caps
    # the derived posture at partial — never presented as full evidence.
    assert row["status"] == "partial"
    assert row["credit"] == "partial"
    assert row["provenance"][0]["control_id"] == "8.1"


def test_derive_endpoint_iso_inbound(api):
    """Declaring an ISO control derives what RMiT requirement it addresses."""
    assessment = _create_assessment(api, "Derive: ISO inbound", framework="iso27001")
    aid = assessment["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.31", "status": "implemented"}
    ])

    body = api.get(f"/api/assessments/{aid}/derive").json()
    deriv = body["derivations"][0]
    assert deriv["direction"] == "inbound"
    assert deriv["derived_framework"] == "bnm-rmit"
    row = next(r for r in deriv["derived_states"] if r["id"] == "11.18")
    # 11.18 -> A.5.31 is subset: declaring the target side fully contains the
    # source control's scope, so the derived posture earns full credit.
    assert row["status"] == "implemented"
    assert row["credit"] == "full"


def test_derive_endpoint_empty_for_unmapped_control(api):
    assessment = _create_assessment(api, "Derive: unmapped", framework="iso27001")
    aid = assessment["id"]
    api.put(f"/api/assessments/{aid}/states", json=[
        {"control_id": "A.5.2", "status": "implemented"}  # no curated mapping
    ])

    body = api.get(f"/api/assessments/{aid}/derive").json()
    assert body["derivations"] == []
    assert body["summary"]["derived_controls"] == 0


def test_derive_ui_wiring(api):
    """Guard the derived-posture panel: markup ids + JS renderer must exist."""
    page = api.get("/").text
    for marker in ('id="derive-hint"', 'id="derive-results"'):
        assert marker in page
    js = api.get("/app.js").text
    assert "renderDerived" in js


# ---------------------------------------------------------------------------
# Compliance dashboard (cross-standard overview + report exports)
# ---------------------------------------------------------------------------

def _compliance_entry(api, aid):
    entries = api.get("/api/compliance").json()["entries"]
    return next(e for e in entries if e["assessment_id"] == aid)


def test_compliance_overview_shape_and_counts(api):
    """Per-assessment entries carry counts, maturity and honest scope labelling."""
    partial = _create_assessment(api, "Compliance: TRM", framework="mas-trm")
    complete = _create_assessment(api, "Compliance: RMiT", framework="bnm-rmit")
    api.put(f"/api/assessments/{partial['id']}/states", json=[
        {"control_id": "3.1", "status": "implemented"},
        {"control_id": "3.2", "status": "partial"},
    ])
    api.put(f"/api/assessments/{complete['id']}/states", json=[
        {"control_id": "8.1", "status": "implemented"},
    ])

    body = api.get("/api/compliance").json()
    assert "generated_at" in body

    pe = _compliance_entry(api, partial["id"])
    assert pe["scope_status"] == "partial"
    assert pe["scope_label"] and pe["scope_detail"]
    assert pe["summary"]["total_controls"] == 64   # TRM subsections + annexes
    assert pe["summary"]["declared"] == 2
    assert pe["summary"]["assessable"] == 2        # neither state is not_applicable
    assert pe["summary"]["by_status"]["implemented"] == 1
    assert pe["summary"]["by_status"]["partial"] == 1
    # Weighted coverage: (1.0 + 0.5) / 2 = 75.0% of the mapped scope.
    assert pe["summary"]["coverage_pct"] == 75.0

    ce = _compliance_entry(api, complete["id"])
    assert ce["scope_status"] == "complete"
    assert ce["summary"]["total_controls"] == 121
    assert ce["summary"]["declared"] == 1

    # Maturity block must carry the keys the radar consumes.
    for e in (pe, ce):
        assert {"total", "assessed", "score", "level", "label"} <= set(e["maturity"])


def test_compliance_iso27001_scope_is_annex_a_only(api):
    """Honest scope: the iso27001 catalog covers Annex A (93), not the whole standard."""
    a = _create_assessment(api, "Compliance: ISO scope", framework="iso27001")
    e = _compliance_entry(api, a["id"])
    assert e["scope_status"] == "partial"
    assert e["summary"]["total_controls"] == 93


def test_compliance_export_endpoints(api):
    # Self-contained: create our own assessment so this test does not depend
    # on another test's ordering.
    _create_assessment(api, "Compliance: export probe", framework="mas-trm")

    csv_resp = api.get("/api/compliance/export.csv")
    assert csv_resp.status_code == 200
    assert csv_resp.headers["content-type"].startswith("text/csv")
    assert "compliance_overview.csv" in csv_resp.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(csv_resp.text)))
    assert rows[0] == compliance_report.CSV_COLUMNS
    # Column 2 is the framework key; the partial-scope flag must ride along.
    trm_rows = [r for r in rows[1:] if r[2] == "mas-trm"]
    assert trm_rows, "mas-trm assessment missing from CSV export"
    assert all(r[5] == "partial" for r in trm_rows)

    pdf_resp = api.get("/api/compliance/export.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert "compliance_overview.pdf" in pdf_resp.headers["content-disposition"]
    assert pdf_resp.content.startswith(b"%PDF-")

    docx_resp = api.get("/api/compliance/export.docx")
    assert docx_resp.status_code == 200
    assert docx_resp.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml")
    assert "compliance_overview.docx" in docx_resp.headers["content-disposition"]
    assert docx_resp.content.startswith(b"PK")  # OOXML ZIP container
    with zipfile.ZipFile(io.BytesIO(docx_resp.content)) as zf:
        assert "word/document.xml" in zf.namelist()


def test_compliance_ui_wiring(api):
    """Guard against half-wired frontend states: tab markup + JS functions must exist."""
    page = api.get("/").text
    assert 'data-tab="compliance"' in page
    assert 'id="tab-compliance"' in page
    js = api.get("/app.js").text
    for fn in ("loadCompliance", "renderComplianceCards", "renderCompRadar", "compDrillDown"):
        assert fn in js


def test_compliance_standard_filter_ui_wiring(api):
    """Guard the per-standard on/off filter: markup ids + JS helpers must exist."""
    page = api.get("/").text
    for marker in ('id="comp-standard-filter"', 'id="comp-standard-chips"'):
        assert marker in page
    js = api.get("/app.js").text
    for fn in ("renderCompStandardFilter", "applyCompFilter", "filteredCompliance"):
        assert fn in js


def test_status_filter_ui_wiring(api):
    """Guard the assessment-detail status filters: markup + JS helpers must exist."""
    page = api.get("/").text
    for marker in ('id="state-filter-row"', 'id="state-filter"', 'id="state-filter-count"',
                   'id="gap-filter-row"', 'id="gap-filter"', 'id="gap-filter-count"'):
        assert marker in page
    js = api.get("/app.js").text
    for fn in ("fillStatusFilter", "applyStatusFilter", "GAP_STATUS_ORDER"):
        assert fn in js


# ---------------------------------------------------------------------------
# Unified view + connection map (catalog-level, cross-framework)
# ---------------------------------------------------------------------------

def test_unified_endpoint(api):
    """Columns mirror source catalogs verbatim; links only from curated crosswalks."""
    payload = api.get("/api/unified").json()

    frameworks = {f["key"] for f in api.get("/api/frameworks").json()}
    columns = {col["framework"]: col for col in payload["columns"]}
    assert set(columns) == frameworks  # every loaded catalog gets exactly one column

    for col in payload["columns"]:
        assert col["control_count"] == len(col["controls"]) > 0
        for control in col["controls"]:
            assert control["id"] and control["statement"]
            assert isinstance(control["group"], str)

    # Every link must resolve to real controls in two loaded columns, and carry
    # a verification status from the crosswalk vocabulary. Deliberately not
    # pinned to counts: the curated file may grow or be re-verified over time.
    for link in payload["links"]:
        assert link["source_framework"] in columns and link["target_framework"] in columns
        src_ids = {c["id"] for c in columns[link["source_framework"]]["controls"]}
        tgt_ids = {c["id"] for c in columns[link["target_framework"]]["controls"]}
        assert link["source_id"] in src_ids, f"unresolved source id {link['source_id']}"
        assert link["target_id"] in tgt_ids, f"unresolved target id {link['target_id']}"
        assert link["verification"] in ("candidate", "verified")
        assert link["relationship"] in payload["relationship_labels"]
        # Every link carries its verification references (possibly empty for
        # candidates) so the row-detail panel can cite sources without guessing.
        assert isinstance(link["verified_against"], list)
        assert all(isinstance(ref, str) for ref in link["verified_against"])

    # The disclaimer must state the no-invented-taxonomy stance.
    assert "no shared taxonomy" in payload["disclaimer"]
    assert "curated crosswalk" in payload["disclaimer"]


def test_connections_endpoint(api):
    """Nodes = all frameworks; edges only from curated crosswalks + structural links."""
    payload = api.get("/api/connections").json()

    frameworks = {f["key"] for f in api.get("/api/frameworks").json()}
    nodes = {node["key"]: node for node in payload["nodes"]}
    assert set(nodes) == frameworks
    for node in payload["nodes"]:
        assert node["control_count"] > 0
        assert node["domain"] in (*payload["domains"], "other")

    kinds = {edge["kind"] for edge in payload["edges"]}
    assert kinds <= {"crosswalk", "structural"}

    # The curated BNM RMiT <-> ISO 27001 crosswalk must appear as one edge whose
    # verification split is internally consistent (verified + candidate == pairs).
    bnm_iso = [e for e in payload["edges"]
               if e["kind"] == "crosswalk" and {e["source"], e["target"]} == {"bnm-rmit", "iso27001"}]
    assert len(bnm_iso) == 1
    edge = bnm_iso[0]
    assert edge["pairs"] > 0
    assert edge["verified"] + edge["candidate"] == edge["pairs"]
    assert sum(edge["relationships"].values()) == edge["pairs"]

    # GenAI Profile -> AI RMF structural edge: engine mirrors catalog parent IDs.
    structural = [e for e in payload["edges"] if e["kind"] == "structural"]
    assert len(structural) == 1
    struct = structural[0]
    assert (struct["source"], struct["target"]) == ("genai-profile", "nist-ai-rmf")
    assert struct["pairs"] > 0 and struct["candidate"] == 0

    # Disclaimer must label domain clusters as presentational, not assessed.
    assert "presentational" in payload["disclaimer"]


def test_unified_connections_ui_wiring(api):
    """Guard against half-wired frontend states: tab markup + JS functions must exist."""
    page = api.get("/").text
    for marker in ('data-tab="unified"', 'id="tab-unified"', 'id="uni-grid"', 'id="uni-search"',
                   'data-tab="connections"', 'id="tab-connections"', 'id="conn-svg"',
                   'id="conn-detail-body"', 'id="conn-edge-table"',
                   # Enhancement round: focus banner, row detail, tooltips, matrix.
                   'id="uni-focus"', 'id="uni-focus-label"',
                   'id="uni-focus-clear"', 'id="uni-detail"', 'id="uni-detail-body"',
                   'id="conn-tooltip"', 'id="matrix-count"', 'id="conn-matrix"'):
        assert marker in page
    js = api.get("/app.js").text
    for fn in ("loadUnified", "renderUnifiedGrid", "applyUniFilter", "ensureTabData",
               "loadConnections", "renderConnGraph", "renderConnDetail", "connLayout",
               "renderUniDetail", "openUnifiedFocus",
               "renderConnMatrix", "showConnTooltip"):
        assert fn in js
    # Edges are curved hit-path SVG (not bare <line>): the invisible wide stroke
    # class must exist in both JS and CSS or hover/click silently breaks.
    assert "conn-edge-hit" in js
    css = api.get("/styles.css").text
    assert ".conn-edge-hit" in css
    # Cross-column ribbon lines were removed deliberately (visual clutter):
    # linked rows are marked by border color + badge instead. Keep them out.
    assert "uni-ribbons" not in page
    assert "renderUniRibbons" not in js
    assert ".uni-ribbon" not in css