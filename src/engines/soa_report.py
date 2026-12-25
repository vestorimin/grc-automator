"""Renderers for Statement of Applicability exports (CSV / PDF / DOCX).

Mirrors compliance_report.py conventions: latin-1-safe PDF text via the shared
`_latin1` helper, 14mm margins (182mm usable width), DOCX "Table Grid"
style with Pt(9) body text. Audit content (justifications) is never truncated —
it renders in full-width cells that wrap; table cells are clipped by measured
string width, so nothing that fits is ever cut short.

Honesty constraints carried from engines/soa.py:
- Missing justifications render as explicit pending markers, never blank or
  invented text (CSV keeps empty cells so nothing can be mistaken for recorded).
- Pending-decision rows say so; they are never presented as applied/excluded.
- The scope note and disclaimer appear in every non-CSV format.
- PDF/DOCX carry a framework-attribution footer (QA FIX-5) when the caller
  supplies catalog provenance; CSV stays strictly tabular (FIX-6 option b).
"""

import csv
import io

from .compliance_report import _latin1, _now_stamp, _provenance_line

CSV_COLUMNS = [
    "control_id",
    "title",
    "theme",
    "theme_name",
    "applied",
    "implementation_status",
    "justification",
]


def render_csv(doc: dict) -> str:
    """Strictly tabular SoA CSV (spreadsheet-friendly, no preamble block).

    Empty justification -> empty cell: a placeholder string could be mistaken
    for recorded text. Document context lives in the filename.
    """
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(CSV_COLUMNS)
    for row in doc["rows"]:
        writer.writerow([
            row["control_id"],
            row["title"],
            row["theme"] or "",
            row["theme_name"],
            row["applied"],
            row["implementation_status"] or "",
            row["justification"] or "",
        ])
    return buf.getvalue()


def _justification_text(row: dict) -> str:
    """Human-readable justification cell, distinguishing the three honest cases."""
    if row["justification"]:
        return row["justification"]
    if row["applied"] == "pending":
        return "(decision pending - control not declared; no applicability decision recorded)"
    if row["applied"] == "no":
        return "(exclusion justification pending)"
    return "(justification pending)"


def _scope_note_lines(doc: dict) -> list[str]:
    note = doc.get("scope_note")
    if not note:
        return []
    lines = [f"Scope: {note['label']}."]
    if note.get("detail"):
        lines.append(f"{' '.join(note['detail'].split())}")
    return lines


def render_pdf(doc: dict, provenance: dict | None = None) -> bytes:
    """Statement of Applicability as PDF bytes.

    `provenance` (catalog metadata dict) stamps the attribution footer after
    the disclaimer; None skips it gracefully (QA FIX-5).
    """
    from fpdf import FPDF

    assessment = doc["assessment"]
    pdf = FPDF()
    pdf.set_margin(14)  # usable width is 210 - 28 = 182mm
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    def _fit(text: str, width_mm: float) -> str:
        """Latin-1-safe text clipped to fit width_mm in the PDF's current font.

        Measured with get_string_width rather than a char-count heuristic, so
        content that fits is never truncated (e.g. "Implementation status"
        measures 30mm in a 32mm column); only genuinely oversized text gets an
        ellipsis. Call after set_font - string widths are font-dependent.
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
    pdf.cell(0, 10, _latin1("Statement of Applicability"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 9)
    pdf.cell(
        0, 6,
        _latin1(f"Assessment: {assessment['name']} | {doc['framework_name']} v{doc['framework_version']}"),
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.cell(0, 6, _latin1(f"Generated {doc.get('generated_at', _now_stamp())}"), new_x="LMARGIN", new_y="NEXT")
    for line in _scope_note_lines(doc):
        pdf.set_font("helvetica", "I", 9)
        # new_x/new_y park the cursor at the left margin after each line:
        # multi_cell alone leaves x at the right margin, so a following line
        # would have zero available width and raise FPDFException.
        pdf.multi_cell(0, 5, _latin1(line), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    s = doc["summary"]
    pdf.set_font("helvetica", "", 9)
    pdf.multi_cell(
        0, 5,
        _latin1(
            f"Controls: {s['total_controls']} total | applied: {s['applied']} | "
            f"excluded: {s['excluded']} | decisions pending: {s['pending_decision']} | "
            f"inclusion justifications missing: {s['justification_missing']}"
        ),
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.ln(1)
    pdf.set_font("helvetica", "I", 8)
    pdf.multi_cell(0, 4.5, _latin1(doc["disclaimer"]), new_x="LMARGIN", new_y="NEXT")
    footer = _provenance_line(provenance)
    if footer:
        pdf.set_font("helvetica", "", 7)
        pdf.multi_cell(0, 4, _latin1(footer), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    # Per-control rows: data line + full-width justification (never clipped).
    widths = [20, 96, 24, 32]  # sums to 172mm <= 182mm usable width
    headers = ["Control", "Title", "Applied", "Implementation status"]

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
        # the first justification line (5mm); longer justifications are wrapped
        # by multi_cell's own auto-break.
        if pdf.will_page_break(12):
            pdf.add_page()
            draw_table_header()
        pdf.set_font("helvetica", "", 8)
        cells = [
            _fit(row["control_id"], widths[0]),
            _fit(row["title"], widths[1]),
            _fit(row["applied"], widths[2]),
            _fit(row["implementation_status"] or "n/a", widths[3]),
        ]
        for txt, w in zip(cells, widths):
            pdf.cell(w, 6, txt, border=1)
        pdf.ln(6)
        pdf.set_font("helvetica", "", 8)
        pdf.multi_cell(0, 5, _latin1(_justification_text(row)), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)  # row separation (cursor already at left margin via new_x)

    return bytes(pdf.output())


def render_docx(doc: dict, provenance: dict | None = None) -> bytes:
    """Statement of Applicability as DOCX bytes.

    `provenance` (catalog metadata dict) stamps the attribution footer after
    the disclaimer paragraph; None skips it gracefully (QA FIX-5).
    """
    from docx import Document
    from docx.shared import Pt

    assessment = doc["assessment"]
    document = Document()
    document.add_heading("Statement of Applicability", level=0)
    document.add_paragraph(
        f"Assessment: {assessment['name']} | {doc['framework_name']} v{doc['framework_version']}"
    )
    document.add_paragraph(f"GRC Automator - generated {doc.get('generated_at', _now_stamp())}")
    for line in _scope_note_lines(doc):
        document.add_paragraph(line)

    s = doc["summary"]
    document.add_paragraph(
        f"Controls: {s['total_controls']} total | applied: {s['applied']} | "
        f"excluded: {s['excluded']} | decisions pending: {s['pending_decision']} | "
        f"inclusion justifications missing: {s['justification_missing']}"
    )
    document.add_paragraph(doc["disclaimer"])
    footer = _provenance_line(provenance)
    if footer:
        para = document.add_paragraph(footer)
        for run in para.runs:
            run.font.size = Pt(8)
            run.font.italic = True

    table = document.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    headers = ["Control", "Title", "Applied", "Implementation status", "Justification"]
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = h
        for run in cell.paragraphs[0].runs:
            run.font.bold = True
            run.font.size = Pt(9)

    for row in doc["rows"]:
        cells = table.add_row().cells
        values = [
            row["control_id"],
            row["title"],
            row["applied"],
            row["implementation_status"] or "n/a",
            _justification_text(row),
        ]
        for i, v in enumerate(values):
            cells[i].text = str(v)
            for run in cells[i].paragraphs[0].runs:
                run.font.size = Pt(9)

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()