"""
Integration tests for run_scan() — Proof Unit 4.

Verifies end-to-end: walker → reader → detection → SQLite storage with source_line.

Run: uv run pytest tests/test_scanner.py -v
"""

from pathlib import Path

import pytest

from scanmenow.scanner import run_scan
from scanmenow.storage.repository import get_findings_for_job

FIXTURES = Path(__file__).parent / "fixtures"


def test_run_scan_returns_summary(tmp_db_path) -> None:
    """run_scan() on the fixtures directory returns a ScanSummary."""
    summary = run_scan(FIXTURES, db_path=tmp_db_path)
    assert summary.job_id
    assert summary.source_path == str(FIXTURES)
    assert summary.files_scanned >= 1


def test_run_scan_persists_findings(tmp_db_path) -> None:
    """run_scan() persists findings in SQLite for jobs with PHI content."""
    summary = run_scan(FIXTURES, db_path=tmp_db_path)
    assert summary.total_findings >= 1

    findings = get_findings_for_job(summary.job_id, db_path=tmp_db_path)
    assert len(findings) >= 1


def test_run_scan_source_file_populated(tmp_db_path) -> None:
    """Every finding has source_file set to an absolute path."""
    summary = run_scan(FIXTURES, db_path=tmp_db_path)
    findings = get_findings_for_job(summary.job_id, db_path=tmp_db_path)
    assert findings, "Expected at least one finding"
    for f in findings:
        assert f.source_file, f"source_file is empty for finding {f.finding_id}"
        assert Path(f.source_file).suffix  # sanity: has an extension


def test_run_scan_source_line_populated_for_text_files(tmp_db_path, tmp_path) -> None:
    """
    Findings from text-based formats (TXT, CSV, JSON) have source_line populated
    as a positive integer.
    """
    # Use a dedicated TXT file so we know exactly what to expect
    txt = tmp_path / "phi.txt"
    txt.write_text(
        "line1: nothing here\n"
        "line2: Patient email is test@example.com\n"
        "line3: more irrelevant data\n",
        encoding="utf-8",
    )
    summary = run_scan(txt, db_path=tmp_db_path)
    findings = get_findings_for_job(summary.job_id, db_path=tmp_db_path)

    text_findings = [f for f in findings if Path(f.source_file).suffix == ".txt"]
    assert text_findings, "Expected at least one finding in the TXT file"

    for f in text_findings:
        assert f.source_line is not None, (
            f"source_line is None for TXT finding {f.finding_id}"
        )
        assert f.source_line >= 1, f"source_line must be >= 1, got {f.source_line}"


def test_run_scan_files_scanned_count(tmp_db_path) -> None:
    """files_scanned is >= 3 when scanning the fixtures directory."""
    summary = run_scan(FIXTURES, db_path=tmp_db_path)
    assert summary.files_scanned >= 3


def test_run_scan_depth_limit(tmp_db_path, tmp_path) -> None:
    """max_depth=0 limits scan to files directly in the root dir."""
    root = tmp_path / "scan_root"
    root.mkdir()
    (root / "top.txt").write_text("SSN: 123-45-6789", encoding="utf-8")

    sub = root / "subdir"
    sub.mkdir()
    (sub / "nested.txt").write_text("email: sub@example.com", encoding="utf-8")

    summary_shallow = run_scan(root, max_depth=0, db_path=tmp_db_path)
    findings_shallow = get_findings_for_job(summary_shallow.job_id, db_path=tmp_db_path)
    shallow_files = {Path(f.source_file).name for f in findings_shallow}

    assert "top.txt" in shallow_files or summary_shallow.files_scanned == 1
    assert "nested.txt" not in shallow_files


def test_run_scan_empty_directory(tmp_db_path, tmp_path) -> None:
    """Scanning an empty directory returns a summary with zero findings."""
    empty = tmp_path / "empty"
    empty.mkdir()
    summary = run_scan(empty, db_path=tmp_db_path)
    assert summary.total_findings == 0
    assert summary.files_scanned == 0


def test_run_scan_reports_progress_for_each_file(tmp_db_path, tmp_path) -> None:
    """run_scan() calls the progress callback before each file is read."""
    target = tmp_path / "progress.txt"
    target.write_text("Patient email is progress@example.com", encoding="utf-8")
    seen: list[Path] = []

    summary = run_scan(target, db_path=tmp_db_path, progress_callback=seen.append)

    assert summary.files_scanned == 1
    assert seen == [target]
