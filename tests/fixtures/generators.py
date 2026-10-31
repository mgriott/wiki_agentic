"""Generadores de documentos de prueba (no se versionan binarios opacos, §23.1)."""

from __future__ import annotations

from pathlib import Path

INFORME_P1 = (
    "Informe de gestión anual. La facturación consolidada alcanzó 1250 millones durante 2024, "
    "con un margen operativo del 18 por ciento y una plantilla de 3400 empleados."
)
INFORME_P2 = (
    "Perspectivas para el próximo ejercicio: expansión regional, inversión tecnológica de 75 "
    "millones y reducción de costes logísticos estimada en 12 por ciento."
)


def make_pdf(path: Path, pages: tuple[str, ...] = (INFORME_P1, INFORME_P2)) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    pdf = canvas.Canvas(str(path), pagesize=A4)
    for number, text in enumerate(pages, 1):
        pdf.setFont("Helvetica-Bold", 16)
        pdf.drawString(72, 780, f"Sección {number}")
        pdf.setFont("Helvetica", 10)
        y = 750
        line = ""
        for word in text.split():
            if len(line) + len(word) > 85:
                pdf.drawString(72, y, line)
                y -= 14
                line = ""
            line = f"{line} {word}".strip()
        pdf.drawString(72, y, line)
        pdf.showPage()
    pdf.save()
    return path


def make_docx(path: Path) -> Path:
    from docx import Document

    doc = Document()
    doc.add_heading("Informe anual", level=1)
    doc.add_paragraph(INFORME_P1)
    doc.add_heading("Perspectivas", level=2)
    doc.add_paragraph(INFORME_P2)
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Región", "Ventas"
    table.cell(1, 0).text, table.cell(1, 1).text = "Norte", "1250"
    doc.sections[0].header.paragraphs[0].text = "Encabezado confidencial"
    doc.save(str(path))
    return path


def make_xlsx(path: Path) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    ventas = wb.active
    assert ventas is not None
    ventas.title = "Ventas"
    ventas.append(["Región", "Importe", "Variación"])
    ventas.append(["Norte", 1250.5, 0.12])
    ventas.append(["Sur", 980, -0.03])
    costes = wb.create_sheet("Costes")
    costes.append(["Concepto", "Monto"])
    costes.append(["Logística", 75])
    wb.save(str(path))
    return path


def make_pptx(path: Path) -> Path:
    from pptx import Presentation

    prs = Presentation()
    for title, body in [
        ("Resultados 2024", "Facturación consolidada récord"),
        ("Perspectivas", "Expansión regional prevista"),
        ("Cierre", "Gracias por su atención"),
    ]:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
        slide.notes_slide.notes_text_frame.text = f"Nota del orador: {title}"
    prs.save(str(path))
    return path


def make_png(path: Path, text: str = "Factura 2024 total 1250") -> Path:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (480, 120), "white")
    ImageDraw.Draw(image).text((20, 50), text, fill="black")
    image.save(path, format="PNG")
    return path


def make_html(path: Path) -> Path:
    path.write_text(
        "<!DOCTYPE html><html><head><title>T</title><style>p{color:red}</style>"
        "<script>var oculto = 1;</script></head><body><h1>Informe</h1>"
        f"<p>{INFORME_P1}</p></body></html>",
        encoding="utf-8",
    )
    return path
