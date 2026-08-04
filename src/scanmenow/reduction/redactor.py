"""
Format-aware redaction — replace detected PII/PHI with black blocks (█).

Spans from the scanner index into *extracted* text, which only maps back to the
file byte-for-byte for plain text. For structured formats (csv/json/docx/xlsx/
pptx) we re-detect PII inside each text unit (cell, string leaf, paragraph) so
offsets map correctly to that unit, then rewrite it.

Output is always a redacted COPY; originals are never modified here. Each detected
value becomes a run of U+2588 FULL BLOCK characters of the same length (complete
mask — no value or type leakage).
"""

from __future__ import annotations

import csv
import json
import shutil
from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path
from typing import List

from presidio_analyzer import AnalyzerEngine

from scanmenow.detection.analyzer import filter_analyzer_results
from scanmenow.walker.reader import read_file_text

BLOCK = "█"  # █

# Formats we can redact in place within their structure.
REDACTABLE = {".txt", ".csv", ".json", ".docx", ".xlsx", ".pptx"}
# Formats we read but cannot safely rewrite yet (visual / binary).
UNREDACTABLE = {".pdf", ".doc", ".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".gif"}


@dataclass
class RedactionResult:
    """Outcome of redacting one file."""

    source: str
    output: str | None
    status: str  # "redacted" | "copied_clean" | "unredactable" | "skipped"
    redactions: int = 0
    error: str | None = None


def _mask(length: int) -> str:
    return BLOCK * length


def redact_unit(text: str, analyzer: AnalyzerEngine) -> tuple[str, int]:
    """Detect PII in a single text unit and replace each span with black blocks."""
    if not text or not text.strip():
        return text, 0
    results = filter_analyzer_results(
        analyzer.analyze(text=text, language="en"), text
    )
    if not results:
        return text, 0
    # Apply right-to-left so earlier offsets stay valid.
    for r in sorted(results, key=lambda r: r.start, reverse=True):
        text = text[: r.start] + _mask(r.end - r.start) + text[r.end :]
    return text, len(results)


def detect_values(text: str, analyzer: AnalyzerEngine) -> List[str]:
    """
    Return the distinct detected value strings, longest first.

    Detection runs on the same whole text the scanner reads (read_file_text),
    so structured-format redaction masks exactly what a scan would flag — not a
    weaker per-cell view. Longest-first ordering prevents a short value from
    matching inside an already-masked longer one.
    """
    results = filter_analyzer_results(
        analyzer.analyze(text=text, language="en"), text
    )
    values: set[str] = set()
    for r in results:
        value = text[r.start : r.end]
        if value.strip():
            values.add(value)
        # Detections can span the newline that joins separate paragraphs/cells;
        # add each line fragment so it can be masked within its own unit.
        for fragment in value.split("\n"):
            fragment = fragment.strip()
            if len(fragment) >= 3:
                values.add(fragment)
    return sorted(values, key=len, reverse=True)


def _mask_values(text: str, values: List[str]) -> tuple[str, int]:
    """Replace every occurrence of each detected value with black blocks."""
    count = 0
    for value in values:
        occurrences = text.count(value)
        if occurrences:
            text = text.replace(value, _mask(len(value)))
            count += occurrences
    return text, count


# ---------------------------------------------------------------------------
# Per-format redactors -> (redaction_count)
# ---------------------------------------------------------------------------
def _redact_txt(src: Path, dst: Path, analyzer: AnalyzerEngine) -> int:
    try:
        text = src.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = src.read_text(encoding="latin-1")
    redacted, n = redact_unit(text, analyzer)
    dst.write_text(redacted, encoding="utf-8")
    return n


def _redact_csv(src: Path, dst: Path, analyzer: AnalyzerEngine) -> int:
    values = detect_values(read_file_text(src), analyzer)
    try:
        raw = src.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = src.read_text(encoding="latin-1")
    total = 0
    out_rows: list[list[str]] = []
    for row in csv.reader(StringIO(raw)):
        new_row = []
        for cell in row:
            red, n = _mask_values(cell, values)
            total += n
            new_row.append(red)
        out_rows.append(new_row)
    with dst.open("w", encoding="utf-8", newline="") as h:
        csv.writer(h).writerows(out_rows)
    return total


def _redact_json(src: Path, dst: Path, analyzer: AnalyzerEngine) -> int:
    values = detect_values(read_file_text(src), analyzer)
    data = json.loads(src.read_text(encoding="utf-8"))
    count = [0]

    def walk(node):
        if isinstance(node, str):
            red, n = _mask_values(node, values)
            count[0] += n
            return red
        if isinstance(node, list):
            return [walk(x) for x in node]
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        return node

    redacted = walk(data)
    dst.write_text(json.dumps(redacted, indent=2) + "\n", encoding="utf-8")
    return count[0]


def _redact_paragraph(paragraph, values: List[str]) -> int:
    """Mask detected values in a docx/pptx paragraph; collapse runs into one."""
    text = paragraph.text
    redacted, n = _mask_values(text, values)
    if n and redacted != text:
        for run in paragraph.runs:
            run.text = ""
        if paragraph.runs:
            paragraph.runs[0].text = redacted
        else:
            paragraph.add_run(redacted)
    return n


def _redact_docx(src: Path, dst: Path, analyzer: AnalyzerEngine) -> int:
    import docx  # noqa: PLC0415

    values = detect_values(read_file_text(src), analyzer)
    doc = docx.Document(str(src))
    total = 0
    for para in doc.paragraphs:
        total += _redact_paragraph(para, values)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    total += _redact_paragraph(para, values)
    doc.save(str(dst))
    return total


def _redact_xlsx(src: Path, dst: Path, analyzer: AnalyzerEngine) -> int:
    import openpyxl  # noqa: PLC0415

    values = detect_values(read_file_text(src), analyzer)
    wb = openpyxl.load_workbook(str(src))
    total = 0
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    red, n = _mask_values(cell.value, values)
                    if n:
                        cell.value = red
                        total += n
    wb.save(str(dst))
    wb.close()
    return total


def _redact_pptx(src: Path, dst: Path, analyzer: AnalyzerEngine) -> int:
    from pptx import Presentation  # noqa: PLC0415

    values = detect_values(read_file_text(src), analyzer)
    prs = Presentation(str(src))
    total = 0
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    total += _redact_paragraph(para, values)
    prs.save(str(dst))
    return total


_DISPATCH = {
    ".txt": _redact_txt,
    ".csv": _redact_csv,
    ".json": _redact_json,
    ".docx": _redact_docx,
    ".xlsx": _redact_xlsx,
    ".pptx": _redact_pptx,
}


def redact_file(
    src: Path,
    dst: Path,
    analyzer: AnalyzerEngine,
    copy_clean: bool = True,
) -> RedactionResult:
    """
    Write a redacted copy of `src` to `dst`.

    - Redactable text/office formats: PII replaced with black blocks.
    - Unredactable formats (pdf/doc/images): not copied — flagged so PHI is never
      emitted unredacted. Caller surfaces these for manual handling.
    - Files with no detections: copied verbatim when copy_clean is True.
    """
    suffix = src.suffix.lower()
    src_str, dst_str = str(src), str(dst)

    if suffix in UNREDACTABLE:
        return RedactionResult(src_str, None, "unredactable")
    if suffix not in _DISPATCH:
        return RedactionResult(src_str, None, "skipped")

    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        count = _DISPATCH[suffix](src, dst, analyzer)
    except Exception as exc:  # never leave a half-written or unredacted artifact
        if dst.exists():
            dst.unlink()
        return RedactionResult(src_str, None, "skipped", error=str(exc))

    if count == 0:
        if copy_clean:
            return RedactionResult(src_str, dst_str, "copied_clean", 0)
        dst.unlink(missing_ok=True)
        return RedactionResult(src_str, None, "skipped", 0)
    return RedactionResult(src_str, dst_str, "redacted", count)


def redact_in_place(
    src: Path,
    backup: Path,
    analyzer: AnalyzerEngine,
) -> RedactionResult:
    """
    Replace `src` with its redacted version, moving the original to `backup`.

    Order guarantees the original is never lost: the redacted content is written
    to a temp file first, then the original is moved to `backup`, then the temp
    takes the original's place. Files with no detections and unredactable formats
    are left untouched (no backup move).
    """
    suffix = src.suffix.lower()
    src_str = str(src)

    if suffix in UNREDACTABLE:
        return RedactionResult(src_str, None, "unredactable")
    if suffix not in _DISPATCH:
        return RedactionResult(src_str, None, "skipped")

    tmp = src.with_name(src.name + ".redacted.tmp")
    try:
        count = _DISPATCH[suffix](src, tmp, analyzer)
    except Exception as exc:
        if tmp.exists():
            tmp.unlink()
        return RedactionResult(src_str, None, "skipped", error=str(exc))

    if count == 0:
        tmp.unlink(missing_ok=True)
        return RedactionResult(src_str, src_str, "unchanged", 0)

    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(src_str, str(backup))   # preserve original first
    shutil.move(str(tmp), src_str)      # redacted version takes its place
    return RedactionResult(src_str, str(backup), "redacted", count)
