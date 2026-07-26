# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this tool is

A **batch video transcoding utility**: Python + Tkinter GUI driving a bundled `ffmpeg`.
Clients transcode videos in bulk **locally** before uploading, to avoid paying for
Tencent Cloud VOD (腾讯云点播) server-side transcoding. Output is designed to match
Tencent's VOD templates so the cloud pipeline accepts the files unchanged. The GUI
targets non-technical users; ffmpeg is driven under the hood, never exposed.

Runtime depends on the **Python standard library only** (tkinter, subprocess,
threading, pathlib). PyInstaller is a build-time-only dependency.

## Commands

```bash
# Run from source (needs ffmpeg.exe + ffprobe.exe in vendor/ffmpeg/, or on PATH)
python main.py

# Install build tooling
pip install -r requirements.txt

# Build the standalone Windows .exe (bundles vendor/ffmpeg/) -> dist/BatchVideoTranscoder.exe
pyinstaller build.spec
```

There is no test suite yet. `ffmpeg.exe`/`ffprobe.exe` are **not** committed — drop them
in `vendor/ffmpeg/` (see that folder's README) before running or building.

## Transcoding presets (the core spec)

Two output formats, both **H.264 / MP4 / AAC**, produced by default. Defined in
`src/presets.py`; the ids mirror Tencent VOD template names and must stay exact.

| Preset id | Bitrate | FPS | Scaling |
|-----------|---------|-----|---------|
| `STD-H264-MP4-1080P` | 2500 Kbps | 25 | short side = 1080, aspect preserved |
| `STD-H264-MP4-720P`  | 1800 Kbps | 25 | short side = 720, aspect preserved |

Scaling rule ("等比例缩放 x N"): keep aspect ratio, set the **short side** to the target,
force **even** output dimensions (H.264 requirement, via ffmpeg's `-2`), and **never
upscale** (short side capped at the source's). See `Preset.video_filter()` — it handles
landscape vs portrait with `if(gt(iw,ih),...)`.

## Architecture

Layered so the ffmpeg/threading logic is independent of the GUI:

- `main.py` — entry point; calls `src.gui.app.main()`.
- `src/presets.py` — `Preset` dataclass, the two presets, and the ffmpeg arg/scale-filter
  builder. **Change transcode parameters here.**
- `src/ffmpeg_locator.py` — resolves `ffmpeg`/`ffprobe`: bundled `vendor/ffmpeg` first
  (via `sys._MEIPASS` when frozen), then system PATH. Raises `FFmpegNotFound` otherwise.
- `src/ffmpeg_runner.py` — `probe_duration()` (ffprobe) and `transcode()`: runs ffmpeg
  with `-progress pipe:1`, parses `out_time_us` against the probed duration for a 0–1
  progress fraction, supports cancellation, captures the stderr tail on failure, and
  deletes partial output on failure/cancel. Subprocesses use `CREATE_NO_WINDOW`.
- `src/transcoder.py` — `BatchJob` expands (files × presets) into `TaskItem`s and runs
  them sequentially on a **worker thread**. Per-file failures never abort the batch;
  results roll up into a `BatchSummary`. Reports via the `Callbacks` struct.
- `src/gui/app.py` — Tkinter window (file list, preset checkboxes, output picker,
  progress, log, start/cancel).

### Threading rule (important)

The batch runs on a background thread. **Tkinter is only ever touched from the main
thread** — every worker-thread callback in `gui/app.py` marshals its UI update through
`self.root.after(0, ...)`. Preserve this when adding new progress/status hooks.

### Encoder choice

CPU `libx264` is used deliberately (portable across client machines; matches Tencent
template fidelity). Do not switch to GPU/NVENC without a reason — it shifts
quality/bitrate behavior and isn't portable.
