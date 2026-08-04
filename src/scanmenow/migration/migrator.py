"""
Migrate files between locations — copy (default) or move — with verification.

Content is never modified (no redaction). Each file is copied with metadata,
verified by SHA-256, and only then is the source removed in move mode — so a
failed or interrupted migration never loses data. A lineage manifest recording
every source -> destination mapping (with hash and size) is written to the
destination root, preserving an audit trail of what moved where.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

from scanmenow.walker.walker import FileSystemWalker

_CHUNK = 1 << 20  # 1 MiB
MANIFEST_NAME = "_migration_manifest.json"


@dataclass
class MigrationResult:
    source: str
    dest: str | None
    status: str  # "migrated" | "failed" | "skipped"
    bytes: int = 0
    sha256: str = ""
    error: str | None = None


@dataclass
class MigrationSummary:
    dest_root: str
    mode: str = "copy"  # "copy" | "move"
    files_migrated: int = 0
    files_failed: int = 0
    total_bytes: int = 0
    manifest_path: str | None = None
    results: List[MigrationResult] = field(default_factory=list)
    failures: List[MigrationResult] = field(default_factory=list)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def migrate_file(src: Path, dst: Path, move: bool = False) -> MigrationResult:
    """
    Copy `src` to `dst` (preserving metadata) and verify by SHA-256.

    In move mode the source is deleted only after the destination hash matches,
    so the original is never lost to a partial or corrupt copy.
    """
    src_str = str(src)
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

        src_hash = _sha256(src)
        if _sha256(dst) != src_hash:
            dst.unlink(missing_ok=True)
            return MigrationResult(
                src_str, None, "failed", error="hash mismatch after copy"
            )

        size = dst.stat().st_size
        if move:
            src.unlink()
        return MigrationResult(src_str, str(dst), "migrated", size, src_hash)
    except Exception as exc:
        # Leave the source intact; remove any partial destination.
        if not move:
            try:
                if dst.exists():
                    dst.unlink()
            except OSError:
                pass
        return MigrationResult(src_str, None, "failed", error=str(exc))


def migrate_files(
    src_root: Path,
    dst_root: Path,
    files: Optional[List[Path]] = None,
    move: bool = False,
    write_manifest: bool = True,
    job_id: Optional[str] = None,
    progress_callback: Optional[Callable[[Path], None]] = None,
) -> MigrationSummary:
    """
    Migrate files into dst_root, mirroring each path relative to src_root.

    If `files` is None, walks src_root for all supported files. Writes a lineage
    manifest to dst_root unless write_manifest is False.
    """
    mode = "move" if move else "copy"
    summary = MigrationSummary(dest_root=str(dst_root), mode=mode)

    if files is None:
        if src_root.is_file():
            targets = [src_root]
            src_root = src_root.parent
        else:
            targets = list(FileSystemWalker(root=src_root).walk())
    else:
        targets = files

    src_root = src_root.resolve()

    for src in targets:
        if progress_callback:
            progress_callback(src)
        try:
            rel = src.resolve().relative_to(src_root)
        except ValueError:
            rel = Path(src.name)
        dst = dst_root / rel

        result = migrate_file(src, dst, move=move)
        summary.results.append(result)
        if result.status == "migrated":
            summary.files_migrated += 1
            summary.total_bytes += result.bytes
        else:
            summary.files_failed += 1
            summary.failures.append(result)

    if write_manifest and summary.results:
        summary.manifest_path = _write_manifest(dst_root, summary, job_id)

    return summary


def _write_manifest(
    dst_root: Path, summary: MigrationSummary, job_id: Optional[str]
) -> str:
    dst_root.mkdir(parents=True, exist_ok=True)
    manifest = dst_root / MANIFEST_NAME
    payload = {
        "mode": summary.mode,
        "scan_job_id": job_id,
        "files_migrated": summary.files_migrated,
        "files_failed": summary.files_failed,
        "total_bytes": summary.total_bytes,
        "lineage": [
            {
                "source": r.source,
                "dest": r.dest,
                "status": r.status,
                "bytes": r.bytes,
                "sha256": r.sha256,
                "error": r.error,
            }
            for r in summary.results
        ],
    }
    manifest.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return str(manifest)
