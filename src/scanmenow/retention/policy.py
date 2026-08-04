"""
Retention policy — map a file's detected data classes to retention thresholds.

Each data class has two thresholds in years:
  - archive_years: move the file to a retention/hold folder at this age
  - delete_years:  delete (Recycle Bin) the file at this age

A file's governing class is the one with the LONGEST delete window — you must
keep it until every legal obligation expires. Windows are DEFAULTS only; set them
to your organisation's legal requirements (or load a JSON policy).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

DAYS_PER_YEAR = 365.25

DEFAULT_ENTITY_CLASS: Dict[str, str] = {
    "MEDICAL_RECORD_NUMBER": "phi",
    "HEALTH_PLAN_BENEFICIARY_NUMBER": "phi",
    "HEALTH_PLAN_BENEFICIARY": "phi",
    "NPI": "phi",
    "BIOMETRIC_IDENTIFIER": "phi",
    "DATE_OF_BIRTH": "phi",
    "US_SSN": "phi",
    "PERSON": "phi",
    "CREDIT_CARD": "financial",
    "IBAN": "financial",
    "US_BANK_ROUTING_NUMBER": "financial",
    "ACCOUNT_NUMBER": "financial",
    "CLAIM_NUMBER": "financial",
    "PASSPORT": "identity",
    "US_DRIVER_LICENSE": "identity",
    "CERTIFICATE_LICENSE_NUMBER": "identity",
    "DEVICE_IDENTIFIER": "identity",
}

# DEFAULT (archive_years, delete_years) per class — placeholders, set your own.
DEFAULT_CLASS_WINDOWS: Dict[str, Tuple[float, float]] = {
    "phi": (1.0, 6.0),        # archive after 1y, delete after 6y (e.g. HIPAA)
    "financial": (2.0, 7.0),
    "identity": (1.0, 6.0),
}
DEFAULT_WINDOW: Tuple[float, float] = (1.0, 3.0)


@dataclass
class RetentionPolicy:
    class_windows: Dict[str, Tuple[float, float]] = field(
        default_factory=lambda: dict(DEFAULT_CLASS_WINDOWS)
    )
    default_window: Tuple[float, float] = DEFAULT_WINDOW
    entity_class: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ENTITY_CLASS))
    legal_holds: List[str] = field(default_factory=list)

    def windows_for(self, entity_types: Iterable[str]) -> Tuple[float, float, str]:
        """Return (archive_days, delete_days, governing_class) — longest delete wins."""
        classes = {self.entity_class.get(t, "default") for t in entity_types}
        if not classes:
            classes = {"default"}
        best = (-1.0, -1.0, "default")  # (archive_years, delete_years, class)
        for cls in classes:
            archive_y, delete_y = self.class_windows.get(cls, self.default_window)
            if delete_y > best[1]:
                best = (archive_y, delete_y, cls)
        return best[0] * DAYS_PER_YEAR, best[1] * DAYS_PER_YEAR, best[2]

    def is_held(self, path: Path) -> bool:
        text = str(path).replace("\\", "/").lower()
        return any(fnmatch(text, pattern.lower()) for pattern in self.legal_holds)


def default_policy() -> RetentionPolicy:
    return RetentionPolicy()


def load_policy(path: Path) -> RetentionPolicy:
    """Load a policy from JSON; missing keys fall back to defaults."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    base = RetentionPolicy()
    windows = dict(base.class_windows)
    for cls, pair in data.get("class_windows", {}).items():
        windows[cls] = (float(pair[0]), float(pair[1]))
    default_window = data.get("default_window")
    return RetentionPolicy(
        class_windows=windows,
        default_window=(
            (float(default_window[0]), float(default_window[1]))
            if default_window
            else base.default_window
        ),
        entity_class={**base.entity_class, **data.get("entity_class", {})},
        legal_holds=list(data.get("legal_holds", [])),
    )
