"""AccountNumberRecognizer — HIPAA Safe Harbor identifier #10."""

from __future__ import annotations

import re
from typing import List

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


class AccountNumberRecognizer(EntityRecognizer):
    """Detect labeled account numbers without NLP context boosting."""

    LABEL_RE = re.compile(
        r"\b(?:Account|Acct|Billing\s+Account|Patient\s+Account|"
        r"Financial\s+Account|Customer\s+Account)"
        r"\s*(?:Number|No\.?|#)?[\s:#.-]+"
        r"(?P<account>(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{5,19})\b",
        re.IGNORECASE,
    )
    PREFIXED_RE = re.compile(
        r"\b(?P<account>ACCT?-(?=[A-Z0-9]*\d)[A-Z0-9]{4,12})\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["ACCOUNT_NUMBER"],
            name="AccountNumberRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "ACCOUNT_NUMBER" not in entities:
            return []

        results: list[RecognizerResult] = []
        seen: set[tuple[int, int]] = set()
        for regex, score in ((self.LABEL_RE, 0.85), (self.PREFIXED_RE, 0.75)):
            for match in regex.finditer(text):
                start, end = match.span("account")
                if (start, end) in seen:
                    continue
                results.append(RecognizerResult("ACCOUNT_NUMBER", start, end, score))
                seen.add((start, end))
        return results
