"""CreditCardRecognizer — payment card numbers (Luhn + brand validated).

Safe to detect UNLABELED: requires a known brand prefix AND a valid Luhn
checksum, so random 16-digit decoys (order numbers, etc.) do not match.
"""

from __future__ import annotations

import re
from typing import List

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


def _luhn_ok(num: str) -> bool:
    total, alt = 0, False
    for ch in reversed(num):
        d = ord(ch) - 48
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def _brand(num: str) -> bool:
    if num.startswith("4") and len(num) in (13, 16, 19):
        return True
    if num[:2] in {"34", "37"} and len(num) == 15:
        return True
    if 51 <= int(num[:2] or 0) <= 55 and len(num) == 16:
        return True
    if 2221 <= int(num[:4] or 0) <= 2720 and len(num) == 16:
        return True
    if (num.startswith("6011") or num[:2] == "65") and len(num) == 16:
        return True
    return False


class CreditCardRecognizer(EntityRecognizer):
    """Detect payment card numbers via brand prefix + Luhn checksum."""

    CC_RE = re.compile(r"(?<![\d-])(?P<cc>(?:\d[ -]?){12,18}\d)(?![\d-])")
    LABEL_RE = re.compile(r"(?i)\b(?:card|pan|payment|credit\s*card)\b")

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["CREDIT_CARD"],
            name="CreditCardRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "CREDIT_CARD" not in entities:
            return []

        results: list[RecognizerResult] = []
        for match in self.CC_RE.finditer(text):
            raw = match.group("cc")
            digits = re.sub(r"[ -]", "", raw)
            if not (13 <= len(digits) <= 19):
                continue
            if not (_brand(digits) and _luhn_ok(digits)):
                continue
            start, end = match.span("cc")
            labeled = bool(self.LABEL_RE.search(text[max(0, start - 25):start]))
            results.append(RecognizerResult("CREDIT_CARD", start, end,
                                            0.95 if labeled else 0.85))
        return results
