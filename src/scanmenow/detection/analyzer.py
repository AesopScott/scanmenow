"""Presidio Analyzer wrapper — detects PII/PHI entities in text."""

from __future__ import annotations

import re
from typing import Iterable, Iterator, List, Tuple

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts, NlpEngine

from scanmenow.detection.recognizers import ALL_RECOGNIZERS


class LightweightNlpEngine(NlpEngine):
    """
    Minimal NLP engine for packaged desktop scans.

    Presidio creates and loads a spaCy engine when no NLP engine is supplied.
    In frozen desktop builds that can hang during model startup. This engine
    provides enough token/keyword information for pattern recognizer context
    boosting without loading a statistical NLP model.
    """

    engine_name = "lightweight"

    def load(self) -> None:
        """No model load is required."""

    def is_loaded(self) -> bool:
        return True

    def process_text(self, text: str, language: str) -> NlpArtifacts:
        lemmas = re.findall(r"[A-Za-z0-9#]+", text.lower())
        return NlpArtifacts(
            entities=[],
            tokens=[],
            tokens_indices=[],
            lemmas=lemmas,
            nlp_engine=self,
            language=language,
        )

    def process_batch(
        self,
        texts: Iterable[str],
        language: str,
        batch_size: int = 1,
        n_process: int = 1,
        **kwargs: object,
    ) -> Iterator[Tuple[str, NlpArtifacts]]:
        for text in texts:
            yield text, self.process_text(text, language)

    def is_stopword(self, word: str, language: str) -> bool:
        return word.lower() in {
            "a",
            "an",
            "and",
            "are",
            "as",
            "at",
            "be",
            "by",
            "for",
            "from",
            "in",
            "is",
            "of",
            "on",
            "or",
            "the",
            "to",
            "was",
            "were",
            "with",
        }

    def is_punct(self, word: str, language: str) -> bool:
        return all(not char.isalnum() for char in word)

    def get_supported_entities(self) -> List[str]:
        return []

    def get_supported_languages(self) -> List[str]:
        return ["en"]


def build_analyzer() -> AnalyzerEngine:
    """
    Production analyzer factory.

    Prefers the robust engine — ScanMeNow's validated recognizers plus spaCy
    NER for names — and falls back to the lightweight (NER-free) engine when a
    spaCy model is unavailable (e.g. some frozen builds). Both paths use an
    explicit registry, avoiding Presidio's default recognizer auto-loader.
    """
    import sys

    # Frozen desktop builds must not attempt to load spaCy: model startup can
    # hang in PyInstaller bundles (a hang would not be caught below). The
    # lightweight engine still includes every validated pattern recognizer.
    if getattr(sys, "frozen", False):
        return build_lightweight_analyzer()

    try:
        return build_robust_analyzer()
    except Exception as exc:  # pragma: no cover - environment dependent
        import logging

        logging.getLogger(__name__).warning(
            "Falling back to lightweight analyzer (no spaCy NER): %s", exc
        )
        return build_lightweight_analyzer()


def build_robust_analyzer(model_name: str = "en_core_web_lg") -> AnalyzerEngine:
    """
    Reliable high-recall analyzer: ScanMeNow's validated recognizers plus real
    spaCy NER for names — without Presidio's flaky default recognizer loader.

    Builds an explicit registry (custom recognizers + a spaCy recognizer backed
    by a loaded model) so detection does not depend on labels for structured
    identifiers and statistical NER drives PERSON/name detection.
    """
    from presidio_analyzer.nlp_engine import SpacyNlpEngine
    from presidio_analyzer.predefined_recognizers import SpacyRecognizer

    nlp_engine = SpacyNlpEngine(models=[{"lang_code": "en", "model_name": model_name}])
    registry = RecognizerRegistry(supported_languages=["en"])
    for recognizer in ALL_RECOGNIZERS:
        registry.add_recognizer(recognizer)
    registry.add_recognizer(SpacyRecognizer(supported_language="en"))
    return AnalyzerEngine(
        registry=registry,
        nlp_engine=nlp_engine,
        supported_languages=["en"],
    )


def build_lightweight_analyzer() -> AnalyzerEngine:
    """
    Create an analyzer without loading spaCy.

    This is intended for the desktop app's default scan path so packaged builds
    start reliably. It detects Presidio's pattern-based recognizers and
    ScanMeNow's HIPAA pattern recognizers, but it does not perform statistical
    NLP entity detection such as PERSON names.
    """
    nlp_engine = LightweightNlpEngine()
    registry = RecognizerRegistry(supported_languages=["en"])
    for recognizer in ALL_RECOGNIZERS:
        registry.add_recognizer(recognizer)
    return AnalyzerEngine(
        registry=registry,
        nlp_engine=nlp_engine,
        supported_languages=["en"],
    )


def analyze_text(
    text: str,
    language: str = "en",
    analyzer: AnalyzerEngine | None = None,
) -> List[RecognizerResult]:
    """
    Detect PII/PHI entities in the given text.

    Args:
        text: The input text to analyze.
        language: Language code (default: 'en').
        analyzer: Optional pre-built AnalyzerEngine; creates a new one if absent.

    Returns:
        List of RecognizerResult with entity_type, start, end, score.
    """
    engine = analyzer or build_analyzer()
    return filter_analyzer_results(engine.analyze(text=text, language=language), text)


def filter_analyzer_results(
    results: List[RecognizerResult], text: str
) -> List[RecognizerResult]:
    """Remove noisy overlapping findings from the raw analyzer output."""
    filtered: list[RecognizerResult] = []
    email_spans = [
        (result.start, result.end)
        for result in results
        if result.entity_type == "EMAIL_ADDRESS"
    ]
    ip_spans = [
        (result.start, result.end)
        for result in results
        if result.entity_type == "IP_ADDRESS"
    ]
    url_spans = [
        (result.start, result.end)
        for result in results
        if result.entity_type == "URL"
    ]
    dob_spans = [
        (result.start, result.end)
        for result in results
        if result.entity_type == "DATE_OF_BIRTH"
    ]
    beneficiary_spans = [
        (result.start, result.end)
        for result in results
        if result.entity_type == "HEALTH_PLAN_BENEFICIARY"
    ]

    for result in results:
        if result.entity_type in {"DATE_TIME", "LOCATION", "NRP", "ORGANIZATION"}:
            continue
        if _is_low_confidence_builtin_noise(result):
            continue
        if result.entity_type == "PHONE_NUMBER" and not _is_full_phone_number(
            text[result.start : result.end]
        ):
            continue
        # Trust statistical NER names (score >= 0.85); gate weaker regex-only
        # PERSON hits on surrounding context to keep precision high.
        if (
            result.entity_type == "PERSON"
            and result.score < 0.85
            and not _has_person_context(text, result)
        ):
            continue
        if result.entity_type == "URL" and any(
            start <= result.start and result.end <= end for start, end in email_spans
        ):
            continue
        if result.entity_type == "URL" and not text[
            result.start : result.end
        ].lower().startswith(("http://", "https://")):
            continue
        if result.entity_type == "CLAIM_NUMBER" and any(
            start <= result.start and result.end <= end for start, end in url_spans
        ):
            continue
        if result.entity_type == "CERTIFICATE_LICENSE_NUMBER" and any(
            result.start == start and result.end == end
            for start, end in beneficiary_spans
        ):
            continue
        filtered.append(result)

    return _resolve_overlaps(filtered)


# Detection priority for overlap resolution (earlier = higher priority). When two
# different-typed detections cover the same text, keep the more specific/validated
# one and drop the greedier label recognizer's guess.
_OVERLAP_PRIORITY = [
    "EMAIL_ADDRESS", "URL", "IP_ADDRESS", "CREDIT_CARD", "IBAN", "US_SSN", "NPI",
    "PASSPORT", "PHONE_NUMBER", "DATE_OF_BIRTH", "STREET_ADDRESS", "US_ZIP_CODE",
    "HEALTH_PLAN_BENEFICIARY", "CLAIM_NUMBER", "ACCOUNT_NUMBER",
    "MEDICAL_RECORD_NUMBER", "US_BANK_ROUTING_NUMBER", "VEHICLE_IDENTIFIER",
    "DEVICE_IDENTIFIER", "CERTIFICATE_LICENSE_NUMBER", "US_DRIVER_LICENSE",
    "BIOMETRIC_IDENTIFIER", "PERSON",
]
_PRIORITY_RANK = {name: index for index, name in enumerate(_OVERLAP_PRIORITY)}


def _resolve_overlaps(results: List[RecognizerResult]) -> List[RecognizerResult]:
    """Drop a detection when it overlaps a higher-priority, different-typed one."""
    ordered = sorted(
        results,
        key=lambda r: (_PRIORITY_RANK.get(r.entity_type, 999), -(r.end - r.start)),
    )
    kept: list[RecognizerResult] = []
    for result in ordered:
        if any(
            result.entity_type != k.entity_type
            and _spans_overlap(result.start, result.end, k.start, k.end)
            for k in kept
        ):
            continue
        kept.append(result)
    return kept


def _is_full_phone_number(value: str) -> bool:
    return bool(
        re.fullmatch(
            r"(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}",
            value,
        )
    )


def _has_person_context(text: str, result: RecognizerResult) -> bool:
    value = text[result.start : result.end]
    if re.fullmatch(
        r"(?i:patient)\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}",
        value,
    ):
        return True

    # Surname-first form ("Pettersson, Paloma") is a strong name signal.
    if re.fullmatch(r"[A-Z][a-z]{2,},\s+[A-Z][a-z]{2,}", value):
        return True

    line_start = text.rfind("\n", 0, result.start) + 1
    line_end = text.find("\n", result.end)
    if line_end == -1:
        line_end = len(text)

    prefix = text[line_start : result.start].lower()
    suffix = text[result.end : line_end]
    if re.search(
        r"(assigned[_\s-]*to|patient[_\s-]*name|p\s*a\s*t\s*i\s*e\s*n\s*t|"
        r"\bpatient\b|\bname\b|belongs\s+to)[\s\"':=#._-]*$",
        prefix,
    ):
        return True
    # Honorific/title immediately before the name ("Dr. Aaron North").
    if re.search(r"\b(?:dr|mr|mrs|ms|prof)\.?\s*$", prefix):
        return True
    return bool(
        re.match(
            r"\s*,\s*(?:ACC-|ACCT-|MRN-|MR|HP|MEM|SUB|CLM-|APL-|CASE-|\d)",
            suffix,
        )
    )


def _is_low_confidence_builtin_noise(result: RecognizerResult) -> bool:
    """Suppress built-in recognizer noise that overlaps ScanMeNow's custom rules."""
    if result.entity_type in {
        "PHONE_NUMBER",
        "US_DRIVER_LICENSE",
        "US_PASSPORT",
        "US_BANK_NUMBER",
        "VEHICLE_IDENTIFIER",
    }:
        return result.score < 0.5
    if result.entity_type in {"MEDICAL_LICENSE", "UK_NHS"}:
        return True
    return False


def _spans_overlap(start_a: int, end_a: int, start_b: int, end_b: int) -> bool:
    return start_a < end_b and start_b < end_a
