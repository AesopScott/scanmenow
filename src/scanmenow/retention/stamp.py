"""
Stamp a retention date onto the FILE itself — no database.

The clock travels with the file and survives even if ScanMeNow and its data are
gone. Two mechanisms, chosen per file type:

  - OOXML (.docx/.xlsx/.pptx): an embedded custom document property
    "ScanMeNowRetention". Travels inside the file across copy/zip/email.
  - Everything else on Windows: an NTFS Alternate Data Stream
    ("scanmenow.retention"). Invisible, content untouched. Survives NTFS->NTFS
    copy/move; lost crossing to non-NTFS or through some transfers.
  - Everything else on Linux/macOS where available: a user extended attribute
    ("user.scanmenow.retention"). Content remains untouched; support depends on
    filesystem mount options.

Stamps are FROZEN: an existing stamp is never overwritten, so the clock starts
once. The stored value is the ISO-8601 UTC datetime the file was first stamped.
"""

from __future__ import annotations

import io
import os
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape

STAMP_NAME = "ScanMeNowRetention"
ADS_STREAM = "scanmenow.retention"
XATTR_NAME = "user.scanmenow.retention"
OOXML_EXTS = {".docx", ".xlsx", ".pptx"}

_CT = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
    "custom-properties"
)
_NS_CUSTOM = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
_NS_VT = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
_FMTID = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _iso_to_epoch(value: str) -> Optional[float]:
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return None


# --- NTFS Alternate Data Stream --------------------------------------------

def _ads_path(path: Path) -> str:
    return f"{path}:{ADS_STREAM}"


def _read_ads(path: Path) -> Optional[str]:
    try:
        with open(_ads_path(path), "r", encoding="utf-8") as handle:
            return handle.read().strip() or None
    except (FileNotFoundError, OSError):
        return None


def _write_ads(path: Path, value: str) -> None:
    with open(_ads_path(path), "w", encoding="utf-8") as handle:
        handle.write(value)


# --- POSIX extended attribute ----------------------------------------------

def _read_xattr(path: Path) -> Optional[str]:
    if not hasattr(os, "getxattr"):
        return None
    try:
        value = os.getxattr(path, XATTR_NAME)
        return value.decode("utf-8").strip() or None
    except (AttributeError, OSError):
        return None


def _write_xattr(path: Path, value: str) -> None:
    if not hasattr(os, "setxattr"):
        raise OSError("extended attributes are not available on this platform")
    os.setxattr(path, XATTR_NAME, value.encode("utf-8"))


def _read_native_stamp(path: Path) -> Optional[str]:
    if sys.platform == "win32":
        return _read_ads(path)
    return _read_xattr(path)


def _write_native_stamp(path: Path, value: str) -> None:
    if sys.platform == "win32":
        _write_ads(path, value)
    else:
        _write_xattr(path, value)


# --- OOXML embedded custom property ----------------------------------------

def _read_ooxml(path: Path) -> Optional[str]:
    try:
        with zipfile.ZipFile(path) as zf:
            if "docProps/custom.xml" not in zf.namelist():
                return None
            xml = zf.read("docProps/custom.xml").decode("utf-8", "replace")
    except (OSError, zipfile.BadZipFile):
        return None
    # Lightweight parse: find our named property's <vt:lpwstr> value.
    marker = f'name="{STAMP_NAME}"'
    idx = xml.find(marker)
    if idx == -1:
        return None
    start = xml.find(">", idx)
    open_tag = xml.find("<vt:lpwstr>", start)
    if open_tag == -1:
        return None
    open_tag += len("<vt:lpwstr>")
    close_tag = xml.find("</vt:lpwstr>", open_tag)
    if close_tag == -1:
        return None
    return xml[open_tag:close_tag].strip() or None


def _custom_xml(value: str) -> bytes:
    safe = escape(value)
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
        f'<Properties xmlns="{_NS_CUSTOM}" xmlns:vt="{_NS_VT}">'
        f'<property fmtid="{_FMTID}" pid="2" name="{STAMP_NAME}">'
        f"<vt:lpwstr>{safe}</vt:lpwstr></property></Properties>"
    ).encode("utf-8")


def _ensure_content_type(data: bytes) -> bytes:
    text = data.decode("utf-8")
    if "/docProps/custom.xml" in text:
        return data
    override = (
        f'<Override PartName="/docProps/custom.xml" ContentType="{_CT}"/>'
    )
    return text.replace("</Types>", override + "</Types>").encode("utf-8")


def _ensure_root_rels(data: bytes) -> bytes:
    text = data.decode("utf-8")
    if _REL_TYPE in text:
        return data
    rel = (
        '<Relationship Id="rIdScanMeNow" '
        f'Type="{_REL_TYPE}" Target="docProps/custom.xml"/>'
    )
    return text.replace("</Relationships>", rel + "</Relationships>").encode("utf-8")


def _write_ooxml(path: Path, value: str) -> None:
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        parts = {name: zf.read(name) for name in names}

    parts["[Content_Types].xml"] = _ensure_content_type(parts["[Content_Types].xml"])
    parts["_rels/.rels"] = _ensure_root_rels(parts["_rels/.rels"])
    parts["docProps/custom.xml"] = _custom_xml(value)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
        # Keep [Content_Types].xml first, as Office expects.
        ordered = ["[Content_Types].xml"] + [
            n for n in parts if n != "[Content_Types].xml"
        ]
        for name in ordered:
            out.writestr(name, parts[name])
    path.write_bytes(buffer.getvalue())


# --- public API -------------------------------------------------------------

def read_stamp(path: Path) -> Optional[float]:
    """Return the retention-start epoch stamped on the file, or None."""
    path = Path(path)
    raw = _read_ooxml(path) if path.suffix.lower() in OOXML_EXTS else None
    if raw is None:
        raw = _read_native_stamp(path)
    return _iso_to_epoch(raw) if raw else None


def stamp_file(path: Path, when: Optional[str] = None) -> str:
    """
    Stamp a frozen retention-start date onto the file. Returns:
      "already"     — a stamp already exists (left untouched)
      "stamped"     — a new stamp was written
      "error:<msg>" — stamping failed (e.g. non-NTFS target for the ADS path)
    """
    path = Path(path)
    if read_stamp(path) is not None:
        return "already"
    value = when or _now_iso()
    try:
        if path.suffix.lower() in OOXML_EXTS:
            try:
                _write_ooxml(path, value)
                return "stamped"
            except (OSError, zipfile.BadZipFile, KeyError):
                _write_native_stamp(path, value)  # fall back if the OOXML is unusual
                return "stamped"
        _write_native_stamp(path, value)
        return "stamped"
    except OSError as exc:
        return f"error:{exc}"
