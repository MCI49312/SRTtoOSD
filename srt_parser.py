"""DJI SRT subtitle parser and flight telemetry calculator."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional


@dataclass
class TelemetryPoint:
    """Single parsed telemetry sample from a DJI SRT block."""

    index: int
    start_sec: float
    end_sec: float
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    rel_alt: Optional[float] = None
    abs_alt: Optional[float] = None
    battery: Optional[float] = None
    mode: Optional[str] = None
    # Computed fields
    altitude_m: float = 0.0
    distance_m: float = 0.0
    h_speed_kmh: float = 0.0
    v_speed_kmh: float = 0.0


_TIME_RE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)
_BRACKET_KV_RE = re.compile(r"\[([^\]]+)\]")
_PAIR_RE = re.compile(r"([a-zA-Z_]+)\s*:\s*([-+]?\d*\.?\d+|[^\s\]]+)")
_GPS_PAREN_RE = re.compile(
    r"GPS\s*\(\s*([-+]?\d*\.?\d+)\s*,\s*([-+]?\d*\.?\d+)(?:\s*,\s*([-+]?\d*\.?\d+))?\s*\)",
    re.IGNORECASE,
)


def _hms_to_sec(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 coordinates."""
    r = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _safe_float(val: str) -> Optional[float]:
    try:
        cleaned = re.sub(r"[^0-9.+\-eE]", "", val)
        if not cleaned:
            return None
        return float(cleaned)
    except ValueError:
        return None


def parse_dji_srt(srt_text: str) -> list[TelemetryPoint]:
    """Parse DJI SRT text into a list of TelemetryPoint entries."""
    blocks = re.split(r"\r?\n\s*\r?\n", srt_text.strip())
    points: list[TelemetryPoint] = []

    for idx, block in enumerate(blocks, start=1):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue

        time_match = None
        time_line_idx = -1
        for i, ln in enumerate(lines):
            m = _TIME_RE.search(ln)
            if m:
                time_match = m
                time_line_idx = i
                break

        if not time_match:
            continue

        start_sec = _hms_to_sec(*time_match.groups()[:4])
        end_sec = _hms_to_sec(*time_match.groups()[4:])
        body = " ".join(lines[time_line_idx + 1 :])
        # Strip HTML tags like <font size="28">
        body_clean = re.sub(r"<[^>]+>", " ", body)

        lat: Optional[float] = None
        lon: Optional[float] = None
        rel_alt: Optional[float] = None
        abs_alt: Optional[float] = None
        battery: Optional[float] = None
        mode: Optional[str] = None

        # Parse both [key: val] bracketed pairs and any unbracketed key: val pairs
        search_chunks = _BRACKET_KV_RE.findall(body_clean)
        if not search_chunks:
            search_chunks = [body_clean]
        else:
            search_chunks.append(body_clean)

        for chunk in search_chunks:
            for key, raw_val in _PAIR_RE.findall(chunk):
                k = key.lower()
                if k in ("latitude", "lat", "gps_lat"):
                    val = _safe_float(raw_val)
                    if val is not None:
                        lat = val
                elif k in ("longitude", "longtitude", "lon", "lng", "long", "gps_lon", "gps_lng"):
                    val = _safe_float(raw_val)
                    if val is not None:
                        lon = val
                elif k in ("rel_alt", "relative_alt", "height", "h"):
                    val = _safe_float(raw_val)
                    if val is not None:
                        rel_alt = val
                elif k in ("abs_alt", "altitude", "alt"):
                    val = _safe_float(raw_val)
                    if val is not None:
                        abs_alt = val
                elif k in ("battery", "bat", "drone_bat"):
                    val = _safe_float(raw_val)
                    if val is not None:
                        battery = val
                elif k in ("mode", "flight_mode"):
                    mode = raw_val.strip().upper()[:1]

        if lat is None or lon is None:
            gps_m = _GPS_PAREN_RE.search(body_clean)
            if gps_m:
                # DJI GPS(lon, lat, ...) format
                g1 = _safe_float(gps_m.group(1))
                g2 = _safe_float(gps_m.group(2))
                if g1 is not None and g2 is not None:
                    # Heuristic: latitude is always in [-90, 90]; DJI uses (lon, lat)
                    if abs(g1) > 90 >= abs(g2):
                        lon, lat = g1, g2
                    else:
                        lon, lat = g1, g2

        # Fallback for inline "H 5.6m" if no bracketed rel_alt
        if rel_alt is None:
            hm = re.search(r"\bH\s+(-?\d+(?:\.\d+)?)\s*m\b", body_clean)
            if hm:
                rel_alt = _safe_float(hm.group(1))

        points.append(
            TelemetryPoint(
                index=idx,
                start_sec=start_sec,
                end_sec=end_sec,
                latitude=lat,
                longitude=lon,
                rel_alt=rel_alt,
                abs_alt=abs_alt,
                battery=battery,
                mode=mode,
            )
        )

    return points


def compute_telemetry(
    points: list[TelemetryPoint],
    smoothing_window_sec: float = 0.5,
    home_lat: Optional[float] = None,
    home_lon: Optional[float] = None,
) -> list[TelemetryPoint]:
    """Compute altitude, distance from home, and horizontal/vertical speeds from SRT points."""
    if not points:
        return points

    # Determine home coordinates from first valid GPS point if not provided
    if home_lat is None or home_lon is None:
        for p in points:
            if (
                p.latitude is not None
                and p.longitude is not None
                and (abs(p.latitude) > 1e-6 or abs(p.longitude) > 1e-6)
            ):
                home_lat = p.latitude
                home_lon = p.longitude
                break

    # Determine base abs_alt if rel_alt is missing
    base_abs_alt: Optional[float] = None
    for p in points:
        if p.abs_alt is not None:
            base_abs_alt = p.abs_alt
            break

    # First pass: compute raw altitude and distance
    for p in points:
        if p.rel_alt is not None:
            p.altitude_m = p.rel_alt
        elif p.abs_alt is not None and base_abs_alt is not None:
            p.altitude_m = p.abs_alt - base_abs_alt
        else:
            p.altitude_m = 0.0

        if (
            home_lat is not None
            and home_lon is not None
            and p.latitude is not None
            and p.longitude is not None
            and (abs(p.latitude) > 1e-6 or abs(p.longitude) > 1e-6)
        ):
            p.distance_m = haversine_m(home_lat, home_lon, p.latitude, p.longitude)
        else:
            p.distance_m = 0.0

    # Second pass: compute speeds using a centered/trailing time window to smooth GPS jitter
    half_win = max(0.1, smoothing_window_sec / 2.0)
    n = len(points)
    for i, p in enumerate(points):
        t_cur = 0.5 * (p.start_sec + p.end_sec)

        # Find earliest point within [t_cur - half_win, t_cur] and latest within [t_cur, t_cur + half_win]
        j_start = i
        while j_start > 0:
            t_prev = 0.5 * (points[j_start - 1].start_sec + points[j_start - 1].end_sec)
            if t_cur - t_prev > half_win:
                break
            j_start -= 1

        j_end = i
        while j_end < n - 1:
            t_next = 0.5 * (points[j_end + 1].start_sec + points[j_end + 1].end_sec)
            if t_next - t_cur > half_win:
                break
            j_end += 1

        # Ensure at least two distinct points if available
        if j_start == j_end:
            if j_end < n - 1:
                j_end += 1
            elif j_start > 0:
                j_start -= 1

        p1 = points[j_start]
        p2 = points[j_end]
        dt = 0.5 * (p2.start_sec + p2.end_sec) - 0.5 * (p1.start_sec + p1.end_sec)

        if dt > 1e-4:
            # Vertical speed (magnitude, matching DJI Goggles OSD display)
            dv = abs(p2.altitude_m - p1.altitude_m)
            p.v_speed_kmh = (dv / dt) * 3.6

            # Horizontal speed from GPS
            if (
                p1.latitude is not None
                and p1.longitude is not None
                and p2.latitude is not None
                and p2.longitude is not None
                and (abs(p1.latitude) > 1e-6 or abs(p1.longitude) > 1e-6)
                and (abs(p2.latitude) > 1e-6 or abs(p2.longitude) > 1e-6)
            ):
                dh = haversine_m(p1.latitude, p1.longitude, p2.latitude, p2.longitude)
                p.h_speed_kmh = (dh / dt) * 3.6
            else:
                p.h_speed_kmh = 0.0
        else:
            p.v_speed_kmh = 0.0
            p.h_speed_kmh = 0.0

    return points
