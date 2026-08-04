"""Windowed ScanMeNow endpoint agent."""

from __future__ import annotations

import queue
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk

from scanmenow import __version__
from scanmenow.agent import run_network_agent_once


class ScanMeNowAgentApp:
    """Desktop control surface for an endpoint polling agent."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"ScanMeNow Agent {__version__}")
        self.root.minsize(620, 420)

        self.server_url_var = tk.StringVar(value="http://127.0.0.1:8765")
        self.endpoint_var = tk.StringVar(value=socket.gethostname())
        self.interval_var = tk.StringVar(value="30")
        self.status_var = tk.StringVar(value="Agent is stopped.")

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._queue: queue.Queue[str] = queue.Queue()

        self._build_ui()
        self._poll_messages()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _build_ui(self) -> None:
        frame = ttk.Frame(self.root, padding=16)
        frame.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(5, weight=1)

        ttk.Label(frame, text="Server URL").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.server_url_var).grid(
            row=0, column=1, sticky="ew", pady=4
        )

        ttk.Label(frame, text="Endpoint ID").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.endpoint_var).grid(row=1, column=1, sticky="ew", pady=4)

        ttk.Label(frame, text="Poll interval").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.interval_var).grid(
            row=2, column=1, sticky="ew", pady=4
        )

        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=2, sticky="w", pady=(14, 8))
        ttk.Button(buttons, text="Start Agent", command=self.start_agent).grid(row=0, column=0)
        ttk.Button(buttons, text="Stop Agent", command=self.stop_agent).grid(
            row=0, column=1, padx=(8, 0)
        )

        ttk.Label(frame, textvariable=self.status_var).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )
        self.log = tk.Text(frame, height=12, wrap="word")
        self.log.grid(row=5, column=0, columnspan=2, sticky="nsew", pady=(8, 0))

    def start_agent(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self.status_var.set("Agent is running.")
        self._log("Agent started.")

    def stop_agent(self) -> None:
        self._stop_event.set()
        self.status_var.set("Agent is stopping.")
        self._log("Agent stop requested.")

    def close(self) -> None:
        self._stop_event.set()
        self.root.destroy()

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                result = run_network_agent_once(
                    self.server_url_var.get().strip(),
                    endpoint_id=self.endpoint_var.get().strip() or None,
                )
                if result is None:
                    self._queue.put("No job available.")
                else:
                    self._queue.put(f"Job {result.job_id}: {result.status}.")
            except Exception as exc:
                self._queue.put(f"Agent error: {exc}")
            self._stop_event.wait(self._interval_seconds())
        self._queue.put("Agent stopped.")

    def _interval_seconds(self) -> int:
        try:
            return max(5, int(self.interval_var.get().strip()))
        except ValueError:
            return 30

    def _poll_messages(self) -> None:
        while True:
            try:
                self._log(self._queue.get_nowait())
            except queue.Empty:
                break
        self.root.after(250, self._poll_messages)

    def _log(self, message: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        self.log.insert("end", f"[{timestamp}] {message}\n")
        self.log.see("end")
        if message == "Agent stopped.":
            self.status_var.set("Agent is stopped.")


def main() -> None:
    root = tk.Tk()
    ScanMeNowAgentApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
