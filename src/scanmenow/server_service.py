"""Headless ScanMeNow browser workbench service entry point."""

from __future__ import annotations

import os
from pathlib import Path

from scanmenow.server import run_server


def main() -> None:
    host = os.getenv("SCANMENOW_SERVER_HOST", "0.0.0.0")
    port = int(os.getenv("SCANMENOW_SERVER_PORT", "8765"))
    state_path = Path(os.getenv("SCANMENOW_SERVER_STATE", "/var/lib/scanmenow/server-state.json"))
    token = os.getenv("SCANMENOW_SERVER_TOKEN") or None
    run_server(host, port, state_path, token=token)


if __name__ == "__main__":
    main()
