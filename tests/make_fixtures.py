"""
Helper script — generates binary test fixtures (DOCX, XLSX, PPTX, PDF, PNG).
Run once: uv run python tests/make_fixtures.py

The generated files are committed to the repo under tests/fixtures/.
"""

from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURES.mkdir(exist_ok=True)


def make_docx() -> None:
    import docx
    doc = docx.Document()
    doc.add_paragraph("Patient: Carol White")
    doc.add_paragraph("DOB: 1990-07-22")
    doc.add_paragraph("Email: carol@clinic.org")
    doc.save(str(FIXTURES / "sample.docx"))
    print("Created sample.docx")


def make_xlsx() -> None:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Patients"
    ws.append(["Name", "Email", "Phone"])
    ws.append(["David Lee", "david@hospital.org", "555-111-2222"])
    wb.save(str(FIXTURES / "sample.xlsx"))
    print("Created sample.xlsx")


def make_pptx() -> None:
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    slide_layout = prs.slide_layouts[1]
    slide = prs.slides.add_slide(slide_layout)
    slide.shapes.title.text = "Patient Summary"
    slide.placeholders[1].text = "Name: Eve Martin\nSSN: 987-65-4321\nEmail: eve@clinic.net"
    prs.save(str(FIXTURES / "sample.pptx"))
    print("Created sample.pptx")


def make_pdf() -> None:
    """Create a minimal text-layer PDF using reportlab if available,
    otherwise write a tiny valid PDF by hand."""
    out = FIXTURES / "sample.pdf"
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas
        c = canvas.Canvas(str(out), pagesize=letter)
        c.setFont("Helvetica", 12)
        c.drawString(72, 720, "Patient: Frank Green")
        c.drawString(72, 700, "MRN: MRN-00077")
        c.drawString(72, 680, "Email: frank@hospital.org")
        c.save()
        print("Created sample.pdf (reportlab)")
    except ImportError:
        # Hand-crafted minimal valid PDF with text stream
        pdf_bytes = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj
4 0 obj<</Length 72>>
stream
BT /F1 12 Tf 72 720 Td (Patient: Frank Green MRN: MRN-00077) Tj ET
endstream
endobj
5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj
xref
0 6
0000000000 65535 f
0000000009 00000 n
0000000058 00000 n
0000000115 00000 n
0000000266 00000 n
0000000390 00000 n
trailer<</Size 6/Root 1 0 R>>
startxref
470
%%EOF"""
        out.write_bytes(pdf_bytes)
        print("Created sample.pdf (minimal hand-crafted)")


def make_png() -> None:
    """Create a tiny PNG with text using Pillow."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (400, 100), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((10, 10), "Patient: Grace Hall\nEmail: grace@clinic.org", fill="black")
    img.save(str(FIXTURES / "sample.png"))
    print("Created sample.png")


def make_tiff() -> None:
    """Create a TIFF fixture (same path as PNG, different format)."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (400, 100), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((10, 10), "Lab result: MRN-00013 DOB: 1965-04-20", fill="black")
    img.save(str(FIXTURES / "sample.tiff"))
    print("Created sample.tiff")


def make_bmp() -> None:
    """Create a BMP fixture."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (400, 100), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((10, 10), "Consent form: patient Henry Fox SSN: 111-22-3333", fill="black")
    img.save(str(FIXTURES / "sample.bmp"))
    print("Created sample.bmp")


if __name__ == "__main__":
    make_docx()
    make_xlsx()
    make_pptx()
    make_pdf()
    make_png()
    make_tiff()
    make_bmp()
    print("All fixtures created in", FIXTURES)
