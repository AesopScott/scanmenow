"""MedicalRecordRecognizer — HIPAA Safe Harbor identifier #8."""

from __future__ import annotations

import re
from typing import List

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


class MedicalRecordRecognizer(EntityRecognizer):
    """Detect medical record numbers without relying on NLP context boosts."""

    LABEL_RE = re.compile(
        r"\b(?:MRN|M\s*R\s*N|MR|Medical[_\s-]+Record(?:[_\s-]+Number)?|"
        r"Record[_\s-]+(?:Number|No\.?|#)|Chart[_\s-]+(?:Number|No\.?|#)|"
        r"Record\s*#|Patient[_\s-]+(?:ID|Number|No\.?|#))"
        r"[\s\"':=#._-]+(?:MRN[\s:#.-]*)?"
        r"(?P<mrn>(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{4,14})\b",
        re.IGNORECASE,
    )
    PREFIXED_RE = re.compile(
        r"\b(?:MRN|M\s*R\s*N|MR)[-:\s]{0,2}(?P<mrn>(?=[A-Z0-9-]*\d)[A-Z0-9-]{5,12})\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["MEDICAL_RECORD_NUMBER"],
            name="MedicalRecordRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "MEDICAL_RECORD_NUMBER" not in entities:
            return []

        results: list[RecognizerResult] = []
        seen: set[tuple[int, int]] = set()

        for regex, score in (
            (self.LABEL_RE, 0.85),
            (self.PREFIXED_RE, 0.80),
        ):
            for match in regex.finditer(text):
                start, end = match.span("mrn")
                if (start, end) in seen:
                    continue
                # Skip product/part codes that share the "MR-" shape
                # (e.g. "Part MR-9425", "Model MR-12").
                pre = text[max(0, start - 14):start].lower()
                if any(w in pre for w in ("part", "model", "sku", "lot ", "item", "unit")):
                    continue
                results.append(
                    RecognizerResult("MEDICAL_RECORD_NUMBER", start, end, score)
                )
                seen.add((start, end))

        return results
