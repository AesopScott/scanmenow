"""Tests for the retention engine (file-stamp clock, tiers, archive, delete)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from scanmenow.retention import (
    default_policy, evaluate_retention, read_stamp, stamp_file,
)

_NOW = 1_000_000_000.0


def _iso(days_ago: float) -> str:
    return (
        datetime.fromtimestamp(_NOW - days_ago * 86400, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
    )


def _make(path: Path, stamped_days_ago: float | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("SSN 123-45-6789", encoding="utf-8")
    if stamped_days_ago is not None:
        assert stamp_file(path, when=_iso(stamped_days_ago)) == "stamped"
    return path


def test_longest_delete_window_governs():
    _archive, delete_days, cls = default_policy().windows_for({"US_SSN", "CREDIT_CARD"})
    assert cls == "financial"
    assert round(delete_days / 365.25) == 7


def test_dry_run_tiers_from_stamp(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "scanmenow.retention.evaluator._to_recycle_bin",
        lambda p: (_ for _ in ()).throw(AssertionError("no delete in dry run")),
    )
    old = _make(tmp_path / "old.txt", 365 * 10)    # > delete (6y) -> expired
    mid = _make(tmp_path / "mid.txt", 365 * 3)     # archive..delete -> archive
    young = _make(tmp_path / "young.txt", 30)      # < archive -> retained
    report = evaluate_retention(
        {old: {"US_SSN"}, mid: {"US_SSN"}, young: {"US_SSN"}},
        apply=False, now=_NOW, audit_path=tmp_path / "a.jsonl",
    )
    status = {d.path: d.status for d in report.decisions}
    assert status[str(old)] == "expired"
    assert status[str(mid)] == "archive"
    assert status[str(young)] == "retained"
    assert all(d.age_basis == "stamp" for d in report.decisions)


def test_apply_archives_then_deletes(tmp_path, monkeypatch):
    recycled: list[Path] = []
    monkeypatch.setattr(
        "scanmenow.retention.evaluator._to_recycle_bin",
        lambda p: recycled.append(Path(p)) or Path(p).unlink(),
    )
    old = _make(tmp_path / "data" / "old.txt", 365 * 10)
    mid = _make(tmp_path / "data" / "mid.txt", 365 * 3)
    retention_dir = tmp_path / "retention"

    report = evaluate_retention(
        {old: {"US_SSN"}, mid: {"US_SSN"}},
        apply=True, now=_NOW, retention_dir=retention_dir,
        audit_path=tmp_path / "a.jsonl",
    )
    assert report.deleted == 1 and recycled == [old] and not old.exists()
    assert report.archived == 1 and not mid.exists()
    assert list(retention_dir.rglob("mid.txt"))


def test_unstamped_dry_run_does_not_write(tmp_path):
    f = _make(tmp_path / "f.txt")  # no stamp
    assert read_stamp(f) is None
    report = evaluate_retention(
        {f: {"US_SSN"}}, apply=False, now=_NOW, audit_path=tmp_path / "a.jsonl"
    )
    decision = report.decisions[0]
    assert decision.age_basis == "unstamped"
    assert decision.status == "retained"
    assert read_stamp(f) is None  # dry-run never stamped it


def test_unstamped_apply_stamps_now(tmp_path):
    f = _make(tmp_path / "f.txt")  # no stamp
    report = evaluate_retention(
        {f: {"US_SSN"}}, apply=True, now=_NOW, audit_path=tmp_path / "a.jsonl"
    )
    assert report.decisions[0].age_basis == "stamped-now"
    assert read_stamp(f) is not None  # clock now frozen onto the file


def test_legal_hold_never_touched(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "scanmenow.retention.evaluator._to_recycle_bin",
        lambda p: Path(p).unlink(),
    )
    held = _make(tmp_path / "keep_me.txt", 365 * 10)
    policy = default_policy()
    policy.legal_holds = ["*keep_me*"]
    report = evaluate_retention(
        {held: {"US_SSN"}}, policy=policy, apply=True, now=_NOW,
        retention_dir=tmp_path / "ret", audit_path=tmp_path / "a.jsonl",
    )
    assert report.held == 1 and report.deleted == 0 and report.archived == 0
    assert held.exists()
