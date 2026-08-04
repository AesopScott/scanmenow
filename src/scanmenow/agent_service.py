"""Headless ScanMeNow endpoint agent service entry point."""

from __future__ import annotations

import os
import socket
import time

from scanmenow.agent import run_network_agent_once


def main() -> None:
    server_url = os.getenv("SCANMENOW_SERVER_URL", "http://127.0.0.1:8765")
    endpoint_id = os.getenv("SCANMENOW_ENDPOINT_ID") or socket.gethostname()
    token = os.getenv("SCANMENOW_SERVER_TOKEN") or None
    interval = max(5, int(os.getenv("SCANMENOW_AGENT_INTERVAL", "30")))

    while True:
        try:
            run_network_agent_once(server_url, endpoint_id=endpoint_id, token=token)
        except Exception as exc:
            print(f"ScanMeNow agent error: {exc}", flush=True)
        time.sleep(interval)


if __name__ == "__main__":
    main()
