Place ffmpeg.exe and ffprobe.exe in this folder.

Download a Windows build from https://www.gyan.dev/ffmpeg/builds/ (the
"release essentials" build is sufficient) or https://github.com/BtbN/FFmpeg-Builds,
and copy ffmpeg.exe and ffprobe.exe here.

At runtime the app looks here first, then falls back to any ffmpeg on the system PATH.
These binaries are bundled into the standalone .exe by build.spec.
