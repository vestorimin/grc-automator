"""Renderers for corrective-action exports (CSV / PDF / DOCX).

Mirrors risk_report.py conventions: latin-1-safe PDF text via the shared
`_latin1` helper, 14mm margins (182mm usable width), measured `_fit` clipping,
DOCX "Table Grid" style with Pt(9) body text. Audit content (descriptions) is
never truncated - it renders in full-width wrapped sub-cells; compact columns
are clipped by measured string width, so nothing that fits is ever cut short.

Honesty constraints carried from engines/corrective_actions.py (spec §3):
- `overdue` is a computed field, deterministic from two recorded fields
  (due_date, status); CSV carries it as literal true/false, human formats show
  the " (overdue)" suffix on the Due cell. The derivation is stated in the
  disclaimer and spec, so any reviewer can recompute it.
- Missing owner/due/description get explicit parenthesised markers in PDF/DOCX;
  CSV keeps empty cells so nothing can be mistaken for recorded data.
- Completed/cancelled actions never carry the overdue marker however old their
  due date - the flag reflects pending work only.
- The disclaimer appears in every non-CSV format; CSV provenance lives in the
  filename (strictly tabular, no preamble block - same rule as the SoA and
  register CSVs).
- PDF/DOCX carry a framework-attribution footer (QA FIX-5) when the caller
  supplies catalog provenance for an assessment-scoped export.

PDF column widths deviate from the spec's proposal for the Due column with
measured justification (spec §6.2 implementation note): "YYYY-MM-DD (overdue)"
measures 27.29mm at Pt(8), so a 22mm Due column (20mm budget) would clip the
honest overdue marker under _fit. Due is 30mm (28mm budget >= 27.29mm); Risk
absorbs the difference. The sum stays 180mm <= 182mm usable width.
"""

import csv
import io

from .compliance_report import _latin1, _now_stamp, _provenance_line

CSV_COLUMNS = [
    "id",
    "risk_id",
    "risk_title",
    "title",
    "description",
    "owner",
    "due_date",
    "status",
    "overdue",
    "source_assessment_id",
    "source_control_id",
    "created_at",
]

NO_OWNER = "(no owner recorded)"
NO_DUE = "(no due date set)"
NO_DESCRIPTION = "(no description recorded)"
NONE_DUE = "(none)"
OVERDUE_SUFFIX = " (overdue)"


def render_csv(doc: dict) -> str:
    """Strictly tabular action CSV (spreadsheet-friendly, no preamble block).

    Empty cells for genuinely missing values (description, owner, due date,
    linkage). `overdue` is the literal string true/false - a computed field with
    the same standing as inherent_band in the register CSV: derived from recorded
    data, documented, recomputable. No marker text here; empty means nothing
    recorded (v0.8.0 rule 5).
    """
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(CSV_COLUMNS)
    for row in doc["rows"]:
        writer.writerow([
            row["id"],
            row["risk_id"],
            row["risk_title"],
            row["title"],
            row["description"] or "",
            row["owner"] or "",
            row["due_date"] or "",
            row["status"],
            "true" if row["overdue"] else "false",
            row["source_assessment_id"] if row["source_assessment_id"] is not None else "",
            row["source_control_id"] or "",
            row["created_at"],
        ])
    return buf.getvalue()


def _due_cell(row: dict, missing: str = NONE_DUE) -> str:
    """Compact Due cell: ISO date, or the `missing` marker; overdue appends the suffix.

    PDF passes the default (none) because its sub-cell already carries the full
    marker vocabulary; DOCX has no sub-cell, so it passes NO_DUE to keep the
    spec §6.3 promise that missing fields carry honest markers in every column.
    Never clipped in practice - the widest possible content ("YYYY-MM-DD
    (overdue)") measures 27.29mm at Pt(8), inside the PDF Due column's budget.
    """
    if row["due_date"]:
        return row["due_date"] + (OVERDUE_SUFFIX if row["overdue"] else "")
    return missing


def _subcell_text(row: dict) -> str:
    """Full-width PDF sub-cell: honest markers for missing fields, then description.

    Each marker appears only when the field is missing, so a fully recorded row
    reads as just its description; e.g. "(no owner recorded) · (no due date set)
    · <description>". The separator is U+00B7 (latin-1 safe).
    """
    parts = []
    if not row["owner"]:
        parts.append(NO_OWNER)
    if not row["due_date"]:
        parts.append(NO_DUE)
    parts.append(row["description"] or NO_DESCRIPTION)
    return " · ".join(parts)


def _scope_line(doc: dict) -> str:
    scope = doc.get("scope")
    if scope and scope.get("assessment_id") is not None:
        return f"Scope: actions linked to assessment #{scope['assessment_id']}"
    return "Scope: all corrective actions"


def _summary_text(doc: dict) -> str:
    s = doc["summary"]
    by = s["by_status"]
    return (
        f"Actions: {s['total']} total | open {by['open']} / in progress {by['in_progress']} / "
        f"completed {by['completed']} / cancelled {by['cancelled']} | "
        f"overdue {s['overdue']} | no due date {s['without_due_date']}"
    )


def render_pdf(doc: dict, provenance: dict | None = None) -> bytes:
    """Corrective actions as PDF bytes.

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
        as risk_report): content that fits is never truncated; only genuinely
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

    # Header block (same layout as the SoA / risk-register headers).
    pdf.set_font("helvetica", "B", 16)
    pdf.cell(0, 10, _latin1("Corrective Actions"), new_x="LMARGIN", new_y="NEXT")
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

    # Per-action rows: data line + full-width audit text (never clipped).
    # Widths sum to 180mm <= 182mm usable. Due is 30mm so the measured widest
    # content "YYYY-MM-DD (overdue)" (27.29mm at Pt(8)) is never clipped - the
    # honest overdue marker must survive _fit (spec §6.2 implementation note).
    widths = [10, 40, 50, 26, 30, 24]
    headers = ["ID", "Risk", "Action", "Owner", "Due", "Status"]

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
        # auto-break (same pattern as risk_report).
        if pdf.will_page_break(12):
            pdf.add_page()
            draw_table_header()
        pdf.set_font("helvetica", "", 8)
        cells = [
            _fit(str(row["id"]), widths[0]),
            _fit(row["risk_title"], widths[1]),
            _fit(row["title"], widths[2]),
            _fit(row["owner"] or "", widths[3]),
            _fit(_due_cell(row), widths[4]),
            _fit(row["status"], widths[5]),
        ]
        for txt, w in zip(cells, widths):
            pdf.cell(w, 6, txt, border=1)
        pdf.ln(6)
        pdf.set_font("helvetica", "", 8)
        pdf.multi_cell(0, 5, _latin1(_subcell_text(row)), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)  # row separation (cursor already at left margin via new_x)

    return bytes(pdf.output())


def render_docx(doc: dict, provenance: dict | None = None) -> bytes:
    """Corrective actions as DOCX bytes.

    `provenance` (catalog metadata dict) stamps the attribution footer after
    the disclaimer paragraph; None skips it gracefully (QA FIX-5).
    """
    from docx import Document
    from docx.shared import Pt

    document = Document()
    document.add_heading("Corrective Actions", level=0)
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

    table = document.add_table(rows=1, cols=7)
    table.style = "Table Grid"
    headers = ["ID", "Risk", "Action", "Owner", "Due", "Status", "Description"]
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = h
        for run in cell.paragraphs[0].runs:
            run.font.bold = True
            run.font.size = Pt(9)

    for row in doc["rows"]:
        cells = table.add_row().cells
        # DOCX has no sub-cell, so every column stands alone: missing fields
        # carry their own honest marker (same vocabulary as the PDF), never a
        # blank that could be mistaken for "shown but empty".
        values = [
            str(row["id"]),
            row["risk_title"],
            row["title"],
            row["owner"] or NO_OWNER,
            _due_cell(row, missing=NO_DUE),
            row["status"],
            row["description"] or NO_DESCRIPTION,
        ]
        for i, v in enumerate(values):
            cells[i].text = str(v)
            for run in cells[i].paragraphs[0].runs:
                run.font.size = Pt(9)

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()