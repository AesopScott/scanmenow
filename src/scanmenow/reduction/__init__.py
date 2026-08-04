"""Reduction engine — redacts detected PII/PHI into masked copies of files."""

from scanmenow.reduction.redactor import (
    RedactionResult,
    redact_file,
    redact_in_place,
    redact_unit,
)

__all__ = ["RedactionResult", "redact_file", "redact_in_place", "redact_unit"]
