"""Tkinter main window for the batch video transcoding utility.

The GUI collects input files, lets the user pick which presets to produce and an output
folder, then runs a :class:`~src.transcoder.BatchJob` on a worker thread. All UI updates
triggered from that worker thread are marshalled back onto the Tk main loop via
``root.after`` so Tkinter is only ever touched from the main thread.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from ..ffmpeg_locator import FFmpegNotFound, ffmpeg_path
from ..presets import PRESETS, Preset
from ..transcoder import VIDEO_EXTENSIONS, BatchJob, BatchSummary, Callbacks, TaskItem

APP_TITLE = "Batch Video Transcoder for 腾讯云点播版"


class App(ttk.Frame):
    def __init__(self, root: tk.Tk) -> None:
        super().__init__(root, padding=10)
        self.root = root
        self.grid(row=0, column=0, sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)

        self._inputs: list[Path] = []
        self._preset_vars: dict[str, tk.BooleanVar] = {}
        self._job: BatchJob | None = None
        self._running = False

        self._build_widgets()

    # ---- layout -----------------------------------------------------------

    def _build_widgets(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.rowconfigure(5, weight=1)

        # Top button bar.
        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Button(bar, text="添加文件…", command=self._add_files).pack(side="left")
        ttk.Button(bar, text="添加文件夹…", command=self._add_folder).pack(side="left", padx=4)
        ttk.Button(bar, text="移除所选", command=self._remove_selected).pack(side="left")
        ttk.Button(bar, text="清空", command=self._clear).pack(side="left", padx=4)

        # File list with a per-item status column.
        list_frame = ttk.Frame(self)
        list_frame.grid(row=1, column=0, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            list_frame, columns=("file", "status"), show="headings", selectmode="extended"
        )
        self.tree.heading("file", text="文件")
        self.tree.heading("status", text="状态")
        self.tree.column("file", width=460, anchor="w")
        self.tree.column("status", width=160, anchor="w")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)

        # Presets + output folder.
        opts = ttk.LabelFrame(self, text="选项", padding=8)
        opts.grid(row=2, column=0, sticky="ew", pady=6)
        opts.columnconfigure(1, weight=1)

        ttk.Label(opts, text="转码格式：").grid(row=0, column=0, sticky="w")
        preset_box = ttk.Frame(opts)
        preset_box.grid(row=0, column=1, sticky="w")
        for preset in PRESETS:
            # Only the 1080P preset is ticked by default.
            var = tk.BooleanVar(value=(preset.short_side == 1080))
            self._preset_vars[preset.id] = var
            ttk.Checkbutton(
                preset_box,
                text=f"{preset.id}  ({preset.bitrate_k}k, {preset.short_side}p)",
                variable=var,
            ).pack(side="left", padx=(0, 12))

        ttk.Label(opts, text="输出文件夹：").grid(row=1, column=0, sticky="w", pady=(6, 0))
        out_row = ttk.Frame(opts)
        out_row.grid(row=1, column=1, sticky="ew", pady=(6, 0))
        out_row.columnconfigure(0, weight=1)
        self.output_var = tk.StringVar()
        ttk.Entry(out_row, textvariable=self.output_var).grid(row=0, column=0, sticky="ew")
        ttk.Button(out_row, text="浏览…", command=self._choose_output).grid(row=0, column=1, padx=(4, 0))

        # Action row + overall progress.
        action = ttk.Frame(self)
        action.grid(row=3, column=0, sticky="ew", pady=(0, 6))
        action.columnconfigure(2, weight=1)
        self.start_btn = ttk.Button(action, text="开始", command=self._start)
        self.start_btn.grid(row=0, column=0)
        self.cancel_btn = ttk.Button(action, text="取消", command=self._cancel, state="disabled")
        self.cancel_btn.grid(row=0, column=1, padx=4)
        self.overall = ttk.Progressbar(action, mode="determinate", maximum=1.0)
        self.overall.grid(row=0, column=2, sticky="ew", padx=(8, 0))

        ttk.Label(self, text="日志：").grid(row=4, column=0, sticky="w")
        log_frame = ttk.Frame(self)
        log_frame.grid(row=5, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log = tk.Text(log_frame, height=8, wrap="word", state="disabled")
        self.log.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=log_scroll.set)

    # ---- file list actions ------------------------------------------------

    def _add_files(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Select video files",
            filetypes=[("Video files", " ".join(f"*{e}" for e in sorted(VIDEO_EXTENSIONS))), ("All files", "*.*")],
        )
        self._add_paths(Path(p) for p in paths)

    def _add_folder(self) -> None:
        folder = filedialog.askdirectory(title="Select a folder of videos")
        if not folder:
            return
        found = [
            p for p in sorted(Path(folder).rglob("*"))
            if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
        ]
        if not found:
            messagebox.showinfo(APP_TITLE, "No video files found in that folder.")
        self._add_paths(found)

    def _add_paths(self, paths) -> None:
        existing = set(self._inputs)
        for p in paths:
            p = p.resolve()
            if p not in existing:
                self._inputs.append(p)
                existing.add(p)
                self.tree.insert("", "end", iid=str(p), values=(str(p), "pending"))
        # Default the output folder to the first input's directory.
        if self._inputs and not self.output_var.get():
            self.output_var.set(str(self._inputs[0].parent / "transcoded"))

    def _remove_selected(self) -> None:
        if self._running:
            return
        for iid in self.tree.selection():
            path = Path(iid)
            if path in self._inputs:
                self._inputs.remove(path)
            self.tree.delete(iid)

    def _clear(self) -> None:
        if self._running:
            return
        self._inputs.clear()
        for iid in self.tree.get_children():
            self.tree.delete(iid)

    def _choose_output(self) -> None:
        folder = filedialog.askdirectory(title="Select output folder")
        if folder:
            self.output_var.set(folder)

    # ---- run --------------------------------------------------------------

    def _selected_presets(self) -> list[Preset]:
        return [p for p in PRESETS if self._preset_vars[p.id].get()]

    def _start(self) -> None:
        if self._running:
            return
        if not self._inputs:
            messagebox.showwarning(APP_TITLE, "Add at least one video file first.")
            return
        presets = self._selected_presets()
        if not presets:
            messagebox.showwarning(APP_TITLE, "Select at least one preset.")
            return
        output_dir = self.output_var.get().strip()
        if not output_dir:
            messagebox.showwarning(APP_TITLE, "Choose an output folder.")
            return

        # Fail fast with a clear message if ffmpeg cannot be found.
        try:
            ffmpeg_path()
        except FFmpegNotFound as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return

        # Reset row statuses.
        for iid in self.tree.get_children():
            self.tree.set(iid, "status", "pending")

        self._set_running(True)
        self.overall["value"] = 0
        self._append_log(f"Starting: {len(self._inputs)} file(s) x {len(presets)} preset(s)")

        callbacks = Callbacks(
            on_task_start=self._on_task_start,
            on_task_progress=self._on_task_progress,
            on_task_done=self._on_task_done,
            on_overall_progress=self._on_overall_progress,
            on_log=self._on_log,
            on_finished=self._on_finished,
        )
        self._job = BatchJob(self._inputs, presets, Path(output_dir), callbacks)
        self._job.start()

    def _cancel(self) -> None:
        if self._job:
            self._append_log("Cancelling…")
            self._job.cancel()
            self.cancel_btn["state"] = "disabled"

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.start_btn["state"] = "disabled" if running else "normal"
        self.cancel_btn["state"] = "normal" if running else "disabled"

    # ---- worker-thread callbacks (marshalled onto the Tk main loop) -------

    def _row_status(self, task: TaskItem, status: str) -> None:
        iid = str(task.input_path)
        if self.tree.exists(iid):
            self.tree.set(iid, "status", status)

    def _on_task_start(self, index: int, task: TaskItem) -> None:
        self.root.after(0, lambda: self._row_status(task, f"{task.preset.suffix}: 0%"))

    def _on_task_progress(self, index: int, fraction: float) -> None:
        task = self._job.tasks[index] if self._job else None
        if task is None:
            return
        pct = int(fraction * 100)
        self.root.after(0, lambda: self._row_status(task, f"{task.preset.suffix}: {pct}%"))

    def _on_task_done(self, index: int, task: TaskItem) -> None:
        label = {"done": "done", "failed": "failed", "cancelled": "cancelled"}.get(task.status, task.status)
        self.root.after(0, lambda: self._row_status(task, f"{task.preset.suffix}: {label}"))

    def _on_overall_progress(self, fraction: float) -> None:
        self.root.after(0, lambda: self.overall.configure(value=fraction))

    def _on_log(self, message: str) -> None:
        self.root.after(0, lambda: self._append_log(message))

    def _on_finished(self, summary: BatchSummary) -> None:
        self.root.after(0, lambda: self._finish(summary))

    def _finish(self, summary: BatchSummary) -> None:
        self._set_running(False)
        self._job = None
        parts = [f"{summary.succeeded} succeeded", f"{summary.failed} failed"]
        if summary.cancelled:
            parts.append("cancelled")
        self._append_log("Finished: " + ", ".join(parts))
        if summary.failures:
            self._append_log("Failures:")
            for path, err in summary.failures:
                self._append_log(f"  {path.name}: {err}")
        msg = ", ".join(parts)
        if summary.failures:
            failing = "\n".join(f"• {p.name}" for p, _ in summary.failures)
            messagebox.showwarning(APP_TITLE, f"{msg}\n\nFailed files:\n{failing}")
        else:
            messagebox.showinfo(APP_TITLE, msg)

    def _append_log(self, message: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", message + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")


def main() -> None:
    root = tk.Tk()
    root.title(APP_TITLE)
    root.geometry("760x620")
    root.minsize(640, 520)
    App(root)
    root.mainloop()
