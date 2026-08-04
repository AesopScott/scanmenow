"""
Local privilege elevation (Windows UAC).

Distinct from run-as alternate domain credentials: this relaunches the SAME app
as Administrator using the current user, for cases where the operator already
has admin rights but the process is not elevated (e.g. ACL-protected local files).

Credentials remain optional everywhere — the default is to run with whatever
privileges the current process already has. Elevation and run-as are both opt-in.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys


def is_admin() -> bool:
    """Return True if the current process is running elevated (Administrator)."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:
        return False


def can_elevate() -> bool:
    """Return True if elevation is available on this platform."""
    return os.name == "nt" and not is_admin()


def relaunch_as_admin() -> bool:
    """
    Relaunch this application elevated via UAC. Returns True if a new elevated
    process was started (caller should then exit), False if already elevated or
    the user declined the UAC prompt.
    """
    if is_admin():
        return False

    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = subprocess.list2cmdline(sys.argv[1:])
    else:
        exe = sys.executable
        params = subprocess.list2cmdline([os.path.abspath(sys.argv[0]), *sys.argv[1:]])

    try:
        # ShellExecuteW with the "runas" verb triggers the UAC consent prompt.
        result = ctypes.windll.shell32.ShellExecuteW(  # type: ignore[attr-defined]
            None, "runas", exe, params, None, 1
        )
    except Exception:
        return False
    return int(result) > 32  # >32 indicates success per ShellExecute contract
