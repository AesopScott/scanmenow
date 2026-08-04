"""Local endpoint-agent job runner for ScanMeNow."""

from __future__ import annotations

import json
import socket
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib import request

from scanmenow.detection.analyzer import build_analyzer, build_lightweight_analyzer
from scanmenow.scanner import ScanSummary, run_scan
from scanmenow.storage.repository import export_csv


@dataclass
class AgentScanResult:
    """Result for one target path in an endpoint-agent job."""

    target: str
    status: str
    summary: dict[str, Any] | None = None
    csv_path: str | None = None
    error: str | None = None


@dataclass
class AgentJobResult:
    """Serializable result envelope for an endpoint-agent job."""

    job_id: str
    endpoint_id: str
    status: str
    started_at: str
    completed_at: str
    duration_seconds: float
    db_path: str | None = None
    scans: list[AgentScanResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def run_agent_job(job_path: Path, result_path: Path | None = None) -> AgentJobResult:
    """
    Run a local endpoint-agent scan job from a JSON file.

    Job shape:

    {
      "job_id": "optional-id",
      "endpoint_id": "optional-endpoint-name",
      "paths": ["C:/path/to/scan"],
      "max_depth": null,
      "skip_patterns": ["*.tmp"],
      "follow_symlinks": false,
      "include_hidden": false,
      "db_path": "optional/local.db",
      "output_dir": "optional/results",
      "export_csv": true,
      "analyzer": "lightweight"
    }
    """
    raw_job = json.loads(job_path.read_text(encoding="utf-8"))
    result = run_agent_job_data(raw_job, job_path.parent)
    if result_path:
        write_agent_result(result, result_path)
    return result


def run_agent_job_data(
    raw_job: dict[str, Any],
    base_dir: Path | None = None,
) -> AgentJobResult:
    """Run an endpoint-agent scan job from an already parsed job object."""
    if not isinstance(raw_job, dict):
        raise ValueError("Agent job must be a JSON object.")

    paths = _read_paths(raw_job)
    job_id = str(raw_job.get("job_id") or f"local-{int(time.time())}")
    endpoint_id = str(raw_job.get("endpoint_id") or socket.gethostname())
    started = _now_iso()
    started_perf = time.perf_counter()

    db_path = _optional_path(raw_job.get("db_path"))
    output_dir = _optional_path(raw_job.get("output_dir"))
    export_results = bool(raw_job.get("export_csv", False))
    analyzer = _build_agent_analyzer(str(raw_job.get("analyzer", "lightweight")))

    scans: list[AgentScanResult] = []
    errors: list[str] = []

    for target in paths:
        target_path = Path(target)
        if not target_path.exists():
            message = f"Target does not exist: {target_path}"
            errors.append(message)
            scans.append(AgentScanResult(target=str(target_path), status="failed", error=message))
            continue

        try:
            summary = run_scan(
                target_path,
                max_depth=_optional_int(raw_job.get("max_depth")),
                extra_skip_patterns=_optional_str_list(raw_job.get("skip_patterns")),
                follow_symlinks=bool(raw_job.get("follow_symlinks", False)),
                include_hidden=bool(raw_job.get("include_hidden", False)),
                db_path=db_path,
                analyzer=analyzer,
            )
            csv_path = None
            if export_results:
                resolved_output_dir = output_dir or base_dir or Path.cwd()
                resolved_output_dir.mkdir(parents=True, exist_ok=True)
                csv_file = resolved_output_dir / f"{summary.job_id}.csv"
                export_csv(summary.job_id, csv_file, db_path=db_path)
                csv_path = str(csv_file)
            scans.append(
                AgentScanResult(
                    target=str(target_path),
                    status="completed",
                    summary=_summary_to_dict(summary),
                    csv_path=csv_path,
                )
            )
        except Exception as exc:  # pragma: no cover - exercised through CLI/manual use
            message = f"{target_path}: {exc}"
            errors.append(message)
            scans.append(
                AgentScanResult(target=str(target_path), status="failed", error=message)
            )

    if errors and any(scan.status == "completed" for scan in scans):
        status = "completed_with_errors"
    elif errors:
        status = "failed"
    else:
        status = "completed"

    result = AgentJobResult(
        job_id=job_id,
        endpoint_id=endpoint_id,
        status=status,
        started_at=started,
        completed_at=_now_iso(),
        duration_seconds=round(time.perf_counter() - started_perf, 3),
        db_path=str(db_path) if db_path else None,
        scans=scans,
        errors=errors,
    )

    return result


def run_network_agent_once(
    server_url: str,
    endpoint_id: str | None = None,
    token: str | None = None,
) -> AgentJobResult | None:
    """
    Register with a central server, poll one job, run it, and post the result.

    Returns None when the server has no pending job for this endpoint.
    """
    resolved_endpoint = endpoint_id or socket.gethostname()
    _post_json(
        server_url,
        "/api/endpoints/register",
        {
            "endpoint_id": resolved_endpoint,
            "hostname": socket.gethostname(),
            "agent_version": _agent_version(),
        },
        token=token,
    )

    job = _get_json(
        server_url,
        f"/api/jobs/next?endpoint_id={_quote(resolved_endpoint)}",
        token=token,
    )
    if not job:
        return None

    result = run_agent_job_data(job, base_dir=None)
    _post_json(server_url, "/api/results", _result_to_dict(result), token=token)
    return result


def submit_server_job(
    server_url: str,
    job: dict[str, Any],
    token: str | None = None,
) -> dict[str, Any]:
    """Submit a scan job to the central server."""
    return _post_json(server_url, "/api/jobs", job, token=token)


def write_agent_result(result: AgentJobResult, result_path: Path) -> None:
    """Write an agent result envelope as UTF-8 JSON."""
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(
        json.dumps(_result_to_dict(result), indent=2, sort_keys=True),
        encoding="utf-8",
    )


def _post_json(
    server_url: str,
    path: str,
    payload: dict[str, Any],
    token: str | None = None,
) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        _url(server_url, path),
        data=body,
        headers=_headers(token),
        method="POST",
    )
    with request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _get_json(server_url: str, path: str, token: str | None = None) -> dict[str, Any] | None:
    req = request.Request(_url(server_url, path), headers=_headers(token), method="GET")
    with request.urlopen(req, timeout=30) as response:
        if response.status == 204:
            return None
        raw = response.read().decode("utf-8")
        return json.loads(raw) if raw else None


def _headers(token: str | None = None) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _url(server_url: str, path: str) -> str:
    return f"{server_url.rstrip('/')}{path}"


def _quote(value: str) -> str:
    from urllib.parse import quote

    return quote(value, safe="")


def _agent_version() -> str:
    from scanmenow import __version__

    return __version__


def _read_paths(job: dict[str, Any]) -> list[str]:
    raw_paths = job.get("paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        raise ValueError("Agent job requires a non-empty 'paths' list.")
    paths = [str(path) for path in raw_paths if str(path).strip()]
    if not paths:
        raise ValueError("Agent job requires at least one non-empty path.")
    return paths


def _build_agent_analyzer(mode: str):
    normalized = mode.lower().strip()
    if normalized == "robust":
        return build_analyzer()
    if normalized == "lightweight":
        return build_lightweight_analyzer()
    raise ValueError("Agent job analyzer must be 'lightweight' or 'robust'.")


def _optional_path(value: object) -> Path | None:
    if value is None or str(value).strip() == "":
        return None
    return Path(str(value))


def _optional_int(value: object) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    parsed = int(str(value))
    if parsed < 0:
        raise ValueError("max_depth must be zero or greater.")
    return parsed


def _optional_str_list(value: object) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError("skip_patterns must be a list of strings.")
    patterns = [str(item).strip() for item in value if str(item).strip()]
    return patterns or None


def _summary_to_dict(summary: ScanSummary) -> dict[str, Any]:
    return asdict(summary)


def _result_to_dict(result: AgentJobResult) -> dict[str, Any]:
    data = asdict(result)
    data["scans"] = [asdict(scan) for scan in result.scans]
    return data


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
