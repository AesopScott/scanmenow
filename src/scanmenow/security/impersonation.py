"""
Run-as: execute file I/O under alternate Windows domain credentials.

The operator supplies a ``domain\\user`` and password at run time; the tool then
accesses (and redacts) network shares as that account via Win32 LogonUser +
ImpersonateLoggedOnUser. Nothing is embedded or persisted — credentials live only
in memory for the duration of a run and are never logged.

Notes:
  - Impersonation is per-thread. Enter the context on the SAME thread that does
    the work (the scan/redact worker), and it reverts in a finally block.
  - LOGON32_LOGON_NEW_CREDENTIALS keeps the local identity but presents the new
    credentials for outbound network (SMB) auth — exactly the "reach the shares
    as another account" case.
  - Windows + pywin32 only. On other platforms or without pywin32, the functions
    raise ImpersonationError with an actionable message.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Iterator, Optional


class ImpersonationError(RuntimeError):
    """Raised when alternate-credential logon or impersonation fails."""


@dataclass
class Credentials:
    """Alternate run-as credentials. Held in memory only, never persisted."""

    domain: str
    username: str
    password: str

    @property
    def display(self) -> str:
        """Account label safe to show/log (never includes the password)."""
        return f"{self.domain}\\{self.username}" if self.domain else self.username


def _win32():
    try:
        import win32con  # noqa: PLC0415
        import win32security  # noqa: PLC0415
    except ImportError as exc:  # non-Windows or pywin32 missing
        raise ImpersonationError(
            "Run-as requires pywin32 on Windows; it is not available in this "
            "environment."
        ) from exc
    return win32security, win32con


def _logon(creds: Credentials, logon_type: int, provider: int):
    """Return a logon token for the credentials, or raise ImpersonationError."""
    win32security, _ = _win32()
    try:
        return win32security.LogonUser(
            creds.username,
            creds.domain or None,
            creds.password,
            logon_type,
            provider,
        )
    except Exception as exc:  # pywin32 raises pywintypes.error
        raise ImpersonationError(
            f"Logon failed for {creds.display}: {exc}"
        ) from exc


def validate_credentials(creds: Credentials) -> None:
    """
    Verify the password up front, before starting a sweep.

    Uses an INTERACTIVE/NETWORK logon, which validates the password against the
    domain immediately (unlike NEW_CREDENTIALS, which defers validation to the
    first network access). Raises ImpersonationError on failure.
    """
    _, win32con = _win32()
    token = _logon(
        creds,
        win32con.LOGON32_LOGON_NETWORK,
        win32con.LOGON32_PROVIDER_DEFAULT,
    )
    token.Close()


@contextlib.contextmanager
def impersonate(creds: Credentials) -> Iterator[None]:
    """
    Impersonate `creds` on the current thread for the duration of the block.

    Uses NEW_CREDENTIALS so the account's credentials are presented for outbound
    network (SMB) access while keeping the local identity — the right mode for
    reaching and rewriting files on remote shares.
    """
    win32security, win32con = _win32()
    token = _logon(
        creds,
        win32con.LOGON32_LOGON_NEW_CREDENTIALS,
        win32con.LOGON32_PROVIDER_WINNT50,
    )
    win32security.ImpersonateLoggedOnUser(token)
    try:
        yield
    finally:
        win32security.RevertToSelf()
        token.Close()


@contextlib.contextmanager
def maybe_impersonate(creds: Optional[Credentials]) -> Iterator[None]:
    """Impersonate when creds are given; otherwise run as the current user."""
    if creds is None:
        yield
        return
    with impersonate(creds):
        yield
