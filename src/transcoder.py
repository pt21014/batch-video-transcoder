"""Batch orchestration: expand (files x presets) into tasks and run them on a worker
thread, reporting progress back to the caller via callbacks.

The GUI passes callbacks that marshal onto the Tk main thread. Per-file failures never
abort the batch — each task's outcome is recorded and reported in a final summary.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .ffmpeg_runner import transcode
from .presets import Preset

# Video extensions recognized when adding a folder recursively.
VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi", ".flv", ".wmv", ".m4v",
    ".mpg", ".mpeg", ".ts", ".webm", ".3gp", ".m2ts",
}


@dataclass
class TaskItem:
    """One (input file, preset) unit of work."""

    input_path: Path
    preset: Preset
    output_path: Path
    status: str = "pending"  # pending | running | done | failed | cancelled
    error: str | None = None


@dataclass
class BatchSummary:
    """Aggregate result reported when a batch finishes."""

    succeeded: int = 0
    failed: int = 0
    cancelled: bool = False
    failures: list[tuple[Path, str]] = field(default_factory=list)


def output_name(input_path: Path, preset: Preset) -> str:
    """Output filename for a given input + preset, e.g. ``clip_1080P.mp4``."""
    return f"{input_path.stem}_{preset.suffix}.mp4"


@dataclass
class Callbacks:
    """Hooks invoked during a batch run. All are optional."""

    on_task_start: Callable[[int, TaskItem], None] | None = None
    on_task_progress: Callable[[int, float], None] | None = None
    on_task_done: Callable[[int, TaskItem], None] | None = None
    on_overall_progress: Callable[[float], None] | None = None
    on_log: Callable[[str], None] | None = None
    on_finished: Callable[[BatchSummary], None] | None = None


class BatchJob:
    """Runs a batch of transcodes on a background thread."""

    def __init__(
        self,
        inputs: list[Path],
        presets: list[Preset],
        output_dir: Path,
        callbacks: Callbacks | None = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.callbacks = callbacks or Callbacks()
        self.tasks: list[TaskItem] = [
            TaskItem(
                input_path=inp,
                preset=preset,
                output_path=self.output_dir / output_name(inp, preset),
            )
            for inp in inputs
            for preset in presets
        ]
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Launch the batch on a daemon worker thread."""
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        """Request cancellation; the current transcode is terminated promptly."""
        self._cancel.set()

    def _log(self, message: str) -> None:
        if self.callbacks.on_log:
            self.callbacks.on_log(message)

    def _run(self) -> None:
        summary = BatchSummary()
        total = len(self.tasks)

        for index, task in enumerate(self.tasks):
            if self._cancel.is_set():
                summary.cancelled = True
                break

            task.status = "running"
            if self.callbacks.on_task_start:
                self.callbacks.on_task_start(index, task)
            self._log(f"Transcoding {task.input_path.name} -> {task.output_path.name}")

            def progress(fraction: float, i: int = index) -> None:
                if self.callbacks.on_task_progress:
                    self.callbacks.on_task_progress(i, fraction)
                if self.callbacks.on_overall_progress:
                    self.callbacks.on_overall_progress((i + fraction) / total)

            try:
                result = transcode(
                    task.input_path,
                    task.output_path,
                    task.preset,
                    on_progress=progress,
                    cancel_event=self._cancel,
                )
            except Exception as exc:  # ffmpeg missing, unexpected OS error, etc.
                result = None
                task.status = "failed"
                task.error = str(exc)
                summary.failed += 1
                summary.failures.append((task.input_path, str(exc)))
                self._log(f"  ERROR: {exc}")

            if result is not None:
                if result.ok:
                    task.status = "done"
                    summary.succeeded += 1
                    self._log(f"  done: {task.output_path.name}")
                elif result.error == "cancelled":
                    task.status = "cancelled"
                    summary.cancelled = True
                    self._log("  cancelled")
                else:
                    task.status = "failed"
                    task.error = result.error
                    summary.failed += 1
                    summary.failures.append((task.input_path, result.error or "unknown"))
                    self._log(f"  FAILED: {result.error}")

            if self.callbacks.on_task_done:
                self.callbacks.on_task_done(index, task)
            if self.callbacks.on_overall_progress:
                self.callbacks.on_overall_progress((index + 1) / total)

            if summary.cancelled:
                break

        if self.callbacks.on_finished:
            self.callbacks.on_finished(summary)
