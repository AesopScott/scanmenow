"""DeviceIdentifierRecognizer — HIPAA Safe Harbor identifier #13."""

from __future__ import annotations

import re
from typing import List

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


class DeviceIdentifierRecognizer(EntityRecognizer):
    """Detect labeled device, equipment, serial, lot, and UDI identifiers."""

    LABEL_RE = re.compile(
        r"\b(?:Device\s+(?:Identifier|ID|Serial)|Device|Equipment\s+(?:ID|Serial)|"
        r"Asset\s+(?:ID|Number)|Instrument\s+ID|Model\s+Number|Lot\s+Number|"
        r"Batch\s+Number|UDI|Unique\s+Device\s+Identifier|Serial\s+(?:Number|No\.?|#)|"
        r"S/N|SN)"
        r"[\s:#.-]+(?P<device>(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{5,19})\b",
        re.IGNORECASE,
    )
    UDI_RE = re.compile(r"(?P<device>\(0[12]\)\d{13,14})", re.IGNORECASE)
    PREFIXED_RE = re.compile(
        r"\b(?P<device>DEV-[A-Z0-9]{4,12})\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["DEVICE_IDENTIFIER"],
            name="DeviceIdentifierRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "DEVICE_IDENTIFIER" not in entities:
            return []

        results: list[RecognizerResult] = []
        seen: set[tuple[int, int]] = set()
        for regex, score in (
            (self.LABEL_RE, 0.85),
            (self.UDI_RE, 0.85),
            (self.PREFIXED_RE, 0.75),
        ):
            for match in regex.finditer(text):
                start, end = match.span("device")
                if (start, end) in seen:
                    continue
                results.append(RecognizerResult("DEVICE_IDENTIFIER", start, end, score))
                seen.add((start, end))
        return results
