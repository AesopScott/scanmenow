"""PII recognizers for common identifiers Presidio may miss in desktop mode."""

from __future__ import annotations

import re
import csv
from io import StringIO
from typing import List

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


_SSN_BODY = r"(?!000|666)\d{3}(?:[- ]?)(?!00)\d{2}(?:[- ]?)(?!0000)\d{4}"
_SSN_BODY_SPACED = r"(?!000|666)\d{3}\s*-\s*(?!00)\d{2}\s*-\s*(?!0000)\d{4}"


class ScanMeNowSsnRecognizer(EntityRecognizer):
    """Detect U.S. Social Security numbers using PII-first rules."""

    FORMATTED_RE = re.compile(
        r"\b(?P<ssn>(?!000|666)\d{3}(?:-\d{2}-\d{4}|\s\d{2}\s\d{4}))\b"
    )
    CONTEXT_RE = re.compile(
        rf"\b(?:SSN|SS\s*(?:No\.?|Number|#)|SS#|"
        rf"Social\s+Security(?:\s+(?:Number|No\.?|#))?|Soc\.?\s*Sec\.?)"
        rf"\s*(?:number|no\.?|#|:|-)?\s*(?P<ssn>{_SSN_BODY})\b",
        re.IGNORECASE,
    )
    OCR_CONTEXT_RE = re.compile(
        rf"\bS\s*S\s*N\b\s*(?:number|no\.?|#|:|-)?\s*"
        rf"(?P<ssn>{_SSN_BODY_SPACED})\b",
        re.IGNORECASE,
    )
    LAST_FOUR_RE = re.compile(
        r"\bssn[_\s-]*(?:last[_\s-]*)?(?:four|4)\b[\s\"':#._-]*"
        r"(?P<ssn>\d{4})\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["US_SSN"],
            name="ScanMeNowUsSsnRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "US_SSN" not in entities:
            return []

        results: list[RecognizerResult] = []
        seen: set[tuple[int, int]] = set()

        for regex in (self.CONTEXT_RE, self.OCR_CONTEXT_RE):
            for match in regex.finditer(text):
                ssn_match = match.group("ssn")
                start, end = match.span("ssn")
                if (start, end) not in seen:
                    results.append(RecognizerResult("US_SSN", start, end, 0.90))
                    seen.add((start, end))

        for match in self.CONTEXT_RE.finditer(text):
            ssn_match = match.group("ssn")
            start, end = match.span("ssn")
            if (start, end) not in seen:
                results.append(RecognizerResult("US_SSN", start, end, 0.90))
                seen.add((start, end))

        for match in self.FORMATTED_RE.finditer(text):
            start, end = match.span()
            matched_text = match.group()
            if "-" not in matched_text and " " not in matched_text:
                continue
            if (start, end) not in seen:
                results.append(RecognizerResult("US_SSN", start, end, 0.85))
                seen.add((start, end))

        for match in self.LAST_FOUR_RE.finditer(text):
            start, end = match.span("ssn")
            if (start, end) not in seen:
                results.append(RecognizerResult("US_SSN", start, end, 0.65))
                seen.add((start, end))

        return results


_DATE_VALUE = (
    r"(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4})"
    r"|(?:\d{4}-\d{1,2}-\d{1,2})"
    r"|(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
    r"[a-z]*\.?\s+\d{1,2},?\s+\d{4})"
)


class ScanMeNowDateOfBirthRecognizer(EntityRecognizer):
    """Detect dates when directly labeled as date-of-birth PII."""

    DOB_RE = re.compile(
        rf"\b(?:DOB|D\s*O\s*B|D\.O\.B\.|Date\s+of\s+Birth|Birth\s+Date|birth[_\s-]*date)"
        rf"[\s\"':#._-]*(?P<dob>{_DATE_VALUE})\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["DATE_OF_BIRTH"],
            name="ScanMeNowDateOfBirthRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "DATE_OF_BIRTH" not in entities:
            return []

        results = [
            RecognizerResult("DATE_OF_BIRTH", *match.span("dob"), 0.85)
            for match in self.DOB_RE.finditer(text)
        ]
        seen = {(result.start, result.end) for result in results}
        for start, end in _find_csv_dob_values(text):
            if (start, end) in seen:
                continue
            results.append(RecognizerResult("DATE_OF_BIRTH", start, end, 0.75))
            seen.add((start, end))

        return results


def _find_csv_dob_values(text: str) -> list[tuple[int, int]]:
    lines = text.splitlines(keepends=True)
    if len(lines) < 2 or "," not in lines[0]:
        return []

    try:
        header = next(csv.reader(StringIO(lines[0])))
    except csv.Error:
        return []

    dob_indexes = {
        index
        for index, name in enumerate(header)
        if re.fullmatch(
            r"(?i)(dob|d_o_b|date[_\s-]*of[_\s-]*birth|birth[_\s-]*date)",
            name.strip(),
        )
    }
    if not dob_indexes:
        return []

    offsets: list[tuple[int, int]] = []
    absolute = len(lines[0])
    date_re = re.compile(rf"^{_DATE_VALUE}$", re.IGNORECASE)
    for line in lines[1:]:
        raw_line = line.rstrip("\r\n")
        try:
            row = next(csv.reader(StringIO(raw_line)))
        except csv.Error:
            absolute += len(line)
            continue

        search_start = 0
        for index, value in enumerate(row):
            if index in dob_indexes and date_re.fullmatch(value.strip()):
                cell_start = raw_line.find(value, search_start)
                if cell_start >= 0:
                    start = absolute + cell_start
                    offsets.append((start, start + len(value)))
            found_at = raw_line.find(value, search_start)
            if found_at >= 0:
                search_start = found_at + len(value)
        absolute += len(line)

    return offsets


class ScanMeNowStreetAddressRecognizer(EntityRecognizer):
    """Detect common U.S. street-address shapes."""

    ADDRESS_RE = re.compile(
        r"\b\d{1,6}\s+"
        r"(?:[A-Za-z0-9.'-]+\s+){1,7}"
        r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|"
        r"Drive|Dr\.?|Lane|Ln\.?|Court|Ct\.?|Circle|Cir\.?|Way|"
        r"Parkway|Pkwy\.?|Place|Pl\.?|Terrace|Ter\.?|Trail|Trl\.?)"
        r"(?:\s+(?:Apt|Apartment|Unit|Suite|Ste\.?|#)\s*[A-Za-z0-9-]+)?\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["STREET_ADDRESS"],
            name="ScanMeNowStreetAddressRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "STREET_ADDRESS" not in entities:
            return []

        return [
            RecognizerResult("STREET_ADDRESS", match.start(), match.end(), 0.75)
            for match in self.ADDRESS_RE.finditer(text)
        ]


class ScanMeNowZipCodeRecognizer(EntityRecognizer):
    """Detect ZIP codes when they are explicitly labeled."""

    ZIP_RE = re.compile(
        r"\b(?:ZIP|Zip\s+Code|Postal\s+Code)\s*(?:code|is|:|#|-)?\s*"
        r"(?P<zip>\d{5}(?:-\d{4})?)\b",
        re.IGNORECASE,
    )
    ADDRESS_ZIP_RE = re.compile(
        r"\b(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|IA|ID|IL|IN|KS|KY|LA|"
        r"MA|MD|ME|MI|MN|MO|MS|MT|NC|ND|NE|NH|NJ|NM|NV|NY|OH|OK|OR|PA|"
        r"RI|SC|SD|TN|TX|UT|VA|VT|WA|WI|WV|WY)\s+"
        r"(?P<zip>\d{5}(?:-\d{4})?)\b"
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["US_ZIP_CODE"],
            name="ScanMeNowZipCodeRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "US_ZIP_CODE" not in entities:
            return []

        results: list[RecognizerResult] = []
        seen: set[tuple[int, int]] = set()
        for regex, score in ((self.ZIP_RE, 0.70), (self.ADDRESS_ZIP_RE, 0.65)):
            for match in regex.finditer(text):
                start, end = match.span("zip")
                if (start, end) in seen:
                    continue
                results.append(RecognizerResult("US_ZIP_CODE", start, end, score))
                seen.add((start, end))
        return results


class ScanMeNowBankRoutingRecognizer(EntityRecognizer):
    """Detect U.S. bank routing numbers when directly labeled."""

    ROUTING_RE = re.compile(
        r"\b(?:ABA\s+)?Routing(?:[_\s-]+(?:Number|No\.?|#))?\s*(?:is|:|-)?\s*"
        r"(?P<routing>\d{9})\b",
        re.IGNORECASE,
    )
    CSV_ROUTING_RE = re.compile(r"(?m)(?:^|,)(?P<routing>\d{9})(?:,|$)")
    BARE_RE = re.compile(r"(?<!\d)(?P<routing>\d{9})(?!\d)")

    @staticmethod
    def _aba_ok(num: str) -> bool:
        d = [ord(c) - 48 for c in num]
        return (3 * (d[0] + d[3] + d[6]) + 7 * (d[1] + d[4] + d[7])
                + (d[2] + d[5] + d[8])) % 10 == 0

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["US_BANK_ROUTING_NUMBER"],
            name="ScanMeNowBankRoutingRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "US_BANK_ROUTING_NUMBER" not in entities:
            return []

        results: list[RecognizerResult] = []
        seen: set[tuple[int, int]] = set()
        for match in self.ROUTING_RE.finditer(text):
            start, end = match.span("routing")
            results.append(RecognizerResult("US_BANK_ROUTING_NUMBER", start, end, 0.85))
            seen.add((start, end))

        if re.search(r"(?im)^.*routing[_\s-]*number.*$", text):
            for match in self.CSV_ROUTING_RE.finditer(text):
                start, end = match.span("routing")
                if (start, end) in seen:
                    continue
                results.append(
                    RecognizerResult("US_BANK_ROUTING_NUMBER", start, end, 0.65)
                )
                seen.add((start, end))

        # Unlabeled 9-digit values that satisfy the ABA checksum are very likely
        # routing numbers; the checksum keeps false positives low. Skip values in
        # invoice/order/ticket context or prefixed with '#', which collide.
        for match in self.BARE_RE.finditer(text):
            start, end = match.span("routing")
            if (start, end) in seen:
                continue
            pre = text[max(0, start - 14):start].lower()
            if text[start - 1:start] == "#" or any(
                w in pre for w in ("invoice", "order", "po ", "ticket", "tracking", "lot ")
            ):
                continue
            if self._aba_ok(match.group("routing")):
                results.append(
                    RecognizerResult("US_BANK_ROUTING_NUMBER", start, end, 0.6)
                )
                seen.add((start, end))

        return results


class ScanMeNowDriverLicenseRecognizer(EntityRecognizer):
    """Detect labeled U.S. driver license and state ID numbers."""

    DL_VALUE = r"[A-Z0-9][A-Z0-9-]{3,19}"
    DL_RE = re.compile(
        rf"\b(?:DL|D/L|Driver'?s?[_\s-]+Lic(?:ense)?|"
        rf"Driver'?s?[_\s-]+License|Driver[_\s-]+ID|State[_\s-]+ID|License)"
        rf"(?:\s+(?:number|no\.?))?[\s\"':=#._-]+(?P<dl>(?=[A-Z0-9-]*\d){DL_VALUE})\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["US_DRIVER_LICENSE"],
            name="ScanMeNowDriverLicenseRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "US_DRIVER_LICENSE" not in entities:
            return []

        return [
            RecognizerResult("US_DRIVER_LICENSE", *match.span("dl"), 0.85)
            for match in self.DL_RE.finditer(text)
        ]


class ScanMeNowEmailRecognizer(EntityRecognizer):
    """Detect practical email addresses, including reserved test domains."""

    EMAIL_RE = re.compile(
        r"\b(?P<email>[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,24})\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["EMAIL_ADDRESS"],
            name="ScanMeNowEmailRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "EMAIL_ADDRESS" not in entities:
            return []

        return [
            RecognizerResult("EMAIL_ADDRESS", *match.span("email"), 0.90)
            for match in self.EMAIL_RE.finditer(text)
        ]


class ScanMeNowUrlRecognizer(EntityRecognizer):
    """Detect full HTTP(S) URLs."""

    URL_RE = re.compile(r"\b(?P<url>https?://[^\s<>'\")|]*[A-Z0-9/#])", re.IGNORECASE)

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["URL"],
            name="ScanMeNowUrlRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "URL" not in entities:
            return []

        return [
            RecognizerResult("URL", *match.span("url"), 0.85)
            for match in self.URL_RE.finditer(text)
        ]


class ScanMeNowIpAddressRecognizer(EntityRecognizer):
    """Detect IPv4 addresses without relying on Presidio's packaged YAML."""

    IP_RE = re.compile(
        r"\b(?P<ip>(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
        r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d))\b"
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["IP_ADDRESS"],
            name="ScanMeNowIpAddressRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "IP_ADDRESS" not in entities:
            return []

        return [
            RecognizerResult("IP_ADDRESS", *match.span("ip"), 0.80)
            for match in self.IP_RE.finditer(text)
        ]


class ScanMeNowPhoneRecognizer(EntityRecognizer):
    """Detect common U.S. phone number formats at useful confidence."""

    PHONE_RE = re.compile(
        r"(?<!\d)(?P<phone>(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4})(?!\d)"
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["PHONE_NUMBER"],
            name="ScanMeNowPhoneRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "PHONE_NUMBER" not in entities:
            return []

        return [
            RecognizerResult("PHONE_NUMBER", *match.span("phone"), 0.80)
            for match in self.PHONE_RE.finditer(text)
        ]


class ScanMeNowPersonFieldRecognizer(EntityRecognizer):
    """Detect person names in explicit structured name fields."""

    PERSON_RE = re.compile(
        r"\b(?i:assigned[_\s-]*to|patient[_\s-]*name|p\s*a\s*t\s*i\s*e\s*n\s*t|patient|name)\b[\s\"':=#._-]*"
        r"(?P<person>[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\b"
    )
    CSV_NAME_RE = re.compile(
        r"(?m)^(?P<person>[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}),"
        r"(?:ACC-|ACCT-|MRN-|MR|HP|MEM|SUB|CLM-|APL-|CASE-|\d)"
    )
    BELONGS_TO_RE = re.compile(
        r"\b(?i:belongs\s+to)\s+(?P<person>[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\b"
    )
    # "Last, First" surname-first form (common in records/exports).
    LAST_FIRST_RE = re.compile(
        r"\b(?P<person>[A-Z][a-z]{2,},\s+[A-Z][a-z]{2,})\b"
    )
    # Title-prefixed names: "Dr. Aaron North", "Ms. Paloma Reed".
    TITLED_RE = re.compile(
        r"\b(?:Dr|Mr|Mrs|Ms|Prof)\.?\s+"
        r"(?P<person>[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\b"
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["PERSON"],
            name="ScanMeNowPersonFieldRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "PERSON" not in entities:
            return []

        results: list[RecognizerResult] = []
        seen: set[tuple[int, int]] = set()
        for regex, score in (
            (self.PERSON_RE, 0.80),
            (self.CSV_NAME_RE, 0.70),
            (self.BELONGS_TO_RE, 0.70),
            (self.TITLED_RE, 0.75),
            (self.LAST_FIRST_RE, 0.70),
        ):
            for match in regex.finditer(text):
                start, end = match.span("person")
                if (start, end) in seen:
                    continue
                results.append(RecognizerResult("PERSON", start, end, score))
                seen.add((start, end))
        return results


class ScanMeNowClaimNumberRecognizer(EntityRecognizer):
    """Detect labeled claim, appeal, and case identifiers."""

    CLAIM_RE = re.compile(
        r"\b(?:claim[_\s-]*(?:number|no|id)?|appeal[_\s-]*id|case[_\s-]*(?:number|id)?)"
        r"\b[\s\"':=#._-]*(?P<claim>(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{5,24})\b",
        re.IGNORECASE,
    )
    PREFIXED_RE = re.compile(
        r"\b(?P<claim>(?:CLM|APL|CASE)-(?=[A-Z0-9-]*\d)[A-Z0-9-]{5,20})\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        super().__init__(
            supported_entities=["CLAIM_NUMBER"],
            name="ScanMeNowClaimNumberRecognizer",
            supported_language="en",
        )

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts | None = None,
    ) -> List[RecognizerResult]:
        if "CLAIM_NUMBER" not in entities:
            return []

        results: list[RecognizerResult] = []
        seen: set[tuple[int, int]] = set()
        for regex, score in ((self.CLAIM_RE, 0.85), (self.PREFIXED_RE, 0.80)):
            for match in regex.finditer(text):
                start, end = match.span("claim")
                if (start, end) in seen:
                    continue
                results.append(RecognizerResult("CLAIM_NUMBER", start, end, score))
                seen.add((start, end))
        return results
