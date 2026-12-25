"""Renderers for the Compliance dashboard exports (CSV / PDF / DOCX).

The compliance overview payload is a list of per-assessment entries carrying
mapped-scope compliance figures, catalog scope labelling and maturity. These
renderers turn that into downloadable reports. Partial catalog scopes are
labelled in every format so a percentage is never quoted as if the whole
standard were covered — the "Mapped-Scope Compliance %" wording appears
wherever scope_status is partial.
"""

import csv
import io
from datetime import datetime, timezone

CSV_COLUMNS = [
    "assessment_id",
    "name",
    "framework",
    "framework_name",
    "version",
    "scope_status",
    "scope_label",
    "total_controls",
    "declared",
    "unassessed",
    "implemented",
    "partial",
    "planned",
    "not_implemented",
    "not_applicable",
    "assessable",
    "coverage_pct",
    "gap_count",
    "maturity_score",
    "maturity_level",
    "maturity_label",
    "updated_at",
]


def _compliance_label(entry: dict) -> str:
    """Honest label for the headline percentage, per scope status.

    Only an explicit ``complete`` earns the unqualified label; anything else —
    including a missing field — is treated as partial so a hand-built entry can
    never masquerade as whole-standard coverage.
    """
    if entry.get("scope_status") == "complete":
        return "Compliance"
    return "Mapped-Scope Compliance"


def _headline_pct(entry: dict) -> float:
    return entry["summary"]["coverage_pct"]


def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def provenance_from_catalog(catalog) -> dict:
    """Attribution fields from a loaded FrameworkCatalog (QA FIX-5).

    Duck-typed so this module stays free of model imports; the shape matches
    FrameworkCatalog's publisher/version/license/verified_date metadata.
    """
    return {
        "name": getattr(catalog, "name", ""),
        "version": str(getattr(catalog, "version", "") or ""),
        "publisher": getattr(catalog, "publisher", ""),
        "license": getattr(catalog, "license", ""),
        "verified_date": str(getattr(catalog, "verified_date", "") or ""),
    }


def _provenance_line(provenance: dict | None) -> str | None:
    """Build the framework-attribution footer line; None when nothing is recorded.

    QA FIX-5: exports citing framework content must carry citable provenance -
    publisher, version, license and verification date as recorded by the catalog
    loader. Fields appear only when the catalog records them (an incomplete
    catalog never fabricates attribution), and an empty/absent provenance
    returns None so callers skip the footer gracefully.
    """
    if not provenance:
        return None
    parts = []
    name = str(provenance.get("name") or "").strip()
    version = str(provenance.get("version") or "").strip()
    publisher = str(provenance.get("publisher") or "").strip()
    license_ = str(provenance.get("license") or "").strip()
    verified = str(provenance.get("verified_date") or "").strip()
    if not any((name, version, publisher, license_, verified)):
        return None
    head = name or "Framework"
    if version:
        head = f"{head} v{version}"
    parts.append(head)
    if publisher:
        parts.append(publisher)
    if license_:
        parts.append(f"license: {license_}")
    if verified:
        parts.append(f"catalog verified {verified}")
    return "Framework content: " + " · ".join(parts)


def render_csv(entries: list[dict]) -> str:
    """Flat one-row-per-assessment CSV (spreadsheet-friendly, no comments)."""
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(CSV_COLUMNS)
    for e in entries:
        s = e["summary"]
        by = s["by_status"]
        m = e.get("maturity") or {}
        writer.writerow([
            e["assessment_id"],
            e["name"],
            e["framework"],
            e["framework_name"],
            e.get("version", ""),
            # Never default a missing scope_status to "complete" — an unknown
            # scope must not be recorded as whole-standard coverage.
            e.get("scope_status") or "",
            e.get("scope_label", ""),
            s["total_controls"],
            s["declared"],
            s["unassessed"],
            by.get("implemented", 0),
            by.get("partial", 0),
            by.get("planned", 0),
            by.get("not_implemented", 0),
            by.get("not_applicable", 0),
            s["assessable"],
            s["coverage_pct"],
            s["gap_count"],
            m.get("score"),
            m.get("level"),
            m.get("label", ""),
            e.get("updated_at", ""),
        ])
    return buf.getvalue()


# ---------------------------------------------------------------------------
# PDF (fpdf2, core helvetica fonts -> latin-1 safe text)
# ---------------------------------------------------------------------------

_PDF_REPLACEMENTS = {
    "\u2014": "-",  # em dash
    "\u2013": "-",  # en dash
    "\u2018": "'",  # left single quote
    "\u2019": "'",  # right single quote
    "\u201c": '"',  # left double quote
    "\u201d": '"',  # right double quote
    "\u2026": "...",  # ellipsis
    "\u00a0": " ",  # non-breaking space
}


def _latin1(text: str) -> str:
    """Make arbitrary text safe for fpdf2 core (latin-1) fonts."""
    for src, dst in _PDF_REPLACEMENTS.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", errors="replace").decode("latin-1")


def _clip(text: str, max_chars: int) -> str:
    text = _latin1(str(text))
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1] + "..."


def render_pdf(entries: list[dict]) -> bytes:
    """Consolidated compliance report as PDF bytes."""
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_margin(14)  # explicit margins: usable width is 210 - 28 = 182mm
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("helvetica", "B", 16)
    pdf.cell(0, 10, _latin1("GRC Automator - Compliance Overview"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 9)
    pdf.cell(0, 6, _latin1(f"Generated {_now_stamp()}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    if not entries:
        pdf.set_font("helvetica", "", 11)
        pdf.multi_cell(0, 7, "No assessments have been recorded yet.")
        return _finalize(pdf)

    note = (
        "Percentages are computed against the mapped scope of each catalog. "
        "Where a catalog covers only part of its standard, figures are labelled "
        "Mapped-Scope Compliance and the scope is stated explicitly."
    )
    pdf.set_font("helvetica", "I", 9)
    pdf.multi_cell(0, 5, _latin1(note))
    pdf.ln(3)

    # Consolidated table.
    headers = ["Assessment", "Framework", "Scope", "Compliance %", "Met/Assessable", "Gaps", "Maturity"]
    widths = [42, 36, 30, 20, 22, 10, 20]  # sums to 180mm <= 182mm usable width
    pdf.set_font("helvetica", "B", 9)
    for h, w in zip(headers, widths):
        pdf.cell(w, 7, _clip(h, int(w / 1.6)), border=1)
    pdf.ln(7)

    pdf.set_font("helvetica", "", 8)
    for e in entries:
        s = e["summary"]
        m = e.get("maturity") or {}
        scope = "Full" if e.get("scope_status") == "complete" else _clip(e.get("scope_label", "Partial"), 20)
        cells = [
            _clip(e["name"], 28),
            _clip(e["framework_name"], 24),
            scope,
            f"{_headline_pct(e)}%",
            f"{s['by_status'].get('implemented', 0)}/{s['assessable']}",
            str(s["gap_count"]),
            _clip(f"{m.get('label', 'n/a')}", 12),
        ]
        for txt, w in zip(cells, widths):
            pdf.cell(w, 6, txt, border=1)
        pdf.ln(6)
    pdf.ln(4)

    # Per-assessment detail.
    for e in entries:
        s = e["summary"]
        by = s["by_status"]
        m = e.get("maturity") or {}
        label = _compliance_label(e)

        pdf.set_font("helvetica", "B", 12)
        pdf.cell(0, 8, _clip(f"{e['name']} ({e['framework_name']})", 60), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", "", 9)

        if e.get("scope_status") == "complete":
            pdf.set_font("helvetica", "B", 10)
            pdf.cell(0, 6, _clip(f"{label}: {_headline_pct(e)}%", 60), new_x="LMARGIN", new_y="NEXT")
        else:
            pdf.set_font("helvetica", "B", 10)
            pdf.cell(
                0, 6,
                _clip(f"{label}: {_headline_pct(e)}% - scope: {e.get('scope_label', 'partial')}", 80),
                new_x="LMARGIN", new_y="NEXT",
            )

        pdf.set_font("helvetica", "", 9)
        counts = (
            f"Catalog: {s['total_controls']} controls | declared: {s['declared']} | "
            f"assessable: {s['assessable']} | gaps: {s['gap_count']}"
        )
        pdf.cell(0, 6, _latin1(counts), new_x="LMARGIN", new_y="NEXT")
        breakdown = (
            f"implemented {by.get('implemented', 0)}, partial {by.get('partial', 0)}, "
            f"planned {by.get('planned', 0)}, not implemented {by.get('not_implemented', 0)}, "
            f"not applicable {by.get('not_applicable', 0)}"
        )
        pdf.multi_cell(0, 5, _latin1(breakdown))
        # multi_cell(0) parks the cursor at the right margin; reset x before the
        # next full-width cell or fpdf2 finds zero horizontal space.
        pdf.ln(1)
        maturity_line = (
            f"Maturity: level {m.get('level')} ({m.get('label', 'Not assessed')}) - "
            f"{m.get('description', '')}" if m.get("level") is not None
            else "Maturity: not assessed (no declared states)"
        )
        pdf.multi_cell(0, 5, _latin1(maturity_line))
        pdf.ln(1)  # reset x after the full-width cell (see note above)
        detail = e.get("scope_detail") or ""
        if detail and e.get("scope_status") != "complete":
            pdf.set_font("helvetica", "I", 8)
            pdf.multi_cell(0, 4.5, _latin1(f"Scope note: {' '.join(detail.split())}"))
        pdf.ln(3)

    return _finalize(pdf)


def _finalize(pdf) -> bytes:
    """fpdf2 returns a bytearray from output(); hand back immutable bytes."""
    return bytes(pdf.output())


# ---------------------------------------------------------------------------
# DOCX (python-docx)
# ---------------------------------------------------------------------------

def render_docx(entries: list[dict]) -> bytes:
    """Consolidated compliance report as DOCX bytes."""
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    doc.add_heading("Compliance Overview", level=0)
    doc.add_paragraph(f"GRC Automator - generated {_now_stamp()}")
    doc.add_paragraph(
        "Percentages are computed against the mapped scope of each catalog. Where a "
        "catalog covers only part of its standard, figures are labelled Mapped-Scope "
        "Compliance and the scope is stated explicitly."
    )

    if not entries:
        doc.add_paragraph("No assessments have been recorded yet.")
        return _docx_bytes(doc)

    table = doc.add_table(rows=1, cols=6)
    table.style = "Table Grid"
    headers = ["Assessment", "Framework", "Scope", f"{_compliance_label({'scope_status': 'complete'})} % / Mapped-Scope %", "Met/Assessable", "Gaps"]
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = h
        for run in cell.paragraphs[0].runs:
            run.font.bold = True
            run.font.size = Pt(9)

    for e in entries:
        s = e["summary"]
        row = table.add_row().cells
        values = [
            e["name"],
            e["framework_name"],
            # Only an explicit complete scope earns "Full"; anything unknown is
            # shown as its (possibly empty) label, never implied full coverage.
            "Full" if e.get("scope_status") == "complete" else e.get("scope_label", ""),
            f"{_headline_pct(e)}%",
            f"{s['by_status'].get('implemented', 0)}/{s['assessable']}",
            str(s["gap_count"]),
        ]
        for i, v in enumerate(values):
            row[i].text = str(v)
            for run in row[i].paragraphs[0].runs:
                run.font.size = Pt(9)

    doc.add_paragraph()
    for e in entries:
        s = e["summary"]
        by = s["by_status"]
        m = e.get("maturity") or {}
        doc.add_heading(f"{e['name']} - {e['framework_name']}", level=2)
        label = _compliance_label(e)
        if e.get("scope_status") == "complete":
            doc.add_paragraph(f"{label}: {_headline_pct(e)}%")
        else:
            doc.add_paragraph(
                f"{label}: {_headline_pct(e)}% (scope: {e.get('scope_label', 'partial')})"
            )
        doc.add_paragraph(
            f"Catalog: {s['total_controls']} controls | declared: {s['declared']} | "
            f"assessable: {s['assessable']} | gaps: {s['gap_count']}"
        )
        doc.add_paragraph(
            f"Status breakdown: implemented {by.get('implemented', 0)}, partial "
            f"{by.get('partial', 0)}, planned {by.get('planned', 0)}, not implemented "
            f"{by.get('not_implemented', 0)}, not applicable {by.get('not_applicable', 0)}"
        )
        if m.get("level") is not None:
            doc.add_paragraph(
                f"Maturity: level {m['level']} ({m['label']}) - {m.get('description', '')}"
            )
        else:
            doc.add_paragraph("Maturity: not assessed (no declared states)")
        if e.get("scope_status") == "partial" and e.get("scope_detail"):
            doc.add_paragraph(f"Scope note: {' '.join(e['scope_detail'].split())}")

    return _docx_bytes(doc)


def _docx_bytes(doc) -> bytes:
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()