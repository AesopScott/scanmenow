"""CertificateLicenseRecognizer — HIPAA Safe Harbor identifier #11."""

from __future__ import annotations

import re
from typing import List

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


class CertificateLicenseRecognizer(EntityRecognizer):
    """Detect labeled certificate, credential, license, DEA, NPI, and permit IDs."""

    LABEL_RE = re.compile(
        r"\b(?:State\s+License|Professional\s+License|Occupational\s+License|"
        r"Certificate|Credential|Registration|Permit|DEA|NPI-like\s+reference|NPI)"
        r"\s*(?:Number|No\.?|#)?[\s:#.-]+"
        r"(?P<license>(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{4,19})\b",
        re.IGNORECASE,
    )
    PREFIXED_RE = re.compile(
        r"\b(?P<license>(?:LIC|CERT|DEA|NPI)-(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,16})\b",
        re.IGNORECASE,
    )
    DEA_RE = re.compile(r"\b(?P<license>[A-Z]{2}\d{7})\b")

    @staticmethod
    def _dea_ok(value: str) -> bool:
        """Validate the DEA registration checksum (last digit)."""
        d = [ord(c) - 48 for c in value[2:]]
        check = (d[0] + d[2] + d[4] + 2 * (d[1] + d[3] + d[5])) % 10
        return check == d[6]

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["CERTIFICATE_LICENSE_NUMBER"],
            name="CertificateLicenseRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "CERTIFICATE_LICENSE_NUMBER" not in entities:
            return []

        results: list[RecognizerResult] = []
        seen: set[tuple[int, int]] = set()
        for regex, score in (
            (self.LABEL_RE, 0.85),
            (self.PREFIXED_RE, 0.80),
            (self.DEA_RE, 0.70),
        ):
            for match in regex.finditer(text):
                start, end = match.span("license")
                if (start, end) in seen:
                    continue
                # The unlabeled DEA pattern collides with passport-shaped IDs;
                # require a valid DEA checksum before trusting it.
                if regex is self.DEA_RE and not self._dea_ok(match.group("license")):
                    continue
                results.append(
                    RecognizerResult("CERTIFICATE_LICENSE_NUMBER", start, end, score)
                )
                seen.add((start, end))
        return results
