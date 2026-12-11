"""Tiny PDF writer used by every export (question papers, answer keys, worksheets, reports).

Content is described as a list of blocks, e.g. ("h1", "Title"), ("p", "text"),
("list", [...]), ("table", [[...], ...]), ("pagebreak", None). All text is
XML-escaped first: ReportLab paragraphs understand markup, and generated or
uploaded text must never be interpreted as markup.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    KeepTogether,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

Block = tuple[str, Any]

_ss = getSampleStyleSheet()
STYLES = {
    "h1": ParagraphStyle("h1", parent=_ss["Heading1"], fontSize=16, spaceAfter=6),
    "h2": ParagraphStyle("h2", parent=_ss["Heading2"], fontSize=12.5, spaceBefore=8, spaceAfter=4),
    "h3": ParagraphStyle("h3", parent=_ss["Heading3"], fontSize=11, spaceBefore=6, spaceAfter=2),
    "p": ParagraphStyle("p", parent=_ss["BodyText"], fontSize=10, leading=14, spaceAfter=4),
    "small": ParagraphStyle("small", parent=_ss["BodyText"], fontSize=8.5, leading=11,
                            textColor=colors.HexColor("#555555")),
    "quote": ParagraphStyle("quote", parent=_ss["BodyText"], fontSize=9, leading=12, leftIndent=12,
                            textColor=colors.HexColor("#333333"), backColor=colors.HexColor("#f3f4f6"),
                            borderPadding=4, spaceAfter=6),
    "banner": ParagraphStyle("banner", parent=_ss["BodyText"], fontSize=8.5, textColor=colors.HexColor("#b45309")),
}


def _para(text: str, style: str = "p") -> Paragraph:
    return Paragraph(escape(str(text)).replace("\n", "<br/>"), STYLES[style])


def build_pdf(path: Path, blocks: list[Block], footer: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)

    def _decorate(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillGray(0.45)
        canvas.drawString(1.8 * cm, 1.1 * cm, footer[:120])
        canvas.drawRightString(A4[0] - 1.8 * cm, 1.1 * cm, f"Page {doc.page}")
        canvas.restoreState()

    flow: list[Any] = []
    for kind, value in blocks:
        if kind in ("h1", "h2", "h3", "p", "small", "quote", "banner"):
            flow.append(_para(value, kind))
        elif kind == "list":
            flow.append(ListFlowable([ListItem(_para(v), leftIndent=12) for v in value], bulletType="bullet",
                                     start="•", leftIndent=12))
        elif kind == "olist":
            flow.append(ListFlowable([ListItem(_para(v), leftIndent=14) for v in value], bulletType="1",
                                     leftIndent=14))
        elif kind == "table":
            rows = [[_para(c, "small") for c in row] for row in value]
            t = Table(rows, repeatRows=1, hAlign="LEFT")
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5e7eb")),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#9ca3af")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            flow.append(t)
            flow.append(Spacer(1, 6))
        elif kind == "keep":  # a list of blocks kept on one page (e.g. a question with its options)
            flow.append(KeepTogether([_para(v, s) for s, v in value]))
        elif kind == "space":
            flow.append(Spacer(1, float(value or 8)))
        elif kind == "pagebreak":
            flow.append(PageBreak())
        else:
            raise ValueError(f"unknown PDF block kind: {kind}")
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm,
                            topMargin=1.6 * cm, bottomMargin=1.8 * cm, title=str(blocks[0][1]) if blocks else "")
    doc.build(flow, onFirstPage=_decorate, onLaterPages=_decorate)
    return path
