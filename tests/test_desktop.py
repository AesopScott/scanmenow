"""Desktop app helper tests."""

from scanmenow.desktop import (
    format_summaries,
    format_summary,
    parse_depth,
    parse_skip_patterns,
    text_index_from_offset,
)
from scanmenow.scanner import ScanSummary


def test_parse_depth_blank_is_unlimited() -> None:
    assert parse_depth("") is None
    assert parse_depth("   ") is None


def test_parse_depth_rejects_negative() -> None:
    try:
        parse_depth("-1")
    except ValueError as exc:
        assert "zero or greater" in str(exc)
    else:
        raise AssertionError("Expected ValueError for negative depth")


def test_parse_skip_patterns_returns_clean_list() -> None:
    assert parse_skip_patterns("*.log, node_modules, , dist") == [
        "*.log",
        "node_modules",
        "dist",
    ]


def test_format_summary_includes_core_counts() -> None:
    summary = ScanSummary(
        job_id="job-1",
        source_path="C:/demo",
        files_scanned=3,
        files_with_findings=2,
        total_findings=5,
        files_skipped=1,
    )
    assert format_summary(summary) == (
        "3 files scanned, 2 with findings, 5 total findings, 1 skipped"
    )


def test_format_summaries_combines_multiple_jobs() -> None:
    first = ScanSummary(
        job_id="job-1",
        source_path="C:/",
        files_scanned=3,
        files_with_findings=2,
        total_findings=5,
        files_skipped=1,
    )
    second = ScanSummary(
        job_id="job-2",
        source_path="D:/",
        files_scanned=4,
        files_with_findings=1,
        total_findings=2,
        files_skipped=3,
    )

    assert format_summaries([first, second]) == (
        "7 files scanned, 3 with findings, 7 total findings, 4 skipped"
    )


def test_text_index_from_offset_clamps_negative_offsets() -> None:
    assert text_index_from_offset(12) == "1.0 + 12 chars"
    assert text_index_from_offset(-4) == "1.0 + 0 chars"
