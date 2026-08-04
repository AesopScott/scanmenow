"""Smoke tests for detection core — Analyzer, Anonymizer, and spaCy NER."""

import time
import pytest
from scanmenow.detection.analyzer import (
    analyze_text,
    build_analyzer,
    build_lightweight_analyzer,
)
from scanmenow.detection.anonymizer import anonymize_text, build_anonymizer

SAMPLE_EMAIL_TEXT = "Please contact support@example.com for help."
SAMPLE_PERSON_TEXT = "Dr. John Smith reviewed the patient records."

# --- Shared fixtures ---

@pytest.fixture(scope="module")
def analyzer():
    return build_analyzer()


@pytest.fixture(scope="module")
def anonymizer():
    return build_anonymizer()


# --- PU2: Presidio Analyzer ---

def test_analyzer_detects_email(analyzer):
    """Analyzer detects EMAIL_ADDRESS with confidence >= 0.5."""
    results = analyze_text(SAMPLE_EMAIL_TEXT, analyzer=analyzer)
    email_findings = [r for r in results if r.entity_type == "EMAIL_ADDRESS"]
    assert len(email_findings) >= 1, f"Expected EMAIL_ADDRESS finding, got: {results}"
    assert email_findings[0].score >= 0.5


def test_analyzer_returns_span(analyzer):
    """Analyzer finding contains valid start/end offsets within the text."""
    results = analyze_text(SAMPLE_EMAIL_TEXT, analyzer=analyzer)
    email_findings = [r for r in results if r.entity_type == "EMAIL_ADDRESS"]
    assert len(email_findings) >= 1
    finding = email_findings[0]
    assert finding.start >= 0
    assert finding.end > finding.start
    assert finding.end <= len(SAMPLE_EMAIL_TEXT)


# --- PU3: Presidio Anonymizer ---

def test_anonymizer_redacts_email(analyzer, anonymizer):
    """Anonymizer replaces EMAIL_ADDRESS with a tag; original email not present."""
    results = analyze_text(SAMPLE_EMAIL_TEXT, analyzer=analyzer)
    anonymized = anonymize_text(SAMPLE_EMAIL_TEXT, results, anonymizer=anonymizer)
    assert "support@example.com" not in anonymized
    assert "<EMAIL_ADDRESS>" in anonymized


def test_anonymizer_preserves_non_pii(analyzer, anonymizer):
    """Non-PII text is preserved unchanged after anonymization."""
    results = analyze_text(SAMPLE_EMAIL_TEXT, analyzer=analyzer)
    anonymized = anonymize_text(SAMPLE_EMAIL_TEXT, results, anonymizer=anonymizer)
    assert "Please contact" in anonymized
    assert "for help." in anonymized


# --- PU4: spaCy NER ---

def test_spacy_detects_person():
    """spaCy en_core_web_lg loads and detects a PERSON entity in sample text."""
    import time
    from scanmenow.detection.ner import get_nlp, extract_entities

    start = time.perf_counter()
    entities = extract_entities(SAMPLE_PERSON_TEXT)
    elapsed = time.perf_counter() - start

    print(f"\n  spaCy entity extraction: {elapsed:.2f}s, found: {entities}")

    person_entities = [e for e in entities if e[1] == "PERSON"]
    assert len(person_entities) >= 1, (
        f"Expected at least one PERSON entity in '{SAMPLE_PERSON_TEXT}', got: {entities}"
    )


def test_spacy_model_caches():
    """Calling get_nlp() twice returns the same object (no double-load)."""
    from scanmenow.detection.ner import get_nlp
    nlp1 = get_nlp()
    nlp2 = get_nlp()
    assert nlp1 is nlp2


def test_lightweight_analyzer_detects_patterns_without_person_ner():
    """Desktop analyzer detects patterns and titled/labeled names, but no bare NER.

    The lightweight engine has no statistical model: it catches names via the
    pattern recognizer (titles, labels, surname-first) but cannot recover a bare
    name that only statistical NER would find.
    """
    analyzer = build_lightweight_analyzer()

    email_results = analyze_text(SAMPLE_EMAIL_TEXT, analyzer=analyzer)
    assert any(r.entity_type == "EMAIL_ADDRESS" for r in email_results)

    # Titled name IS recovered by the pattern recognizer (no model needed).
    titled_results = analyze_text(SAMPLE_PERSON_TEXT, analyzer=analyzer)
    assert any(r.entity_type == "PERSON" for r in titled_results)

    # A bare name with no title/label/structure is NOT detected without NER.
    bare_results = analyze_text(
        "The summary was reviewed yesterday by Aaron Wexford.", analyzer=analyzer
    )
    assert not any(r.entity_type == "PERSON" for r in bare_results)


def test_analyzer_detects_formatted_us_ssn():
    """PII standard: formatted U.S. SSNs are detected explicitly."""
    analyzer = build_analyzer()
    text = "Patient SSN: 123-45-6789"

    results = analyze_text(text, analyzer=analyzer)

    assert any(
        r.entity_type == "US_SSN" and text[r.start : r.end] == "123-45-6789"
        for r in results
    )


def test_lightweight_analyzer_detects_us_ssn():
    """Desktop analyzer catches SSNs without relying on Presidio context boosts."""
    analyzer = build_lightweight_analyzer()
    text = "Patient Social Security Number 123456789 is in the file."

    results = analyze_text(text, analyzer=analyzer)

    assert any(
        r.entity_type == "US_SSN" and text[r.start : r.end] == "123456789"
        for r in results
    )


def test_lightweight_analyzer_detects_pii_supplement_entities():
    """Desktop analyzer detects deterministic ScanMeNow PII supplement entities."""
    analyzer = build_lightweight_analyzer()
    text = (
        "DOB: 04/12/1980\n"
        "Address: 742 Evergreen Terrace Apt 2\n"
        "ZIP Code: 90210-1234\n"
        "Routing Number: 021000021\n"
        "DL # D1234567\n"
    )

    results = analyze_text(text, analyzer=analyzer)
    detected = {r.entity_type for r in results}

    assert "DATE_OF_BIRTH" in detected
    assert "STREET_ADDRESS" in detected
    assert "US_ZIP_CODE" in detected
    assert "US_BANK_ROUTING_NUMBER" in detected
    assert "US_DRIVER_LICENSE" in detected


def test_lightweight_analyzer_detects_labeled_mrns_without_context_boost():
    """Desktop analyzer detects MRNs even without Presidio NLP context boosting."""
    analyzer = build_lightweight_analyzer()
    samples = [
        "MRN: 7834291",
        "medical record number 7834291",
        "Medical Record #: 7834291",
        "Patient ID: 123456",
    ]

    for text in samples:
        results = analyze_text(text, analyzer=analyzer)
        assert any(
            r.entity_type == "MEDICAL_RECORD_NUMBER" and r.score >= 0.5
            for r in results
        ), f"Expected MRN in {text!r}, got {results}"


def test_lightweight_analyzer_does_not_flag_generic_biometric_word():
    """The standalone category word 'biometric' is not an identifier by itself."""
    analyzer = build_lightweight_analyzer()

    generic_results = analyze_text(
        "The biometric policy was reviewed.", analyzer=analyzer
    )
    assert not any(r.entity_type == "BIOMETRIC_IDENTIFIER" for r in generic_results)

    identifier_results = analyze_text(
        "The patient fingerprint scan was collected.", analyzer=analyzer
    )
    assert any(r.entity_type == "BIOMETRIC_IDENTIFIER" for r in identifier_results)


def test_lightweight_analyzer_detects_common_ssn_label_variants():
    """Desktop analyzer catches common SSN label variants."""
    analyzer = build_lightweight_analyzer()
    samples = [
        "SS#: 123-45-6789",
        "SS No. 123456789",
        "SS Number: 123 45 6789",
        "SSN 987-65-4321",
    ]

    for text in samples:
        results = analyze_text(text, analyzer=analyzer)
        assert any(
            r.entity_type == "US_SSN" and r.score >= 0.5 for r in results
        ), f"Expected SSN in {text!r}, got {results}"


def test_lightweight_analyzer_detects_common_driver_license_labels():
    """Desktop analyzer catches common driver's license label variants."""
    analyzer = build_lightweight_analyzer()
    samples = [
        "DL # D1234567",
        "Driver License: D1234567",
        "Driver's License No. A123456789",
        "License #: S123-456-789",
        "State ID: X12345678",
    ]

    for text in samples:
        results = analyze_text(text, analyzer=analyzer)
        assert any(
            r.entity_type == "US_DRIVER_LICENSE" and r.score >= 0.5
            for r in results
        ), f"Expected driver license in {text!r}, got {results}"


def test_lightweight_analyzer_covers_dense_validation_record():
    """Dense validation record should catch the visible PII/PHI lines."""
    from pathlib import Path

    analyzer = build_lightweight_analyzer()
    text = Path("test-data/pii-phi-samples/14-dense-mixed-record.txt").read_text(
        encoding="utf-8"
    )

    results = analyze_text(text, analyzer=analyzer)
    detected = {r.entity_type for r in results if r.score >= 0.5}

    assert {
        "MEDICAL_RECORD_NUMBER",
        "HEALTH_PLAN_BENEFICIARY",
        "ACCOUNT_NUMBER",
        "VEHICLE_IDENTIFIER",
        "DEVICE_IDENTIFIER",
        "BIOMETRIC_IDENTIFIER",
        "EMAIL_ADDRESS",
        "PHONE_NUMBER",
        "US_SSN",
        "URL",
        "US_DRIVER_LICENSE",
    } <= detected
    assert not any(
        r.entity_type == "MEDICAL_RECORD_NUMBER" and text[r.start : r.end] == "number"
        for r in results
    )
    assert not any(
        r.entity_type == "HEALTH_PLAN_BENEFICIARY"
        and text[r.start : r.end].lower() == "beneficiary"
        for r in results
    )
    assert any(
        r.entity_type == "URL"
        and text[r.start : r.end] == "https://care.example.test/patient/MRN11223344"
        for r in results
    )


def test_lightweight_analyzer_covers_patient_intake_screenshot_record():
    """Patient intake file should catch visible PII without email URL noise."""
    from pathlib import Path

    analyzer = build_lightweight_analyzer()
    text = Path("test-data/pii-phi-samples/01-patient-intake.txt").read_text(
        encoding="utf-8"
    )

    results = analyze_text(text, analyzer=analyzer)
    detected = {r.entity_type for r in results if r.score >= 0.5}

    assert {
        "DATE_OF_BIRTH",
        "PHONE_NUMBER",
        "EMAIL_ADDRESS",
        "US_SSN",
        "MEDICAL_RECORD_NUMBER",
    } <= detected
    assert not any(r.entity_type == "URL" for r in results)


def test_lightweight_analyzer_covers_insurance_appeal_screenshot_record():
    """Insurance appeal JSON should catch structured-field PII/PHI values."""
    from pathlib import Path

    analyzer = build_lightweight_analyzer()
    text = Path("test-data/pii-phi-samples/10-insurance-appeal.json").read_text(
        encoding="utf-8"
    )

    results = analyze_text(text, analyzer=analyzer)
    found = {
        (r.entity_type, text[r.start : r.end])
        for r in results
        if r.score >= 0.5
    }

    assert ("CLAIM_NUMBER", "APL-2026-4477") in found
    assert ("PERSON", "Isaac Turner") in found
    assert ("HEALTH_PLAN_BENEFICIARY", "HPLAN-33445566") in found
    assert ("CLAIM_NUMBER", "CLM-77889900") in found
    assert ("US_SSN", "6789") in found
    assert ("EMAIL_ADDRESS", "appeals@example.test") in found


def test_lightweight_analyzer_covers_large_corpus_dense_variants():
    """Large corpus compact labels should be detected without spaCy NER."""
    analyzer = build_lightweight_analyzer()
    text = (
        "Case=CLM-7700004|Name=Emerson Miller|MRN:MRN-1100004|"
        "SSN 204-14-1148|BEN HP0000004|ACC ACC-330004|"
        "Phone(303-555-1004)|URL=https://care.example.test/patient/MRN-1100004|"
        "DL# D00000004"
    )

    results = analyze_text(text, analyzer=analyzer)
    found = {
        (r.entity_type, text[r.start : r.end])
        for r in results
        if r.score >= 0.5
    }

    assert ("CLAIM_NUMBER", "CLM-7700004") in found
    assert ("PERSON", "Emerson Miller") in found
    assert ("MEDICAL_RECORD_NUMBER", "1100004") in found
    assert ("US_SSN", "204-14-1148") in found
    assert ("HEALTH_PLAN_BENEFICIARY", "HP0000004") in found
    assert ("PHONE_NUMBER", "303-555-1004") in found
    assert ("URL", "https://care.example.test/patient/MRN-1100004") in found
    assert ("US_DRIVER_LICENSE", "D00000004") in found


def test_lightweight_analyzer_suppresses_category_only_controls():
    """Category words without identifier values should not become findings."""
    analyzer = build_lightweight_analyzer()
    text = (
        "This file mentions scanner categories such as SSN, MRN, biometric, "
        "account number, claim number, driver license, and beneficiary "
        "identifier, but does not include actual synthetic values."
    )

    results = analyze_text(text, analyzer=analyzer)

    assert not any(
        r.entity_type
        in {
            "CLAIM_NUMBER",
            "MEDICAL_RECORD_NUMBER",
            "BIOMETRIC_IDENTIFIER",
            "US_DRIVER_LICENSE",
            "HEALTH_PLAN_BENEFICIARY",
        }
        for r in results
    )


def test_lightweight_analyzer_suppresses_low_confidence_builtin_noise():
    """Built-in license/passport noise should not obscure custom findings."""
    analyzer = build_lightweight_analyzer()
    text = "claim_number,driver_license\nCLM-7700001,D00000001\n"

    results = analyze_text(text, analyzer=analyzer)

    assert any(r.entity_type == "CLAIM_NUMBER" for r in results)
    assert not any(r.entity_type == "US_PASSPORT" for r in results)
    assert not any(r.entity_type == "MEDICAL_LICENSE" for r in results)
    assert not any(
        r.entity_type == "US_DRIVER_LICENSE" and r.score < 0.5 for r in results
    )


def test_lightweight_analyzer_detects_csv_routing_numbers_without_noise():
    """CSV routing columns should detect values and avoid HP duplicate labels."""
    analyzer = build_lightweight_analyzer()
    text = (
        "patient_name,account_number,beneficiary_id,claim_number,routing_number\n"
        "Blake Diaz,ACC-330001,HP0000001,CLM-7700001,021000001\n"
    )

    results = analyze_text(text, analyzer=analyzer)
    found = {
        (r.entity_type, text[r.start : r.end])
        for r in results
        if r.score >= 0.5
    }

    assert ("US_BANK_ROUTING_NUMBER", "021000001") in found
    assert ("HEALTH_PLAN_BENEFICIARY", "HP0000001") in found
    assert ("CERTIFICATE_LICENSE_NUMBER", "HP0000001") not in found


def test_lightweight_analyzer_covers_challenge_csv_and_json_shapes():
    """Challenge corpus field names should be recognized without URL overlap."""
    analyzer = build_lightweight_analyzer()
    text = (
        "patient,subscriber_no,member_number,account,appeal_id,routing_number,contact\n"
        "Miles Fields,SUB770001,MEM550001,ACCT-440001,APL-2027-3301,"
        "031000001,miles.fields.0001@example.test\n"
        '{ "assigned_to": "Elena Lewis", "patient_number": "PT-880002", '
        '"case_url": "https://portal.example.test/cases/CASE-990002" }'
    )

    results = analyze_text(text, analyzer=analyzer)
    found = {
        (r.entity_type, text[r.start : r.end])
        for r in results
        if r.score >= 0.5
    }

    assert ("PERSON", "Miles Fields") in found
    assert ("PERSON", "Elena Lewis") in found
    assert ("MEDICAL_RECORD_NUMBER", "PT-880002") in found
    assert ("HEALTH_PLAN_BENEFICIARY", "SUB770001") in found
    assert ("HEALTH_PLAN_BENEFICIARY", "MEM550001") in found
    assert ("ACCOUNT_NUMBER", "ACCT-440001") in found
    assert ("CLAIM_NUMBER", "APL-2027-3301") in found
    assert ("URL", "https://portal.example.test/cases/CASE-990002") in found
    assert ("CLAIM_NUMBER", "CASE-990002") not in found


def test_lightweight_analyzer_covers_ocr_spaced_labels():
    """OCR-like spaced labels should map to the intended entity types."""
    analyzer = build_lightweight_analyzer()
    text = (
        "P a t i e n t : Felix Moss\n"
        "S S N : 405 - 15 - 3215\n"
        "M R N : MRN-330005\n"
        "D O B : 1960-06-06\n"
    )

    results = analyze_text(text, analyzer=analyzer)
    found = {
        (r.entity_type, text[r.start : r.end])
        for r in results
        if r.score >= 0.5
    }

    assert ("PERSON", "Felix Moss") in found
    assert ("US_SSN", "405 - 15 - 3215") in found
    assert any(entity == "MEDICAL_RECORD_NUMBER" for entity, _ in found)
    assert ("DATE_OF_BIRTH", "1960-06-06") in found
    assert ("DATE_TIME", "1960-06-06") not in found


def test_lightweight_analyzer_rejects_account_lookalike_without_digits():
    """Account-looking trap values need digits to be treated as identifiers."""
    analyzer = build_lightweight_analyzer()
    text = "Part ACCT-LOOKALIKE and case CASE-STUDY are not identifiers."

    results = analyze_text(text, analyzer=analyzer)

    assert not any(r.entity_type == "ACCOUNT_NUMBER" for r in results)
