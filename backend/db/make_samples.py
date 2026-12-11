"""Generate demo files in sample_data/ (all synthetic and clearly labelled).

Run:  uv run python -m backend.db.make_samples
Creates one PDF per Physics chapter plus a combined textbook PDF.
"""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from backend.config import PROJECT_ROOT
from backend.db.textbook import TEXTBOOK

SAMPLE_DIR = PROJECT_ROOT / "sample_data"

_styles = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=_styles["Heading1"], fontSize=18, spaceAfter=10)
H2 = ParagraphStyle("h2", parent=_styles["Heading2"], fontSize=13, spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("body", parent=_styles["BodyText"], fontSize=10.5, leading=15, spaceAfter=6)
NOTE = ParagraphStyle("note", parent=_styles["BodyText"], fontSize=8, textColor="#777777")


def _footer(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillGray(0.45)
    canvas.drawString(2 * cm, 1.2 * cm, "EduPilot demo - synthetic Class 10 Physics text (original, not from any textbook)")
    canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
    canvas.restoreState()


def _chapter_flow(number: int, chapter: str) -> list:
    flow: list = [Paragraph(f"Chapter {number}: {chapter}", H1)]
    for heading, paragraphs in TEXTBOOK[chapter]:
        flow.append(Paragraph(heading, H2))
        flow.extend(Paragraph(p, BODY) for p in paragraphs)
    return flow


def build_samples(out_dir: Path = SAMPLE_DIR) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    chapters = list(TEXTBOOK)
    for i, chapter in enumerate(chapters, start=1):
        slug = chapter.split(" -")[0].lower().replace(" ", "_")
        path = out_dir / f"class10_physics_ch{i}_{slug}.pdf"
        doc = SimpleDocTemplate(str(path), pagesize=A4, title=f"Class 10 Physics - {chapter}",
                                topMargin=2 * cm, bottomMargin=2 * cm)
        doc.build(_chapter_flow(i, chapter), onFirstPage=_footer, onLaterPages=_footer)
        paths.append(path)
    combined = out_dir / "class10_physics_textbook_sample.pdf"
    flow: list = [Paragraph("Class 10 Physics - Sample Textbook", H1),
                  Paragraph("Synthetic content generated for the EduPilot AI demonstration.", NOTE), Spacer(1, 12)]
    for i, chapter in enumerate(chapters, start=1):
        flow.extend(_chapter_flow(i, chapter))
        if i < len(chapters):
            flow.append(PageBreak())
    SimpleDocTemplate(str(combined), pagesize=A4, title="Class 10 Physics - Sample Textbook",
                      topMargin=2 * cm, bottomMargin=2 * cm).build(flow, onFirstPage=_footer, onLaterPages=_footer)
    paths.append(combined)
    return paths


if __name__ == "__main__":
    for p in build_samples():
        print("wrote", p.relative_to(PROJECT_ROOT))
