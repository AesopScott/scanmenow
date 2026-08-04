"""Tests for the migration engine."""

from __future__ import annotations

import json

from scanmenow.migration import migrate_file, migrate_files
from scanmenow.migration.migrator import MANIFEST_NAME


def test_copy_keeps_source_and_verifies(tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("payload", encoding="utf-8")
    dst = tmp_path / "out" / "a.txt"

    result = migrate_file(src, dst, move=False)

    assert result.status == "migrated"
    assert result.sha256
    assert src.exists()  # copy keeps source
    assert dst.read_text(encoding="utf-8") == "payload"


def test_move_deletes_source_after_verify(tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("payload", encoding="utf-8")
    dst = tmp_path / "out" / "a.txt"

    result = migrate_file(src, dst, move=True)

    assert result.status == "migrated"
    assert not src.exists()  # source removed after verified copy
    assert dst.read_text(encoding="utf-8") == "payload"


def test_migrate_files_mirrors_structure_and_writes_manifest(tmp_path):
    root = tmp_path / "src"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "a.txt").write_text("one", encoding="utf-8")
    (root / "b.txt").write_text("two", encoding="utf-8")
    dst = tmp_path / "dest"

    summary = migrate_files(root, dst, move=False, job_id="job-123")

    assert summary.files_migrated == 2
    assert summary.files_failed == 0
    assert (dst / "sub" / "a.txt").exists()
    assert (dst / "b.txt").exists()

    manifest = json.loads((dst / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["mode"] == "copy"
    assert manifest["scan_job_id"] == "job-123"
    assert len(manifest["lineage"]) == 2
    assert all(entry["sha256"] for entry in manifest["lineage"])


def test_failed_migration_keeps_source(tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("payload", encoding="utf-8")
    # Destination parent is an existing FILE -> mkdir/copy fails.
    blocker = tmp_path / "blocked"
    blocker.write_text("x", encoding="utf-8")
    dst = blocker / "a.txt"

    result = migrate_file(src, dst, move=True)

    assert result.status == "failed"
    assert src.exists()  # never lose the source on failure
