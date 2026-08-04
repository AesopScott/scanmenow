"""Tests for validated recognizers added in the detection rebuild.

These use the lightweight analyzer (no spaCy) so they are fast and deterministic
and assert the label-independent, checksum-validated detection behavior.
"""

from scanmenow.detection.analyzer import analyze_text, build_lightweight_analyzer


def _types(text: str) -> set[str]:
    analyzer = build_lightweight_analyzer()
    return {r.entity_type for r in analyze_text(text, analyzer=analyzer)}


# --- Credit card: brand prefix + Luhn, safe unlabeled ---
def test_credit_card_valid_luhn_detected():
    assert "CREDIT_CARD" in _types("Charged 4111111111111111 to the account.")


def test_credit_card_random_16_digits_not_detected():
    # Fails Luhn -> must not be flagged as a card (decoy order number).
    assert "CREDIT_CARD" not in _types("Order 4471009822310456 shipped today.")


# --- IBAN: mod-97 / label / grouped format ---
def test_iban_valid_mod97_detected():
    assert "IBAN" in _types("Transfer to GB82WEST12345698765432 please.")


def test_iban_random_unlabeled_string_not_detected():
    assert "IBAN" not in _types("Reference ZZ00 0000 0000 is not an account.")


# --- NPI: 10 digits validated by 80840-prefixed Luhn, or labeled ---
def test_npi_valid_check_digit_detected():
    assert "NPI" in _types("Provider 1234567893 submitted the claim.")


def test_npi_random_10_digits_not_detected():
    assert "NPI" not in _types("Ticket 1234567890 was closed.")


# --- Passport: label-gated (no checksum) ---
def test_passport_labeled_detected():
    assert "PASSPORT" in _types("Passport No X1234567 on file.")


def test_passport_unlabeled_not_detected():
    assert "PASSPORT" not in _types("The code X1234567 unlocks the cabinet.")


# --- Bank routing: bare 9-digit accepted only with valid ABA checksum ---
def test_routing_bare_valid_aba_detected():
    assert "US_BANK_ROUTING_NUMBER" in _types("Wire cleared via 111000025 overnight.")


def test_routing_bare_invalid_aba_not_detected():
    assert "US_BANK_ROUTING_NUMBER" not in _types("Lot 111000024 was archived.")
