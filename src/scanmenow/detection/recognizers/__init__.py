"""
Custom PatternRecognizer sub-package for PII and HIPAA Safe Harbor identifiers.

Exports ALL_RECOGNIZERS — a list of instantiated recognizer objects
covering the 7 HIPAA Safe Harbor identifiers not natively detected by
Presidio. Register these with AnalyzerEngine.registry.add_recognizer().

Entity types introduced by this package:
  US_SSN                    — PII U.S. Social Security number
  DATE_OF_BIRTH             — PII date of birth
  US_DRIVER_LICENSE         — PII driver's license or state ID number
  STREET_ADDRESS            — PII street address
  US_ZIP_CODE               — PII ZIP/postal code
  US_BANK_ROUTING_NUMBER    — PII bank routing number
  MEDICAL_RECORD_NUMBER     — HIPAA #8
  HEALTH_PLAN_BENEFICIARY   — HIPAA #9
  ACCOUNT_NUMBER            — HIPAA #10 (supplemental)
  CERTIFICATE_LICENSE_NUMBER — HIPAA #11 (supplemental)
  VEHICLE_IDENTIFIER        — HIPAA #12
  DEVICE_IDENTIFIER         — HIPAA #13
  BIOMETRIC_IDENTIFIER      — HIPAA #16
"""

from .account import AccountNumberRecognizer
from .beneficiary import HealthPlanBeneficiaryRecognizer
from .biometric import BiometricIdentifierRecognizer
from .creditcard import CreditCardRecognizer
from .device import DeviceIdentifierRecognizer
from .iban import IbanRecognizer
from .license import CertificateLicenseRecognizer
from .mrn import MedicalRecordRecognizer
from .npi import NpiRecognizer
from .passport import PassportRecognizer
from .pii import (
    ScanMeNowBankRoutingRecognizer,
    ScanMeNowDateOfBirthRecognizer,
    ScanMeNowDriverLicenseRecognizer,
    ScanMeNowEmailRecognizer,
    ScanMeNowIpAddressRecognizer,
    ScanMeNowPhoneRecognizer,
    ScanMeNowClaimNumberRecognizer,
    ScanMeNowPersonFieldRecognizer,
    ScanMeNowSsnRecognizer,
    ScanMeNowStreetAddressRecognizer,
    ScanMeNowUrlRecognizer,
    ScanMeNowZipCodeRecognizer,
)
from .vehicle import VehicleIdentifierRecognizer

ALL_RECOGNIZERS = [
    ScanMeNowSsnRecognizer(),
    ScanMeNowDateOfBirthRecognizer(),
    ScanMeNowDriverLicenseRecognizer(),
    ScanMeNowEmailRecognizer(),
    ScanMeNowPhoneRecognizer(),
    ScanMeNowPersonFieldRecognizer(),
    ScanMeNowClaimNumberRecognizer(),
    ScanMeNowUrlRecognizer(),
    ScanMeNowIpAddressRecognizer(),
    ScanMeNowStreetAddressRecognizer(),
    ScanMeNowZipCodeRecognizer(),
    ScanMeNowBankRoutingRecognizer(),
    MedicalRecordRecognizer(),
    HealthPlanBeneficiaryRecognizer(),
    AccountNumberRecognizer(),
    CertificateLicenseRecognizer(),
    VehicleIdentifierRecognizer(),
    DeviceIdentifierRecognizer(),
    BiometricIdentifierRecognizer(),
    CreditCardRecognizer(),
    IbanRecognizer(),
    NpiRecognizer(),
    PassportRecognizer(),
]

__all__ = [
    "MedicalRecordRecognizer",
    "HealthPlanBeneficiaryRecognizer",
    "AccountNumberRecognizer",
    "CertificateLicenseRecognizer",
    "ScanMeNowBankRoutingRecognizer",
    "ScanMeNowDateOfBirthRecognizer",
    "ScanMeNowDriverLicenseRecognizer",
    "ScanMeNowEmailRecognizer",
    "ScanMeNowIpAddressRecognizer",
    "ScanMeNowPhoneRecognizer",
    "ScanMeNowClaimNumberRecognizer",
    "ScanMeNowPersonFieldRecognizer",
    "ScanMeNowSsnRecognizer",
    "ScanMeNowStreetAddressRecognizer",
    "ScanMeNowUrlRecognizer",
    "ScanMeNowZipCodeRecognizer",
    "VehicleIdentifierRecognizer",
    "DeviceIdentifierRecognizer",
    "BiometricIdentifierRecognizer",
    "CreditCardRecognizer",
    "IbanRecognizer",
    "NpiRecognizer",
    "PassportRecognizer",
    "ALL_RECOGNIZERS",
]
