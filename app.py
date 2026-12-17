"""DJI SRT to Transparent DJI Goggles OSD Video Converter (Web App + CLI)."""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tempfile
import threading
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from osd_renderer import OSDConfig, render_osd_frame
from srt_parser import compute_telemetry, parse_dji_srt
from video_exporter import FORMAT_PRESETS, export_osd_video


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()


def _build_config(params: dict[str, Any]) -> OSDConfig:
    bat_start_raw = params.get("battery_start")
    bat_end_raw = params.get("battery_end")
    bat_start = float(bat_start_raw) if bat_start_raw not in (None, "", "null") else None
    bat_end = float(bat_end_raw) if bat_end_raw not in (None, "", "null") else None
    return OSDConfig(
        width=int(params.get("width", 1920)),
        height=int(params.get("height", 1080)),
        scale=float(params.get("scale", 1.0)),
        flight_mode=str(params.get("flight_mode", "M"))[:1].upper() or "M",
        speed_unit=str(params.get("speed_unit", "km/h")),
        show_battery=bool(params.get("show_battery", True)),
        battery_start=bat_start,
        battery_end=bat_end,
        show_manual_warning=bool(params.get("show_manual_warning", True)),
        manual_warning_position=str(params.get("manual_warning_position", "above")),
        bottom_margin_pct=float(params.get("bottom_margin_pct", 4.0)),
        left_margin_pct=float(params.get("left_margin_pct", 2.5)),
        shadow_opacity=int(params.get("shadow_opacity", 170)),
    )


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            index_path = os.path.join(BASE_DIR, "index.html")
            with open(index_path, "rb") as f:
                data = f.read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if parsed.path == "/api/formats":
            formats = [
                {"id": k, "label": v["label"], "ext": v["ext"]}
                for k, v in FORMAT_PRESETS.items()
            ]
            self._send_json({"formats": formats})
            return

        if parsed.path == "/api/progress":
            qs = parse_qs(parsed.query)
            job_id = qs.get("job_id", [""])[0]
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if not job:
                    self._send_json({"error": "Job not found"}, status=404)
                    return
                self._send_json(
                    {
                        "status": job["status"],
                        "current": job["current"],
                        "total": job["total"],
                        "error": job.get("error"),
                        "filename": job.get("filename"),
                    }
                )
            return

        if parsed.path == "/api/download":
            qs = parse_qs(parsed.query)
            job_id = qs.get("job_id", [""])[0]
            with JOBS_LOCK:
                job = JOBS.get(job_id)
            if not job or job["status"] != "done" or not os.path.exists(job["output_path"]):
                self._send_json({"error": "File not ready"}, status=404)
                return

            output_path = job["output_path"]
            filename = job["filename"]
            size = os.path.getsize(output_path)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with open(output_path, "rb") as f:
                while chunk := f.read(65536):
                    self.wfile.write(chunk)
            return

        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            payload = self._read_json_body()
        except Exception as exc:
            self._send_json({"error": f"Invalid JSON: {exc}"}, status=400)
            return

        if parsed.path == "/api/parse":
            srt_text = payload.get("srt", "")
            smoothing = float(payload.get("smoothing", 0.5))
            points = compute_telemetry(parse_dji_srt(srt_text), smoothing_window_sec=smoothing)
            if not points:
                self._send_json({"error": "No valid DJI SRT telemetry blocks found."}, status=400)
                return

            duration = max(p.end_sec for p in points)
            has_battery = any(p.battery is not None for p in points)
            max_alt = max(p.altitude_m for p in points)
            max_dist = max(p.distance_m for p in points)
            max_speed = max(p.h_speed_kmh for p in points)
            self._send_json(
                {
                    "count": len(points),
                    "duration_sec": round(duration, 2),
                    "has_battery": has_battery,
                    "max_alt_m": round(max_alt, 1),
                    "max_dist_m": round(max_dist, 1),
                    "max_speed_kmh": round(max_speed, 1),
                }
            )
            return

        if parsed.path == "/api/preview":
            srt_text = payload.get("srt", "")
            smoothing = float(payload.get("smoothing", 0.5))
            t = float(payload.get("time_sec", 0.0))
            points = compute_telemetry(parse_dji_srt(srt_text), smoothing_window_sec=smoothing)
            if not points:
                self._send_json({"error": "No valid SRT points"}, status=400)
                return

            # Find point at time t
            chosen = points[0]
            for p in points:
                if p.start_sec <= t:
                    chosen = p
                else:
                    break

            duration = max(0.001, max(p.end_sec for p in points))
            ratio = max(0.0, min(1.0, t / duration))
            config = _build_config(payload)
            img = render_osd_frame(chosen, config, progress_ratio=ratio)

            # Crop to bottom OSD strip for crisp fast preview if full frame is large
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            png_bytes = buf.getvalue()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(png_bytes)))
            self.end_headers()
            self.wfile.write(png_bytes)
            return

        if parsed.path == "/api/export":
            srt_text = payload.get("srt", "")
            smoothing = float(payload.get("smoothing", 0.5))
            fps = int(payload.get("fps", 30))
            video_format = str(payload.get("format", "mp4_rgba"))
            base_name = os.path.splitext(str(payload.get("filename", "dji_osd")))[0] or "dji_osd"

            points = compute_telemetry(parse_dji_srt(srt_text), smoothing_window_sec=smoothing)
            if not points:
                self._send_json({"error": "No valid SRT points"}, status=400)
                return
            if video_format not in FORMAT_PRESETS:
                self._send_json({"error": "Invalid format"}, status=400)
                return

            config = _build_config(payload)
            ext = FORMAT_PRESETS[video_format]["ext"]
            job_id = str(uuid.uuid4())
            out_dir = tempfile.mkdtemp(prefix="dji_osd_")
            out_name = f"{base_name}_osd{ext}"
            out_path = os.path.join(out_dir, out_name)

            with JOBS_LOCK:
                JOBS[job_id] = {
                    "status": "running",
                    "current": 0,
                    "total": 1,
                    "output_path": out_path,
                    "filename": out_name,
                    "error": None,
                }

            def _worker() -> None:
                def _prog(cur: int, tot: int) -> None:
                    with JOBS_LOCK:
                        if job_id in JOBS:
                            JOBS[job_id]["current"] = cur
                            JOBS[job_id]["total"] = tot

                try:
                    export_osd_video(
                        points=points,
                        output_path=out_path,
                        config=config,
                        fps=fps,
                        video_format=video_format,
                        progress_cb=_prog,
                    )
                    with JOBS_LOCK:
                        JOBS[job_id]["status"] = "done"
                except Exception as exc:
                    with JOBS_LOCK:
                        JOBS[job_id]["status"] = "error"
                        JOBS[job_id]["error"] = str(exc)

            threading.Thread(target=_worker, daemon=True).start()
            self._send_json({"job_id": job_id})
            return

        self._send_json({"error": "Not found"}, status=404)


def run_cli(args: argparse.Namespace) -> int:
    with open(args.input, "r", encoding="utf-8", errors="replace") as f:
        srt_text = f.read()
    points = compute_telemetry(parse_dji_srt(srt_text), smoothing_window_sec=args.smoothing)
    if not points:
        print("Error: No valid DJI SRT telemetry blocks found.", file=sys.stderr)
        return 1

    config = OSDConfig(
        width=args.width,
        height=args.height,
        scale=args.scale,
        flight_mode=args.mode,
        speed_unit=args.unit,
        show_battery=not args.no_battery,
        battery_start=args.battery_start,
        battery_end=args.battery_end,
        show_manual_warning=not args.no_manual_warning,
        manual_warning_position=args.manual_warning_pos,
    )
    print(f"Rendering {len(points)} SRT entries to {args.output} ({args.format})...")
    export_osd_video(
        points=points,
        output_path=args.output,
        config=config,
        fps=args.fps,
        video_format=args.format,
        progress_cb=lambda c, t: print(f"\rFrame {c}/{t} ({100*c//t}%)", end="", flush=True),
    )
    print("\nDone!")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="DJI SRT to Transparent DJI Goggles OSD Video")
    parser.add_argument("--cli", action="store_true", help="Run in CLI mode instead of web UI")
    parser.add_argument("-i", "--input", help="Input .srt file (CLI mode)")
    parser.add_argument("-o", "--output", default="osd_output.mp4", help="Output video path (CLI mode)")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--mode", default="M")
    parser.add_argument("--unit", default="km/h", choices=["km/h", "m/s", "mph"])
    parser.add_argument("--format", default="mp4_rgba", choices=list(FORMAT_PRESETS.keys()))
    parser.add_argument("--smoothing", type=float, default=0.5)
    parser.add_argument("--no-battery", action="store_true")
    parser.add_argument("--no-manual-warning", action="store_true")
    parser.add_argument("--manual-warning-pos", default="above", choices=["above", "left"])
    parser.add_argument("--battery-start", type=float, default=None)
    parser.add_argument("--battery-end", type=float, default=None)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if args.cli:
        if not args.input:
            parser.error("--input is required in --cli mode")
        return run_cli(args)

    server = ThreadingHTTPServer(("127.0.0.1", args.port), AppHandler)
    url = f"http://127.0.0.1:{args.port}"
    print(f"DJI Goggles OSD Converter running at {url}")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
