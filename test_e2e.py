import os
import subprocess
import tempfile
from PIL import Image
from srt_parser import parse_dji_srt, compute_telemetry
from osd_renderer import OSDConfig, render_osd_frame

# Test DJI firmware "longtitude" typo + standard format
srt = """1
00:00:00,000 --> 00:00:00,500
<font size="28">FrameCnt: 1, DiffTime: 500ms
[iso: 100] [latitude: 37.566500] [longtitude: 126.978000] [rel_alt: 1.000 abs_alt: 41.000] </font>

2
00:00:00,500 --> 00:00:01,000
<font size="28">FrameCnt: 2, DiffTime: 500ms
[iso: 100] [latitude: 37.566550] [longtitude: 126.978020] [rel_alt: 2.150 abs_alt: 42.150] </font>

3
00:00:01,000 --> 00:00:01,500
<font size="28">FrameCnt: 3, DiffTime: 500ms
[iso: 100] [latitude: 37.566600] [longtitude: 126.978040] [rel_alt: 3.300 abs_alt: 43.300] </font>
"""

pts = compute_telemetry(parse_dji_srt(srt))
for p in pts:
    print(f"idx={p.index} H={p.altitude_m:.2f}m D={p.distance_m:.2f}m HSpd={p.h_speed_kmh:.1f}km/h VSpd={p.v_speed_kmh:.1f}km/h")

assert pts[1].distance_m > 0, "Distance should be > 0!"
assert pts[1].h_speed_kmh > 0, "Horizontal speed should be > 0!"

# Render M, N, S strips stacked on dark green/gray background for visual verification
strips = []
for mode in ("M", "N", "S"):
    cfg = OSDConfig(flight_mode=mode, battery_start=87, battery_end=87)
    img = render_osd_frame(pts[1], cfg)
    crop = img.crop((0, 940, 1920, 1080))
    bg = Image.new("RGBA", crop.size, (32, 48, 36, 255))
    strips.append(Image.alpha_composite(bg, crop))

combined = Image.new("RGBA", (1920, 140 * 3))
for i, st in enumerate(strips):
    combined.paste(st, (0, i * 140))

combined.save(r"C:\Users\oanyu\.gemini\antigravity\brain\262e31e7-f239-4921-b27b-ce706690b289\preview_osd.png")
print("Saved preview_osd.png successfully.")
