"""Security helpers — run-as impersonation and local UAC elevation (both opt-in)."""

from scanmenow.security.elevation import (
    can_elevate,
    is_admin,
    relaunch_as_admin,
)
from scanmenow.security.impersonation import (
    Credentials,
    ImpersonationError,
    impersonate,
    maybe_impersonate,
    validate_credentials,
)

__all__ = [
    "Credentials",
    "ImpersonationError",
    "impersonate",
    "maybe_impersonate",
    "validate_credentials",
    "can_elevate",
    "is_admin",
    "relaunch_as_admin",
]
