"""NpiRecognizer — U.S. National Provider Identifier (10 digits, Luhn-checked).

The NPI check digit is the Luhn of the prefix "80840" + first 9 digits. That
validation makes unlabeled detection safe (random 10-digit IDs rarely pass).
"""

from __future__ import annotations

import re
from typing import List

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


def _npi_valid(npi: str) -> bool:
    if len(npi) != 10 or not npi.isdigit():
        return False
    base = "80840" + npi[:9]
    total, alt = 0, True  # rightmost of base is doubled
    for ch in reversed(base):
        d = ord(ch) - 48
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return (total + int(npi[9])) % 10 == 0


class NpiRecognizer(EntityRecognizer):
    """Detect National Provider Identifiers (label OR valid Luhn check digit)."""

    NPI_RE = re.compile(r"(?<!\d)(?P<npi>\d{10})(?!\d)")
    LABEL_RE = re.compile(r"(?i)\b(?:NPI|provider\s*id)\b")

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["NPI"],
            name="NpiRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "NPI" not in entities:
            return []

        results: list[RecognizerResult] = []
        for match in self.NPI_RE.finditer(text):
            npi = match.group("npi")
            start, end = match.span("npi")
            labeled = bool(self.LABEL_RE.search(text[max(0, start - 20):start]))
            valid = _npi_valid(npi)
            if not (labeled or valid):
                continue
            results.append(RecognizerResult("NPI", start, end,
                                            0.85 if valid else 0.6))
        return results
