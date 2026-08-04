"""Tkinter desktop app for ScanMeNow."""

from __future__ import annotations

import csv
import os
import queue
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from scanmenow import __version__
from scanmenow.detection.analyzer import build_lightweight_analyzer
from scanmenow.migration import MigrationSummary, migrate_files
from scanmenow.reduction.sweep import RedactionSummary, sweep_redact
from scanmenow.scanner import ScanSummary, run_scan
from scanmenow.security import (
    Credentials,
    ImpersonationError,
    is_admin,
    maybe_impersonate,
    relaunch_as_admin,
    validate_credentials,
)
from scanmenow.storage.models import Finding
from scanmenow.storage.repository import CSV_HEADERS, get_findings_for_job
from scanmenow.walker.reader import read_file_text

DEPTH_HELP = (
    "Depth controls how many folder levels ScanMeNow enters below the scan target.\n\n"
    "Leave it blank to scan everything under the selected folder.\n"
    "Use 0 to scan only files directly inside the selected folder.\n"
    "Use 1 to include one level of subfolders, 2 for two levels, and so on."
)

SKIP_PATTERNS_HELP = (
    "Skip patterns are comma-separated file or folder patterns to ignore.\n\n"
    "Examples:\n"
    "*.log ignores log files\n"
    "node_modules ignores that folder\n"
    "archive* ignores names starting with archive\n\n"
    "These are added to ScanMeNow's built-in skips such as .git, .venv, "
    "__pycache__, dist, and build."
)


@dataclass(frozen=True)
class ScanOptions:
    """Validated desktop scan options."""

    paths: list[Path]
    max_depth: int | None
    follow_symlinks: bool
    include_hidden: bool
    skip_patterns: list[str] | None


def parse_depth(value: str) -> int | None:
    """Parse a desktop depth field into the scanner's max_depth value."""
    stripped = value.strip()
    if not stripped:
        return None
    depth = int(stripped)
    if depth < 0:
        raise ValueError("Depth must be zero or greater.")
    return depth


def parse_skip_patterns(value: str) -> list[str] | None:
    """Parse comma-separated skip patterns for the scanner."""
    patterns = [part.strip() for part in value.split(",") if part.strip()]
    return patterns or None


def format_summary(summary: ScanSummary) -> str:
    """Return a compact human-readable scan summary."""
    return (
        f"{summary.files_scanned} files scanned, "
        f"{summary.files_with_findings} with findings, "
        f"{summary.total_findings} total findings, "
        f"{summary.files_skipped} skipped"
    )


def format_summaries(summaries: list[ScanSummary]) -> str:
    """Return a compact summary for one or more scan jobs."""
    if not summaries:
        return "No scan has run yet."
    files_scanned = sum(summary.files_scanned for summary in summaries)
    files_with_findings = sum(summary.files_with_findings for summary in summaries)
    total_findings = sum(summary.total_findings for summary in summaries)
    files_skipped = sum(summary.files_skipped for summary in summaries)
    return (
        f"{files_scanned} files scanned, "
        f"{files_with_findings} with findings, "
        f"{total_findings} total findings, "
        f"{files_skipped} skipped"
    )


def find_windows_drives() -> list[Path]:
    """Return currently available Windows drive roots."""
    return [
        Path(f"{letter}:\\")
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        if Path(f"{letter}:\\").exists()
    ]


def text_index_from_offset(offset: int) -> str:
    """Return a Tk Text index expression for a character offset."""
    return f"1.0 + {max(offset, 0)} chars"


class ScanMeNowDesktop:
    """Windowed ScanMeNow workflow."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        elevated = " (Administrator)" if is_admin() else ""
        self.root.title(f"ScanMeNow {__version__}{elevated}")
        self.root.minsize(980, 700)

        self.depth_var = tk.StringVar()
        self.skip_var = tk.StringVar()
        self.follow_symlinks_var = tk.BooleanVar(value=False)
        self.include_hidden_var = tk.BooleanVar(value=False)
        self.show_activity_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Choose a file or folder to scan.")
        self.summary_var = tk.StringVar(value="No scan has run yet.")
        self.current_file_var = tk.StringVar(value="No file is being scanned.")
        self.elapsed_var = tk.StringVar(value="Elapsed: 00:00")

        self._result_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._active_summaries: list[ScanSummary] = []
        self._active_findings: list[Finding] = []
        self._finding_by_item: dict[str, Finding] = {}
        self._scan_targets: list[Path] = []
        self._scan_thread: threading.Thread | None = None
        self._pause_event = threading.Event()
        self._scan_started_at: float | None = None
        self._scan_finished = True
        self._activity_limit = 1000
        self._sort_descending: dict[str, bool] = {}
        self._run_as_credentials: Credentials | None = None
        self._retention_policy = None  # lazily set to default_policy()

        self._build_ui()
        self._poll_results()
        self._tick_timer()

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(2, weight=1)

        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="Add Folder", command=self.add_folder)
        file_menu.add_command(label="Add Files", command=self.add_files)
        file_menu.add_command(label="Add Drives", command=self.add_drives)
        file_menu.add_command(label="Export CSV", command=self.export_results)
        file_menu.add_separator()
        file_menu.add_command(
            label="Run As Different Account...", command=self.open_run_as_dialog
        )
        file_menu.add_command(
            label="Run As Current User", command=self.clear_run_as
        )
        file_menu.add_command(
            label="Restart as Administrator", command=self.restart_as_admin
        )
        file_menu.add_separator()
        file_menu.add_command(
            label="Stamp Found Files", command=self.stamp_found_files
        )
        file_menu.add_command(
            label="Apply Retention Policy...", command=self.open_retention_dialog
        )
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.destroy)
        menubar.add_cascade(label="File", menu=file_menu)
        self.root.config(menu=menubar)

        controls = ttk.Frame(self.root, padding=16)
        controls.grid(row=0, column=0, sticky="ew")
        controls.columnconfigure(1, weight=1)

        ttk.Label(controls, text="Scan targets").grid(row=0, column=0, sticky="nw")
        target_frame = ttk.Frame(controls)
        target_frame.grid(row=0, column=1, sticky="ew", padx=(8, 8))
        target_frame.columnconfigure(0, weight=1)
        self.targets_list = tk.Listbox(target_frame, height=4)
        self.targets_list.grid(row=0, column=0, sticky="ew")
        targets_scroll = ttk.Scrollbar(
            target_frame,
            orient=tk.VERTICAL,
            command=self.targets_list.yview,
        )
        targets_scroll.grid(row=0, column=1, sticky="ns")
        self.targets_list.configure(yscrollcommand=targets_scroll.set)

        ttk.Button(controls, text="Folder", command=self.add_folder).grid(
            row=0, column=2, padx=(0, 6)
        )
        ttk.Button(controls, text="Files", command=self.add_files).grid(row=0, column=3)

        target_actions = ttk.Frame(controls)
        target_actions.grid(row=1, column=1, sticky="w", padx=(8, 8), pady=(8, 0))
        ttk.Button(target_actions, text="Drives", command=self.add_drives).grid(
            row=0,
            column=0,
        )
        ttk.Button(target_actions, text="Remove", command=self.remove_selected_targets).grid(
            row=0,
            column=1,
            padx=(8, 0),
        )
        ttk.Button(target_actions, text="Clear", command=self.clear_targets).grid(
            row=0,
            column=2,
            padx=(8, 0),
        )

        depth_label = ttk.Frame(controls)
        depth_label.grid(row=2, column=0, sticky="w", pady=(12, 0))
        ttk.Label(depth_label, text="Depth").grid(row=0, column=0, sticky="w")
        ttk.Button(
            depth_label,
            text="?",
            width=3,
            command=self.show_depth_help,
        ).grid(row=0, column=1, padx=(6, 0))
        ttk.Entry(controls, textvariable=self.depth_var, width=12).grid(
            row=2, column=1, sticky="w", padx=(8, 8), pady=(12, 0)
        )
        ttk.Checkbutton(
            controls,
            text="Include hidden",
            variable=self.include_hidden_var,
        ).grid(row=2, column=2, sticky="w", pady=(12, 0))
        ttk.Checkbutton(
            controls,
            text="Follow symlinks",
            variable=self.follow_symlinks_var,
        ).grid(row=2, column=3, sticky="w", pady=(12, 0))

        skip_label = ttk.Frame(controls)
        skip_label.grid(row=3, column=0, sticky="w", pady=(12, 0))
        ttk.Label(skip_label, text="Skip patterns").grid(row=0, column=0, sticky="w")
        ttk.Button(
            skip_label,
            text="?",
            width=3,
            command=self.show_skip_patterns_help,
        ).grid(row=0, column=1, padx=(6, 0))
        ttk.Entry(controls, textvariable=self.skip_var).grid(
            row=3, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(12, 0)
        )
        ttk.Checkbutton(
            controls,
            text="Show files being scanned",
            variable=self.show_activity_var,
            command=self._sync_activity_visibility,
        ).grid(row=4, column=1, columnspan=3, sticky="w", padx=(8, 0), pady=(12, 0))

        actions = ttk.Frame(self.root, padding=(16, 0, 16, 12))
        actions.grid(row=1, column=0, sticky="ew")
        actions.columnconfigure(8, weight=1)

        self.scan_button = ttk.Button(actions, text="Start Scan", command=self.start_scan)
        self.scan_button.grid(row=0, column=0, sticky="w")
        self.pause_button = ttk.Button(
            actions,
            text="Pause",
            command=self.toggle_pause,
            state=tk.DISABLED,
        )
        self.pause_button.grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.export_button = ttk.Button(
            actions,
            text="Export CSV",
            command=self.export_results,
            state=tk.DISABLED,
        )
        self.export_button.grid(row=0, column=2, sticky="w", padx=(8, 0))
        self.open_button = ttk.Button(
            actions,
            text="Open Finding",
            command=self.open_selected_finding,
            state=tk.DISABLED,
        )
        self.open_button.grid(row=0, column=3, sticky="w", padx=(8, 0))
        self.redact_all_button = ttk.Button(
            actions,
            text="Redact All Found",
            command=self.redact_all_found,
            state=tk.DISABLED,
        )
        self.redact_all_button.grid(row=0, column=4, sticky="w", padx=(8, 0))
        self.redact_selected_button = ttk.Button(
            actions,
            text="Redact Selected",
            command=self.redact_selected_files,
            state=tk.DISABLED,
        )
        self.redact_selected_button.grid(row=0, column=5, sticky="w", padx=(8, 0))
        self.migrate_all_button = ttk.Button(
            actions,
            text="Migrate All Found",
            command=self.migrate_all_found,
            state=tk.DISABLED,
        )
        self.migrate_all_button.grid(row=0, column=6, sticky="w", padx=(8, 0))
        self.migrate_selected_button = ttk.Button(
            actions,
            text="Migrate Selected",
            command=self.migrate_selected_files,
            state=tk.DISABLED,
        )
        self.migrate_selected_button.grid(row=0, column=7, sticky="w", padx=(8, 0))

        ttk.Label(actions, textvariable=self.elapsed_var).grid(
            row=0,
            column=9,
            sticky="e",
            padx=(16, 12),
        )
        ttk.Label(actions, textvariable=self.summary_var).grid(row=0, column=10, sticky="e")

        self.content = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        self.content.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 12))

        table_frame = ttk.Frame(self.content)
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)

        columns = ("entity_type", "score", "source_file", "source_line", "span")
        self.findings_table = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            selectmode="extended",
        )
        self.findings_table.heading(
            "entity_type",
            text="Entity",
            command=lambda: self._sort_table("entity_type", numeric=False),
        )
        self.findings_table.heading(
            "score",
            text="Score",
            command=lambda: self._sort_table("score", numeric=True),
        )
        self.findings_table.heading(
            "source_file",
            text="Source file",
            command=lambda: self._sort_table("source_file", numeric=False),
        )
        self.findings_table.heading(
            "source_line",
            text="Line",
            command=lambda: self._sort_table("source_line", numeric=True),
        )
        self.findings_table.heading("span", text="Span")
        self.findings_table.column("entity_type", width=140, minwidth=120)
        self.findings_table.column("score", width=80, minwidth=70, anchor="center")
        self.findings_table.column("source_file", width=420, minwidth=220)
        self.findings_table.column("source_line", width=80, minwidth=70, anchor="center")
        self.findings_table.column("span", width=120, minwidth=90, anchor="center")
        self.findings_table.grid(row=0, column=0, sticky="nsew")
        self.findings_table.bind("<<TreeviewSelect>>", self._on_finding_selected)
        self.findings_table.bind("<Double-1>", self.open_selected_finding)

        yscroll = ttk.Scrollbar(
            table_frame,
            orient=tk.VERTICAL,
            command=self.findings_table.yview,
        )
        yscroll.grid(row=0, column=1, sticky="ns")
        self.findings_table.configure(yscrollcommand=yscroll.set)
        self.content.add(table_frame, weight=3)

        self.activity_frame = ttk.LabelFrame(
            self.content,
            text="Scan activity",
            padding=8,
        )
        self.activity_frame.columnconfigure(0, weight=1)
        self.activity_frame.rowconfigure(1, weight=1)
        ttk.Label(self.activity_frame, textvariable=self.current_file_var).grid(
            row=0, column=0, sticky="ew", pady=(0, 6)
        )
        self.activity_list = tk.Listbox(self.activity_frame, height=7)
        self.activity_list.grid(row=1, column=0, sticky="nsew")
        activity_scroll = ttk.Scrollbar(
            self.activity_frame,
            orient=tk.VERTICAL,
            command=self.activity_list.yview,
        )
        activity_scroll.grid(row=1, column=1, sticky="ns")
        self.activity_list.configure(yscrollcommand=activity_scroll.set)
        self.content.add(self.activity_frame, weight=1)

        status = ttk.Frame(self.root, padding=(16, 0, 16, 12))
        status.grid(row=3, column=0, sticky="ew")
        status.columnconfigure(0, weight=1)
        ttk.Label(status, textvariable=self.status_var).grid(row=0, column=0, sticky="w")
        self._sync_activity_visibility()

    def add_folder(self) -> None:
        selected = filedialog.askdirectory(title="Choose folder to scan")
        if selected:
            self._add_targets([Path(selected)])

    def add_files(self) -> None:
        selected = filedialog.askopenfilenames(title="Choose files to scan")
        self._add_targets([Path(path) for path in selected])

    def add_drives(self) -> None:
        drives = find_windows_drives()
        if not drives:
            messagebox.showinfo("ScanMeNow", "No drives were found.")
            return

        dialog = tk.Toplevel(self.root)
        dialog.title("Add Drives")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.resizable(False, False)

        ttk.Label(dialog, text="Select drives to scan").grid(
            row=0,
            column=0,
            sticky="w",
            padx=12,
            pady=(12, 6),
        )
        selections: list[tuple[Path, tk.BooleanVar]] = []
        for row, drive in enumerate(drives, start=1):
            var = tk.BooleanVar(value=False)
            selections.append((drive, var))
            ttk.Checkbutton(dialog, text=str(drive), variable=var).grid(
                row=row,
                column=0,
                sticky="w",
                padx=12,
                pady=2,
            )

        buttons = ttk.Frame(dialog)
        buttons.grid(row=len(drives) + 1, column=0, sticky="e", padx=12, pady=12)

        def add_selected() -> None:
            self._add_targets([drive for drive, var in selections if var.get()])
            dialog.destroy()

        ttk.Button(buttons, text="Add", command=add_selected).grid(row=0, column=0)
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).grid(
            row=0,
            column=1,
            padx=(8, 0),
        )

    def remove_selected_targets(self) -> None:
        selected = list(self.targets_list.curselection())
        for index in reversed(selected):
            del self._scan_targets[index]
        self._refresh_targets()

    def clear_targets(self) -> None:
        self._scan_targets = []
        self._refresh_targets()

    def _add_targets(self, paths: list[Path]) -> None:
        existing = {path.resolve() for path in self._scan_targets}
        for path in paths:
            resolved = path.expanduser().resolve()
            if resolved not in existing:
                self._scan_targets.append(resolved)
                existing.add(resolved)
        self._refresh_targets()

    def _refresh_targets(self) -> None:
        self.targets_list.delete(0, tk.END)
        for path in self._scan_targets:
            self.targets_list.insert(tk.END, str(path))
        count = len(self._scan_targets)
        self.status_var.set(f"{count} scan target(s) selected.")

    def show_depth_help(self) -> None:
        messagebox.showinfo("Depth", DEPTH_HELP)

    def show_skip_patterns_help(self) -> None:
        messagebox.showinfo("Skip patterns", SKIP_PATTERNS_HELP)

    def stamp_found_files(self) -> None:
        if not self._active_findings:
            messagebox.showinfo(
                "Stamp", "Run a scan first so there are files to stamp."
            )
            return
        files = sorted({Path(f.source_file) for f in self._active_findings})
        if not messagebox.askyesno(
            "Stamp Files",
            f"Stamp {len(files)} file(s) with today's retention-start date?\n\n"
            "The date is written into each file's own metadata (no database). "
            "Files already stamped are left unchanged.",
        ):
            return
        self.status_var.set(f"Stamping {len(files)} file(s) ...")
        threading.Thread(
            target=self._run_stamp_worker, args=(files,), daemon=True
        ).start()

    def _run_stamp_worker(self, files: list[Path]) -> None:
        from scanmenow.retention import stamp_file

        stamped = already = errors = 0
        try:
            with maybe_impersonate(self._run_as_credentials):
                for target in files:
                    self._queue_current_file(target)
                    result = stamp_file(target)
                    if result == "stamped":
                        stamped += 1
                    elif result == "already":
                        already += 1
                    else:
                        errors += 1
            self._result_queue.put(("stamp_done", (stamped, already, errors)))
        except Exception as exc:
            self._result_queue.put(("stamp_error", exc))

    def _show_stamp_result(self, counts: tuple[int, int, int]) -> None:
        stamped, already, errors = counts
        self.status_var.set(
            f"Stamped {stamped}; already stamped {already}; errors {errors}."
        )
        messagebox.showinfo(
            "Stamp complete",
            f"Stamped {stamped} file(s).\nAlready stamped: {already}\n"
            f"Errors: {errors}",
        )

    def open_retention_dialog(self) -> None:
        from scanmenow.retention import (
            default_policy, evaluate_retention, load_policy,
        )

        if not self._active_findings:
            messagebox.showinfo(
                "Retention",
                "Run a scan first so there are flagged files to evaluate.",
            )
            return

        file_types: dict[Path, set[str]] = {}
        for finding in self._active_findings:
            file_types.setdefault(Path(finding.source_file), set()).add(
                finding.entity_type
            )

        if self._retention_policy is None:
            self._retention_policy = default_policy()

        retention_dir_var = tk.StringVar()
        manage_now_var = tk.BooleanVar(value=True)

        def run_eval(apply: bool):
            raw = retention_dir_var.get().strip()
            retention_dir = Path(raw) if raw else None
            with maybe_impersonate(self._run_as_credentials):
                return evaluate_retention(
                    file_types, policy=self._retention_policy, apply=apply,
                    retention_dir=retention_dir,
                    manage_now=manage_now_var.get(),
                )

        try:
            report = run_eval(apply=False)
        except Exception as exc:
            messagebox.showerror("Retention", str(exc))
            return

        dialog = tk.Toplevel(self.root)
        dialog.title("Retention Policy")
        dialog.transient(self.root)
        dialog.minsize(900, 520)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(4, weight=1)

        ttk.Label(
            dialog,
            text=(
                "Move flagged files into a retention folder now, while attaching "
                "their retention class and delete window in the audit trail. "
                "The age clock still controls DELETE to the Recycle Bin at the "
                "delete age. DRY-RUN — nothing changes until you apply. "
                "Legal holds are never touched."
            ),
            wraplength=860,
            justify="left",
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(12, 4))

        summary_var = tk.StringVar()

        def set_summary(rep) -> None:
            summary_var.set(
                f"Evaluated {rep.evaluated} | move/manage {rep.to_archive} | "
                f"delete {rep.expired} | retained {rep.retained} | "
                f"hold {rep.held} | errors {rep.errors}"
            )

        set_summary(report)
        ttk.Label(dialog, textvariable=summary_var).grid(
            row=1, column=0, sticky="w", padx=12, pady=(0, 6)
        )

        folder_row = ttk.Frame(dialog)
        folder_row.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 6))
        folder_row.columnconfigure(1, weight=1)
        ttk.Label(folder_row, text="Retention folder").grid(row=0, column=0, sticky="w")
        ttk.Entry(folder_row, textvariable=retention_dir_var).grid(
            row=0, column=1, sticky="ew", padx=(8, 8)
        )

        def choose_folder() -> None:
            selected = filedialog.askdirectory(title="Choose retention folder")
            if selected:
                retention_dir_var.set(selected)

        ttk.Button(folder_row, text="Browse...", command=choose_folder).grid(
            row=0, column=2
        )
        ttk.Checkbutton(
            dialog,
            text="Move/manage all evaluated flagged files now (ignore archive age)",
            variable=manage_now_var,
            command=lambda: refresh(),
        ).grid(row=3, column=0, sticky="w", padx=12, pady=(0, 6))

        table_frame = ttk.Frame(dialog)
        table_frame.grid(row=4, column=0, sticky="nsew", padx=12)
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        columns = ("action", "age", "archive", "delete", "class", "path")
        table = ttk.Treeview(table_frame, columns=columns, show="headings")
        for key, label, width in (
            ("action", "Action", 70),
            ("age", "Age (yrs)", 80),
            ("archive", "Archive>", 80),
            ("delete", "Delete>", 80),
            ("class", "Class", 90),
            ("path", "File", 460),
        ):
            table.heading(key, text=label)
            table.column(key, width=width, anchor="w")
        table.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=table.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        table.configure(yscrollcommand=scroll.set)

        def fill_table(rep) -> None:
            for item in table.get_children():
                table.delete(item)
            pending = [d for d in rep.decisions if d.status in ("archive", "expired")]
            for decision in sorted(pending, key=lambda d: -d.age_days):
                action = "MOVE" if decision.status == "archive" else "DELETE"
                table.insert(
                    "", tk.END,
                    values=(
                        action,
                        f"{decision.age_days / 365.25:.1f}",
                        f"{decision.archive_years}",
                        f"{decision.delete_years}",
                        decision.governing_class,
                        decision.path,
                    ),
                )

        fill_table(report)

        buttons = ttk.Frame(dialog)
        buttons.grid(row=5, column=0, sticky="e", padx=12, pady=12)

        def refresh() -> None:
            nonlocal report
            try:
                report = run_eval(apply=False)
            except Exception as exc:
                messagebox.showerror("Retention", str(exc), parent=dialog)
                return
            set_summary(report)
            fill_table(report)

        def load_policy_file() -> None:
            selected = filedialog.askopenfilename(
                title="Load retention policy (JSON)",
                filetypes=(("JSON", "*.json"), ("All files", "*.*")),
            )
            if not selected:
                return
            try:
                self._retention_policy = load_policy(Path(selected))
            except Exception as exc:
                messagebox.showerror("Retention", str(exc), parent=dialog)
                return
            refresh()

        def apply_retention() -> None:
            if report.to_archive == 0 and report.expired == 0:
                messagebox.showinfo("Retention", "Nothing to act on.", parent=dialog)
                return
            if report.to_archive and not retention_dir_var.get().strip():
                messagebox.showwarning(
                    "Retention",
                    f"{report.to_archive} file(s) are ready to MOVE/manage but no "
                    "retention folder is set. Set one, or only the DELETE tier will run.",
                    parent=dialog,
                )
            if not messagebox.askyesno(
                "Confirm",
                f"Move/manage {report.to_archive} file(s) in the retention folder and "
                f"send {report.expired} expired file(s) to the Recycle Bin?\n\n"
                "Deletes go to the Recycle Bin (recoverable). Files on shares with "
                "no Recycle Bin are skipped, not deleted.",
                parent=dialog,
            ):
                return
            try:
                applied = run_eval(apply=True)
            except Exception as exc:
                messagebox.showerror("Retention", str(exc), parent=dialog)
                return
            moved_paths = {
                decision.path: decision.dest
                for decision in applied.decisions
                if decision.action == "archived" and decision.dest
            }
            if moved_paths:
                self._rewrite_active_finding_paths(moved_paths)
            messagebox.showinfo(
                "Retention",
                f"Moved/managed {applied.archived}, recycled {applied.deleted}, "
                f"errors {applied.errors}.\nAudit log: {applied.audit_path}",
                parent=dialog,
            )
            dialog.destroy()

        ttk.Button(buttons, text="Load Policy...", command=load_policy_file).grid(
            row=0, column=0
        )
        ttk.Button(buttons, text="Refresh", command=refresh).grid(
            row=0, column=1, padx=(8, 0)
        )
        ttk.Button(buttons, text="Apply (manage + recycle)", command=apply_retention).grid(
            row=0, column=2, padx=(8, 0)
        )
        ttk.Button(buttons, text="Close", command=dialog.destroy).grid(
            row=0, column=3, padx=(8, 0)
        )

    def _rewrite_active_finding_paths(self, moved_paths: dict[str, str]) -> None:
        """Point current findings/table rows at files moved by retention."""
        if not moved_paths:
            return
        for finding in self._active_findings:
            replacement = moved_paths.get(finding.source_file)
            if replacement:
                finding.source_file = replacement
        for item, finding in self._finding_by_item.items():
            if item in self.findings_table.get_children(""):
                self.findings_table.set(item, "source_file", finding.source_file)

    def open_run_as_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Run As Different Account")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.resizable(False, False)

        domain_var = tk.StringVar()
        user_var = tk.StringVar()
        pw_var = tk.StringVar()
        if self._run_as_credentials:
            domain_var.set(self._run_as_credentials.domain)
            user_var.set(self._run_as_credentials.username)

        ttk.Label(
            dialog,
            text=(
                "These credentials are used to read and redact the scan targets\n"
                "(for example network shares). They are kept in memory only for\n"
                "this session and are never saved or logged."
            ),
            justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(12, 8))

        ttk.Label(dialog, text="Domain").grid(row=1, column=0, sticky="e", padx=(12, 6), pady=4)
        ttk.Entry(dialog, textvariable=domain_var, width=32).grid(
            row=1, column=1, sticky="w", padx=(0, 12), pady=4
        )
        ttk.Label(dialog, text="Username").grid(row=2, column=0, sticky="e", padx=(12, 6), pady=4)
        ttk.Entry(dialog, textvariable=user_var, width=32).grid(
            row=2, column=1, sticky="w", padx=(0, 12), pady=4
        )
        ttk.Label(dialog, text="Password").grid(row=3, column=0, sticky="e", padx=(12, 6), pady=4)
        pw_entry = ttk.Entry(dialog, textvariable=pw_var, width=32, show="*")
        pw_entry.grid(row=3, column=1, sticky="w", padx=(0, 12), pady=4)

        buttons = ttk.Frame(dialog)
        buttons.grid(row=4, column=0, columnspan=2, sticky="e", padx=12, pady=12)

        def apply() -> None:
            username = user_var.get().strip()
            if not username:
                messagebox.showerror("Run As", "Username is required.", parent=dialog)
                return
            creds = Credentials(
                domain=domain_var.get().strip(),
                username=username,
                password=pw_var.get(),
            )
            try:
                validate_credentials(creds)
            except ImpersonationError as exc:
                messagebox.showerror("Run As", str(exc), parent=dialog)
                return
            self._run_as_credentials = creds
            pw_var.set("")  # clear the password from the widget variable
            self.status_var.set(
                f"Run-as account set: {creds.display}. Scans and redactions use it."
            )
            dialog.destroy()

        ttk.Button(buttons, text="Validate & Use", command=apply).grid(row=0, column=0)
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).grid(
            row=0, column=1, padx=(8, 0)
        )
        pw_entry.focus_set()

    def clear_run_as(self) -> None:
        self._run_as_credentials = None
        self.status_var.set(
            "Run-as cleared. Scans and redactions use your current account."
        )

    def restart_as_admin(self) -> None:
        if is_admin():
            messagebox.showinfo(
                "ScanMeNow", "ScanMeNow is already running as Administrator."
            )
            return
        if not messagebox.askyesno(
            "Restart as Administrator",
            "Relaunch ScanMeNow with Administrator privileges?\n\n"
            "Windows will show a UAC prompt. This window will close and a new "
            "elevated one will open. Credentials are optional either way — "
            "elevation just raises this app's own rights.",
        ):
            return
        if relaunch_as_admin():
            self.root.destroy()  # elevated instance is starting
        else:
            messagebox.showinfo(
                "ScanMeNow",
                "Elevation was cancelled or is not available on this system.",
            )

    def open_selected_finding(self, event: object | None = None) -> None:
        selection = self.findings_table.selection()
        if not selection:
            messagebox.showinfo("ScanMeNow", "Select a finding first.")
            return

        finding = self._finding_by_item.get(selection[0])
        if not finding:
            messagebox.showinfo("ScanMeNow", "The selected finding is no longer available.")
            return

        self._open_finding_viewer(finding)

    def toggle_pause(self) -> None:
        if self._scan_finished:
            return

        if self._pause_event.is_set():
            self._pause_event.clear()
            self.pause_button.configure(text="Pause")
            self.status_var.set("Scan resumed.")
        else:
            self._pause_event.set()
            self.pause_button.configure(text="Resume")
            self.status_var.set("Scan paused. It will stop before the next file.")

    def start_scan(self) -> None:
        try:
            options = self._read_options()
        except (OSError, ValueError) as exc:
            messagebox.showerror("ScanMeNow", str(exc))
            return

        self._clear_results()
        self.scan_button.configure(state=tk.DISABLED)
        self.pause_button.configure(state=tk.NORMAL, text="Pause")
        self.export_button.configure(state=tk.DISABLED)
        self.redact_all_button.configure(state=tk.DISABLED)
        self.redact_selected_button.configure(state=tk.DISABLED)
        self.migrate_all_button.configure(state=tk.DISABLED)
        self.migrate_selected_button.configure(state=tk.DISABLED)
        self._pause_event.clear()
        self._scan_started_at = time.monotonic()
        self._scan_finished = False
        self.elapsed_var.set("Elapsed: 00:00")
        self.status_var.set(f"Preparing scanner for {len(options.paths)} target(s) ...")

        self._scan_thread = threading.Thread(
            target=self._run_scan_worker,
            args=(options,),
            daemon=True,
        )
        self._scan_thread.start()

    def export_results(self) -> None:
        if not self._active_summaries:
            messagebox.showinfo("ScanMeNow", "Run a scan before exporting.")
            return

        default_name = f"scanmenow-{self._active_summaries[0].job_id}.csv"
        selected = filedialog.asksaveasfilename(
            title="Export findings",
            defaultextension=".csv",
            initialfile=default_name,
            filetypes=(("CSV files", "*.csv"), ("All files", "*.*")),
        )
        if not selected:
            return

        count = self._export_active_findings(Path(selected))
        self.status_var.set(f"Exported {count} findings to {selected}")

    def redact_all_found(self) -> None:
        files = sorted({Path(f.source_file) for f in self._active_findings})
        self._begin_redaction(files, "all found files")

    def redact_selected_files(self) -> None:
        selection = self.findings_table.selection()
        files = sorted({
            Path(self._finding_by_item[item].source_file)
            for item in selection
            if item in self._finding_by_item
        })
        if not files:
            messagebox.showinfo("ScanMeNow", "Select one or more findings first.")
            return
        self._begin_redaction(files, f"{len(files)} selected file(s)")

    def _begin_redaction(self, files: list[Path], label: str) -> None:
        if not files:
            messagebox.showinfo("ScanMeNow", "No files with findings to redact.")
            return

        # Yes = redact in place (originals backed up); No = redacted copies; Cancel.
        choice = messagebox.askyesnocancel(
            "Redaction mode",
            "Choose how to redact:\n\n"
            "YES = Redact in place. The redacted version replaces each file where "
            "it is now, and the ORIGINAL is moved to a backup folder you pick.\n\n"
            "NO = Write redacted COPIES to a folder you pick; originals stay where "
            "they are, untouched.\n\n"
            "CANCEL = do nothing.",
        )
        if choice is None:
            return
        mode = "in_place" if choice else "copy"

        title = (
            "Choose BACKUP folder for the original files"
            if mode == "in_place"
            else "Choose output folder for redacted copies"
        )
        out_dir = filedialog.askdirectory(title=title)
        if not out_dir:
            return
        out_root = Path(out_dir)

        if mode == "in_place":
            detail = (
                f"Redact {len(files)} file ({label}) IN PLACE.\n\n"
                f"Originals will be MOVED to:\n{out_root}\n\n"
                "The redacted version replaces each file where it is now. Every "
                "detected value becomes a black block. PDF/Word-97/image files "
                "cannot be redacted and are left untouched.\n\nContinue?"
            )
        else:
            detail = (
                f"Redact {len(files)} file ({label}) into:\n{out_root}\n\n"
                "Originals are NOT modified. Every detected value becomes a black "
                "block. PDF/Word-97/image files cannot be redacted and are "
                "skipped.\n\nContinue?"
            )
        if not messagebox.askyesno("Redact", detail):
            return

        self._set_redaction_running(True)
        self.status_var.set(f"Redacting {len(files)} file(s) ...")
        threading.Thread(
            target=self._run_redact_worker,
            args=(files, out_root, mode),
            daemon=True,
        ).start()

    def _run_redact_worker(self, files: list[Path], out_root: Path, mode: str) -> None:
        try:
            analyzer = build_lightweight_analyzer()
            if len(files) == 1:
                src_root = files[0].parent
            else:
                try:
                    src_root = Path(os.path.commonpath([str(f) for f in files]))
                except ValueError:
                    src_root = files[0].parent
            with maybe_impersonate(self._run_as_credentials):
                summary = sweep_redact(
                    src_root=src_root,
                    out_root=out_root,
                    analyzer=analyzer,
                    files=files,
                    mode=mode,
                    progress_callback=self._queue_current_file,
                )
            self._result_queue.put(("redact_success", summary))
        except Exception as exc:
            self._result_queue.put(("redact_error", exc))

    def _set_redaction_running(self, running: bool) -> None:
        self.scan_button.configure(state=tk.DISABLED if running else tk.NORMAL)
        has_findings = bool(self._active_findings)
        for button in (self.redact_all_button, self.migrate_all_button):
            button.configure(
                state=tk.DISABLED if running or not has_findings else tk.NORMAL
            )
        self.redact_selected_button.configure(state=tk.DISABLED)
        self.migrate_selected_button.configure(state=tk.DISABLED)

    def _show_redact_result(self, summary: RedactionSummary) -> None:
        self._set_redaction_running(False)
        if summary.mode == "in_place":
            where = (
                f"Redacted versions replaced the originals in place.\n"
                f"Originals moved to backup: {summary.out_root}\n"
                f"Left unchanged (no findings): {summary.files_clean_copied}"
            )
            unredactable_note = "and were left untouched in place"
        else:
            redacted_paths = {
                result.source: result.dest
                for result in summary.results
                if result.dest and result.status in ("redacted", "copied_clean")
            }
            if redacted_paths:
                self._rewrite_active_finding_paths(redacted_paths)
            where = (
                f"Clean files copied: {summary.files_clean_copied}\n"
                f"Output folder: {summary.out_root}"
            )
            unredactable_note = "and were NOT copied"
        message = (
            f"Redacted {summary.files_redacted} file(s); "
            f"{summary.total_redactions} value(s) masked.\n{where}"
        )
        if summary.files_unredactable:
            message += (
                f"\n\n{summary.files_unredactable} file(s) could not be redacted "
                f"(pdf/doc/image) {unredactable_note}. Handle them manually."
            )
        self.status_var.set(f"Redaction complete -> {summary.out_root}")
        self.current_file_var.set("Redaction complete.")
        messagebox.showinfo("Redaction complete", message)

    def _show_redact_error(self, exc: Exception) -> None:
        self._set_redaction_running(False)
        self.status_var.set("Redaction failed.")
        messagebox.showerror("Redaction failed", str(exc))

    def migrate_all_found(self) -> None:
        files = sorted({Path(f.source_file) for f in self._active_findings})
        self._begin_migration(files, "all found files")

    def migrate_selected_files(self) -> None:
        selection = self.findings_table.selection()
        files = sorted({
            Path(self._finding_by_item[item].source_file)
            for item in selection
            if item in self._finding_by_item
        })
        if not files:
            messagebox.showinfo("ScanMeNow", "Select one or more findings first.")
            return
        self._begin_migration(files, f"{len(files)} selected file(s)")

    def _begin_migration(self, files: list[Path], label: str) -> None:
        if not files:
            messagebox.showinfo("ScanMeNow", "No files with findings to migrate.")
            return

        # Yes = move (relocate), No = copy, Cancel = abort.
        choice = messagebox.askyesnocancel(
            "Migration mode",
            "Choose how to migrate:\n\n"
            "YES = MOVE (relocate). Each source file is deleted only after its "
            "copy is verified by hash.\n\n"
            "NO = COPY. Sources are kept; verified duplicates are written to the "
            "destination.\n\n"
            "CANCEL = do nothing.\n\n"
            "Content is NOT changed (no redaction).",
        )
        if choice is None:
            return
        move = bool(choice)

        dest = filedialog.askdirectory(title="Choose destination folder")
        if not dest:
            return
        dst_root = Path(dest)

        verb = "MOVE" if move else "COPY"
        if not messagebox.askyesno(
            "Migrate",
            f"{verb} {len(files)} file ({label}) to:\n{dst_root}\n\n"
            "Files are verified by SHA-256 and a lineage manifest is written to "
            "the destination. Content is unchanged.\n\nContinue?",
        ):
            return

        self._set_migration_running(True)
        self.status_var.set(f"Migrating {len(files)} file(s) ...")
        threading.Thread(
            target=self._run_migrate_worker,
            args=(files, dst_root, move),
            daemon=True,
        ).start()

    def _run_migrate_worker(
        self, files: list[Path], dst_root: Path, move: bool
    ) -> None:
        try:
            if len(files) == 1:
                src_root = files[0].parent
            else:
                try:
                    src_root = Path(os.path.commonpath([str(f) for f in files]))
                except ValueError:
                    src_root = files[0].parent
            with maybe_impersonate(self._run_as_credentials):
                summary = migrate_files(
                    src_root=src_root,
                    dst_root=dst_root,
                    files=files,
                    move=move,
                    progress_callback=self._queue_current_file,
                )
            self._result_queue.put(("migrate_success", summary))
        except Exception as exc:
            self._result_queue.put(("migrate_error", exc))

    def _set_migration_running(self, running: bool) -> None:
        self.scan_button.configure(state=tk.DISABLED if running else tk.NORMAL)
        has_findings = bool(self._active_findings)
        for button in (self.migrate_all_button, self.redact_all_button):
            button.configure(
                state=tk.DISABLED if running or not has_findings else tk.NORMAL
            )
        self.migrate_selected_button.configure(state=tk.DISABLED)
        self.redact_selected_button.configure(state=tk.DISABLED)

    def _show_migrate_result(self, summary: MigrationSummary) -> None:
        self._set_migration_running(False)
        mb = summary.total_bytes
        message = (
            f"{summary.mode.upper()}: migrated {summary.files_migrated} file(s), "
            f"{mb:,} bytes.\n"
            f"Failed: {summary.files_failed}\n"
            f"Destination: {summary.dest_root}"
        )
        if summary.manifest_path:
            message += f"\nLineage manifest: {summary.manifest_path}"
        if summary.failures:
            message += "\n\nFailures:\n" + "\n".join(
                f"  {f.source}: {f.error}" for f in summary.failures[:8]
            )
        self.status_var.set(f"Migration complete -> {summary.dest_root}")
        self.current_file_var.set("Migration complete.")
        messagebox.showinfo("Migration complete", message)

    def _show_migrate_error(self, exc: Exception) -> None:
        self._set_migration_running(False)
        self.status_var.set("Migration failed.")
        messagebox.showerror("Migration failed", str(exc))

    def _read_options(self) -> ScanOptions:
        if not self._scan_targets:
            raise ValueError("Choose one or more files, folders, or drives to scan.")
        missing = [path for path in self._scan_targets if not path.exists()]
        if missing:
            raise FileNotFoundError(f"Scan target does not exist: {missing[0]}")

        return ScanOptions(
            paths=list(self._scan_targets),
            max_depth=parse_depth(self.depth_var.get()),
            follow_symlinks=self.follow_symlinks_var.get(),
            include_hidden=self.include_hidden_var.get(),
            skip_patterns=parse_skip_patterns(self.skip_var.get()),
        )

    def _run_scan_worker(self, options: ScanOptions) -> None:
        try:
            self._result_queue.put((
                "scan_status",
                "Preparing lightweight detection engine...",
            ))
            analyzer = build_lightweight_analyzer()
            self._result_queue.put((
                "scan_status",
                "Detection engine ready. Name/entity NLP is disabled in this fast desktop mode.",
            ))
            summaries: list[ScanSummary] = []
            findings: list[Finding] = []
            with maybe_impersonate(self._run_as_credentials):
                for index, path in enumerate(options.paths, start=1):
                    self._queue_scan_status(
                        f"Starting target {index} of {len(options.paths)}: {path}"
                    )
                    summary = run_scan(
                        path=path,
                        max_depth=options.max_depth,
                        extra_skip_patterns=options.skip_patterns,
                        follow_symlinks=options.follow_symlinks,
                        include_hidden=options.include_hidden,
                        analyzer=analyzer,
                        progress_callback=self._queue_current_file,
                        status_callback=self._queue_scan_status,
                    )
                    summaries.append(summary)
                    findings.extend(get_findings_for_job(summary.job_id))
            self._result_queue.put(("success", (summaries, findings)))
        except Exception as exc:
            self._result_queue.put(("error", exc))

    def _poll_results(self) -> None:
        try:
            while True:
                event, payload = self._result_queue.get_nowait()
                if event == "success":
                    summaries, findings = payload
                    self._show_results(summaries, findings)
                elif event == "error":
                    self._show_error(payload)
                elif event == "current_file":
                    self._show_current_file(payload)
                elif event == "scan_status":
                    self._show_scan_status(payload)
                elif event == "redact_success":
                    self._show_redact_result(payload)
                elif event == "redact_error":
                    self._show_redact_error(payload)
                elif event == "migrate_success":
                    self._show_migrate_result(payload)
                elif event == "migrate_error":
                    self._show_migrate_error(payload)
                elif event == "stamp_done":
                    self._show_stamp_result(payload)
                elif event == "stamp_error":
                    self._show_redact_error(payload)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_results)

    def _show_results(self, summaries: list[ScanSummary], findings: list[Finding]) -> None:
        self._active_summaries = summaries
        self._active_findings = findings
        self._scan_finished = True
        self._pause_event.clear()
        self.scan_button.configure(state=tk.NORMAL)
        self.pause_button.configure(state=tk.DISABLED, text="Pause")
        self.export_button.configure(
            state=tk.NORMAL if findings else tk.DISABLED
        )
        self.open_button.configure(state=tk.DISABLED)
        self.redact_all_button.configure(
            state=tk.NORMAL if findings else tk.DISABLED
        )
        self.redact_selected_button.configure(state=tk.DISABLED)
        self.migrate_all_button.configure(
            state=tk.NORMAL if findings else tk.DISABLED
        )
        self.migrate_selected_button.configure(state=tk.DISABLED)
        self.summary_var.set(format_summaries(summaries))
        job_ids = ", ".join(summary.job_id for summary in summaries)
        self.status_var.set(f"Scan complete. Job ID(s): {job_ids}")

        for finding in findings:
            item_id = self.findings_table.insert(
                "",
                tk.END,
                values=(
                    finding.entity_type,
                    f"{finding.score:.2f}",
                    finding.source_file,
                    finding.source_line or "",
                    f"{finding.start}-{finding.end}",
                ),
            )
            self._finding_by_item[item_id] = finding

        error_count = sum(len(summary.errors) for summary in summaries)
        if error_count:
            self.status_var.set(
                f"Scan complete with {error_count} warning(s). Job ID(s): {job_ids}"
            )
        self.current_file_var.set("Scan complete.")

    def _show_error(self, exc: Exception) -> None:
        self._scan_finished = True
        self._pause_event.clear()
        self.scan_button.configure(state=tk.NORMAL)
        self.pause_button.configure(state=tk.DISABLED, text="Pause")
        self.export_button.configure(state=tk.DISABLED)
        self.open_button.configure(state=tk.DISABLED)
        self.status_var.set("Scan failed.")
        messagebox.showerror("Scan failed", str(exc))

    def _export_active_findings(self, output_path: Path) -> int:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
            writer.writeheader()
            for finding in self._active_findings:
                writer.writerow({
                    "job_id": finding.job_id,
                    "entity_type": finding.entity_type,
                    "start": finding.start,
                    "end": finding.end,
                    "score": finding.score,
                    "text_snippet": finding.text_snippet,
                    "source_line": finding.source_line,
                })
        return len(self._active_findings)

    def _clear_results(self) -> None:
        self._active_summaries = []
        self._active_findings = []
        self._finding_by_item = {}
        self.summary_var.set("Scan in progress.")
        self.current_file_var.set("Preparing scanner...")
        self.activity_list.delete(0, tk.END)
        for item in self.findings_table.get_children():
            self.findings_table.delete(item)
        self.open_button.configure(state=tk.DISABLED)
        self.redact_all_button.configure(state=tk.DISABLED)
        self.redact_selected_button.configure(state=tk.DISABLED)
        self.migrate_all_button.configure(state=tk.DISABLED)
        self.migrate_selected_button.configure(state=tk.DISABLED)

    def _on_finding_selected(self, event: object | None = None) -> None:
        has_selection = bool(self.findings_table.selection())
        self.open_button.configure(state=tk.NORMAL if has_selection else tk.DISABLED)
        # Only offer per-selection actions once a scan has finished.
        selected_state = tk.NORMAL if (has_selection and self._scan_finished) else tk.DISABLED
        self.redact_selected_button.configure(state=selected_state)
        self.migrate_selected_button.configure(state=selected_state)

    def _sort_table(self, column: str, numeric: bool) -> None:
        descending = not self._sort_descending.get(column, True)
        self._sort_descending[column] = descending

        def value_for(item: str) -> object:
            value = self.findings_table.set(item, column)
            if numeric:
                try:
                    return float(value) if value != "" else -1.0
                except ValueError:
                    return -1.0
            return value.lower()

        items = list(self.findings_table.get_children(""))
        items.sort(key=value_for, reverse=descending)
        for index, item in enumerate(items):
            self.findings_table.move(item, "", index)

    def _open_finding_viewer(self, finding: Finding) -> None:
        source_path = Path(finding.source_file)
        try:
            text = read_file_text(source_path)
        except Exception as exc:
            messagebox.showerror("Open finding", f"Could not read source file:\n{exc}")
            return

        if not text:
            messagebox.showinfo(
                "Open finding",
                "No readable text was extracted for this file.",
            )
            return

        viewer = tk.Toplevel(self.root)
        viewer.title(f"{finding.entity_type} - {source_path.name}")
        viewer.minsize(900, 620)
        viewer.columnconfigure(0, weight=1)
        viewer.rowconfigure(1, weight=1)

        header = ttk.Frame(viewer, padding=12)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        details = (
            f"{finding.entity_type} | score {finding.score:.2f} | "
            f"line {finding.source_line or 'n/a'} | span {finding.start}-{finding.end}"
        )
        ttk.Label(header, text=details).grid(row=0, column=0, sticky="w")
        ttk.Button(
            header,
            text="Open Source File",
            command=lambda: self._open_source_file(source_path),
        ).grid(row=0, column=1, sticky="e")
        ttk.Label(header, text=str(source_path)).grid(
            row=1,
            column=0,
            columnspan=2,
            sticky="w",
            pady=(6, 0),
        )

        body = ttk.Frame(viewer, padding=(12, 0, 12, 12))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        text_view = tk.Text(body, wrap="word", undo=False)
        text_view.grid(row=0, column=0, sticky="nsew")
        yscroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=text_view.yview)
        yscroll.grid(row=0, column=1, sticky="ns")
        text_view.configure(yscrollcommand=yscroll.set)
        text_view.insert("1.0", text)

        start_index = text_index_from_offset(finding.start)
        end_index = text_index_from_offset(finding.end)
        text_view.tag_configure("finding", background="#fff2a8", foreground="#111111")
        text_view.tag_add("finding", start_index, end_index)
        text_view.see(start_index)
        text_view.configure(state=tk.DISABLED)

    def _open_source_file(self, source_path: Path) -> None:
        try:
            os.startfile(source_path)  # type: ignore[attr-defined]
        except Exception as exc:
            messagebox.showerror("Open source file", f"Could not open file:\n{exc}")

    def _queue_current_file(self, file_path: Path) -> None:
        self._result_queue.put(("current_file", str(file_path)))
        while self._pause_event.is_set():
            time.sleep(0.2)

    def _queue_scan_status(self, message: str) -> None:
        self._result_queue.put(("scan_status", message))

    def _show_current_file(self, file_path: str) -> None:
        self.current_file_var.set(f"Scanning: {file_path}")
        self._append_activity(f"Scanning: {file_path}")
        self.status_var.set(f"Scanning {file_path}")

    def _show_scan_status(self, message: str) -> None:
        self.current_file_var.set(message)
        self._append_activity(message)
        self.status_var.set(message)

    def _append_activity(self, message: str) -> None:
        self.activity_list.insert(tk.END, message)
        if self.activity_list.size() > self._activity_limit:
            self.activity_list.delete(0, self.activity_list.size() - self._activity_limit)
        self.activity_list.see(tk.END)

    def _tick_timer(self) -> None:
        if self._scan_started_at is not None and not self._scan_finished:
            elapsed_seconds = int(time.monotonic() - self._scan_started_at)
            minutes, seconds = divmod(elapsed_seconds, 60)
            hours, minutes = divmod(minutes, 60)
            if hours:
                value = f"Elapsed: {hours:02d}:{minutes:02d}:{seconds:02d}"
            else:
                value = f"Elapsed: {minutes:02d}:{seconds:02d}"
            self.elapsed_var.set(value)
        self.root.after(1000, self._tick_timer)

    def _sync_activity_visibility(self) -> None:
        panes = self.content.panes()
        pane_names = {str(pane) for pane in panes}
        activity_name = str(self.activity_frame)
        if self.show_activity_var.get():
            if activity_name not in pane_names:
                self.content.add(self.activity_frame, weight=1)
        elif activity_name in pane_names:
            self.content.forget(self.activity_frame)


def main() -> None:
    """Launch the ScanMeNow desktop app."""
    root = tk.Tk()
    ScanMeNowDesktop(root)
    root.mainloop()


if __name__ == "__main__":
    main()
