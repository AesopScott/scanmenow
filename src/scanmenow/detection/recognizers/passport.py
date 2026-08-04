"""PassportRecognizer — passport numbers.

Passport numbers carry no checksum, so unlabeled detection is unsafe (they
collide with many alphanumeric IDs). This recognizer is label-gated to keep
precision high; it surfaces values that appear next to a passport label.
"""

from __future__ import annotations

import re
from typing import List

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


class PassportRecognizer(EntityRecognizer):
    """Detect passport numbers when labeled as such."""

    PASSPORT_RE = re.compile(
        r"\b(?:Passport(?:\s*(?:No\.?|Number|#))?)"
        r"[\s:#.\-]*(?P<pp>(?=[A-Z0-9]*\d)[A-Z0-9]{6,9})\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["PASSPORT"],
            name="PassportRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "PASSPORT" not in entities:
            return []

        return [
            RecognizerResult("PASSPORT", *match.span("pp"), 0.8)
            for match in self.PASSPORT_RE.finditer(text)
        ]
