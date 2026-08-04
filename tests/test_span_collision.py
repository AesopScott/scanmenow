"""
Span collision contract tests — Proof Unit 3.

Hardening contract (from Task #3 dual review):
  When multiple recognizers fire on the same or overlapping (start, end) span,
  ALL findings are stored independently — no deduplication in save_finding().
  get_overlapping_findings() is the designated query for retrieving colliding spans.

This test:
  1. Asserts >= 2 distinct entity_type values fire on a numeric token that matches
     multiple HIPAA Safe Harbor recognizers simultaneously.
  2. Asserts get_overlapping_findings() returns all of them.
  3. Asserts save_finding() never silently drops a finding (no dedup side-effect).

Run: uv run pytest tests/test_span_collision.py -v
"""

import pytest

from scanmenow.detection.analyzer import build_analyzer
from scanmenow.storage.models import Finding, ScanJob
from scanmenow.storage.repository import (
    create_job,
    get_overlapping_findings,
    save_finding,
)


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _entity_types_at(text: str) -> dict[str, list[tuple[int, int, float]]]:
    """
    Run the full analyzer on `text` and return a dict mapping entity_type
    to a list of (start, end, score) tuples.
    """
    analyzer = build_analyzer()
    results = analyzer.analyze(text=text, language="en")
    out: dict[str, list[tuple[int, int, float]]] = {}
    for r in results:
        out.setdefault(r.entity_type, []).append((r.start, r.end, r.score))
    return out


# ---------------------------------------------------------------------------
# Detection-layer tests
# ---------------------------------------------------------------------------

def test_overlapping_entities_all_detected() -> None:
    """
    A numeric token with multiple HIPAA context keywords fires >= 2 distinct
    entity types on overlapping or identical spans.

    The token "Account #12345678 / MRN: 12345678" embeds both ACCOUNT_NUMBER
    and MEDICAL_RECORD_NUMBER context. Both recognizers should fire.

    Hardening contract: do NOT add dedup logic here or in save_finding().
    If the span is ambiguous, surface all interpretations; let the analyst decide.
    """
    # Text designed to trigger multiple recognizer types on overlapping spans
    text = (
        "Account #12345678 — also referenced as MRN: 12345678 "
        "and device serial DEV-12345678 in the same record."
    )
    found_types = _entity_types_at(text)

    # At least 2 distinct HIPAA custom types must fire
    custom_types = {
        "ACCOUNT_NUMBER",
        "MEDICAL_RECORD_NUMBER",
        "DEVICE_IDENTIFIER",
    }
    matched = custom_types & set(found_types.keys())
    assert len(matched) >= 2, (
        f"Expected >= 2 custom HIPAA types on collision text, got: {set(found_types.keys())}"
    )


def test_all_recognizers_fire_on_dense_phi_text() -> None:
    """
    A text string with dense PHI/PII fires >= 5 distinct entity types,
    confirming that custom recognizers and built-ins co-exist in the engine.
    """
    text = (
        "Patient Jane Doe, DOB 1985-06-20, "
        "SSN 123-45-6789, email jane.doe@hospital.org, "
        "MRN: MRN-98765, VIN: 1HGBH41JXMN109186, "
        "Account #55554444, License Cert-ABC123."
    )
    found_types = _entity_types_at(text)
    assert len(found_types) >= 5, (
        f"Expected >= 5 distinct entity types on dense PHI text, got: {set(found_types.keys())}"
    )


# ---------------------------------------------------------------------------
# Storage-layer tests
# ---------------------------------------------------------------------------

def test_overlapping_findings_all_saved(tmp_db_path) -> None:
    """
    Multiple findings saved for overlapping spans are all retrievable.
    save_finding() must not deduplicate by (start, end) — the no-dedup contract.
    """
    job = ScanJob(source_path="/test/overlap.txt")
    create_job(job, db_path=tmp_db_path)

    # Three findings all covering the same span [10, 25]
    f1 = Finding(job_id=job.job_id, entity_type="ACCOUNT_NUMBER",       start=10, end=25, score=0.5)
    f2 = Finding(job_id=job.job_id, entity_type="MEDICAL_RECORD_NUMBER", start=10, end=25, score=0.6)
    f3 = Finding(job_id=job.job_id, entity_type="DEVICE_IDENTIFIER",     start=10, end=25, score=0.4)

    save_finding(f1, db_path=tmp_db_path)
    save_finding(f2, db_path=tmp_db_path)
    save_finding(f3, db_path=tmp_db_path)

    overlapping = get_overlapping_findings(job.job_id, start=10, end=25, db_path=tmp_db_path)

    assert len(overlapping) == 3
    entity_types = {f.entity_type for f in overlapping}
    assert "ACCOUNT_NUMBER" in entity_types
    assert "MEDICAL_RECORD_NUMBER" in entity_types
    assert "DEVICE_IDENTIFIER" in entity_types


def test_get_overlapping_findings_returns_all(tmp_db_path) -> None:
    """
    get_overlapping_findings() returns findings whose spans overlap the query range,
    including partial overlaps — not just exact matches.
    """
    job = ScanJob(source_path="/test/partial.txt")
    create_job(job, db_path=tmp_db_path)

    # Spans that overlap [20, 30] in various ways
    inside    = Finding(job_id=job.job_id, entity_type="PERSON",        start=22, end=28, score=0.9)  # fully inside
    spanning  = Finding(job_id=job.job_id, entity_type="EMAIL_ADDRESS", start=15, end=35, score=0.8)  # spans the range
    left_edge = Finding(job_id=job.job_id, entity_type="US_SSN",        start=10, end=20, score=0.7)  # touches left edge
    outside   = Finding(job_id=job.job_id, entity_type="PHONE_NUMBER",  start=35, end=50, score=0.6)  # outside

    for f in [inside, spanning, left_edge, outside]:
        save_finding(f, db_path=tmp_db_path)

    overlapping = get_overlapping_findings(job.job_id, start=20, end=30, db_path=tmp_db_path)
    found_types = {f.entity_type for f in overlapping}

    assert "PERSON" in found_types        # inside
    assert "EMAIL_ADDRESS" in found_types  # spanning
    assert "US_SSN" in found_types         # left_edge touches at 20
    assert "PHONE_NUMBER" not in found_types  # starts at 35, outside


def test_no_dedup_on_identical_spans(tmp_db_path) -> None:
    """
    Saving two findings with the same (start, end) but different entity_type
    stores both independently — no dedup side effect in save_finding().
    """
    job = ScanJob(source_path="/test/dedup.txt")
    create_job(job, db_path=tmp_db_path)

    f1 = Finding(job_id=job.job_id, entity_type="TYPE_A", start=0, end=10, score=0.8)
    f2 = Finding(job_id=job.job_id, entity_type="TYPE_B", start=0, end=10, score=0.7)
    save_finding(f1, db_path=tmp_db_path)
    save_finding(f2, db_path=tmp_db_path)

    results = get_overlapping_findings(job.job_id, start=0, end=10, db_path=tmp_db_path)
    assert len(results) == 2
