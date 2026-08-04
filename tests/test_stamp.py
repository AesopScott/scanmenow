"""Tests for file retention stamping (embedded property + ADS fallback)."""

from __future__ import annotations

import docx
import openpyxl

from scanmenow.retention.stamp import read_stamp, stamp_file


def test_txt_ads_round_trip_and_frozen(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("SSN 123-45-6789", encoding="utf-8")
    assert read_stamp(f) is None
    assert stamp_file(f) == "stamped"
    assert read_stamp(f) is not None
    assert stamp_file(f) == "already"          # frozen: not re-stamped
    assert f.read_text(encoding="utf-8") == "SSN 123-45-6789"  # content untouched


def test_docx_embedded_round_trip_and_opens(tmp_path):
    f = tmp_path / "a.docx"
    doc = docx.Document()
    doc.add_paragraph("Patient: Jane Doe")
    doc.save(f)

    assert stamp_file(f) == "stamped"
    assert read_stamp(f) is not None
    # File still opens and content is intact after embedding the property.
    reopened = docx.Document(f)
    assert reopened.paragraphs[0].text == "Patient: Jane Doe"


def test_xlsx_embedded_round_trip_and_opens(tmp_path):
    f = tmp_path / "a.xlsx"
    wb = openpyxl.Workbook()
    wb.active["A1"] = "MRN 0083"
    wb.save(f)

    assert stamp_file(f) == "stamped"
    assert read_stamp(f) is not None
    reopened = openpyxl.load_workbook(f)
    assert reopened.active["A1"].value == "MRN 0083"
