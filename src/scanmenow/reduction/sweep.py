"""
Redaction sweep — drive redact_file over many files into a mirror output tree.

Two entry workflows:
  - sweep all files under a scanned path (or all files-with-findings from a job)
  - redact a caller-selected subset of files
Both write redacted copies under out_root, preserving the relative structure.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

from presidio_analyzer import AnalyzerEngine

from scanmenow.reduction.redactor import RedactionResult, redact_file, redact_in_place
from scanmenow.storage.db import get_db_path
from scanmenow.walker.walker import FileSystemWalker

log = logging.getLogger(__name__)


@dataclass
class RedactionSummary:
    out_root: str
    mode: str = "copy"
    files_redacted: int = 0
    files_clean_copied: int = 0
    files_unredactable: int = 0
    files_skipped: int = 0
    total_redactions: int = 0
    unredactable_paths: List[str] = field(default_factory=list)
    results: List[RedactionResult] = field(default_factory=list)


def files_with_findings(job_id: str, db_path: Optional[Path] = None) -> List[Path]:
    """Return distinct source files that produced at least one finding in a job."""
    resolved = str(db_path or get_db_path())
    conn = sqlite3.connect(resolved)
    try:
        rows = conn.execute(
            "SELECT DISTINCT source_file FROM findings WHERE job_id=?", (job_id,)
        ).fetchall()
    finally:
        conn.close()
    return [Path(r[0]) for r in rows]


def sweep_redact(
    src_root: Path,
    out_root: Path,
    analyzer: AnalyzerEngine,
    files: Optional[List[Path]] = None,
    copy_clean: bool = True,
    mode: str = "copy",
    progress_callback: Optional[Callable[[Path], None]] = None,
) -> RedactionSummary:
    """
    Redact files, mirroring their path relative to src_root.

    mode="copy": write redacted COPIES under out_root; originals stay in place.
    mode="in_place": replace each original with its redacted version and move the
    original to out_root (the backup folder). Clean/unredactable files stay put.

    If `files` is None, walks src_root for all supported files.
    """
    summary = RedactionSummary(out_root=str(out_root), mode=mode)

    if files is None:
        if src_root.is_file():
            targets = [src_root]
            src_root = src_root.parent
        else:
            targets = list(FileSystemWalker(root=src_root).walk())
    else:
        targets = files

    # Resolve to absolute so relative_to() is stable regardless of how the
    # walker or caller expressed paths; preserves the source directory tree.
    src_root = src_root.resolve()

    for src in targets:
        if progress_callback:
            progress_callback(src)
        try:
            rel = src.resolve().relative_to(src_root)
        except ValueError:
            rel = Path(src.name)
        dst = out_root / rel

        if mode == "in_place":
            result = redact_in_place(src, dst, analyzer)
        else:
            result = redact_file(src, dst, analyzer, copy_clean=copy_clean)
        summary.results.append(result)
        if result.status == "redacted":
            summary.files_redacted += 1
            summary.total_redactions += result.redactions
        elif result.status in ("copied_clean", "unchanged"):
            summary.files_clean_copied += 1
        elif result.status == "unredactable":
            summary.files_unredactable += 1
            summary.unredactable_paths.append(result.source)
        else:
            summary.files_skipped += 1

    return summary
