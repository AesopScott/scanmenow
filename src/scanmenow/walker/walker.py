"""
Filesystem walker — enumerates files under a root path applying skip patterns,
depth limits, symlink policy, and hidden-file policy.
"""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Callable, Iterator, List, Optional

# File formats supported by read_file_text() in reader.py.
# Any file whose suffix is not in this set is silently skipped by the walker.
SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({
    ".txt", ".csv", ".json",
    ".pdf",
    ".docx", ".xlsx", ".pptx",
    ".doc",
    ".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".gif",
})

# Directory / file patterns skipped by default.
# These are applied against the *name* (not the full path) of each entry.
DEFAULT_SKIP_PATTERNS: tuple[str, ...] = (
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
    "$Recycle.Bin",
    "Recycle Bin",
    "RECYCLER",
    "Recycler",
    "*.pyc",
    "*.log",
    "*.tmp",
)


class FileSystemWalker:
    """
    Walk a filesystem tree and yield paths to scannable files.

    Applies:
    - Skip patterns (glob-style, matched against entry name)
    - Max depth (relative to the root path; None = unlimited)
    - Symlink policy (follow_symlinks=False skips all symlinks)
    - Hidden-file policy (include_hidden=False skips entries whose name starts with '.')
    - Extension filter (only yields files in SUPPORTED_EXTENSIONS)

    Usage::

        walker = FileSystemWalker(Path("/data"), max_depth=3)
        for file_path in walker.walk():
            text = read_file_text(file_path)
    """

    def __init__(
        self,
        root: Path,
        max_depth: Optional[int] = None,
        extra_skip_patterns: Optional[List[str]] = None,
        follow_symlinks: bool = False,
        include_hidden: bool = False,
    ) -> None:
        """
        Args:
            root: Root directory (or single file) to scan.
            max_depth: Maximum traversal depth relative to root.
                       Depth 0 = root dir itself (yields files directly in root).
                       Depth 1 = root + one level down.
                       None = unlimited.
            extra_skip_patterns: Additional glob patterns merged with DEFAULT_SKIP_PATTERNS.
            follow_symlinks: If True, follow symbolic links. Default False (skip).
            include_hidden: If True, include hidden entries (name starts with '.').
                            Default False (skip hidden).
        """
        self.root = root.resolve()
        self.max_depth = max_depth
        self.skip_patterns: tuple[str, ...] = DEFAULT_SKIP_PATTERNS + tuple(
            extra_skip_patterns or []
        )
        self.follow_symlinks = follow_symlinks
        self.include_hidden = include_hidden

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def walk(self) -> Iterator[Path]:
        """
        Yield absolute Path objects for each scannable file under root.

        If root is a file, yields it directly (if it passes all filters).
        If root is a directory, recurses subject to depth / skip / hidden constraints.
        """
        if self.root.is_file():
            if self._accept_file(self.root):
                yield self.root
            return

        if not self.root.is_dir():
            return  # Root doesn't exist or is not accessible

        yield from self._recurse(self.root, depth=0)

    def walk_with_progress(
        self,
        progress_callback: Callable[[Path, str], None],
    ) -> Iterator[Path]:
        """
        Yield scannable files while reporting traversal progress.

        The callback receives the path and a status string:
        - "checking": entry is being inspected
        - "scannable": entry will be yielded for scanning
        - "skipped": entry was filtered out
        - "denied": directory could not be read
        """
        if self.root.is_file():
            progress_callback(self.root, "checking")
            if self._accept_file(self.root):
                progress_callback(self.root, "scannable")
                yield self.root
            else:
                progress_callback(self.root, "skipped")
            return

        if not self.root.is_dir():
            progress_callback(self.root, "denied")
            return

        yield from self._recurse(self.root, depth=0, progress_callback=progress_callback)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _recurse(
        self,
        directory: Path,
        depth: int,
        progress_callback: Optional[Callable[[Path, str], None]] = None,
    ) -> Iterator[Path]:
        """Recursively walk `directory` at the given depth."""
        try:
            entries = list(directory.iterdir())
        except PermissionError:
            if progress_callback:
                progress_callback(directory, "denied")
            return

        for entry in sorted(entries):
            if progress_callback:
                progress_callback(entry, "checking")

            # Symlink check (applies to both files and directories)
            if not self.follow_symlinks and entry.is_symlink():
                if progress_callback:
                    progress_callback(entry, "skipped")
                continue

            # Hidden check
            if not self.include_hidden and entry.name.startswith("."):
                if progress_callback:
                    progress_callback(entry, "skipped")
                continue

            # Skip-pattern check (against name only)
            if self._matches_skip(entry.name):
                if progress_callback:
                    progress_callback(entry, "skipped")
                continue

            if entry.is_dir():
                # Depth guard: if max_depth is set, don't recurse past it
                if self.max_depth is not None and depth >= self.max_depth:
                    if progress_callback:
                        progress_callback(entry, "skipped")
                    continue
                yield from self._recurse(entry, depth + 1, progress_callback)

            elif entry.is_file():
                if self._accept_file(entry):
                    if progress_callback:
                        progress_callback(entry, "scannable")
                    yield entry
                elif progress_callback:
                    progress_callback(entry, "skipped")

    def _accept_file(self, path: Path) -> bool:
        """Return True if path should be yielded to the caller."""
        # Symlink check for single-file roots
        if not self.follow_symlinks and path.is_symlink():
            return False

        # Hidden check for single-file roots
        if not self.include_hidden and path.name.startswith("."):
            return False

        # Skip-pattern check
        if self._matches_skip(path.name):
            return False

        # Extension filter
        return path.suffix.lower() in SUPPORTED_EXTENSIONS

    def _matches_skip(self, name: str) -> bool:
        """Return True if `name` matches any skip pattern."""
        for pattern in self.skip_patterns:
            if fnmatch.fnmatch(name, pattern):
                return True
        return False
