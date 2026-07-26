"""Locate the ffmpeg / ffprobe binaries.

Resolution order:
  1. A bundled ``vendor/ffmpeg`` directory shipped alongside the app. When frozen by
     PyInstaller the bundle lives under ``sys._MEIPASS``; when running from source it
     lives next to the project root.
  2. The system ``PATH`` (via :func:`shutil.which`).

Raises :class:`FFmpegNotFound` with a user-facing message if neither is available.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


class FFmpegNotFound(Exception):
    """Raised when a required ffmpeg/ffprobe binary cannot be located."""


def _exe_name(tool: str) -> str:
    return f"{tool}.exe" if sys.platform.startswith("win") else tool


def _bundle_dirs() -> list[Path]:
    """Candidate directories that may contain a bundled ffmpeg/ffprobe."""
    dirs: list[Path] = []
    # PyInstaller extraction dir (one-file) or executable dir (one-folder).
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass) / "vendor" / "ffmpeg")
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent / "vendor" / "ffmpeg")
    # Running from source: project root is the parent of this file's package.
    dirs.append(Path(__file__).resolve().parent.parent / "vendor" / "ffmpeg")
    return dirs


def _locate(tool: str) -> str:
    name = _exe_name(tool)
    for d in _bundle_dirs():
        candidate = d / name
        if candidate.is_file():
            return str(candidate)
    on_path = shutil.which(tool)
    if on_path:
        return on_path
    raise FFmpegNotFound(
        f"Could not find '{name}'. Place ffmpeg.exe and ffprobe.exe in a "
        f"'vendor/ffmpeg' folder next to the app, or install ffmpeg and add it to PATH."
    )


def ffmpeg_path() -> str:
    """Absolute path to the ffmpeg binary. Raises :class:`FFmpegNotFound` if missing."""
    return _locate("ffmpeg")


def ffprobe_path() -> str:
    """Absolute path to the ffprobe binary. Raises :class:`FFmpegNotFound` if missing."""
    return _locate("ffprobe")
