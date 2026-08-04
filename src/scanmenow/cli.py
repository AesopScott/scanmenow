"""ScanMeNow CLI entry point."""

import logging
import os
import sys
from pathlib import Path
from typing import List, Optional

import typer

from scanmenow import __version__

# ---------------------------------------------------------------------------
# Logging setup — SCANMENOW_LOG_LEVEL env var (hard mandate from Task #5 audit)
# ---------------------------------------------------------------------------

def _configure_logging() -> None:
    """
    Configure the root logger from the SCANMENOW_LOG_LEVEL environment variable.

    Valid values: DEBUG, INFO, WARNING, ERROR (case-insensitive).
    Defaults to INFO if unset or invalid.
    """
    raw = os.getenv("SCANMENOW_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, raw, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )


_configure_logging()

# ---------------------------------------------------------------------------
# Typer app
# ---------------------------------------------------------------------------

app = typer.Typer(
    name="scanmenow",
    help="Data governance platform for discovering and managing sensitive data.",
    no_args_is_help=True,
)


def version_callback(value: bool) -> None:
    if value:
        typer.echo(f"scanmenow {__version__}")
        raise typer.Exit()


def _resolve_run_as(run_as: Optional[str]):
    """Prompt for a password, validate the logon, and return Credentials or None."""
    if not run_as:
        return None
    from scanmenow.security import (
        Credentials, ImpersonationError, validate_credentials,
    )

    if "\\" in run_as:
        domain, username = run_as.split("\\", 1)
    elif "@" in run_as:
        username, domain = run_as.split("@", 1)
    else:
        domain, username = "", run_as

    password = typer.prompt(f"Password for {run_as}", hide_input=True)
    creds = Credentials(domain=domain, username=username, password=password)
    try:
        validate_credentials(creds)
    except ImpersonationError as exc:
        typer.echo(f"Run-as logon failed: {exc}", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"Running as {creds.display}")
    return creds


@app.callback()
def main(
    version: Optional[bool] = typer.Option(
        None,
        "--version",
        "-v",
        callback=version_callback,
        is_eager=True,
        help="Show version and exit.",
    ),
) -> None:
    """ScanMeNow — data governance platform."""


# ---------------------------------------------------------------------------
# scanmenow scan <path>
# ---------------------------------------------------------------------------

@app.command()
def scan(
    path: Path = typer.Argument(
        ...,
        help="Directory or file to scan.",
        exists=True,
    ),
    depth: Optional[int] = typer.Option(
        None,
        "--depth", "-d",
        help="Maximum traversal depth (default: unlimited).",
        min=0,
    ),
    skip: Optional[List[str]] = typer.Option(
        None,
        "--skip", "-s",
        help="Additional glob skip pattern (repeatable, merged with defaults).",
    ),
    follow_symlinks: bool = typer.Option(
        False,
        "--follow-symlinks",
        help="Follow symbolic links (default: skip).",
    ),
    include_hidden: bool = typer.Option(
        False,
        "--include-hidden",
        help="Include hidden files and directories (default: skip).",
    ),
    output: Optional[Path] = typer.Option(
        None,
        "--output", "-o",
        help="Export findings to this path after scan.",
    ),
    fmt: str = typer.Option(
        "csv",
        "--format", "-f",
        help="Export format when --output is given: csv or json.",
    ),
    run_as: Optional[str] = typer.Option(
        None,
        "--run-as",
        help="DOMAIN\\user to access the targets as (prompts for password). "
             "Use for network shares your own account cannot read.",
    ),
) -> None:
    """
    Scan a local directory or file for PHI/PII.

    Walks the filesystem, reads all supported file formats, runs detection,
    and persists findings to SQLite.

    \b
    Supported formats: .txt .csv .json .pdf .docx .xlsx .pptx .doc
                       .png .jpg .jpeg .tiff .tif .bmp .gif

    \b
    Default skip patterns: .git __pycache__ .venv node_modules dist build
                           *.pyc *.log *.tmp
    """
    from scanmenow.scanner import run_scan
    from scanmenow.security import maybe_impersonate
    from scanmenow.storage.repository import export_csv

    credentials = _resolve_run_as(run_as)
    typer.echo(f"Scanning {path} …")

    with maybe_impersonate(credentials):
        summary = run_scan(
            path=path,
            max_depth=depth,
            extra_skip_patterns=list(skip) if skip else None,
            follow_symlinks=follow_symlinks,
            include_hidden=include_hidden,
        )

    # Summary table
    typer.echo("")
    typer.echo("-" * 50)
    typer.echo(f"  Files scanned      : {summary.files_scanned}")
    typer.echo(f"  Files with findings: {summary.files_with_findings}")
    typer.echo(f"  Total findings     : {summary.total_findings}")
    typer.echo(f"  Files skipped      : {summary.files_skipped}")
    typer.echo(f"  Job ID             : {summary.job_id}")
    typer.echo(f"  DB path            : {summary.db_path}")
    typer.echo("-" * 50)

    if output:
        if fmt == "csv":
            count = export_csv(summary.job_id, output)
            typer.echo(f"  Exported {count} findings to {output} (CSV)")
        else:
            typer.echo(f"  JSON export not yet implemented — use csv", err=True)

    if summary.errors:
        typer.echo(f"\n  Warnings ({len(summary.errors)}):", err=True)
        for e in summary.errors[:10]:
            typer.echo(f"    {e}", err=True)


# ---------------------------------------------------------------------------
# scanmenow redact
# ---------------------------------------------------------------------------

@app.command()
def redact(
    path: Optional[Path] = typer.Argument(
        None,
        help="Directory or file to scan and redact.",
    ),
    job: Optional[str] = typer.Option(
        None,
        "--job",
        help="Redact every file that had a finding in this existing scan job ID.",
    ),
    file: Optional[List[Path]] = typer.Option(
        None,
        "--file",
        help="Redact a specific file (repeatable). Use after reviewing a scan.",
    ),
    output: Optional[Path] = typer.Option(
        None,
        "--out", "-o",
        help="Copy mode: folder for redacted copies. In-place mode: backup folder "
             "for the moved originals. Default: <source>-redacted.",
    ),
    in_place: bool = typer.Option(
        False,
        "--in-place",
        help="Replace each original with its redacted version; move the original "
             "to --out as a backup. Originals are never deleted.",
    ),
    no_copy_clean: bool = typer.Option(
        False,
        "--no-copy-clean",
        help="Copy mode only: skip files with no detections instead of copying them.",
    ),
    run_as: Optional[str] = typer.Option(
        None,
        "--run-as",
        help="DOMAIN\\user to read/write the targets as (prompts for password). "
             "Use when redacting network shares your own account cannot modify.",
    ),
) -> None:
    """
    Write redacted COPIES with every detected value masked by black blocks.

    Originals are never modified. Three ways to choose what to redact:

    \b
      scanmenow redact <path>            scan a folder/file and redact all hits
      scanmenow redact --job <id>        redact files found by an earlier scan
      scanmenow redact --file a --file b  redact specific reviewed files

    \b
    Redactable: .txt .csv .json .docx .xlsx .pptx
    Not redacted (flagged for manual handling): .pdf .doc images
    """
    from scanmenow.detection.analyzer import build_lightweight_analyzer
    from scanmenow.reduction.sweep import (
        RedactionSummary, files_with_findings, sweep_redact,
    )
    from scanmenow.security import maybe_impersonate
    from scanmenow.storage.db import get_db_path

    credentials = _resolve_run_as(run_as)
    files: Optional[List[Path]] = None
    if job:
        import sqlite3
        conn = sqlite3.connect(str(get_db_path()))
        row = conn.execute(
            "SELECT source_path FROM scan_jobs WHERE job_id=?", (job,)
        ).fetchone()
        conn.close()
        if not row:
            typer.echo(f"No scan job {job} found.", err=True)
            raise typer.Exit(code=1)
        src_root = Path(row[0])
        files = files_with_findings(job)
    elif file:
        files = list(file)
        src_root = Path(os.path.commonpath([str(f.parent) for f in files]))
    elif path:
        src_root = path
    else:
        typer.echo("Provide a path, --job <id>, or --file <path>.", err=True)
        raise typer.Exit(code=1)

    _base = str(src_root).rstrip("/\\")
    suffix = "-originals" if in_place else "-redacted"
    out_root = output or Path(f"{_base}{suffix}")
    mode = "in_place" if in_place else "copy"
    if in_place:
        typer.echo(f"Redacting IN PLACE; originals -> {out_root} (black-block mask) ...")
    else:
        typer.echo(f"Redacting -> {out_root} (black-block mask, copies only) ...")

    analyzer = build_lightweight_analyzer()
    with maybe_impersonate(credentials):
        summary: RedactionSummary = sweep_redact(
            src_root=src_root,
            out_root=out_root,
            analyzer=analyzer,
            files=files,
            copy_clean=not no_copy_clean,
            mode=mode,
        )

    typer.echo("")
    typer.echo("-" * 50)
    typer.echo(f"  Files redacted     : {summary.files_redacted}")
    typer.echo(f"  Values masked      : {summary.total_redactions}")
    if in_place:
        typer.echo(f"  Left unchanged     : {summary.files_clean_copied}")
        typer.echo(f"  Unredactable       : {summary.files_unredactable}")
        typer.echo(f"  Skipped/errors     : {summary.files_skipped}")
        typer.echo(f"  Originals moved to : {summary.out_root}")
    else:
        typer.echo(f"  Clean files copied : {summary.files_clean_copied}")
        typer.echo(f"  Unredactable       : {summary.files_unredactable}")
        typer.echo(f"  Skipped/errors     : {summary.files_skipped}")
        typer.echo(f"  Output folder      : {summary.out_root}")
    typer.echo("-" * 50)

    if summary.unredactable_paths:
        typer.echo(
            f"\n  ! {len(summary.unredactable_paths)} file(s) could not be redacted "
            f"(pdf/doc/image) - NOT copied, handle manually:",
            err=True,
        )
        for p in summary.unredactable_paths[:10]:
            typer.echo(f"    {p}", err=True)


# ---------------------------------------------------------------------------
# scanmenow migrate
# ---------------------------------------------------------------------------

@app.command()
def migrate(
    path: Optional[Path] = typer.Argument(
        None,
        help="Directory or file to migrate.",
    ),
    to: Path = typer.Option(
        ...,
        "--to",
        help="Destination root folder (required). Source structure is mirrored.",
    ),
    job: Optional[str] = typer.Option(
        None,
        "--job",
        help="Migrate every file that had a finding in this scan job ID "
             "(files with sensitive data).",
    ),
    file: Optional[List[Path]] = typer.Option(
        None,
        "--file",
        help="Migrate a specific file (repeatable).",
    ),
    move: bool = typer.Option(
        False,
        "--move",
        help="Relocate: delete each source only after its copy is hash-verified. "
             "Default is copy (source kept).",
    ),
    run_as: Optional[str] = typer.Option(
        None,
        "--run-as",
        help="DOMAIN\\user to access source/destination as (prompts for password).",
    ),
) -> None:
    """
    Migrate files to another location, verified by SHA-256. Content is NOT
    modified (no redaction). A lineage manifest is written to the destination.

    \b
      scanmenow migrate <path> --to D:\\archive
      scanmenow migrate --job <id> --to \\\\server\\share   (files with findings)
      scanmenow migrate --file a --file b --to D:\\out --move
    """
    from scanmenow.migration import MigrationSummary, migrate_files
    from scanmenow.reduction.sweep import files_with_findings
    from scanmenow.security import maybe_impersonate
    from scanmenow.storage.db import get_db_path

    credentials = _resolve_run_as(run_as)
    files: Optional[List[Path]] = None
    if job:
        import sqlite3
        conn = sqlite3.connect(str(get_db_path()))
        row = conn.execute(
            "SELECT source_path FROM scan_jobs WHERE job_id=?", (job,)
        ).fetchone()
        conn.close()
        if not row:
            typer.echo(f"No scan job {job} found.", err=True)
            raise typer.Exit(code=1)
        src_root = Path(row[0])
        files = files_with_findings(job)
    elif file:
        files = list(file)
        src_root = Path(os.path.commonpath([str(f.parent) for f in files]))
    elif path:
        src_root = path
    else:
        typer.echo("Provide a path, --job <id>, or --file <path>.", err=True)
        raise typer.Exit(code=1)

    verb = "Moving" if move else "Copying"
    typer.echo(f"{verb} -> {to} (verified, content unchanged) ...")

    with maybe_impersonate(credentials):
        summary: MigrationSummary = migrate_files(
            src_root=src_root,
            dst_root=to,
            files=files,
            move=move,
            job_id=job,
        )

    typer.echo("")
    typer.echo("-" * 50)
    typer.echo(f"  Mode               : {summary.mode}")
    typer.echo(f"  Files migrated     : {summary.files_migrated}")
    typer.echo(f"  Files failed       : {summary.files_failed}")
    typer.echo(f"  Bytes moved        : {summary.total_bytes}")
    typer.echo(f"  Destination        : {summary.dest_root}")
    if summary.manifest_path:
        typer.echo(f"  Lineage manifest   : {summary.manifest_path}")
    typer.echo("-" * 50)

    if summary.failures:
        typer.echo(f"\n  {len(summary.failures)} failure(s):", err=True)
        for f in summary.failures[:10]:
            typer.echo(f"    {f.source}: {f.error}", err=True)


# ---------------------------------------------------------------------------
# scanmenow retain
# ---------------------------------------------------------------------------

@app.command()
def retain(
    job: str = typer.Option(
        ...,
        "--job",
        help="Scan job ID whose flagged files are evaluated for retention.",
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Act for real: move managed/archive-tier files and recycle expired ones. "
             "Default is a dry-run that only reports what WOULD happen.",
    ),
    manage_now: bool = typer.Option(
        False,
        "--manage-now",
        help="Move every non-expired flagged file to the retention folder now, "
             "without waiting for archive age.",
    ),
    retention_dir: Optional[Path] = typer.Option(
        None,
        "--retention-dir",
        help="Folder to move managed/archive-tier files into (structure mirrored). "
             "Without it, files are reported but not moved.",
    ),
    policy_file: Optional[Path] = typer.Option(
        None,
        "--policy",
        help="JSON retention policy (class_windows, default_window, entity_class, "
             "legal_holds). Defaults are placeholders — set your own legal rules.",
    ),
    audit: Optional[Path] = typer.Option(
        None,
        "--audit",
        help="Audit log path (default: ~/.scanmenow/retention-audit-<ts>.jsonl).",
    ),
    run_as: Optional[str] = typer.Option(
        None,
        "--run-as",
        help="DOMAIN\\user to access the files as (prompts for password).",
    ),
) -> None:
    """
    Evaluate retention windows by data class, move managed files, and delete expired files.

    A file's window is the LONGEST window of any sensitive data it holds. Files
    under legal hold are never deleted. Deletion goes to the Recycle Bin and is
    recorded in an audit log. DRY-RUN by default. Pass --manage-now to move
    flagged files immediately while still attaching their retention class and
    delete window.
    """
    import sqlite3

    from scanmenow.retention import (
        default_policy, evaluate_retention, load_policy,
    )
    from scanmenow.security import maybe_impersonate
    from scanmenow.storage.db import get_db_path

    credentials = _resolve_run_as(run_as)

    conn = sqlite3.connect(str(get_db_path()))
    rows = conn.execute(
        "SELECT source_file, entity_type FROM findings WHERE job_id=?", (job,)
    ).fetchall()
    conn.close()
    if not rows:
        typer.echo(f"No findings for job {job}.", err=True)
        raise typer.Exit(code=1)

    file_types: dict = {}
    for source_file, entity_type in rows:
        file_types.setdefault(Path(source_file), set()).add(entity_type)

    policy = load_policy(policy_file) if policy_file else default_policy()

    if apply:
        typer.echo(
            f"APPLY: among {len(file_types)} file(s), managed/archive-tier files move and "
            "expired files go to the Recycle Bin."
        )
    else:
        typer.echo(f"DRY-RUN: evaluating {len(file_types)} file(s); nothing changed.")

    with maybe_impersonate(credentials):
        # Age comes from each file's own retention stamp (no database). Unstamped
        # files are stamped now, freezing today as their retention start.
        report = evaluate_retention(
            file_types,
            policy=policy,
            apply=apply,
            audit_path=audit,
            retention_dir=retention_dir,
            manage_now=manage_now,
        )

    typer.echo("")
    typer.echo("-" * 50)
    typer.echo(f"  Mode               : {'APPLIED' if apply else 'dry-run'}")
    typer.echo(f"  Evaluated          : {report.evaluated}")
    typer.echo(f"  To manage/move     : {report.to_archive}")
    typer.echo(f"  Managed (moved)    : {report.archived}")
    typer.echo(f"  Expired            : {report.expired}")
    typer.echo(f"  Deleted (recycled) : {report.deleted}")
    typer.echo(f"  Retained           : {report.retained}")
    typer.echo(f"  Legal hold         : {report.held}")
    typer.echo(f"  Errors             : {report.errors}")
    typer.echo(f"  Audit log          : {report.audit_path}")
    typer.echo("-" * 50)

    if not apply:
        pending = [d for d in report.decisions if d.status in ("archive", "expired")]
        if pending:
            typer.echo("\n  Pending action (oldest first):")
            for d in sorted(pending, key=lambda d: -d.age_days)[:15]:
                act = "MOVE" if d.status == "archive" else "DELETE"
                typer.echo(
                    f"    {act}: {d.age_days / 365.25:.1f}y old "
                    f"({d.governing_class}, archive>{d.archive_years}y "
                    f"delete>{d.delete_years}y) [{d.age_basis}]: {d.path}"
                )


# ---------------------------------------------------------------------------
# scanmenow stamp
# ---------------------------------------------------------------------------

@app.command()
def stamp(
    job: Optional[str] = typer.Option(
        None, "--job", help="Stamp every file flagged in this scan job."
    ),
    file: Optional[List[Path]] = typer.Option(
        None, "--file", help="Stamp a specific file (repeatable)."
    ),
    path: Optional[Path] = typer.Argument(None, help="Directory or file to stamp."),
    run_as: Optional[str] = typer.Option(
        None, "--run-as", help="DOMAIN\\user to write as (prompts for password)."
    ),
) -> None:
    """
    Stamp a frozen retention-start date onto files (today's date), embedded in the
    file's own metadata — no database. Existing stamps are never overwritten.
    """
    import sqlite3

    from scanmenow.retention import stamp_file
    from scanmenow.security import maybe_impersonate
    from scanmenow.storage.db import get_db_path
    from scanmenow.walker.walker import FileSystemWalker

    credentials = _resolve_run_as(run_as)

    if job:
        conn = sqlite3.connect(str(get_db_path()))
        rows = conn.execute(
            "SELECT DISTINCT source_file FROM findings WHERE job_id=?", (job,)
        ).fetchall()
        conn.close()
        targets = [Path(r[0]) for r in rows]
    elif file:
        targets = list(file)
    elif path and path.is_dir():
        targets = list(FileSystemWalker(root=path).walk())
    elif path:
        targets = [path]
    else:
        typer.echo("Provide a path, --job <id>, or --file <path>.", err=True)
        raise typer.Exit(code=1)

    stamped = already = errors = 0
    with maybe_impersonate(credentials):
        for target in targets:
            result = stamp_file(target)
            if result == "stamped":
                stamped += 1
            elif result == "already":
                already += 1
            else:
                errors += 1
                typer.echo(f"  {target}: {result}", err=True)

    typer.echo(
        f"Stamped {stamped}, already stamped {already}, errors {errors} "
        f"({len(targets)} file(s))."
    )


if __name__ == "__main__":
    app()
