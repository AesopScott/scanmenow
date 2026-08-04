"""IbanRecognizer — International Bank Account Numbers.

Detects IBAN-shaped tokens (country code + check digits + BBAN). A valid
ISO 13616 mod-97 checksum gives high confidence; a label or grouped format
gives lower confidence so labeled-but-test values are still surfaced.
"""

from __future__ import annotations

import re
from typing import List

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


def _mod97_ok(iban: str) -> bool:
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(ord(c) - 55) if c.isalpha() else c for c in rearranged)
    try:
        return int(digits) % 97 == 1
    except ValueError:
        return False


class IbanRecognizer(EntityRecognizer):
    """Detect IBANs by format, validated by mod-97 / label when possible."""

    IBAN_RE = re.compile(
        r"\b(?P<iban>[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{2,4}){2,8})\b"
    )
    LABEL_RE = re.compile(r"(?i)\biban\b")

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["IBAN"],
            name="IbanRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "IBAN" not in entities:
            return []

        results: list[RecognizerResult] = []
        for match in self.IBAN_RE.finditer(text):
            raw = match.group("iban")
            compact = raw.replace(" ", "")
            if not (15 <= len(compact) <= 34):
                continue
            start, end = match.span("iban")
            labeled = bool(self.LABEL_RE.search(text[max(0, start - 12):start]))
            grouped = " " in raw
            if _mod97_ok(compact):
                score = 0.9
            elif labeled:
                score = 0.65
            elif grouped:
                score = 0.5
            else:
                continue
            results.append(RecognizerResult("IBAN", start, end, score))
        return results
