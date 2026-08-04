"""Corpus-level regression tests for synthetic PII/PHI samples."""

from __future__ import annotations

from pathlib import Path

import pytest

from scanmenow.detection.analyzer import analyze_text, build_lightweight_analyzer


SAMPLE_DIR = Path("test-data/pii-phi-samples")
GENERATED_CASES: list[tuple[str, str, set[str]]] = [
    (
        "generated-ssn-social-security.txt",
        "Social Security Number 123456789 belongs to the intake packet.",
        {"US_SSN"},
    ),
    (
        "generated-ssn-last-four.json",
        '{"ssn_last_four": "4321", "note": "appeal supplement"}',
        {"US_SSN"},
    ),
    (
        "generated-ss-number.txt",
        "SS Number: 123 45 6789 was printed on the legacy form.",
        {"US_SSN"},
    ),
    (
        "generated-chart-number.txt",
        "Chart number: CHART778899 was transferred from the old EHR.",
        {"MEDICAL_RECORD_NUMBER"},
    ),
    (
        "generated-patient-number.txt",
        "Patient number PN-667788 is listed on the scanned cover sheet.",
        {"MEDICAL_RECORD_NUMBER"},
    ),
    (
        "generated-record-number.txt",
        "Record #: REC445566 appears on the archival label.",
        {"MEDICAL_RECORD_NUMBER"},
    ),
    (
        "generated-member-id.json",
        '{"member_id": "MEM99887766", "plan": "ExampleCare Gold"}',
        {"HEALTH_PLAN_BENEFICIARY"},
    ),
    (
        "generated-subscriber.csv",
        "subscriber_number,email\nSUB44332211,member@example.test\n",
        {"HEALTH_PLAN_BENEFICIARY", "EMAIL_ADDRESS"},
    ),
    (
        "generated-policy.txt",
        "Policy # POL77889900 was included with the benefit packet.",
        {"HEALTH_PLAN_BENEFICIARY"},
    ),
    (
        "generated-account-number.txt",
        "Account number 991122334455 is active for billing.",
        {"ACCOUNT_NUMBER"},
    ),
    (
        "generated-acct-no.csv",
        "name,acct_no,email\nCasey Reed,ACCT-991100,casey.reed@example.test\n",
        {"ACCOUNT_NUMBER", "EMAIL_ADDRESS"},
    ),
    (
        "generated-customer-account.txt",
        "Customer Account: CUST-887766 was attached to the portal issue.",
        {"ACCOUNT_NUMBER"},
    ),
    (
        "generated-device-sn.txt",
        "SN: DEV998877 was logged before discharge.",
        {"DEVICE_IDENTIFIER"},
    ),
    (
        "generated-device-lot.txt",
        "Lot Number LOT-445566 belongs to the implanted device kit.",
        {"DEVICE_IDENTIFIER"},
    ),
    (
        "generated-device-udi.txt",
        "Unique Device Identifier: UDI9988776655 was entered manually.",
        {"DEVICE_IDENTIFIER"},
    ),
    (
        "generated-fingerprint.txt",
        "Fingerprint template reference BIO-445566 was collected.",
        {"BIOMETRIC_IDENTIFIER"},
    ),
    (
        "generated-iris.txt",
        "The patient iris scan was used for identity verification.",
        {"BIOMETRIC_IDENTIFIER"},
    ),
    (
        "generated-voiceprint.txt",
        "Voiceprint VP-100200 was retained for call-center authentication.",
        {"BIOMETRIC_IDENTIFIER"},
    ),
    (
        "generated-vin.txt",
        "Vehicle VIN 2HGFA16576H500001 was listed in transport notes.",
        {"VEHICLE_IDENTIFIER"},
    ),
    (
        "generated-driver-license.txt",
        "Driver's License No. A123456789 was copied from the wallet card.",
        {"US_DRIVER_LICENSE"},
    ),
    (
        "generated-state-id.txt",
        "State ID: X99887766 appears on the admission form.",
        {"US_DRIVER_LICENSE"},
    ),
    (
        "generated-certificate.txt",
        "Certificate number CERT-445566 was verified by credentialing.",
        {"CERTIFICATE_LICENSE_NUMBER"},
    ),
    (
        "generated-state-license.txt",
        "State license number LIC-CA-889900 was renewed this year.",
        {"CERTIFICATE_LICENSE_NUMBER"},
    ),
    (
        "generated-dea.txt",
        "DEA AB1234567 is printed on the prescribing record.",
        {"CERTIFICATE_LICENSE_NUMBER"},
    ),
    (
        "generated-npi.txt",
        "NPI 1234567893 is associated with the referring clinician.",
        {"NPI"},
    ),
    (
        "generated-address.txt",
        "Address: 1200 North Example Avenue Apt 4, Boulder, CO 80301",
        {"STREET_ADDRESS"},
    ),
    (
        "generated-zip.txt",
        "Postal Code: 80301-1234 was entered on the intake form.",
        {"US_ZIP_CODE"},
    ),
    (
        "generated-routing.txt",
        "Routing Number: 021000021 was included with payment details.",
        {"US_BANK_ROUTING_NUMBER"},
    ),
    (
        "generated-phone-parens.txt",
        "Call back at (303) 555-0101 after the appointment.",
        {"PHONE_NUMBER"},
    ),
    (
        "generated-phone-country.txt",
        "Alternate phone +1 720-555-0199 is on file.",
        {"PHONE_NUMBER"},
    ),
    (
        "generated-email-url-ip.txt",
        "Email nurse@example.test, visit https://portal.example.test/p/7788, "
        "source IP 10.10.8.44.",
        {"EMAIL_ADDRESS", "URL", "IP_ADDRESS"},
    ),
    (
        "generated-person-field.json",
        '{"patient_name": "Nora Bennett", "contact_email": "nora@example.test"}',
        {"PERSON", "EMAIL_ADDRESS"},
    ),
    (
        "generated-claim-number.json",
        '{"claim_number": "CLM-100200300", "appeal_id": "APL-2026-9911"}',
        {"CLAIM_NUMBER"},
    ),
    (
        "generated-dob-text.txt",
        "Date of Birth: Jan 12, 1980 is printed on the old form.",
        {"DATE_OF_BIRTH"},
    ),
    (
        "generated-dob-json.json",
        '{"birth_date": "1980-01-12", "patient_name": "Lena Ortiz"}',
        {"DATE_OF_BIRTH", "PERSON"},
    ),
    (
        "generated-negative-license-plate.txt",
        "License plate HOSP-204 belongs to the shuttle, not a driver ID.",
        set(),
    ),
    (
        "generated-negative-order.txt",
        "Order reference ABC-1234 is for warehouse supplies only.",
        set(),
    ),
    (
        "generated-negative-biometric-policy.txt",
        "The biometric policy was reviewed by legal last quarter.",
        set(),
    ),
    (
        "generated-negative-control.txt",
        "Routine operational memo with no patient identifiers or account data.",
        set(),
    ),
]

EXPECTED_ENTITIES: dict[str, set[str]] = {
    "01-patient-intake.txt": {
        "DATE_OF_BIRTH",
        "EMAIL_ADDRESS",
        "MEDICAL_RECORD_NUMBER",
        "PHONE_NUMBER",
        "US_SSN",
    },
    "02-billing-account.csv": {"ACCOUNT_NUMBER", "EMAIL_ADDRESS"},
    "03-health-plan.json": {"HEALTH_PLAN_BENEFICIARY", "PERSON", "PHONE_NUMBER"},
    "04-vehicle-transport.txt": {"US_DRIVER_LICENSE", "VEHICLE_IDENTIFIER"},
    "05-device-implant.txt": {
        "DEVICE_IDENTIFIER",
        "EMAIL_ADDRESS",
        "MEDICAL_RECORD_NUMBER",
    },
    "06-biometric-note.txt": {"BIOMETRIC_IDENTIFIER", "IP_ADDRESS"},
    "07-lab-order.txt": {"EMAIL_ADDRESS", "MEDICAL_RECORD_NUMBER", "URL"},
    "08-prescription.csv": {"DATE_OF_BIRTH", "PHONE_NUMBER"},
    "09-discharge-summary.txt": {
        "ACCOUNT_NUMBER",
        "EMAIL_ADDRESS",
        "PHONE_NUMBER",
        "STREET_ADDRESS",
    },
    "10-insurance-appeal.json": {
        "CLAIM_NUMBER",
        "EMAIL_ADDRESS",
        "HEALTH_PLAN_BENEFICIARY",
        "PERSON",
        "US_SSN",
    },
    "11-radiology-report.txt": {"MEDICAL_RECORD_NUMBER", "PHONE_NUMBER", "URL"},
    "12-support-ticket.csv": {"EMAIL_ADDRESS", "IP_ADDRESS"},
    "13-license-and-certification.txt": {
        "CERTIFICATE_LICENSE_NUMBER",
        "EMAIL_ADDRESS",
    },
    "14-dense-mixed-record.txt": {
        "ACCOUNT_NUMBER",
        "BIOMETRIC_IDENTIFIER",
        "DEVICE_IDENTIFIER",
        "EMAIL_ADDRESS",
        "HEALTH_PLAN_BENEFICIARY",
        "MEDICAL_RECORD_NUMBER",
        "PHONE_NUMBER",
        "URL",
        "US_DRIVER_LICENSE",
        "US_SSN",
        "VEHICLE_IDENTIFIER",
    },
    "15-control-low-pii.txt": set(),
}


@pytest.fixture(scope="module")
def lightweight_analyzer():
    return build_lightweight_analyzer()


@pytest.mark.parametrize("filename", sorted(EXPECTED_ENTITIES))
def test_sample_file_expected_entity_types(filename: str, lightweight_analyzer) -> None:
    """Every synthetic sample file should meet its expected detection contract."""
    text = (SAMPLE_DIR / filename).read_text(encoding="utf-8")

    results = analyze_text(text, analyzer=lightweight_analyzer)
    detected = {result.entity_type for result in results if result.score >= 0.5}

    assert EXPECTED_ENTITIES[filename] <= detected


def test_control_sample_stays_quiet(lightweight_analyzer) -> None:
    """The low-PII control sample should not produce high-confidence findings."""
    text = (SAMPLE_DIR / "15-control-low-pii.txt").read_text(encoding="utf-8")

    results = analyze_text(text, analyzer=lightweight_analyzer)
    detected = {result.entity_type for result in results if result.score >= 0.5}

    assert detected == set()


@pytest.mark.parametrize("filename,text,expected", GENERATED_CASES)
def test_generated_corpus_expected_entity_types(
    filename: str,
    text: str,
    expected: set[str],
    lightweight_analyzer,
    tmp_path: Path,
) -> None:
    """Generated synthetic files broaden the regression corpus cheaply."""
    path = tmp_path / filename
    path.write_text(text, encoding="utf-8")

    results = analyze_text(path.read_text(encoding="utf-8"), analyzer=lightweight_analyzer)
    detected = {result.entity_type for result in results if result.score >= 0.5}

    assert expected <= detected
    if not expected:
        assert detected == set()
