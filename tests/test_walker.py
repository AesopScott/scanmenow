"""
Unit tests for FileSystemWalker — Proof Unit 1.

Verifies: skip patterns, max depth, symlink skip, hidden file policy,
path resolution, and unsupported extension filtering.

Run: uv run pytest tests/test_walker.py -v
"""

from pathlib import Path

import pytest

from scanmenow.walker.walker import (
    SUPPORTED_EXTENSIONS,
    FileSystemWalker,
)


# ---------------------------------------------------------------------------
# Fixtures — build a temporary directory tree
# ---------------------------------------------------------------------------

@pytest.fixture()
def tree(tmp_path: Path) -> Path:
    """
    Creates this layout under tmp_path:

        root/
          doc.txt          <- scannable
          report.pdf       <- scannable
          image.png        <- scannable
          skip.pyc         <- skip pattern match
          .hidden.txt      <- hidden file
          subdir/
            notes.csv      <- scannable
            deep/
              data.json    <- scannable (depth 2 from root)
          __pycache__/
            module.pyc     <- inside skip-pattern dir
          .hiddendir/
            secret.txt     <- inside hidden dir
          unsupported.xyz  <- unsupported extension
    """
    root = tmp_path / "root"
    root.mkdir()

    (root / "doc.txt").write_text("hello")
    (root / "report.pdf").write_bytes(b"%PDF-1.4")
    (root / "image.png").write_bytes(b"\x89PNG")
    (root / "skip.pyc").write_bytes(b"")
    (root / ".hidden.txt").write_text("secret")
    (root / "unsupported.xyz").write_text("nope")

    subdir = root / "subdir"
    subdir.mkdir()
    (subdir / "notes.csv").write_text("a,b,c")

    deep = subdir / "deep"
    deep.mkdir()
    (deep / "data.json").write_text('{"x": 1}')

    cache = root / "__pycache__"
    cache.mkdir()
    (cache / "module.pyc").write_bytes(b"")

    hdir = root / ".hiddendir"
    hdir.mkdir()
    (hdir / "secret.txt").write_text("private")

    return root


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_basic_walk_yields_supported_files(tree: Path) -> None:
    """Walker yields all supported files when no limits are set."""
    walker = FileSystemWalker(tree)
    found = {p.name for p in walker.walk()}
    assert "doc.txt" in found
    assert "report.pdf" in found
    assert "image.png" in found
    assert "notes.csv" in found
    assert "data.json" in found


def test_unsupported_extension_skipped(tree: Path) -> None:
    """Files with extensions not in SUPPORTED_EXTENSIONS are not yielded."""
    walker = FileSystemWalker(tree)
    found = {p.name for p in walker.walk()}
    assert "unsupported.xyz" not in found


def test_default_skip_pattern_pyc(tree: Path) -> None:
    """*.pyc files are skipped by the default skip pattern."""
    walker = FileSystemWalker(tree)
    found = {p.name for p in walker.walk()}
    assert "skip.pyc" not in found


def test_skip_pattern_directory(tree: Path) -> None:
    """Directories matching a skip pattern are not traversed."""
    walker = FileSystemWalker(tree)
    found = {p.name for p in walker.walk()}
    assert "module.pyc" not in found


def test_recycle_bin_directory_skipped_by_default(tmp_path: Path) -> None:
    """Windows Recycle Bin folders are skipped during broad drive scans."""
    recycle = tmp_path / "$Recycle.Bin"
    recycle.mkdir()
    (recycle / "deleted.txt").write_text("email: deleted@example.com", encoding="utf-8")

    walker = FileSystemWalker(tmp_path)
    found = {p.name for p in walker.walk()}

    assert "deleted.txt" not in found


def test_hidden_files_excluded_by_default(tree: Path) -> None:
    """Hidden files (name starts with '.') are excluded by default."""
    walker = FileSystemWalker(tree)
    found = {p.name for p in walker.walk()}
    assert ".hidden.txt" not in found


def test_hidden_directory_excluded_by_default(tree: Path) -> None:
    """Files inside hidden directories are excluded by default."""
    walker = FileSystemWalker(tree)
    found = {p.name for p in walker.walk()}
    assert "secret.txt" not in found


def test_include_hidden_yields_hidden_files(tree: Path) -> None:
    """include_hidden=True yields hidden files and traverses hidden dirs."""
    walker = FileSystemWalker(tree, include_hidden=True)
    found = {p.name for p in walker.walk()}
    assert ".hidden.txt" in found
    assert "secret.txt" in found


def test_max_depth_zero_yields_root_files_only(tree: Path) -> None:
    """max_depth=0 yields files directly in the root directory only."""
    walker = FileSystemWalker(tree, max_depth=0)
    found = {p.name for p in walker.walk()}
    assert "doc.txt" in found
    assert "report.pdf" in found
    assert "notes.csv" not in found
    assert "data.json" not in found


def test_max_depth_one_yields_one_level(tree: Path) -> None:
    """max_depth=1 yields files in root and one subdirectory level."""
    walker = FileSystemWalker(tree, max_depth=1)
    found = {p.name for p in walker.walk()}
    assert "doc.txt" in found
    assert "notes.csv" in found
    assert "data.json" not in found


def test_max_depth_unlimited_yields_all(tree: Path) -> None:
    """max_depth=None (default) yields files at all depths."""
    walker = FileSystemWalker(tree, max_depth=None)
    found = {p.name for p in walker.walk()}
    assert "data.json" in found


def test_extra_skip_pattern(tree: Path) -> None:
    """extra_skip_patterns merges with DEFAULT_SKIP_PATTERNS."""
    walker = FileSystemWalker(tree, extra_skip_patterns=["*.pdf"])
    found = {p.name for p in walker.walk()}
    assert "report.pdf" not in found
    assert "doc.txt" in found


def test_symlink_skipped_by_default(tree: Path) -> None:
    """Symlinks are skipped when follow_symlinks=False (default)."""
    link_target = tree / "doc.txt"
    link = tree / "link_to_doc.txt"
    try:
        link.symlink_to(link_target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks not supported on this platform")

    walker = FileSystemWalker(tree)
    found = {p.name for p in walker.walk()}
    assert "link_to_doc.txt" not in found


def test_symlink_followed_when_enabled(tree: Path) -> None:
    """Symlinks are followed when follow_symlinks=True."""
    link_target = tree / "doc.txt"
    link = tree / "link_to_doc.txt"
    try:
        link.symlink_to(link_target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks not supported on this platform")

    walker = FileSystemWalker(tree, follow_symlinks=True)
    found = {p.name for p in walker.walk()}
    assert "link_to_doc.txt" in found


def test_single_file_root_supported(tree: Path) -> None:
    """When root is a single supported file, yields it."""
    single = tree / "doc.txt"
    walker = FileSystemWalker(single)
    found = list(walker.walk())
    assert len(found) == 1
    assert found[0].name == "doc.txt"


def test_single_file_root_unsupported(tree: Path) -> None:
    """When root is a single file with unsupported extension, yields nothing."""
    single = tree / "unsupported.xyz"
    walker = FileSystemWalker(single)
    assert list(walker.walk()) == []


def test_path_resolution(tmp_path: Path) -> None:
    """Walker yields absolute paths."""
    f = tmp_path / "sample.txt"
    f.write_text("test")
    walker = FileSystemWalker(tmp_path)
    found = list(walker.walk())
    assert all(p.is_absolute() for p in found)


def test_supported_extensions_contains_all_required_formats() -> None:
    """SUPPORTED_EXTENSIONS contains every format specified in the task spec."""
    required = {
        ".txt", ".csv", ".json",
        ".pdf",
        ".docx", ".xlsx", ".pptx",
        ".doc",
        ".png", ".jpg", ".jpeg",
        ".tiff", ".tif", ".bmp", ".gif",
    }
    assert required <= SUPPORTED_EXTENSIONS


def test_walk_with_progress_reports_checking_and_scannable(tmp_path: Path) -> None:
    """walk_with_progress reports traversal states before yielding files."""
    root = tmp_path / "root"
    root.mkdir()
    supported = root / "sample.txt"
    unsupported = root / "notes.md"
    supported.write_text("email: progress@example.com", encoding="utf-8")
    unsupported.write_text("ignored", encoding="utf-8")
    events: list[tuple[str, str]] = []

    walker = FileSystemWalker(root)
    files = list(
        walker.walk_with_progress(
            lambda path, state: events.append((path.name, state))
        )
    )

    assert files == [supported]
    assert ("sample.txt", "checking") in events
    assert ("sample.txt", "scannable") in events
    assert ("notes.md", "skipped") in events
