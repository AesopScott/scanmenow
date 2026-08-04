from __future__ import annotations

import threading
import time
from http.server import ThreadingHTTPServer
from urllib import request
import json
from urllib.parse import quote

from scanmenow.agent import run_network_agent_once, submit_server_job
from scanmenow.server import ScanMeNowServerStore, make_handler


def test_store_claims_wildcard_job_for_polling_endpoint(tmp_path):
    store = ScanMeNowServerStore(tmp_path / "server-state.json")
    store.register_endpoint({"endpoint_id": "endpoint-a", "hostname": "host-a"})
    store.create_job({"paths": [str(tmp_path)], "endpoint_id": "*"})

    job = store.next_job("endpoint-a")

    assert job is not None
    assert job["endpoint_id"] == "endpoint-a"
    snapshot = store.snapshot()
    stored_job = next(iter(snapshot["jobs"].values()))
    assert stored_job["status"] == "claimed"
    assert stored_job["claimed_by"] == "endpoint-a"


def test_network_agent_roundtrip_scans_and_posts_result(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "patient.txt").write_text(
        "Patient SSN 123-45-6789 and MRN MRN-445566.",
        encoding="utf-8",
    )
    store = ScanMeNowServerStore(tmp_path / "server-state.json")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        server_url = f"http://127.0.0.1:{server.server_port}"
        created = submit_server_job(
            server_url,
            {
                "endpoint_id": "*",
                "paths": [str(target)],
                "db_path": str(tmp_path / "agent.db"),
                "analyzer": "lightweight",
            },
        )

        result = run_network_agent_once(server_url, endpoint_id="endpoint-a")

        assert result is not None
        assert result.job_id == created["job_id"]
        assert result.endpoint_id == "endpoint-a"
        assert result.status == "completed"
        assert result.scans[0].summary is not None
        assert result.scans[0].summary["files_scanned"] == 1
        assert result.scans[0].summary["total_findings"] >= 1

        snapshot = store.snapshot()
        assert snapshot["jobs"][created["job_id"]]["status"] == "completed"
        assert snapshot["results"][created["job_id"]]["endpoint_id"] == "endpoint-a"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_browser_workbench_local_scan_findings_preview_and_export(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    source = target / "patient.txt"
    source.write_text("Patient SSN 123-45-6789 and MRN MRN-445566.", encoding="utf-8")
    store = ScanMeNowServerStore(tmp_path / "server-state.json")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        server_url = f"http://127.0.0.1:{server.server_port}"
        scan = _post(
            server_url,
            "/api/local-scans",
            {
                "paths": [str(target)],
                "db_path": str(tmp_path / "workbench.db"),
            },
        )
        scan_id = scan["scan_id"]

        for _ in range(100):
            current = _get(server_url, f"/api/local-scans/{scan_id}")
            if current["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert current["status"] == "completed"
        findings = _get(server_url, f"/api/local-scans/{scan_id}/findings?sort=score&dir=desc")
        assert findings["findings"]
        scores = [finding["score"] for finding in findings["findings"]]
        assert scores == sorted(scores, reverse=True)

        preview = _get(server_url, f"/api/files/preview?path={quote(str(source), safe='')}")
        assert "123-45-6789" in preview["text"]

        export_path = tmp_path / "findings.csv"
        exported = _post(
            server_url,
            "/api/actions/export",
            {"scan_id": scan_id, "output_path": str(export_path)},
        )
        assert exported["count"] == len(findings["findings"])
        assert export_path.exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _post(server_url: str, path: str, payload: dict):
    req = request.Request(
        f"{server_url}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _get(server_url: str, path: str):
    with request.urlopen(f"{server_url}{path}", timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))
