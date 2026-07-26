"""Transcoding presets mirroring Tencent Cloud VOD (腾讯云点播) templates.

Both presets output H.264 / MP4 with AAC audio. The scaling rule is "等比例缩放 x N":
keep the aspect ratio and set the *short side* to the target height (1080 or 720),
letting the long side scale proportionally. We never upscale — if the source's short
side is already below the target, the source dimensions are kept. This matches the
cloud template behavior and avoids inflating resolution.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    """A single transcoding target.

    Attributes:
        id: Template identifier, matching the Tencent VOD template name.
        suffix: Appended to the output filename stem (e.g. ``clip_1080P.mp4``).
        bitrate_k: Target video bitrate in Kbps.
        fps: Target frame rate.
        short_side: Target short-side resolution in pixels.
    """

    id: str
    suffix: str
    bitrate_k: int
    fps: int
    short_side: int

    def video_filter(self) -> str:
        """Build the ffmpeg ``-vf`` scale expression for this preset.

        Keeps aspect ratio, forces even output dimensions (required by H.264 via the
        ``-2`` token), and never upscales the short side beyond the source. The short
        side is the smaller of width/height, handled for both landscape and portrait
        inputs with ffmpeg's ``if(gt(iw,ih),...)`` expression.
        """
        t = self.short_side
        # short_target = min(target, source_short_side); source short side = min(iw, ih)
        short_target = f"min({t}\\,min(iw\\,ih))"
        # Landscape (iw > ih): short side is height -> set h=short_target, w=-2.
        # Portrait/square (iw <= ih): short side is width -> set w=short_target, h=-2.
        width = f"if(gt(iw\\,ih)\\,-2\\,{short_target})"
        height = f"if(gt(iw\\,ih)\\,{short_target}\\,-2)"
        return f"scale=w={width}:h={height}"

    def ffmpeg_args(self) -> list[str]:
        """ffmpeg output arguments (everything after ``-i <input>`` up to the output)."""
        return [
            "-c:v", "libx264",
            "-b:v", f"{self.bitrate_k}k",
            "-maxrate", f"{self.bitrate_k}k",
            "-bufsize", f"{self.bitrate_k * 2}k",
            "-r", str(self.fps),
            "-vf", self.video_filter(),
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "128k",
            "-movflags", "+faststart",
            "-y",
        ]


STD_1080P = Preset(id="STD-H264-MP4-1080P", suffix="1080P", bitrate_k=2500, fps=25, short_side=1080)
STD_720P = Preset(id="STD-H264-MP4-720P", suffix="720P", bitrate_k=1800, fps=25, short_side=720)

PRESETS: list[Preset] = [STD_1080P, STD_720P]
