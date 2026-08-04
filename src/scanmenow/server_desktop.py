"""Windowed ScanMeNow server launcher."""

from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path
from tkinter import messagebox, ttk

from scanmenow import __version__
from scanmenow.server import create_server


class ScanMeNowServerApp:
    """Small desktop wrapper around the browser-based central server UI."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"ScanMeNow Server {__version__}")
        self.root.minsize(560, 320)

        self.host_var = tk.StringVar(value="127.0.0.1")
        self.port_var = tk.StringVar(value="8765")
        self.state_var = tk.StringVar(
            value=str(Path.home() / ".scanmenow" / "server-state.json")
        )
        self.status_var = tk.StringVar(value="Server is stopped.")

        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _build_ui(self) -> None:
        frame = ttk.Frame(self.root, padding=16)
        frame.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Host").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.host_var).grid(row=0, column=1, sticky="ew", pady=4)

        ttk.Label(frame, text="Port").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.port_var).grid(row=1, column=1, sticky="ew", pady=4)

        ttk.Label(frame, text="State file").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.state_var).grid(row=2, column=1, sticky="ew", pady=4)

        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=2, sticky="w", pady=(14, 8))
        ttk.Button(buttons, text="Start Server", command=self.start_server).grid(row=0, column=0)
        ttk.Button(buttons, text="Stop Server", command=self.stop_server).grid(
            row=0, column=1, padx=(8, 0)
        )
        ttk.Button(buttons, text="Open Browser UI", command=self.open_browser).grid(
            row=0, column=2, padx=(8, 0)
        )

        ttk.Label(frame, textvariable=self.status_var).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )

    def start_server(self) -> None:
        if self._server is not None:
            self.open_browser()
            return
        try:
            host = self.host_var.get().strip() or "127.0.0.1"
            port = int(self.port_var.get().strip())
            state_path = Path(self.state_var.get().strip())
            self._server = create_server(host, port, state_path)
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
            self._thread.start()
            self.status_var.set(f"Server is running at {self.url}")
            self.open_browser()
        except Exception as exc:
            self._server = None
            messagebox.showerror("ScanMeNow Server", str(exc))

    def stop_server(self) -> None:
        if self._server is None:
            self.status_var.set("Server is stopped.")
            return
        self._server.shutdown()
        self._server.server_close()
        if self._thread:
            self._thread.join(timeout=2)
        self._server = None
        self._thread = None
        self.status_var.set("Server is stopped.")

    def open_browser(self) -> None:
        webbrowser.open(self.url)

    def close(self) -> None:
        self.stop_server()
        self.root.destroy()

    @property
    def url(self) -> str:
        return f"http://{self.host_var.get().strip() or '127.0.0.1'}:{self.port_var.get().strip() or '8765'}"


def main() -> None:
    root = tk.Tk()
    ScanMeNowServerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
