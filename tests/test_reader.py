"""
Unit tests for read_file_text() — Proof Unit 2.

Tests every supported format:
  .txt, .csv, .json  — plain text
  .pdf               — pdfplumber text-layer extraction
  .docx              — python-docx
  .xlsx              — openpyxl
  .pptx              — python-pptx
  .doc               — LibreOffice headless (mocked when absent)
  .png .tiff .bmp    — pytesseract OCR (mocked when Tesseract absent)

Graceful-skip tests use monkeypatching to simulate missing system deps.

Run: uv run pytest tests/test_reader.py -v
"""

from pathlib import Path
from unittest.mock import patch

import pytest

from scanmenow.walker.reader import read_file_text

FIXTURES = Path(__file__).parent / "fixtures"


# ---------------------------------------------------------------------------
# Plain text formats
# ---------------------------------------------------------------------------

def test_read_txt() -> None:
    """TXT file returns non-empty text containing expected content."""
    text = read_file_text(FIXTURES / "sample.txt")
    assert len(text) > 0
    assert "John Smith" in text


def test_read_csv() -> None:
    """CSV file returns non-empty text containing header and data rows."""
    text = read_file_text(FIXTURES / "sample.csv")
    assert len(text) > 0
    assert "jane@example.com" in text


def test_read_json() -> None:
    """JSON file returns non-empty text containing expected values."""
    text = read_file_text(FIXTURES / "sample.json")
    assert len(text) > 0
    assert "alice@hospital.org" in text


# ---------------------------------------------------------------------------
# Office document formats
# ---------------------------------------------------------------------------

def test_read_docx() -> None:
    """DOCX file returns non-empty text containing document content."""
    text = read_file_text(FIXTURES / "sample.docx")
    assert len(text) > 0
    assert "Carol White" in text


def test_read_xlsx() -> None:
    """XLSX file returns non-empty text containing cell content."""
    text = read_file_text(FIXTURES / "sample.xlsx")
    assert len(text) > 0
    assert "david@hospital.org" in text


def test_read_pptx() -> None:
    """PPTX file returns non-empty text containing slide content."""
    text = read_file_text(FIXTURES / "sample.pptx")
    assert len(text) > 0
    assert "Eve Martin" in text


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def test_read_pdf_returns_string() -> None:
    """PDF file returns a string (possibly empty for the minimal fixture)."""
    text = read_file_text(FIXTURES / "sample.pdf")
    assert isinstance(text, str)


# ---------------------------------------------------------------------------
# Image formats (OCR via Tesseract)
# ---------------------------------------------------------------------------

def test_read_png_with_tesseract(tmp_path: Path) -> None:
    """PNG file is processed by pytesseract and returns a string."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (400, 60), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((10, 10), "test content", fill="black")
    png = tmp_path / "test.png"
    img.save(str(png))

    text = read_file_text(png)
    assert isinstance(text, str)


def test_read_tiff_returns_string() -> None:
    """TIFF file is processed (fixture exists); returns a string."""
    text = read_file_text(FIXTURES / "sample.tiff")
    assert isinstance(text, str)


def test_read_bmp_returns_string() -> None:
    """BMP file is processed (fixture exists); returns a string."""
    text = read_file_text(FIXTURES / "sample.bmp")
    assert isinstance(text, str)


# ---------------------------------------------------------------------------
# Graceful-skip: Tesseract absent
# ---------------------------------------------------------------------------

def test_image_graceful_skip_when_tesseract_absent(tmp_path: Path) -> None:
    """
    When Tesseract is not available, read_file_text returns "" for image files
    and logs a WARNING. The scan must continue — this is not an exception.
    """
    from PIL import Image
    img = Image.new("RGB", (10, 10), color="white")
    png = tmp_path / "test.png"
    img.save(str(png))

    with patch("scanmenow.walker.reader._tesseract_available", return_value=False):
        text = read_file_text(png)

    assert text == ""


def test_tiff_graceful_skip_when_tesseract_absent(tmp_path: Path) -> None:
    """TIFF returns '' when Tesseract is absent."""
    from PIL import Image
    img = Image.new("RGB", (10, 10), color="white")
    tiff = tmp_path / "test.tiff"
    img.save(str(tiff))

    with patch("scanmenow.walker.reader._tesseract_available", return_value=False):
        text = read_file_text(tiff)

    assert text == ""


def test_bmp_graceful_skip_when_tesseract_absent(tmp_path: Path) -> None:
    """BMP returns '' when Tesseract is absent."""
    from PIL import Image
    img = Image.new("RGB", (10, 10), color="white")
    bmp = tmp_path / "test.bmp"
    img.save(str(bmp))

    with patch("scanmenow.walker.reader._tesseract_available", return_value=False):
        text = read_file_text(bmp)

    assert text == ""


# ---------------------------------------------------------------------------
# Graceful-skip: LibreOffice absent
# ---------------------------------------------------------------------------

def test_doc_graceful_skip_when_libreoffice_absent(tmp_path: Path) -> None:
    """
    When LibreOffice is not available, read_file_text returns "" for .doc files
    and logs a WARNING. The scan must continue — this is not an exception.
    """
    doc_file = tmp_path / "legacy.doc"
    doc_file.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")  # OLE magic bytes

    with patch("scanmenow.walker.reader._libreoffice_available", return_value=False):
        text = read_file_text(doc_file)

    assert text == ""


# ---------------------------------------------------------------------------
# Unsupported extension
# ---------------------------------------------------------------------------

def test_unsupported_extension_returns_empty(tmp_path: Path) -> None:
    """An unsupported file extension logs a warning and returns ''."""
    f = tmp_path / "file.xyz"
    f.write_text("some content")
    text = read_file_text(f)
    assert text == ""
