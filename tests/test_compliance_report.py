"""Unit tests for the Compliance export renderers (CSV / PDF / DOCX).

The critical invariant: a partial catalog scope is NEVER presented as a
whole-standard percentage. `_compliance_label` drives that wording, and every
renderer must carry the scope labelling through to the output file.
"""

import csv
import io
import zipfile

from src.engines import compliance_report


def _entry(scope_status="complete", scope_label=None, coverage=50.0):
    """Minimal entry matching the shape `_compliance_entries` produces."""
    return {
        "assessment_id": 1,
        "name": "Test assessment",
        "framework": "test-fw",
        "framework_name": "Test Framework",
        "version": "1.0",
        "scope_status": scope_status,
        "scope_label": scope_label or ("Whole standard" if scope_status == "complete" else "Annex A only"),
        "scope_detail": None,
        "summary": {
            "total_controls": 10,
            "declared": 4,
            "unassessed": 6,
            "by_status": {"implemented": 2, "partial": 1, "planned": 1,
                          "not_implemented": 0, "not_applicable": 0},
            "assessable": 4,
            "coverage_pct": coverage,
            "gap_count": 3,
        },
        "maturity": {"total": 10, "assessed": 4, "score": 0.45, "level": 2,
                     "label": "Developing", "description": ""},
        "updated_at": "2026-12-22T00:00:00+00:00",
    }


def test_label_partial_vs_complete():
    assert compliance_report._compliance_label({"scope_status": "partial"}) == "Mapped-Scope Compliance"
    assert compliance_report._compliance_label({"scope_status": "complete"}) == "Compliance"
    # Missing scope_status is treated as partial: an unknown scope must never
    # masquerade as whole-standard coverage (honesty invariant).
    assert compliance_report._compliance_label({}) == "Mapped-Scope Compliance"


def test_csv_header_and_scope_columns():
    out = compliance_report.render_csv([_entry("partial"), _entry("complete")])
    rows = list(csv.reader(io.StringIO(out)))
    assert rows[0] == compliance_report.CSV_COLUMNS

    idx = {name: i for i, name in enumerate(compliance_report.CSV_COLUMNS)}
    partial_row = next(r for r in rows[1:] if r[idx["scope_status"]] == "partial")
    complete_row = next(r for r in rows[1:] if r[idx["scope_status"]] == "complete")

    assert partial_row[idx["coverage_pct"]] == "50.0"
    assert partial_row[idx["assessable"]] == "4"
    assert partial_row[idx["implemented"]] == "2"
    assert complete_row[idx["scope_label"]] == "Whole standard"


def test_pdf_is_valid_pdf_bytes():
    data = compliance_report.render_pdf([_entry("partial")])
    assert data.startswith(b"%PDF-")
    assert len(data) > 1000  # a real document, not an empty stub


def test_docx_is_zip_with_labelled_content():
    data = compliance_report.render_docx([_entry("partial", scope_label="Annex A only")])
    assert data.startswith(b"PK")  # OOXML is a ZIP container
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        doc_xml = zf.read("word/document.xml")
    # The mapped-scope wording and the explicit scope label must survive into
    # the document body, not just the generic header note.
    assert "Mapped-Scope Compliance" in doc_xml.decode("utf-8")
    assert "Annex A only" in doc_xml.decode("utf-8")


def test_renderers_handle_empty_entry_list():
    assert compliance_report.render_csv([]).strip().startswith("assessment_id")
    assert compliance_report.render_pdf([]).startswith(b"%PDF-")
    assert compliance_report.render_docx([]).startswith(b"PK")