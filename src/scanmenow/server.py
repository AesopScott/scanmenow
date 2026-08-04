"""Central ScanMeNow browser workbench and endpoint coordination server."""

from __future__ import annotations

import csv
import html
import json
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from scanmenow.detection.analyzer import build_lightweight_analyzer
from scanmenow.retention.stamp import read_stamp, stamp_file
from scanmenow.scanner import run_scan
from scanmenow.storage.repository import get_findings_for_job
from scanmenow.walker.reader import read_file_text


@dataclass
class EndpointRecord:
    endpoint_id: str
    hostname: str
    agent_version: str | None = None
    registered_at: str = field(default_factory=lambda: _now_iso())
    last_seen_at: str = field(default_factory=lambda: _now_iso())


@dataclass
class LocalScanRun:
    scan_id: str
    status: str = "pending"
    created_at: str = field(default_factory=lambda: _now_iso())
    started_at: str | None = None
    completed_at: str | None = None
    elapsed_seconds: float = 0
    current_file: str | None = None
    activity: list[str] = field(default_factory=list)
    summaries: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    db_path: str | None = None

    def add_activity(self, message: str) -> None:
        self.activity.append(message)
        if len(self.activity) > 500:
            self.activity = self.activity[-500:]


@dataclass
class ServerState:
    endpoints: dict[str, EndpointRecord] = field(default_factory=dict)
    jobs: dict[str, dict[str, Any]] = field(default_factory=dict)
    results: dict[str, dict[str, Any]] = field(default_factory=dict)


class ScanMeNowServerStore:
    """JSON-backed endpoint state plus in-memory browser scan state."""

    def __init__(self, state_path: Path) -> None:
        self.state_path = state_path
        self._lock = threading.Lock()
        self._state = self._load()
        self._local_scans: dict[str, LocalScanRun] = {}

    def register_endpoint(self, payload: dict[str, Any]) -> EndpointRecord:
        endpoint_id = str(payload.get("endpoint_id") or "").strip()
        if not endpoint_id:
            raise ValueError("endpoint_id is required.")
        hostname = str(payload.get("hostname") or endpoint_id)
        with self._lock:
            existing = self._state.endpoints.get(endpoint_id)
            if existing:
                existing.hostname = hostname
                existing.agent_version = payload.get("agent_version")
                existing.last_seen_at = _now_iso()
                record = existing
            else:
                record = EndpointRecord(
                    endpoint_id=endpoint_id,
                    hostname=hostname,
                    agent_version=payload.get("agent_version"),
                )
                self._state.endpoints[endpoint_id] = record
            self._save_locked()
            return record

    def create_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        paths = payload.get("paths")
        if not isinstance(paths, list) or not paths:
            raise ValueError("paths must be a non-empty list.")
        job_id = str(payload.get("job_id") or f"job-{uuid4()}")
        endpoint_id = str(payload.get("endpoint_id") or "*")
        job = dict(payload)
        job.update(
            {
                "job_id": job_id,
                "endpoint_id": endpoint_id,
                "status": "pending",
                "created_at": _now_iso(),
                "claimed_at": None,
                "completed_at": None,
            }
        )
        with self._lock:
            self._state.jobs[job_id] = job
            self._save_locked()
        return job

    def next_job(self, endpoint_id: str) -> dict[str, Any] | None:
        with self._lock:
            if endpoint_id in self._state.endpoints:
                self._state.endpoints[endpoint_id].last_seen_at = _now_iso()
            for job in self._state.jobs.values():
                if job.get("status") != "pending":
                    continue
                target = str(job.get("endpoint_id") or "*")
                if target not in {"*", endpoint_id}:
                    continue
                job["status"] = "claimed"
                job["claimed_by"] = endpoint_id
                job["claimed_at"] = _now_iso()
                self._save_locked()
                payload = _agent_job_payload(job)
                payload["endpoint_id"] = endpoint_id
                return payload
            self._save_locked()
            return None

    def store_result(self, payload: dict[str, Any]) -> dict[str, Any]:
        job_id = str(payload.get("job_id") or "").strip()
        if not job_id:
            raise ValueError("job_id is required.")
        with self._lock:
            self._state.results[job_id] = payload
            if job_id in self._state.jobs:
                self._state.jobs[job_id]["status"] = str(payload.get("status") or "completed")
                self._state.jobs[job_id]["completed_at"] = _now_iso()
            endpoint_id = str(payload.get("endpoint_id") or "")
            if endpoint_id in self._state.endpoints:
                self._state.endpoints[endpoint_id].last_seen_at = _now_iso()
            self._save_locked()
        return {"status": "ok", "job_id": job_id}

    def start_local_scan(self, payload: dict[str, Any]) -> LocalScanRun:
        paths = payload.get("paths")
        if not isinstance(paths, list) or not paths:
            raise ValueError("paths must be a non-empty list.")
        scan_id = str(payload.get("scan_id") or f"scan-{uuid4()}")
        db_path = _optional_path(payload.get("db_path"))
        run = LocalScanRun(scan_id=scan_id, db_path=str(db_path) if db_path else None)
        with self._lock:
            self._local_scans[scan_id] = run
        threading.Thread(
            target=self._run_local_scan,
            args=(scan_id, payload),
            daemon=True,
        ).start()
        return run

    def get_local_scan(self, scan_id: str) -> LocalScanRun | None:
        with self._lock:
            return self._local_scans.get(scan_id)

    def local_scan_findings(self, scan_id: str) -> list[dict[str, Any]]:
        with self._lock:
            run = self._local_scans.get(scan_id)
            if not run:
                raise ValueError("scan_id was not found.")
            job_ids = [str(summary["job_id"]) for summary in run.summaries]
            db_path = Path(run.db_path) if run.db_path else None
        findings: list[dict[str, Any]] = []
        for job_id in job_ids:
            for finding in get_findings_for_job(job_id, db_path=db_path):
                findings.append(asdict(finding))
        return findings

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "endpoints": {
                    key: asdict(value)
                    for key, value in sorted(self._state.endpoints.items())
                },
                "jobs": self._state.jobs,
                "results": self._state.results,
                "local_scans": {
                    key: asdict(value)
                    for key, value in sorted(self._local_scans.items())
                },
            }

    def _run_local_scan(self, scan_id: str, payload: dict[str, Any]) -> None:
        started_perf = time.perf_counter()
        analyzer = build_lightweight_analyzer()
        paths = [str(path) for path in payload["paths"] if str(path).strip()]
        db_path = _optional_path(payload.get("db_path"))
        with self._lock:
            run = self._local_scans[scan_id]
            run.status = "running"
            run.started_at = _now_iso()
            run.add_activity("Scan started.")
        try:
            for raw_path in paths:
                target = Path(raw_path)
                if not target.exists():
                    raise ValueError(f"Target does not exist: {target}")

                def progress(file_path: Path) -> None:
                    with self._lock:
                        active = self._local_scans[scan_id]
                        active.current_file = str(file_path)
                        active.add_activity(f"Scanning: {file_path}")

                def status(message: str) -> None:
                    with self._lock:
                        self._local_scans[scan_id].add_activity(message)

                summary = run_scan(
                    target,
                    max_depth=_optional_int(payload.get("max_depth")),
                    extra_skip_patterns=_optional_str_list(payload.get("skip_patterns")),
                    follow_symlinks=bool(payload.get("follow_symlinks", False)),
                    include_hidden=bool(payload.get("include_hidden", False)),
                    db_path=db_path,
                    analyzer=analyzer,
                    progress_callback=progress,
                    status_callback=status,
                )
                with self._lock:
                    self._local_scans[scan_id].summaries.append(asdict(summary))
            with self._lock:
                run = self._local_scans[scan_id]
                run.status = "completed"
                run.completed_at = _now_iso()
                run.elapsed_seconds = round(time.perf_counter() - started_perf, 3)
                run.add_activity("Scan completed.")
        except Exception as exc:
            with self._lock:
                run = self._local_scans[scan_id]
                run.status = "failed"
                run.completed_at = _now_iso()
                run.elapsed_seconds = round(time.perf_counter() - started_perf, 3)
                run.errors.append(str(exc))
                run.add_activity(f"Scan failed: {exc}")

    def _load(self) -> ServerState:
        if not self.state_path.exists():
            return ServerState()
        raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        endpoints = {
            key: EndpointRecord(**value)
            for key, value in raw.get("endpoints", {}).items()
        }
        return ServerState(
            endpoints=endpoints,
            jobs=dict(raw.get("jobs", {})),
            results=dict(raw.get("results", {})),
        )

    def _save_locked(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(
            json.dumps(self.snapshot_unlocked(), indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def snapshot_unlocked(self) -> dict[str, Any]:
        return {
            "endpoints": {
                key: asdict(value)
                for key, value in sorted(self._state.endpoints.items())
            },
            "jobs": self._state.jobs,
            "results": self._state.results,
        }


def make_handler(store: ScanMeNowServerStore, token: str | None = None):
    """Create a request handler bound to a store."""

    class ScanMeNowRequestHandler(BaseHTTPRequestHandler):
        server_version = "ScanMeNowServer/0.2"

        def do_GET(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return
            try:
                parsed = urlparse(self.path)
                if parsed.path == "/":
                    self._send_html(_render_index())
                    return
                if parsed.path == "/api/state":
                    self._send_json(store.snapshot())
                    return
                if parsed.path.startswith("/api/local-scans/"):
                    self._handle_local_scan_get(parsed)
                    return
                if parsed.path == "/api/files/preview":
                    self._send_json(_preview_file(parse_qs(parsed.query)))
                    return
                if parsed.path == "/api/jobs/next":
                    endpoint_id = parse_qs(parsed.query).get("endpoint_id", [""])[0]
                    job = store.next_job(endpoint_id)
                    if job is None:
                        self.send_response(HTTPStatus.NO_CONTENT)
                        self.end_headers()
                        return
                    self._send_json(job)
                    return
                self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

        def do_POST(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return
            try:
                payload = self._read_json()
                if self.path == "/api/endpoints/register":
                    self._send_json(asdict(store.register_endpoint(payload)))
                elif self.path == "/api/jobs":
                    self._send_json(store.create_job(payload), HTTPStatus.CREATED)
                elif self.path == "/api/results":
                    self._send_json(store.store_result(payload))
                elif self.path == "/api/local-scans":
                    self._send_json(asdict(store.start_local_scan(payload)), HTTPStatus.CREATED)
                elif self.path == "/api/actions/export":
                    self._send_json(_export_findings(store, payload))
                elif self.path == "/api/actions/stamp":
                    self._send_json(_stamp_files(payload))
                elif self.path == "/api/actions/redact":
                    self._send_json(_redact_files(payload))
                elif self.path == "/api/actions/migrate":
                    self._send_json(_migrate_files(payload))
                elif self.path == "/api/actions/retention":
                    self._send_json(_retention_status(payload))
                else:
                    self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

        def log_message(self, format: str, *args: object) -> None:
            return

        def _handle_local_scan_get(self, parsed) -> None:
            parts = parsed.path.strip("/").split("/")
            scan_id = parts[2] if len(parts) >= 3 else ""
            if len(parts) == 3:
                run = store.get_local_scan(scan_id)
                if run is None:
                    self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(asdict(run))
                return
            if len(parts) == 4 and parts[3] == "findings":
                findings = store.local_scan_findings(scan_id)
                query = parse_qs(parsed.query)
                sort_key = query.get("sort", ["score"])[0]
                reverse = query.get("dir", ["desc"])[0] != "asc"
                findings.sort(key=lambda item: item.get(sort_key) or 0, reverse=reverse)
                self._send_json({"findings": findings})
                return
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def _authorized(self) -> bool:
            if not token:
                return True
            return self.headers.get("Authorization") == f"Bearer {token}"

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            payload = json.loads(raw or "{}")
            if not isinstance(payload, dict):
                raise ValueError("Request body must be a JSON object.")
            return payload

        def _send_json(
            self,
            payload: dict[str, Any],
            status: HTTPStatus = HTTPStatus.OK,
        ) -> None:
            body = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, body: str) -> None:
            raw = body.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    return ScanMeNowRequestHandler


def run_server(
    host: str,
    port: int,
    state_path: Path,
    token: str | None = None,
) -> ThreadingHTTPServer:
    """Run the central server until interrupted."""
    server = create_server(host, port, state_path, token=token)
    server.serve_forever()
    return server


def create_server(
    host: str,
    port: int,
    state_path: Path,
    token: str | None = None,
) -> ThreadingHTTPServer:
    """Create a central server instance without starting its serve loop."""
    store = ScanMeNowServerStore(state_path)
    return ThreadingHTTPServer((host, port), make_handler(store, token=token))


def _agent_job_payload(job: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "job_id",
        "endpoint_id",
        "paths",
        "max_depth",
        "skip_patterns",
        "follow_symlinks",
        "include_hidden",
        "db_path",
        "output_dir",
        "export_csv",
        "analyzer",
    }
    return {key: value for key, value in job.items() if key in allowed}


def _export_findings(store: ScanMeNowServerStore, payload: dict[str, Any]) -> dict[str, Any]:
    scan_id = str(payload.get("scan_id") or "")
    output_path = _optional_path(payload.get("output_path"))
    if not scan_id:
        raise ValueError("scan_id is required.")
    if output_path is None:
        raise ValueError("output_path is required.")
    findings = store.local_scan_findings(scan_id)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    headers = [
        "job_id",
        "entity_type",
        "start",
        "end",
        "score",
        "text_snippet",
        "source_file",
        "source_line",
    ]
    with open(output_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        for finding in findings:
            writer.writerow({key: finding.get(key) for key in headers})
    return {"status": "ok", "output_path": str(output_path), "count": len(findings)}


def _stamp_files(payload: dict[str, Any]) -> dict[str, Any]:
    paths = _required_paths(payload)
    return {
        "status": "ok",
        "results": [{"path": str(path), "status": stamp_file(path)} for path in paths],
    }


def _redact_files(payload: dict[str, Any]) -> dict[str, Any]:
    from scanmenow.reduction.sweep import sweep_redact

    paths = _required_paths(payload)
    output_dir = _optional_path(payload.get("output_dir"))
    if output_dir is None:
        raise ValueError("output_dir is required.")
    in_place = bool(payload.get("in_place", False))
    results = []
    for path in paths:
        summary = _call_redact_sweep(sweep_redact, path, output_dir, in_place)
        results.append(_serializable(summary))
    return {"status": "ok", "results": results}


def _migrate_files(payload: dict[str, Any]) -> dict[str, Any]:
    from scanmenow.migration import migrate_files

    paths = _required_paths(payload)
    output_dir = _optional_path(payload.get("output_dir"))
    if output_dir is None:
        raise ValueError("output_dir is required.")
    summary = migrate_files(
        paths,
        output_dir,
        move=bool(payload.get("move", False)),
        job_id=payload.get("job_id"),
    )
    return {"status": "ok", "summary": _serializable(summary)}


def _retention_status(payload: dict[str, Any]) -> dict[str, Any]:
    paths = _required_paths(payload)
    results = []
    for path in paths:
        stamp = read_stamp(path)
        results.append(
            {
                "path": str(path),
                "retention_start_epoch": stamp,
                "has_retention_stamp": stamp is not None,
            }
        )
    return {"status": "ok", "results": results}


def _call_redact_sweep(sweep_redact, path: Path, output_dir: Path, in_place: bool):
    try:
        return sweep_redact(path, output_dir=output_dir, in_place=in_place)
    except TypeError:
        try:
            return sweep_redact(path, output_dir, in_place=in_place)
        except TypeError:
            return sweep_redact(path, output_dir)


def _serializable(value: object) -> object:
    if hasattr(value, "__dataclass_fields__"):
        return asdict(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, list):
        return [_serializable(item) for item in value]
    if isinstance(value, dict):
        return {key: _serializable(item) for key, item in value.items()}
    return value


def _preview_file(query: dict[str, list[str]]) -> dict[str, Any]:
    raw_path = query.get("path", [""])[0]
    if not raw_path:
        raise ValueError("path is required.")
    path = Path(raw_path)
    text = read_file_text(path)
    return {
        "path": str(path),
        "text": text[:200000],
        "truncated": len(text) > 200000,
    }


def _required_paths(payload: dict[str, Any]) -> list[Path]:
    raw_paths = payload.get("paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        raise ValueError("paths must be a non-empty list.")
    paths = [Path(str(path)) for path in raw_paths if str(path).strip()]
    if not paths:
        raise ValueError("paths must contain at least one non-empty path.")
    return paths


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
    if isinstance(value, str):
        values = [part.strip() for part in value.split(",")]
    elif isinstance(value, list):
        values = [str(part).strip() for part in value]
    else:
        raise ValueError("skip_patterns must be a list or comma-separated string.")
    patterns = [value for value in values if value]
    return patterns or None


def _render_index() -> str:
    return """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>ScanMeNow</title>
  <style>
    :root { color-scheme: light; --line: #d7dde5; --ink: #1f2937; --muted: #667085; --bg: #f7f9fc; --accent: #1264a3; --warn: #9a3412; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: Segoe UI, Arial, sans-serif; color: var(--ink); background: var(--bg); }
    header { height: 52px; display: flex; align-items: center; justify-content: space-between; padding: 0 18px; background: #ffffff; border-bottom: 1px solid var(--line); }
    header h1 { font-size: 18px; margin: 0; font-weight: 650; }
    main { display: grid; grid-template-columns: 360px minmax(0, 1fr); min-height: calc(100vh - 52px); }
    aside { background: #fff; border-right: 1px solid var(--line); padding: 14px; overflow: auto; }
    section { padding: 14px; overflow: auto; }
    h2 { margin: 14px 0 8px; font-size: 15px; }
    label { display: block; font-size: 12px; font-weight: 650; margin: 10px 0 4px; }
    input, textarea, button, select { font: inherit; font-size: 13px; }
    input, textarea, select { width: 100%; border: 1px solid var(--line); border-radius: 6px; padding: 8px; background: #fff; }
    textarea { min-height: 82px; resize: vertical; }
    button { border: 1px solid var(--line); background: #fff; border-radius: 6px; padding: 8px 10px; cursor: pointer; }
    button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
    button:disabled { opacity: .55; cursor: default; }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .row > * { flex: 1; }
    .check { display: inline-flex; align-items: center; gap: 6px; font-weight: 400; margin-right: 12px; }
    .check input { width: auto; }
    .muted { color: var(--muted); font-size: 12px; }
    .tabs { display: flex; gap: 6px; margin-bottom: 12px; }
    .tabs button.active { border-color: var(--accent); color: var(--accent); font-weight: 650; }
    .panel { display: none; }
    .panel.active { display: block; }
    table { width: 100%; border-collapse: collapse; background: #fff; border: 1px solid var(--line); }
    th, td { padding: 8px; border-bottom: 1px solid var(--line); text-align: left; font-size: 12px; vertical-align: top; }
    th { background: #eef2f6; cursor: pointer; position: sticky; top: 0; z-index: 1; }
    tr:hover td { background: #f8fbff; }
    .split { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(320px, .9fr); gap: 12px; }
    pre { white-space: pre-wrap; word-break: break-word; background: #fff; border: 1px solid var(--line); padding: 12px; min-height: 260px; max-height: 60vh; overflow: auto; }
    mark { background: #ffe58f; padding: 0 1px; }
    .status { background: #fff; border: 1px solid var(--line); border-radius: 6px; padding: 10px; margin-top: 10px; }
    .activity { height: 150px; overflow: auto; background: #fff; border: 1px solid var(--line); border-radius: 6px; padding: 8px; font-family: Consolas, monospace; font-size: 12px; }
    @media (max-width: 900px) { main, .split { grid-template-columns: 1fr; } aside { border-right: 0; border-bottom: 1px solid var(--line); } }
  </style>
</head>
<body>
<header><h1>ScanMeNow</h1><div class="muted" id="serverState">Starting...</div></header>
<main>
  <aside>
    <div class="tabs">
      <button data-tab="local" class="active">Local Scan</button>
      <button data-tab="agent">Agents</button>
      <button data-tab="actions">Actions</button>
    </div>
    <div id="local" class="panel active">
      <h2>Scan Controls</h2>
      <label>Targets</label>
      <textarea id="paths" placeholder="One local path per line"></textarea>
      <div class="row">
        <div><label>Depth</label><input id="depth" type="number" min="0" placeholder="Unlimited"></div>
        <div><label>Skip patterns</label><input id="skip" placeholder="*.log,node_modules"></div>
      </div>
      <label class="check"><input id="hidden" type="checkbox"> Include hidden</label>
      <label class="check"><input id="links" type="checkbox"> Follow symlinks</label>
      <div class="row"><button class="primary" id="startScan">Start Scan</button><button id="refreshFindings">Refresh</button></div>
      <div class="status">
        <div><strong id="scanStatus">No scan running.</strong></div>
        <div class="muted" id="scanSummary"></div>
        <div class="muted" id="currentFile"></div>
      </div>
      <h2>Activity</h2>
      <div id="activity" class="activity"></div>
    </div>
    <div id="agent" class="panel">
      <h2>Network Scan Job</h2>
      <label>Endpoint</label><input id="agentEndpoint" value="*">
      <label>Endpoint-local targets</label><textarea id="agentPaths" placeholder="One endpoint-local path per line"></textarea>
      <button class="primary" id="createAgentJob">Create Agent Job</button>
      <h2>Endpoints</h2><div id="endpoints"></div>
      <h2>Agent Jobs</h2><div id="jobs"></div>
    </div>
    <div id="actions" class="panel">
      <h2>Actions</h2>
      <label>Export CSV path</label><input id="exportPath" placeholder="C:\\Temp\\scanmenow.csv">
      <button id="exportCsv">Export Active Findings</button>
      <label>Stamp paths</label><textarea id="stampPaths" placeholder="One file path per line"></textarea>
      <button id="stampFiles">Stamp Files</button>
      <label>Redact output folder</label><input id="redactOutput" placeholder="C:\\Temp\\redacted">
      <button id="redactSelected">Redact Selected Finding File</button>
      <label>Migrate output folder</label><input id="migrateOutput" placeholder="C:\\Temp\\migrated">
      <button id="migrateSelected">Migrate Selected Finding File</button>
      <button id="retentionSelected">Check Selected Retention</button>
      <div class="muted" id="actionStatus"></div>
    </div>
  </aside>
  <section>
    <div class="split">
      <div>
        <h2>Findings</h2>
        <table>
          <thead><tr><th data-sort="score">Score</th><th data-sort="entity_type">Type</th><th data-sort="source_file">File</th><th data-sort="source_line">Line</th><th>Span</th></tr></thead>
          <tbody id="findings"></tbody>
        </table>
      </div>
      <div>
        <h2>File Preview</h2>
        <div class="muted" id="previewPath">Select a finding.</div>
        <pre id="preview"></pre>
      </div>
    </div>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
let activeScanId = null;
let findings = [];
let selectedFinding = null;
let sortKey = "score";
let sortDir = "desc";

document.querySelectorAll(".tabs button").forEach((button) => {
  button.onclick = () => {
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    button.classList.add("active");
    $(button.dataset.tab).classList.add("active");
  };
});

function lines(id) {
  return $(id).value.split(/\\r?\\n/).map((p) => p.trim()).filter(Boolean);
}

async function post(url, body) {
  const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || response.statusText);
  return payload;
}

$("startScan").onclick = async () => {
  const depth = $("depth").value;
  const payload = {
    paths: lines("paths"),
    max_depth: depth === "" ? null : Number(depth),
    skip_patterns: $("skip").value ? $("skip").value.split(",").map((p) => p.trim()).filter(Boolean) : null,
    include_hidden: $("hidden").checked,
    follow_symlinks: $("links").checked
  };
  const run = await post("/api/local-scans", payload);
  activeScanId = run.scan_id;
  await refreshScan();
};

$("refreshFindings").onclick = () => refreshFindings();
$("createAgentJob").onclick = async () => {
  await post("/api/jobs", { endpoint_id: $("agentEndpoint").value || "*", paths: lines("agentPaths"), analyzer: "lightweight" });
  await refreshState();
};
$("exportCsv").onclick = async () => {
  if (!activeScanId) return;
  const result = await post("/api/actions/export", { scan_id: activeScanId, output_path: $("exportPath").value });
  $("actionStatus").textContent = `Exported ${result.count} findings to ${result.output_path}`;
};
$("stampFiles").onclick = async () => {
  const result = await post("/api/actions/stamp", { paths: lines("stampPaths") });
  $("actionStatus").textContent = result.results.map((r) => `${r.path}: ${r.status}`).join(" | ");
};
$("redactSelected").onclick = async () => {
  if (!selectedFinding) return;
  const result = await post("/api/actions/redact", { paths: [selectedFinding.source_file], output_dir: $("redactOutput").value });
  $("actionStatus").textContent = `Redaction complete: ${JSON.stringify(result.results)}`;
};
$("migrateSelected").onclick = async () => {
  if (!selectedFinding) return;
  const result = await post("/api/actions/migrate", { paths: [selectedFinding.source_file], output_dir: $("migrateOutput").value });
  $("actionStatus").textContent = `Migration complete: ${JSON.stringify(result.summary)}`;
};
$("retentionSelected").onclick = async () => {
  if (!selectedFinding) return;
  const result = await post("/api/actions/retention", { paths: [selectedFinding.source_file] });
  $("actionStatus").textContent = result.results.map((r) => `${r.path}: ${r.has_retention_stamp ? r.retention_start_epoch : "not stamped"}`).join(" | ");
};
document.querySelectorAll("th[data-sort]").forEach((th) => {
  th.onclick = () => {
    sortKey = th.dataset.sort;
    sortDir = sortDir === "desc" ? "asc" : "desc";
    renderFindings();
  };
});

async function refreshScan() {
  if (!activeScanId) return;
  const run = await (await fetch(`/api/local-scans/${activeScanId}`)).json();
  $("scanStatus").textContent = `${run.status} (${run.elapsed_seconds || 0}s)`;
  $("currentFile").textContent = run.current_file ? `Current: ${run.current_file}` : "";
  const totals = run.summaries.reduce((a, s) => {
    a.files += s.files_scanned || 0; a.withFindings += s.files_with_findings || 0; a.findings += s.total_findings || 0; a.skipped += s.files_skipped || 0; return a;
  }, { files: 0, withFindings: 0, findings: 0, skipped: 0 });
  $("scanSummary").textContent = `${totals.files} files, ${totals.withFindings} with findings, ${totals.findings} findings, ${totals.skipped} skipped`;
  $("activity").textContent = (run.activity || []).slice(-120).join("\\n");
  $("activity").scrollTop = $("activity").scrollHeight;
  if (run.status === "completed" || run.status === "failed") await refreshFindings();
}

async function refreshFindings() {
  if (!activeScanId) return;
  const data = await (await fetch(`/api/local-scans/${activeScanId}/findings?sort=${encodeURIComponent(sortKey)}&dir=${sortDir}`)).json();
  findings = data.findings || [];
  renderFindings();
}

function renderFindings() {
  const rows = [...findings].sort((a, b) => {
    const av = a[sortKey] ?? ""; const bv = b[sortKey] ?? "";
    const result = typeof av === "number" && typeof bv === "number" ? av - bv : String(av).localeCompare(String(bv));
    return sortDir === "asc" ? result : -result;
  });
  $("findings").innerHTML = rows.map((f, i) => `<tr data-index="${i}"><td>${Number(f.score || 0).toFixed(2)}</td><td>${esc(f.entity_type)}</td><td>${esc(f.source_file)}</td><td>${f.source_line || ""}</td><td>${f.start}-${f.end}</td></tr>`).join("");
  $("findings").querySelectorAll("tr").forEach((row) => {
    row.onclick = () => openFinding(rows[Number(row.dataset.index)]);
  });
}

async function openFinding(finding) {
  selectedFinding = finding;
  const data = await (await fetch(`/api/files/preview?path=${encodeURIComponent(finding.source_file)}`)).json();
  $("previewPath").textContent = data.path;
  $("preview").innerHTML = highlight(data.text, finding.start, finding.end);
}

function highlight(text, start, end) {
  return `${esc(text.slice(0, start))}<mark>${esc(text.slice(start, end))}</mark>${esc(text.slice(end))}`;
}

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}

async function refreshState() {
  const state = await (await fetch("/api/state")).json();
  $("serverState").textContent = `${Object.keys(state.endpoints).length} endpoint(s), ${Object.keys(state.jobs).length} job(s)`;
  $("endpoints").innerHTML = table(["Endpoint", "Host", "Agent", "Last Seen"], Object.values(state.endpoints).map((e) => [e.endpoint_id, e.hostname, e.agent_version || "", e.last_seen_at]));
  $("jobs").innerHTML = table(["Job", "Endpoint", "Status"], Object.values(state.jobs).map((j) => [j.job_id, j.endpoint_id, j.status]));
  const latest = Object.keys(state.local_scans || {}).pop();
  if (!activeScanId && latest) activeScanId = latest;
}

function table(headers, rows) {
  return `<table><thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

setInterval(refreshState, 2500);
setInterval(refreshScan, 1000);
refreshState();
</script>
</body>
</html>"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
