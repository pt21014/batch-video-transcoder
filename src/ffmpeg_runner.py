"""Run ffmpeg/ffprobe subprocesses: probe duration and transcode with progress.

All subprocess launches suppress the console window on Windows (``CREATE_NO_WINDOW``)
so the packaged GUI app never flashes a terminal.
"""

from __future__ import annotations

import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .ffmpeg_locator import ffmpeg_path, ffprobe_path
from .presets import Preset

# Flag to hide the console window for child processes on Windows.
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0


@dataclass
class TranscodeResult:
    """Outcome of a single transcode."""

    ok: bool
    output: Path
    error: str | None = None


def probe_duration(input_path: str | Path) -> float | None:
    """Return the media duration in seconds, or ``None`` if it cannot be determined."""
    cmd = [
        ffprobe_path(),
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(input_path),
    ]
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, creationflags=_NO_WINDOW,
        )
    except OSError:
        return None
    value = out.stdout.strip()
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if seconds > 0 else None


def transcode(
    input_path: str | Path,
    output_path: str | Path,
    preset: Preset,
    on_progress: Callable[[float], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> TranscodeResult:
    """Transcode ``input_path`` to ``output_path`` using ``preset``.

    Args:
        on_progress: Called with a 0.0–1.0 fraction as encoding advances. Progress is
            only reported when the input duration is known; otherwise it is omitted.
        cancel_event: If set mid-run, the ffmpeg process is terminated and the result
            is marked failed with an ``error`` of ``"cancelled"``.

    Returns a :class:`TranscodeResult`. Never raises for encoding failures — the
    stderr tail is captured in ``result.error`` instead. May raise
    :class:`~src.ffmpeg_locator.FFmpegNotFound` if ffmpeg is missing.
    """
    output_path = Path(output_path)
    duration = probe_duration(input_path)

    cmd = [
        ffmpeg_path(),
        "-hide_banner",
        "-nostdin",
        "-i", str(input_path),
        *preset.ffmpeg_args(),
        "-progress", "pipe:1",
        "-nostats",
        str(output_path),
    ]

    output_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=_NO_WINDOW,
        )
    except OSError as exc:
        return TranscodeResult(ok=False, output=output_path, error=str(exc))

    # Capture stderr on a background thread so a full pipe never deadlocks the encode.
    stderr_lines: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            stderr_lines.append(line)
            if len(stderr_lines) > 200:  # keep only a bounded tail
                del stderr_lines[0]

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    cancelled = False
    assert proc.stdout is not None
    for line in proc.stdout:
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            proc.terminate()
            break
        if on_progress is not None and duration:
            line = line.strip()
            if line.startswith("out_time_us="):
                raw = line.split("=", 1)[1]
                try:
                    out_us = int(raw)
                except ValueError:
                    continue
                fraction = min(out_us / 1_000_000 / duration, 1.0)
                on_progress(max(fraction, 0.0))

    proc.wait()
    stderr_thread.join(timeout=1.0)

    if cancelled:
        _cleanup_partial(output_path)
        return TranscodeResult(ok=False, output=output_path, error="cancelled")

    if proc.returncode != 0:
        _cleanup_partial(output_path)
        tail = "".join(stderr_lines[-15:]).strip()
        return TranscodeResult(
            ok=False,
            output=output_path,
            error=tail or f"ffmpeg exited with code {proc.returncode}",
        )

    if on_progress is not None:
        on_progress(1.0)
    return TranscodeResult(ok=True, output=output_path)


def _cleanup_partial(output_path: Path) -> None:
    """Remove a partially written output so failures never leave a corrupt file."""
    try:
        if output_path.exists():
            output_path.unlink()
    except OSError:
        pass
