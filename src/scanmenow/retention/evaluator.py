"""
Evaluate retention against files and (optionally) act on them.

Tiers, by a file's age:
  - age < archive            -> retained in place, unless manage-now is enabled
  - archive <= age < delete  -> moved (verified) to the retention/hold folder
  - manage-now               -> moved immediately, regardless of archive age
  - age >= delete            -> deleted to the Recycle Bin

Age is measured from the retention register's frozen first_seen when available
(reliable), otherwise the filesystem mtime. Safety: DRY-RUN by default; legal
holds are never touched; deletion goes to the Recycle Bin (recoverable); moves
use the verified migration engine; every decision is written to a JSONL audit.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

from scanmenow.migration import migrate_file
from scanmenow.retention.policy import DAYS_PER_YEAR, RetentionPolicy, default_policy
from scanmenow.retention.stamp import read_stamp, stamp_file


@dataclass
class RetentionDecision:
    path: str
    classes: List[str]
    governing_class: str
    archive_years: float
    delete_years: float
    age_days: float
    age_basis: str       # "stamp" | "stamped-now" | "mtime"
    status: str          # "retained" | "archive" | "expired" | "held" | "error"
    action: str = "none"  # "none" | "archived" | "recycled"
    dest: Optional[str] = None
    error: Optional[str] = None


@dataclass
class RetentionReport:
    dry_run: bool
    evaluated: int = 0
    retained: int = 0
    to_archive: int = 0
    expired: int = 0
    archived: int = 0
    deleted: int = 0
    held: int = 0
    errors: int = 0
    audit_path: Optional[str] = None
    decisions: List[RetentionDecision] = field(default_factory=list)


def _to_recycle_bin(path: Path) -> None:
    from send2trash import send2trash  # noqa: PLC0415

    send2trash(str(path))


def _retention_dest(retention_dir: Path, src: Path) -> Path:
    """Mirror the source path under the retention folder, minus the drive/anchor."""
    parts = src.parts
    rel = Path(*parts[1:]) if len(parts) > 1 else Path(src.name)
    return retention_dir / rel


def evaluate_retention(
    file_types: Dict[Path, Set[str]],
    policy: Optional[RetentionPolicy] = None,
    apply: bool = False,
    now: Optional[float] = None,
    audit_path: Optional[Path] = None,
    retention_dir: Optional[Path] = None,
    manage_now: bool = False,
    stamp_unstamped: bool = True,
) -> RetentionReport:
    """
    Evaluate each file against the policy tiers. With apply=False nothing changes.
    With apply=True: archive-tier files move to retention_dir (if given) and
    expired files go to the Recycle Bin. With manage_now=True, every evaluated
    non-expired file is moved to retention_dir immediately, while the retention
    class and delete window remain attached in the audit log.

    The retention clock is read from a stamp on the file itself (no database).
    When a file has no stamp and stamp_unstamped is True, it is stamped now
    (freezing today as its start) and treated as age 0; otherwise its mtime is
    used as a fallback.
    """
    policy = policy or default_policy()
    now = now if now is not None else time.time()
    report = RetentionReport(dry_run=not apply)

    for path, entity_types in file_types.items():
        archive_days, delete_days, governing = policy.windows_for(entity_types)
        classes = sorted({policy.entity_class.get(t, "default") for t in entity_types})
        decision = RetentionDecision(
            path=str(path),
            classes=classes,
            governing_class=governing,
            archive_years=round(archive_days / DAYS_PER_YEAR, 2),
            delete_years=round(delete_days / DAYS_PER_YEAR, 2),
            age_days=0.0,
            age_basis="mtime",
            status="retained",
        )
        report.evaluated += 1

        if policy.is_held(path):
            decision.status = "held"
            report.held += 1
            report.decisions.append(decision)
            continue

        start = read_stamp(path)
        if start is not None:
            decision.age_basis = "stamp"
        elif stamp_unstamped and apply:
            stamp_file(path)            # freeze today's date onto the file
            start = read_stamp(path) or now
            decision.age_basis = "stamped-now"
        else:
            # Dry-run never writes: an unstamped file's clock would start now.
            start = now
            decision.age_basis = "unstamped"
        decision.age_days = round((now - start) / 86400, 1)

        if decision.age_days >= delete_days:
            decision.status = "expired"
            report.expired += 1
            if apply:
                try:
                    _to_recycle_bin(Path(path))
                    decision.action = "recycled"
                    report.deleted += 1
                except Exception as exc:
                    decision.status = "error"
                    decision.error = f"recycle failed (not deleted): {exc}"
                    report.errors += 1
                    report.expired -= 1
        elif manage_now or decision.age_days >= archive_days:
            decision.status = "archive"
            report.to_archive += 1
            if apply and retention_dir is not None:
                dest = _retention_dest(retention_dir, Path(path))
                result = migrate_file(Path(path), dest, move=True)
                if result.status == "migrated":
                    decision.action = "archived"
                    decision.dest = result.dest
                    report.archived += 1
                else:
                    decision.status = "error"
                    decision.error = f"archive move failed: {result.error}"
                    report.errors += 1
                    report.to_archive -= 1
        else:
            report.retained += 1

        report.decisions.append(decision)

    report.audit_path = _write_audit(report, audit_path, now)
    return report


def _write_audit(
    report: RetentionReport, audit_path: Optional[Path], now: float
) -> Optional[str]:
    if audit_path is None:
        audit_path = Path.home() / ".scanmenow" / f"retention-audit-{int(now)}.jsonl"
    audit_path = Path(audit_path)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "_audit": "scanmenow-retention",
            "dry_run": report.dry_run,
            "timestamp": now,
            "evaluated": report.evaluated,
            "to_archive": report.to_archive,
            "expired": report.expired,
            "archived": report.archived,
            "deleted": report.deleted,
            "held": report.held,
            "errors": report.errors,
        }) + "\n")
        for decision in report.decisions:
            handle.write(json.dumps(asdict(decision)) + "\n")
    return str(audit_path)
