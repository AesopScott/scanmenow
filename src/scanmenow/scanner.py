"""
Scanner orchestrator — run_scan() coordinates walker, reader, detection, and storage.

Produces a ScanSummary with counts and the job_id for downstream use.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

from presidio_analyzer import AnalyzerEngine

from scanmenow.detection.analyzer import build_analyzer, filter_analyzer_results
from scanmenow.storage.db import get_db_path
from scanmenow.storage.models import Finding, ScanJob
from scanmenow.storage.repository import create_job, save_finding, update_job_status
from scanmenow.walker.reader import read_file_text
from scanmenow.walker.walker import FileSystemWalker

log = logging.getLogger(__name__)


@dataclass
class ScanSummary:
    """Result of a completed scan run."""

    job_id: str
    source_path: str
    files_scanned: int = 0
    files_with_findings: int = 0
    total_findings: int = 0
    files_skipped: int = 0
    db_path: str = ""
    errors: List[str] = field(default_factory=list)


def run_scan(
    path: Path,
    max_depth: Optional[int] = None,
    extra_skip_patterns: Optional[List[str]] = None,
    follow_symlinks: bool = False,
    include_hidden: bool = False,
    db_path: Optional[Path] = None,
    analyzer: Optional[AnalyzerEngine] = None,
    progress_callback: Optional[Callable[[Path], None]] = None,
    status_callback: Optional[Callable[[str], None]] = None,
) -> ScanSummary:
    """
    Scan all supported files under `path` for PHI/PII and persist findings.

    Args:
        path: Root directory or single file to scan.
        max_depth: Maximum traversal depth (None = unlimited).
        extra_skip_patterns: Additional glob skip patterns merged with defaults.
        follow_symlinks: Follow symbolic links (default: False).
        include_hidden: Include hidden files and directories (default: False).
        db_path: Override DB path (useful for testing).
        analyzer: Pre-built AnalyzerEngine (built once per scan if None).
        progress_callback: Optional callback called with each file before it is read.
        status_callback: Optional callback for scanner stage messages.

    Returns:
        ScanSummary with counts and the job_id.
    """
    resolved_db = db_path or get_db_path()
    engine = analyzer

    if status_callback:
        status_callback("Creating scan job...")
    job = ScanJob(source_path=str(path))
    create_job(job, db_path=db_path)

    summary = ScanSummary(
        job_id=job.job_id,
        source_path=str(path),
        db_path=str(resolved_db),
    )

    walker = FileSystemWalker(
        root=path,
        max_depth=max_depth,
        extra_skip_patterns=extra_skip_patterns,
        follow_symlinks=follow_symlinks,
        include_hidden=include_hidden,
    )

    if status_callback:
        status_callback("Walking folders and looking for supported files...")

    def report_walk_progress(entry_path: Path, state: str) -> None:
        if status_callback:
            status_callback(f"{state}: {entry_path}")

    file_iter = (
        walker.walk_with_progress(report_walk_progress)
        if status_callback
        else walker.walk()
    )

    try:
        for file_path in file_iter:
            if progress_callback:
                progress_callback(file_path)

            try:
                if status_callback:
                    status_callback(f"Reading: {file_path}")
                text = read_file_text(file_path)
            except Exception as exc:
                log.warning("Failed to read %s: %s", file_path, exc)
                summary.files_skipped += 1
                summary.errors.append(f"{file_path}: {exc}")
                continue

            summary.files_scanned += 1

            if not text.strip():
                # Graceful skip (e.g. missing Tesseract/LibreOffice returned "")
                summary.files_skipped += 1
                continue

            if engine is None:
                if status_callback:
                    status_callback("Loading detection engine...")
                engine = build_analyzer()

            if status_callback:
                status_callback(f"Analyzing: {file_path}")
            results = filter_analyzer_results(
                engine.analyze(text=text, language="en"), text
            )
            if not results:
                continue

            summary.files_with_findings += 1
            lines = text.splitlines()

            for result in results:
                source_line = _char_offset_to_line(result.start, lines)
                finding = Finding(
                    job_id=job.job_id,
                    entity_type=result.entity_type,
                    start=result.start,
                    end=result.end,
                    score=result.score,
                    text_snippet="<redacted>",
                    source_file=str(file_path),
                    source_line=source_line,
                )
                save_finding(finding, db_path=db_path)
                summary.total_findings += 1

            log.info(
                "  %s — %d finding(s)", file_path.name, len(results)
            )
    except Exception:
        update_job_status(job.job_id, "failed", db_path=db_path)
        raise

    update_job_status(job.job_id, "completed", db_path=db_path)

    return summary


def _char_offset_to_line(offset: int, lines: List[str]) -> Optional[int]:
    """
    Convert a character offset in the joined text to a 1-based line number.

    For formats where line tracking is meaningful (text-based). Returns None
    if the offset is out of range (e.g. binary formats that returned no lines).
    """
    if not lines:
        return None
    pos = 0
    for line_num, line in enumerate(lines, start=1):
        # +1 for the newline character that was stripped by splitlines()
        end_pos = pos + len(line) + 1
        if offset < end_pos:
            return line_num
        pos = end_pos
    return len(lines)  # Clamp to last line if offset is at/past end
