"""Renderers for risk-register exports (CSV / PDF / DOCX).

Mirrors soa_report.py conventions: latin-1-safe PDF text via the shared
`_latin1` helper, 14mm margins (182mm usable width), DOCX "Table Grid" style
with Pt(9) body text. Audit content (descriptions, treatment rationales) is
never truncated - it renders in full-width wrapped cells; compact columns are
clipped by measured string width, so nothing that fits is ever cut short.

Honesty constraints carried from engines/risk_export.py (spec §3):
- Undecided treatments render as the literal state label "undecided" in every
  format - hiding them behind blank cells would violate "surfaced, never hidden".
- Unscored residual risks say "(not scored)" in human formats; CSV keeps empty
  cells so nothing can be mistaken for recorded data.
- Missing description/rationale get explicit parenthesised markers in PDF/DOCX.
- The disclaimer appears in every non-CSV format; CSV provenance lives in the
  filename (strictly tabular, no preamble block - same rule as the SoA CSV).
- PDF/DOCX carry a framework-attribution footer (QA FIX-5) when the caller
  supplies catalog provenance for an assessment-scoped export.
"""

import csv
import io

from .compliance_report import _latin1, _now_stamp, _provenance_line

CSV_COLUMNS = [
    "id",
    "title",
    "description",
    "owner",
    "status",
    "inherent_likelihood",
    "inherent_impact",
    "inherent_band",
    "residual_likelihood",
    "residual_impact",
    "residual_band",
    "treatment",
    "treatment_rationale",
    "assessment_id",
    "control_id",
    "created_at",
]

UNDECIDED = "undecided"
NOT_SCORED = "(not scored)"


def render_csv(doc: dict) -> str:
    """Strictly tabular register CSV (spreadsheet-friendly, no preamble block).

    Empty cells for genuinely missing values (description, owner, residual
    scores, rationale, linkage). Treatment NULL renders as the literal state
    label "undecided" - that is the recorded state of the decision (same
    vocabulary as the summary and UI), not a placeholder.
    """
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(CSV_COLUMNS)
    for row in doc["rows"]:
        writer.writerow([
            row["id"],
            row["title"],
            row["description"] or "",
            row["owner"] or "",
            row["status"],
            row["inherent_likelihood"],
            row["inherent_impact"],
            row["inherent_band"],
            row["residual_likelihood"] if row["residual_likelihood"] is not None else "",
            row["residual_impact"] if row["residual_impact"] is not None else "",
            row["residual_band"] or "",
            row["treatment"] or UNDECIDED,
            row["treatment_rationale"] or "",
            row["assessment_id"] if row["assessment_id"] is not None else "",
            row["control_id"] or "",
            row["created_at"],
        ])
    return buf.getvalue()


def _description_text(row: dict) -> str:
    """Human-format description cell with an honest marker when missing."""
    return row["description"] or "(no description recorded)"


def _rationale_text(row: dict) -> str:
    """Human-format rationale cell; undecided is a distinct honest case."""
    if row["treatment"] is None:
        return "(treatment undecided - no rationale recorded)"
    return row["treatment_rationale"] or "(no rationale recorded)"


def _score_text(row: dict, likelihood_key: str, impact_key: str, band_key: str) -> str:
    """Compact score cell: '4x3 High', or the not-scored marker when unscored."""
    if row[band_key] is None:
        return NOT_SCORED
    return f"{row[likelihood_key]}x{row[impact_key]} {row[band_key]}"


def _scope_line(doc: dict) -> str:
    scope = doc.get("scope")
    if scope and scope.get("assessment_id") is not None:
        return f"Scope: risks linked to assessment #{scope['assessment_id']}"
    return "Scope: whole register"


def _summary_text(doc: dict) -> str:
    s = doc["summary"]
    bands = s["by_inherent_band"]
    treatments = s["by_treatment"]
    return (
        f"Risks: {s['total']} total | inherent: {bands['Low']} Low / {bands['Medium']} Medium / "
        f"{bands['High']} High / {bands['Critical']} Critical | treatments: "
        f"mitigate {treatments['mitigate']}, transfer {treatments['transfer']}, "
        f"avoid {treatments['avoid']}, accept {treatments['accept']}, undecided {treatments['undecided']} | "
        f"linked to assessments: {s['linked_to_assessment']} | residual unscored: {s['residual_unscored']}"
    )


def render_pdf(doc: dict, provenance: dict | None = None) -> bytes:
    """Risk register as PDF bytes.

    `provenance` (catalog metadata dict) stamps the attribution footer after
    the disclaimer; None skips it gracefully (QA FIX-5).
    """
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_margin(14)  # usable width is 210 - 28 = 182mm
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    def _fit(text: str, width_mm: float) -> str:
        """Latin-1-safe text clipped to fit width_mm in the PDF's current font.

        Measured with get_string_width rather than a char-count heuristic (same
        as soa_report): content that fits is never truncated; only genuinely
        oversized text gets an ellipsis. Call after set_font.
        """
        text = _latin1(text)
        budget = width_mm - 2  # 1mm padding each side
        if pdf.get_string_width(text) <= budget:
            return text
        clipped = text
        while clipped and pdf.get_string_width(clipped + "...") > budget:
            clipped = clipped[:-1]
        return clipped.rstrip() + "..."

    # Header block.
    pdf.set_font("helvetica", "B", 16)
    pdf.cell(0, 10, _latin1("Risk Register"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 9)
    pdf.cell(0, 6, _latin1(_scope_line(doc)), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, _latin1(f"Generated {doc.get('generated_at', _now_stamp())}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    pdf.set_font("helvetica", "", 9)
    pdf.multi_cell(0, 5, _latin1(_summary_text(doc)), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)
    pdf.set_font("helvetica", "I", 8)
    pdf.multi_cell(0, 4.5, _latin1(doc["disclaimer"]), new_x="LMARGIN", new_y="NEXT")
    footer = _provenance_line(provenance)
    if footer:
        pdf.set_font("helvetica", "", 7)
        pdf.multi_cell(0, 4, _latin1(footer), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    # Per-risk rows: data line + full-width audit text (never clipped).
    widths = [10, 58, 30, 30, 22, 30]  # sums to 180mm <= 182mm usable width
    headers = ["ID", "Title", "Inherent", "Residual", "Treatment", "Owner"]

    def draw_table_header() -> None:
        pdf.set_font("helvetica", "B", 8)
        for h, w in zip(headers, widths):
            pdf.cell(w, 6, _fit(h, w), border=1)
        pdf.ln(6)

    draw_table_header()

    for row in doc["rows"]:
        # Plain cell() does not auto-break pages (fpdf2 only breaks multi_cell),
        # so rows near the page bottom need an explicit break; the column header
        # is repeated on continuation pages. 12mm covers the data row (6mm) plus
        # the first audit line (5mm); longer text wraps via multi_cell's own
        # auto-break (same pattern as soa_report).
        if pdf.will_page_break(12):
            pdf.add_page()
            draw_table_header()
        pdf.set_font("helvetica", "", 8)
        cells = [
            _fit(str(row["id"]), widths[0]),
            _fit(row["title"], widths[1]),
            _fit(_score_text(row, "inherent_likelihood", "inherent_impact", "inherent_band"), widths[2]),
            _fit(_score_text(row, "residual_likelihood", "residual_impact", "residual_band"), widths[3]),
            _fit(row["treatment"] or UNDECIDED, widths[4]),
            _fit(row["owner"] or "", widths[5]),
        ]
        for txt, w in zip(cells, widths):
            pdf.cell(w, 6, txt, border=1)
        pdf.ln(6)
        pdf.set_font("helvetica", "", 8)
        audit = f"Description: {_description_text(row)}\nTreatment rationale: {_rationale_text(row)}"
        pdf.multi_cell(0, 5, _latin1(audit), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)  # row separation (cursor already at left margin via new_x)

    return bytes(pdf.output())


def render_docx(doc: dict, provenance: dict | None = None) -> bytes:
    """Risk register as DOCX bytes.

    `provenance` (catalog metadata dict) stamps the attribution footer after
    the disclaimer paragraph; None skips it gracefully (QA FIX-5).
    """
    from docx import Document
    from docx.shared import Pt

    document = Document()
    document.add_heading("Risk Register", level=0)
    document.add_paragraph(_scope_line(doc))
    document.add_paragraph(f"GRC Automator - generated {doc.get('generated_at', _now_stamp())}")

    document.add_paragraph(_summary_text(doc))
    document.add_paragraph(doc["disclaimer"])
    footer = _provenance_line(provenance)
    if footer:
        para = document.add_paragraph(footer)
        for run in para.runs:
            run.font.size = Pt(8)
            run.font.italic = True

    table = document.add_table(rows=1, cols=8)
    table.style = "Table Grid"
    headers = [
        "ID", "Title", "Inherent", "Residual", "Treatment", "Owner",
        "Description", "Treatment rationale",
    ]
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = h
        for run in cell.paragraphs[0].runs:
            run.font.bold = True
            run.font.size = Pt(9)

    for row in doc["rows"]:
        cells = table.add_row().cells
        values = [
            str(row["id"]),
            row["title"],
            _score_text(row, "inherent_likelihood", "inherent_impact", "inherent_band"),
            _score_text(row, "residual_likelihood", "residual_impact", "residual_band"),
            row["treatment"] or UNDECIDED,
            row["owner"] or "",
            _description_text(row),
            _rationale_text(row),
        ]
        for i, v in enumerate(values):
            cells[i].text = str(v)
            for run in cells[i].paragraphs[0].runs:
                run.font.size = Pt(9)

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()