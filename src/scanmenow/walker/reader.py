"""
Multi-format file reader — public API: read_file_text(path) -> str

This is a hard architectural contract (Task D Contract 2). Task C benchmark runner
imports read_file_text() directly. Any change to extraction libraries or behaviour
must be coordinated with corpus regeneration to keep golden-finding offsets valid.

Supported formats and extraction tools:
  .txt, .csv, .json  — plain text (read as UTF-8 with fallback)
  .pdf               — pdfplumber (text layer); fallback to pytesseract OCR
  .docx              — python-docx
  .xlsx              — openpyxl
  .pptx              — python-pptx
  .doc               — LibreOffice headless subprocess (LIBREOFFICE_CMD env var)
  .png .jpg .jpeg
  .tiff .tif
  .bmp .gif          — pytesseract OCR (TESSERACT_CMD env var)

Graceful-skip contract:
  - If Tesseract binary is absent, image/OCR formats log WARNING and return "".
  - If LibreOffice binary is absent, .doc files log WARNING and return "".
  - Both allow the scan to continue; affected files are counted as skipped.
  - For all other unrecoverable errors, the exception propagates to the caller.
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# System dependency path resolution
# ---------------------------------------------------------------------------

_TESSERACT_DEFAULT_WIN = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
_TESSERACT_DEFAULT_LINUX = "tesseract"

_LIBREOFFICE_DEFAULT_WIN = r"C:\Program Files\LibreOffice\program\soffice.exe"
_LIBREOFFICE_DEFAULT_LINUX = "soffice"


def _tesseract_cmd() -> str:
    """Return the Tesseract binary path from env var or platform default."""
    env = os.getenv("TESSERACT_CMD")
    if env:
        return env
    if os.name == "nt":
        return _TESSERACT_DEFAULT_WIN
    return _TESSERACT_DEFAULT_LINUX


def _libreoffice_cmd() -> str:
    """Return the LibreOffice binary path from env var or platform default."""
    env = os.getenv("LIBREOFFICE_CMD")
    if env:
        return env
    if os.name == "nt":
        return _LIBREOFFICE_DEFAULT_WIN
    return _LIBREOFFICE_DEFAULT_LINUX


def _tesseract_available() -> bool:
    """Return True if the Tesseract binary is accessible."""
    cmd = _tesseract_cmd()
    p = Path(cmd)
    if p.is_absolute():
        return p.exists()
    # Relative / PATH-based: try running it
    try:
        subprocess.run(
            [cmd, "--version"],
            capture_output=True,
            timeout=5,
        )
        return True
    except (FileNotFoundError, OSError):
        return False


def _libreoffice_available() -> bool:
    """Return True if the LibreOffice binary is accessible."""
    cmd = _libreoffice_cmd()
    p = Path(cmd)
    if p.is_absolute():
        return p.exists()
    try:
        subprocess.run(
            [cmd, "--version"],
            capture_output=True,
            timeout=5,
        )
        return True
    except (FileNotFoundError, OSError):
        return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def read_file_text(path: Path) -> str:
    """
    Extract plain text from a file at `path`.

    This is the stable public interface consumed by:
    - FileSystemWalker (via scanner.py)
    - Task C benchmark runner (direct import)

    Returns:
        Extracted text as a str. Returns "" (empty string) on graceful skip
        (missing Tesseract for image files, missing LibreOffice for .doc files).

    Raises:
        For all other unrecoverable errors (corrupt file, permission denied, etc.)
        the exception propagates to the caller.
    """
    suffix = path.suffix.lower()

    if suffix in {".txt", ".csv", ".json"}:
        return _read_text(path)
    elif suffix == ".pdf":
        return _read_pdf(path)
    elif suffix == ".docx":
        return _read_docx(path)
    elif suffix == ".xlsx":
        return _read_xlsx(path)
    elif suffix == ".pptx":
        return _read_pptx(path)
    elif suffix == ".doc":
        return _read_doc(path)
    elif suffix in {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".gif"}:
        return _read_image(path)
    else:
        log.warning("read_file_text: unsupported extension %s — skipping %s", suffix, path)
        return ""


# ---------------------------------------------------------------------------
# Format handlers
# ---------------------------------------------------------------------------

def _read_text(path: Path) -> str:
    """Read plain-text formats (TXT, CSV, JSON) as UTF-8 with latin-1 fallback."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1")


def _read_pdf(path: Path) -> str:
    """
    Extract text from a PDF using pdfplumber (text-layer PDFs).

    pdfplumber is the authoritative PDF extractor for this project — it matches
    what Task H corpus generation uses. Do not substitute pdfminer.six; offsets
    would drift and benchmark accuracy would degrade.

    For scanned PDFs with no text layer, pdfplumber returns empty strings per page.
    Falls back to pytesseract OCR if text layer is absent and Tesseract is available.
    """
    import pdfplumber  # noqa: PLC0415

    pages: list[str] = []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            pages.append(text)

    full_text = "\n".join(pages)

    # If pdfplumber returned nothing, try OCR via pdf2image + pytesseract
    if not full_text.strip():
        full_text = _read_pdf_ocr(path)

    return full_text


def _read_pdf_ocr(path: Path) -> str:
    """OCR fallback for scanned PDFs with no text layer."""
    if not _tesseract_available():
        log.warning(
            "Tesseract not found at '%s' — skipping OCR for scanned PDF: %s",
            _tesseract_cmd(),
            path,
        )
        return ""

    try:
        import pytesseract  # noqa: PLC0415
        from pdf2image import convert_from_path  # noqa: PLC0415

        pytesseract.pytesseract.tesseract_cmd = _tesseract_cmd()
        images = convert_from_path(str(path))
        return "\n".join(pytesseract.image_to_string(img) for img in images)
    except Exception as exc:
        log.warning("OCR failed for scanned PDF %s: %s", path, exc)
        return ""


def _read_docx(path: Path) -> str:
    """Extract text from a .docx file using python-docx."""
    import docx  # noqa: PLC0415

    doc = docx.Document(str(path))
    return "\n".join(para.text for para in doc.paragraphs)


def _read_xlsx(path: Path) -> str:
    """Extract text from a .xlsx file using openpyxl (all sheets, all cells)."""
    import openpyxl  # noqa: PLC0415

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    lines: list[str] = []
    for sheet in wb.worksheets:
        rows = list(sheet.iter_rows(values_only=True))
        headers = [
            str(cell).strip()
            for cell in rows[0]
            if cell is not None and str(cell).strip()
        ] if rows else []
        for row_index, row in enumerate(rows):
            cells = [str(cell) for cell in row if cell is not None]
            if cells:
                lines.append("\t".join(cells))
            if row_index == 0 or not headers:
                continue
            for header, cell in zip(headers, row):
                if cell is None:
                    continue
                value = str(cell).strip()
                if value:
                    lines.append(f"{header}: {value}")
    wb.close()
    return "\n".join(lines)


def _read_pptx(path: Path) -> str:
    """Extract text from a .pptx file using python-pptx (all slides, all shapes)."""
    from pptx import Presentation  # noqa: PLC0415

    prs = Presentation(str(path))
    lines: list[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    text = "".join(run.text for run in para.runs)
                    if text.strip():
                        lines.append(text)
    return "\n".join(lines)


def _read_doc(path: Path) -> str:
    """
    Extract text from a legacy .doc file via LibreOffice headless subprocess.

    LibreOffice converts .doc → .txt in a temp directory, then reads the result.
    This is a system dependency — not a pip package. If LibreOffice is absent,
    logs a WARNING and returns "" (graceful skip).
    """
    if not _libreoffice_available():
        log.warning(
            "LibreOffice not found at '%s' — skipping .doc file: %s",
            _libreoffice_cmd(),
            path,
        )
        return ""

    with tempfile.TemporaryDirectory() as tmpdir:
        cmd = [
            _libreoffice_cmd(),
            "--headless",
            "--convert-to", "txt:Text",
            "--outdir", tmpdir,
            str(path),
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            log.warning(
                "LibreOffice conversion failed for %s: %s",
                path,
                result.stderr.strip(),
            )
            return ""

        # LibreOffice names the output file the same stem with .txt
        out_file = Path(tmpdir) / (path.stem + ".txt")
        if not out_file.exists():
            log.warning("LibreOffice produced no output for %s", path)
            return ""

        return out_file.read_text(encoding="utf-8", errors="replace")


def _read_image(path: Path) -> str:
    """
    Extract text from an image file using pytesseract OCR.

    Supported: .png .jpg .jpeg .tiff .tif .bmp .gif
    TESSERACT_CMD env var overrides the binary path.

    Graceful skip: if Tesseract is not available, logs WARNING and returns "".
    """
    if not _tesseract_available():
        log.warning(
            "Tesseract not found at '%s' — skipping image file: %s",
            _tesseract_cmd(),
            path,
        )
        return ""

    import pytesseract  # noqa: PLC0415
    from PIL import Image  # noqa: PLC0415

    pytesseract.pytesseract.tesseract_cmd = _tesseract_cmd()
    img = Image.open(str(path))
    return pytesseract.image_to_string(img)
