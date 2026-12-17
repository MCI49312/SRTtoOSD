from PIL import Image
from srt_parser import parse_dji_srt, compute_telemetry
from osd_renderer import OSDConfig, render_osd_frame

srt = """1
00:00:00,000 --> 00:00:00,500
<font size="28">FrameCnt: 1, DiffTime: 500ms
[iso: 100] [latitude: 37.566500] [longtitude: 126.978000] [rel_alt: 1.000 abs_alt: 41.000] </font>

2
00:00:00,500 --> 00:00:01,000
<font size="28">FrameCnt: 2, DiffTime: 500ms
[iso: 100] [latitude: 37.566550] [longtitude: 126.978020] [rel_alt: 2.150 abs_alt: 42.150] </font>
"""

pts = compute_telemetry(parse_dji_srt(srt))
strips = []
for pos in ("above", "left"):
    cfg = OSDConfig(
        flight_mode="M",
        battery_start=87,
        battery_end=87,
        show_manual_warning=True,
        manual_warning_position=pos,
    )
    img = render_osd_frame(pts[1], cfg)
    crop = img.crop((0, 880, 1920, 1080))
    bg = Image.new("RGBA", crop.size, (52, 74, 34, 255))
    strips.append(Image.alpha_composite(bg, crop))

combined = Image.new("RGBA", (1920, 200 * 2))
for i, st in enumerate(strips):
    combined.paste(st, (0, i * 200))

combined.save(r"C:\Users\oanyu\.gemini\antigravity\brain\262e31e7-f239-4921-b27b-ce706690b289\preview_osd.png")
print("Saved preview_osd.png successfully.")
