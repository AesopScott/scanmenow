"""Migration engine — relocate/copy files between locations with verification."""

from scanmenow.migration.migrator import (
    MigrationResult,
    MigrationSummary,
    migrate_file,
    migrate_files,
)

__all__ = [
    "MigrationResult",
    "MigrationSummary",
    "migrate_file",
    "migrate_files",
]
