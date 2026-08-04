"""Filesystem walker and file-format reader package."""

from .walker import FileSystemWalker, SUPPORTED_EXTENSIONS, DEFAULT_SKIP_PATTERNS
from .reader import read_file_text

__all__ = [
    "FileSystemWalker",
    "SUPPORTED_EXTENSIONS",
    "DEFAULT_SKIP_PATTERNS",
    "read_file_text",
]
