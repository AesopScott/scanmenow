"""Tests for the local ScanMeNow endpoint agent."""

from __future__ import annotations

import json
from pathlib import Path

from scanmenow.agent import run_agent_job


def test_run_agent_job_scans_local_path_and_writes_result(tmp_path: Path) -> None:
    target = tmp_path / "endpoint"
    target.mkdir()
    (target / "intake.txt").write_text(
        "Patient: Local Agent\nSSN: 123-45-6789\nEmail: local.agent@example.test\n",
        encoding="utf-8",
    )
    output_dir = tmp_path / "results"
    job_path = tmp_path / "job.json"
    result_path = tmp_path / "job-result.json"
    db_path = tmp_path / "agent.db"
    job_path.write_text(
        json.dumps(
            {
                "job_id": "agent-test-001",
                "endpoint_id": "local-test-endpoint",
                "paths": [str(target)],
                "max_depth": None,
                "db_path": str(db_path),
                "output_dir": str(output_dir),
                "export_csv": True,
            }
        ),
        encoding="utf-8",
    )

    result = run_agent_job(job_path, result_path=result_path)

    assert result.status == "completed"
    assert result.job_id == "agent-test-001"
    assert result.endpoint_id == "local-test-endpoint"
    assert result.scans[0].summary is not None
    assert result.scans[0].summary["files_scanned"] == 1
    assert result.scans[0].summary["total_findings"] >= 2
    assert result.scans[0].csv_path is not None
    assert Path(result.scans[0].csv_path).exists()
    written = json.loads(result_path.read_text(encoding="utf-8"))
    assert written["status"] == "completed"
    assert written["scans"][0]["status"] == "completed"


def test_run_agent_job_reports_missing_target(tmp_path: Path) -> None:
    job_path = tmp_path / "job.json"
    job_path.write_text(
        json.dumps({"paths": [str(tmp_path / "missing")]}),
        encoding="utf-8",
    )

    result = run_agent_job(job_path)

    assert result.status == "failed"
    assert result.errors
    assert result.scans[0].status == "failed"
