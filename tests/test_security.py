"""Tests for run-as impersonation helpers (no real domain required)."""

import pytest

from scanmenow.security import (
    Credentials,
    ImpersonationError,
    can_elevate,
    is_admin,
    maybe_impersonate,
    validate_credentials,
)


def test_credentials_display_formats_account():
    assert Credentials("CORP", "alice", "secret").display == "CORP\\alice"
    assert Credentials("", "bob", "secret").display == "bob"


def test_credentials_display_never_includes_password():
    creds = Credentials("CORP", "alice", "hunter2")
    assert "hunter2" not in creds.display


def test_maybe_impersonate_none_runs_body_as_current_user():
    ran = []
    with maybe_impersonate(None):
        ran.append(True)
    assert ran == [True]


def test_elevation_status_is_boolean():
    # Never call relaunch_as_admin() in tests — it would trigger a UAC prompt.
    assert isinstance(is_admin(), bool)
    assert isinstance(can_elevate(), bool)


def test_validate_rejects_bad_credentials():
    # Either pywin32 logon fails (Windows) or pywin32 is unavailable (other OS);
    # both surface as ImpersonationError rather than silently succeeding.
    with pytest.raises(ImpersonationError):
        validate_credentials(
            Credentials("NOSUCHDOMAIN_ZZZ", "nouser_zzz_qqq", "bad-password-xyz")
        )
