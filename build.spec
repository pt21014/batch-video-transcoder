# PyInstaller spec — builds a single-file Windows .exe with ffmpeg bundled.
#
#   pyinstaller build.spec
#
# Requires ffmpeg.exe and ffprobe.exe to be present in vendor/ffmpeg/ before building.
# They are bundled under "vendor/ffmpeg" inside the frozen app; ffmpeg_locator resolves
# them via sys._MEIPASS at runtime.

from pathlib import Path

project_root = Path(SPECPATH)
vendor = project_root / "vendor" / "ffmpeg"

# Bundle every binary found in vendor/ffmpeg (ffmpeg.exe, ffprobe.exe).
datas = [(str(p), "vendor/ffmpeg") for p in vendor.glob("*") if p.is_file()]

a = Analysis(
    ["main.py"],
    pathex=[str(project_root)],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="BatchVideoTranscoder",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,  # GUI app — no console window
    disable_windowed_traceback=False,
)
