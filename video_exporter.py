"""FFmpeg video export pipeline for transparent DJI Goggles OSD overlays."""

from __future__ import annotations

import bisect
import subprocess
from typing import Callable, Optional

from osd_renderer import OSDConfig, _format_distance, _format_speed, render_osd_frame
from srt_parser import TelemetryPoint


FORMAT_PRESETS = {
    "mp4_rgba": {
        "ext": ".mp4",
        "label": "Transparent MP4 (RGBA / PNG)",
        "args": ["-c:v", "png", "-pix_fmt", "rgba"],
    },
    "mov_prores": {
        "ext": ".mov",
        "label": "Transparent MOV (ProRes 4444)",
        "args": ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"],
    },
    "webm_vp9": {
        "ext": ".webm",
        "label": "Transparent WebM (VP9 Alpha)",
        "args": ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "2M", "-auto-alt-ref", "0"],
    },
    "mp4_black": {
        "ext": ".mp4",
        "label": "Standard MP4 (Black BG for Screen Blend)",
        "args": ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"],
    },
}


def _find_point_at_time(
    points: list[TelemetryPoint],
    start_times: list[float],
    t: float,
) -> TelemetryPoint:
    idx = bisect.bisect_right(start_times, t) - 1
    if idx < 0:
        idx = 0
    elif idx >= len(points):
        idx = len(points) - 1
    return points[idx]


def export_osd_video(
    points: list[TelemetryPoint],
    output_path: str,
    config: OSDConfig,
    fps: int = 30,
    video_format: str = "mp4_rgba",
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> None:
    """Render telemetry points to a transparent video file using FFmpeg."""
    if not points:
        raise ValueError("No telemetry points to render.")
    if video_format not in FORMAT_PRESETS:
        raise ValueError(f"Unsupported format: {video_format}")

    preset = FORMAT_PRESETS[video_format]
    total_duration = max(p.end_sec for p in points)
    total_frames = max(1, int(round(total_duration * fps)))
    start_times = [p.start_sec for p in points]

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgba",
        "-s",
        f"{config.width}x{config.height}",
        "-r",
        str(fps),
        "-i",
        "-",
        *preset["args"],
        output_path,
    ]

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    last_key: Optional[tuple] = None
    last_bytes: bytes = b""

    try:
        assert proc.stdin is not None
        for frame_idx in range(total_frames):
            t = frame_idx / float(fps)
            ratio = frame_idx / float(max(1, total_frames - 1))
            pt = _find_point_at_time(points, start_times, t)

            bat_val = pt.battery
            if bat_val is None and config.battery_start is not None:
                end_bat = config.battery_end if config.battery_end is not None else config.battery_start
                bat_val = config.battery_start + (end_bat - config.battery_start) * ratio
            bat_pct = max(0, min(100, int(round(bat_val)))) if (config.show_battery and bat_val is not None) else None

            cache_key = (
                pt.mode or config.flight_mode,
                f"{pt.altitude_m:.1f}",
                _format_distance(pt.distance_m),
                _format_speed(pt.v_speed_kmh, config.speed_unit),
                _format_speed(pt.h_speed_kmh, config.speed_unit),
                bat_pct,
            )

            if cache_key != last_key:
                img = render_osd_frame(pt, config, progress_ratio=ratio)
                last_bytes = img.tobytes()
                last_key = cache_key

            proc.stdin.write(last_bytes)
            if progress_cb and (frame_idx % max(1, fps // 2) == 0 or frame_idx == total_frames - 1):
                progress_cb(frame_idx + 1, total_frames)

        proc.stdin.close()
        stderr_data = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"FFmpeg exited with code {ret}: {stderr_data[-500:]}")
    except Exception:
        proc.kill()
        proc.wait()
        raise
