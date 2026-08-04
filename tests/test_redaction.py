"""Tests for the reduction (redaction) engine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scanmenow.detection.analyzer import build_lightweight_analyzer
from scanmenow.reduction.redactor import BLOCK, redact_file, redact_in_place, redact_unit
from scanmenow.reduction.sweep import sweep_redact


@pytest.fixture(scope="module")
def analyzer():
    return build_lightweight_analyzer()


def test_redact_unit_masks_labeled_value(analyzer):
    text = "SSN: 123-45-6789 on file."
    redacted, n = redact_unit(text, analyzer)
    assert n >= 1
    assert "123-45-6789" not in redacted
    assert BLOCK in redacted


def test_redact_unit_no_findings_returns_unchanged(analyzer):
    text = "The quarterly report is attached."
    redacted, n = redact_unit(text, analyzer)
    assert n == 0
    assert redacted == text


def test_redact_txt_writes_masked_copy_and_leaves_original(analyzer, tmp_path):
    src = tmp_path / "note.txt"
    src.write_text("Email: jane.doe@example.test for records.", encoding="utf-8")
    dst = tmp_path / "out" / "note.txt"

    result = redact_file(src, dst, analyzer)

    assert result.status == "redacted"
    assert result.redactions >= 1
    out = dst.read_text(encoding="utf-8")
    assert "jane.doe@example.test" not in out
    assert BLOCK in out
    # original untouched
    assert "jane.doe@example.test" in src.read_text(encoding="utf-8")


def test_redact_json_masks_string_leaves(analyzer, tmp_path):
    src = tmp_path / "rec.json"
    src.write_text(json.dumps({"contact": "Email me at a.b@example.test"}), encoding="utf-8")
    dst = tmp_path / "out" / "rec.json"

    result = redact_file(src, dst, analyzer)

    assert result.status == "redacted"
    data = json.loads(dst.read_text(encoding="utf-8"))
    assert "a.b@example.test" not in data["contact"]


def test_unredactable_format_is_flagged_not_copied(analyzer, tmp_path):
    src = tmp_path / "scan.pdf"
    src.write_bytes(b"%PDF-1.4 fake")
    dst = tmp_path / "out" / "scan.pdf"

    result = redact_file(src, dst, analyzer)

    assert result.status == "unredactable"
    assert not dst.exists()  # never emit an unredacted PHI carrier


def test_clean_file_copied_verbatim(analyzer, tmp_path):
    src = tmp_path / "clean.txt"
    src.write_text("No sensitive content here at all.", encoding="utf-8")
    dst = tmp_path / "out" / "clean.txt"

    result = redact_file(src, dst, analyzer)

    assert result.status == "copied_clean"
    assert dst.read_text(encoding="utf-8") == src.read_text(encoding="utf-8")


def test_redact_in_place_replaces_original_and_backs_it_up(analyzer, tmp_path):
    src = tmp_path / "rec.txt"
    src.write_text("SSN: 123-45-6789", encoding="utf-8")
    backup = tmp_path / "backup" / "rec.txt"

    result = redact_in_place(src, backup, analyzer)

    assert result.status == "redacted"
    # original location now holds the redacted version
    assert "123-45-6789" not in src.read_text(encoding="utf-8")
    assert BLOCK in src.read_text(encoding="utf-8")
    # original preserved in backup
    assert backup.exists()
    assert "123-45-6789" in backup.read_text(encoding="utf-8")


def test_redact_in_place_leaves_clean_file_untouched(analyzer, tmp_path):
    src = tmp_path / "clean.txt"
    src.write_text("nothing sensitive here", encoding="utf-8")
    backup = tmp_path / "backup" / "clean.txt"

    result = redact_in_place(src, backup, analyzer)

    assert result.status == "unchanged"
    assert not backup.exists()
    assert src.read_text(encoding="utf-8") == "nothing sensitive here"


def test_sweep_in_place_mode_moves_originals(analyzer, tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    (root / "a.txt").write_text("SSN: 123-45-6789", encoding="utf-8")
    backup = tmp_path / "originals"

    summary = sweep_redact(root, backup, analyzer, mode="in_place")

    assert summary.mode == "in_place"
    assert summary.files_redacted == 1
    assert BLOCK in (root / "a.txt").read_text(encoding="utf-8")
    assert (backup / "a.txt").exists()


def test_sweep_preserves_directory_structure(analyzer, tmp_path):
    root = tmp_path / "src"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "a.txt").write_text("SSN: 123-45-6789", encoding="utf-8")
    (root / "b.txt").write_text("nothing here", encoding="utf-8")
    out = tmp_path / "redacted"

    summary = sweep_redact(root, out, analyzer)

    assert summary.files_redacted == 1
    assert (out / "sub" / "a.txt").exists()
    assert BLOCK in (out / "sub" / "a.txt").read_text(encoding="utf-8")
