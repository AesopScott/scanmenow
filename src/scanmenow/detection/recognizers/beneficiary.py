"""HealthPlanBeneficiaryRecognizer — HIPAA Safe Harbor identifier #9."""

from __future__ import annotations

import re
from typing import List

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


class HealthPlanBeneficiaryRecognizer(EntityRecognizer):
    """Detect health plan beneficiary, member, subscriber, and policy IDs."""

    LABEL_RE = re.compile(
        r"\b(?:Health\s+Plan\s+Beneficiary|Beneficiary|Member|Subscriber|"
        r"Insurance|Policy|Group|Coverage|Enrollment|Plan)"
        r"(?:[_\s]+(?:ID|Number|No\.?|#))?[\s\"':=#._-]+"
        r"(?P<beneficiary>(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{5,19})\b",
        re.IGNORECASE,
    )
    PREFIXED_RE = re.compile(
        r"\b(?P<beneficiary>(?:MEM|SUB|BEN|INS|POL|GRP|HP|HPLAN)[A-Z0-9-]*\d[A-Z0-9-]{5,11})\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["HEALTH_PLAN_BENEFICIARY"],
            name="HealthPlanBeneficiaryRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "HEALTH_PLAN_BENEFICIARY" not in entities:
            return []

        results: list[RecognizerResult] = []
        seen: set[tuple[int, int]] = set()
        for regex, score in ((self.LABEL_RE, 0.85), (self.PREFIXED_RE, 0.75)):
            for match in regex.finditer(text):
                start, end = match.span("beneficiary")
                if (start, end) in seen:
                    continue
                results.append(
                    RecognizerResult("HEALTH_PLAN_BENEFICIARY", start, end, score)
                )
                seen.add((start, end))
        return results
