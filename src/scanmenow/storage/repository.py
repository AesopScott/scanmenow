"""CRUD operations and CSV export for scan jobs and findings."""

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from scanmenow.storage.db import get_connection, init_db
from scanmenow.storage.models import Finding, ScanJob

# CSV export column order — locked for analyst consumers. Do not change column order.
# source_file and source_line are available via direct DB query but not exported by default.
CSV_HEADERS = ["job_id", "entity_type", "start", "end", "score", "text_snippet", "source_line"]


def create_job(job: ScanJob, db_path: Path | None = None) -> ScanJob:
    """
    Persist a ScanJob to the database.

    Args:
        job: The ScanJob to insert.
        db_path: Optional path override for the DB file.

    Returns:
        The inserted ScanJob (unchanged).
    """
    init_db(db_path)
    conn = get_connection(db_path)
    with conn:
        conn.execute(
            """
            INSERT INTO scan_jobs (job_id, source_path, status, created_at, completed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (job.job_id, job.source_path, job.status, job.created_at, job.completed_at),
        )
    conn.close()
    return job


def update_job_status(
    job_id: str,
    status: str,
    db_path: Path | None = None,
    completed_at: str | None = None,
) -> None:
    """Update a scan job status and optional completion timestamp."""
    init_db(db_path)
    conn = get_connection(db_path)
    with conn:
        conn.execute(
            """
            UPDATE scan_jobs
            SET status = ?, completed_at = ?
            WHERE job_id = ?
            """,
            (
                status,
                completed_at
                if completed_at is not None
                else datetime.now(timezone.utc).isoformat(),
                job_id,
            ),
        )
    conn.close()


def save_finding(finding: Finding, db_path: Path | None = None) -> Finding:
    """
    Persist a Finding to the database.

    Span collision contract: multiple recognizers may fire on the same (start, end) span.
    All findings are stored independently — no deduplication. Use get_overlapping_findings()
    to query overlapping spans downstream.

    Args:
        finding: The Finding to insert.
        db_path: Optional path override for the DB file.

    Returns:
        The inserted Finding (unchanged).
    """
    init_db(db_path)
    conn = get_connection(db_path)
    with conn:
        conn.execute(
            """
            INSERT INTO findings
                (finding_id, job_id, entity_type, start, end, score,
                 text_snippet, source_file, source_line)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                finding.finding_id,
                finding.job_id,
                finding.entity_type,
                finding.start,
                finding.end,
                finding.score,
                finding.text_snippet,
                finding.source_file,
                finding.source_line,
            ),
        )
    conn.close()
    return finding


def get_findings_for_job(job_id: str, db_path: Path | None = None) -> List[Finding]:
    """
    Retrieve all findings for a given job ID, ordered by start offset.

    Args:
        job_id: The job to look up.
        db_path: Optional path override for the DB file.

    Returns:
        List of Finding objects.
    """
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM findings WHERE job_id = ? ORDER BY start",
            (job_id,),
        ).fetchall()
    finally:
        conn.close()
    return [_row_to_finding(row) for row in rows]


def get_overlapping_findings(
    job_id: str,
    start: int,
    end: int,
    db_path: Path | None = None,
) -> List[Finding]:
    """
    Return all findings whose span overlaps the given [start, end] range.

    Two spans overlap when one starts before the other ends:
        finding.start <= end AND finding.end >= start

    This is the designated query for span collision detection. The span collision
    contract guarantees all-entities-saved (no dedup in save_finding), so this
    query returns the full set of overlapping entities for downstream consumers.

    Args:
        job_id: Scope to a specific scan job.
        start: Inclusive start offset of the query range.
        end: Inclusive end offset of the query range.
        db_path: Optional path override for the DB file.

    Returns:
        List of overlapping Finding objects, ordered by start offset.
    """
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT * FROM findings
            WHERE job_id = ?
              AND start <= ?
              AND end >= ?
            ORDER BY start
            """,
            (job_id, end, start),
        ).fetchall()
    finally:
        conn.close()
    return [_row_to_finding(row) for row in rows]


def export_csv(job_id: str, output_path: Path, db_path: Path | None = None) -> int:
    """
    Export all findings for a job to a CSV file (Excel-importable).

    Headers (locked order): job_id, entity_type, start, end, score, text_snippet, source_line

    Args:
        job_id: The job whose findings to export.
        output_path: Destination CSV file path.
        db_path: Optional path override for the DB file.

    Returns:
        Number of rows written (excluding header).
    """
    init_db(db_path)
    findings = get_findings_for_job(job_id, db_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
        writer.writeheader()
        for finding in findings:
            writer.writerow({
                "job_id": finding.job_id,
                "entity_type": finding.entity_type,
                "start": finding.start,
                "end": finding.end,
                "score": finding.score,
                "text_snippet": finding.text_snippet,
                "source_line": finding.source_line,
            })
    return len(findings)


def _row_to_finding(row: object) -> Finding:
    """Convert a sqlite3.Row to a Finding dataclass."""
    return Finding(
        finding_id=row["finding_id"],
        job_id=row["job_id"],
        entity_type=row["entity_type"],
        start=row["start"],
        end=row["end"],
        score=row["score"],
        text_snippet=row["text_snippet"],
        source_file=row["source_file"],
        source_line=row["source_line"] if "source_line" in row.keys() else None,
    )
