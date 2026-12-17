"""DJI Goggles-style OSD frame renderer using Pillow."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from srt_parser import TelemetryPoint


@dataclass
class OSDConfig:
    width: int = 1920
    height: int = 1080
    scale: float = 1.0
    flight_mode: str = "M"
    speed_unit: str = "km/h"  # "km/h", "m/s", "mph"
    show_battery: bool = True
    battery_start: Optional[float] = None
    battery_end: Optional[float] = None
    show_manual_warning: bool = True
    manual_warning_text: str = "Manual mode. Fly with caution"
    manual_warning_position: str = "above"  # "above" or "left"
    bottom_margin_pct: float = 4.0
    left_margin_pct: float = 2.5
    right_margin_pct: float = 2.5
    shadow_opacity: int = 170


_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\segoeuiz.ttf",   # Segoe UI Bold Italic
    r"C:\Windows\Fonts\seguisbi.ttf",   # Segoe UI Semibold Italic
    r"C:\Windows\Fonts\arialbi.ttf",    # Arial Bold Italic
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
]

_FONT_REGULAR_CANDIDATES = [
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _load_font(size: int, regular: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = _FONT_REGULAR_CANDIDATES if regular else _FONT_CANDIDATES
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=max(8, size))
    return ImageFont.load_default()


def _format_speed(kmh: float, unit: str) -> str:
    if unit == "m/s":
        val = kmh / 3.6
        return f"{val:.1f}m/s"
    if unit == "mph":
        val = kmh * 0.621371
        return f"{val:.1f}mph"
    return f"{kmh:.1f}km/h"


def _format_distance(dist_m: float) -> str:
    if dist_m >= 1000:
        return f"{dist_m / 1000.0:.2f}km"
    if dist_m < 10:
        return f"{dist_m:.1f}m"
    return f"{dist_m:.0f}m"


def _render_mode_badge(mode_char: str, scale: float) -> Image.Image:
    """Render a polished, supersampled slanted DJI Goggles mode badge with transparent cutout letter."""
    ss = 4  # 4x supersampling for crisp anti-aliased slanted edges & rounded corners
    box_w = int(round(56 * scale * ss))
    box_h = int(round(50 * scale * ss))
    skew_px = int(round(12 * scale * ss))
    pad = int(round(6 * scale * ss))
    radius = max(2, int(round(5 * scale * ss)))

    canvas_w = box_w + skew_px + pad * 2
    canvas_h = box_h + pad * 2

    # 1. Draw rounded rectangle before shearing
    rect_img = Image.new("L", (canvas_w, canvas_h), 0)
    rdraw = ImageDraw.Draw(rect_img)
    rdraw.rounded_rectangle(
        (pad, pad, pad + box_w, pad + box_h),
        radius=radius,
        fill=255,
    )

    # 2. Shear horizontally so top shifts right relative to bottom
    shear = skew_px / float(max(1, box_h))
    # Inverse affine matrix: x_src = x_dst + shear * (y_dst - (pad + box_h))
    x_shift = -shear * (pad + box_h)
    sheared_mask = rect_img.transform(
        (canvas_w, canvas_h),
        Image.Transform.AFFINE,
        (1.0, shear, x_shift, 0.0, 1.0, 0.0),
        resample=Image.Resampling.BICUBIC,
    )

    # 3. Cut out the bold italic mode letter from the badge alpha
    font_badge = _load_font(int(round(36 * scale * ss)))
    letter_mask = Image.new("L", (canvas_w, canvas_h), 0)
    ldraw = ImageDraw.Draw(letter_mask)
    bb = ldraw.textbbox((0, 0), mode_char, font=font_badge)
    lw = bb[2] - bb[0]
    lh = bb[3] - bb[1]
    # Center inside the sheared parallelogram
    cx = pad + (box_w + skew_px) / 2.0
    cy = pad + box_h / 2.0
    lx = cx - lw / 2.0 - bb[0]
    ly = cy - lh / 2.0 - bb[1]
    ldraw.text((lx, ly), mode_char, font=font_badge, fill=255)

    # Subtract letter from badge alpha: final_alpha = clamp(badge - letter)
    from PIL import ImageChops
    final_alpha = ImageChops.subtract(sheared_mask, letter_mask)

    badge_hi = Image.new("RGBA", (canvas_w, canvas_h), (255, 255, 255, 255))
    badge_hi.putalpha(final_alpha)

    target_w = max(1, int(round(canvas_w / ss)))
    target_h = max(1, int(round(canvas_h / ss)))
    return badge_hi.resize((target_w, target_h), resample=Image.Resampling.LANCZOS)


def render_osd_frame(
    point: TelemetryPoint,
    config: OSDConfig,
    progress_ratio: float = 0.0,
) -> Image.Image:
    """Render a single RGBA transparent frame with the DJI Goggles-style OSD."""
    w, h = config.width, config.height
    s = (h / 1080.0) * config.scale

    # Layer for crisp white foreground
    fg = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(fg)

    # Typography sizes scaled to 1080p reference
    font_main = _load_font(int(round(36 * s)))
    font_label = _load_font(int(round(30 * s)))
    font_speed = _load_font(int(round(22 * s)))
    font_bat = _load_font(int(round(24 * s)))

    white = (255, 255, 255, 255)

    # Baseline Y near bottom
    bottom_y = h - (config.bottom_margin_pct / 100.0) * h
    cur_x = (config.left_margin_pct / 100.0) * w

    # 1. Flight Mode Badge (M / N / S)
    mode_char = (point.mode or config.flight_mode or "M")[:1].upper()
    badge_img = _render_mode_badge(mode_char, s)
    badge_pad = int(round(6 * s))
    badge_x = int(round(cur_x)) - badge_pad
    badge_y = int(round(bottom_y - badge_img.height + badge_pad))
    fg.alpha_composite(badge_img, (badge_x, badge_y))

    cur_x += badge_img.width - 2 * badge_pad + 30 * s

    # Row Y positions
    main_row_y = bottom_y - 42 * s
    speed_row_y = main_row_y - 28 * s

    # 2. Vertical Speed + Altitude ("H 5.6m")
    v_speed_str = _format_speed(point.v_speed_kmh, config.speed_unit)
    h_val_str = f"{point.altitude_m:.1f}m"

    draw.text((cur_x, main_row_y + 4 * s), "H", font=font_label, fill=white)
    h_label_w = draw.textlength("H ", font=font_label)
    h_val_x = cur_x + h_label_w + 4 * s
    draw.text((h_val_x, main_row_y), h_val_str, font=font_main, fill=white)
    h_val_w = draw.textlength(h_val_str, font=font_main)

    # Vertical speed aligned above the altitude value
    v_speed_w = draw.textlength(v_speed_str, font=font_speed)
    v_speed_x = max(cur_x, h_val_x + h_val_w - v_speed_w)
    draw.text((v_speed_x, speed_row_y), v_speed_str, font=font_speed, fill=white)

    cur_x = max(h_val_x + h_val_w, v_speed_x + v_speed_w) + 46 * s

    # 3. Horizontal Speed + Distance ("D 129m")
    h_speed_str = _format_speed(point.h_speed_kmh, config.speed_unit)
    d_val_str = _format_distance(point.distance_m)

    draw.text((cur_x, main_row_y + 4 * s), "D", font=font_label, fill=white)
    d_label_w = draw.textlength("D ", font=font_label)
    d_val_x = cur_x + d_label_w + 4 * s
    draw.text((d_val_x, main_row_y), d_val_str, font=font_main, fill=white)
    d_val_w = draw.textlength(d_val_str, font=font_main)

    # Horizontal speed aligned above the distance value
    h_speed_w = draw.textlength(h_speed_str, font=font_speed)
    h_speed_x = max(cur_x, d_val_x + d_val_w - h_speed_w)
    draw.text((h_speed_x, speed_row_y), h_speed_str, font=font_speed, fill=white)

    # 4. Drone Battery Icon on the RIGHT side
    bat_val: Optional[float] = point.battery
    if bat_val is None and config.battery_start is not None:
        end_bat = config.battery_end if config.battery_end is not None else config.battery_start
        bat_val = config.battery_start + (end_bat - config.battery_start) * progress_ratio

    right_edge_x = w - (config.right_margin_pct / 100.0) * w
    bat_w = 64 * s
    bat_h = 32 * s
    nub_w = 5 * s
    nub_h = 14 * s
    bat_x = right_edge_x - bat_w - nub_w - 2 * s
    bat_y = bottom_y - bat_h - 4 * s

    if config.show_battery and bat_val is not None:
        bat_pct = max(0, min(100, int(round(bat_val))))
        stroke = max(2, int(round(2.5 * s)))
        radius = int(round(5 * s))

        # Battery body outline
        draw.rounded_rectangle(
            (bat_x, bat_y, bat_x + bat_w, bat_y + bat_h),
            radius=radius,
            outline=white,
            width=stroke,
        )
        # Battery terminal nub on right
        nub_x = bat_x + bat_w + 2 * s
        nub_y = bat_y + (bat_h - nub_h) / 2.0
        draw.rounded_rectangle(
            (nub_x, nub_y, nub_x + nub_w, nub_y + nub_h),
            radius=max(1, int(round(2 * s))),
            fill=white,
        )
        # Battery percentage number inside
        bat_str = str(bat_pct)
        bb = draw.textbbox((0, 0), bat_str, font=font_bat)
        btw = bb[2] - bb[0]
        bth = bb[3] - bb[1]
        btx = bat_x + bat_w / 2.0 - btw / 2.0 - bb[0]
        bty = bat_y + bat_h / 2.0 - bth / 2.0 - bb[1]
        draw.text((btx, bty), bat_str, font=font_bat, fill=white)

    # 5. Optional "Manual mode. Fly with caution" banner (only in M mode, above or left of battery)
    if mode_char == "M" and config.show_manual_warning and config.manual_warning_text:
        font_warn = _load_font(int(round(21 * s)), regular=True)
        warn_text = config.manual_warning_text
        wb = draw.textbbox((0, 0), warn_text, font=font_warn)
        wtw = wb[2] - wb[0]
        # Measure cap/x-height center using a no-descender reference so descenders don't push text up
        cb = draw.textbbox((0, 0), "M", font=font_warn)
        cth = cb[3] - cb[1]

        pad_x = 14 * s
        pad_y = 10 * s
        bar_w = max(3, int(round(4 * s)))
        bar_gap = 10 * s
        box_w = pad_x + bar_w + bar_gap + wtw + pad_x
        box_h = max(38 * s, cth + pad_y * 2)

        pos = (config.manual_warning_position or "above").lower()
        if pos == "left":
            has_bat = config.show_battery and bat_val is not None
            box_x2 = (bat_x - 20 * s) if has_bat else right_edge_x
            box_x1 = box_x2 - box_w
            box_y1 = bat_y + bat_h / 2.0 - box_h / 2.0
            box_y2 = box_y1 + box_h
        else:
            box_x2 = right_edge_x
            box_x1 = box_x2 - box_w
            box_y2 = bat_y - 16 * s
            box_y1 = box_y2 - box_h

        # Dark translucent background box
        draw.rounded_rectangle(
            (box_x1, box_y1, box_x2, box_y2),
            radius=max(2, int(round(5 * s))),
            fill=(26, 28, 32, 215),
        )
        # Orange vertical accent bar on left
        orange = (232, 131, 44, 255)
        bar_x1 = box_x1 + pad_x
        bar_y1 = box_y1 + 7 * s
        bar_y2 = box_y2 - 7 * s
        draw.rounded_rectangle(
            (bar_x1, bar_y1, bar_x1 + bar_w, bar_y2),
            radius=max(1, int(round(2 * s))),
            fill=orange,
        )
        # Orange warning text centered vertically on cap height
        wtx = bar_x1 + bar_w + bar_gap - wb[0]
        wty = box_y1 + box_h / 2.0 - cth / 2.0 - cb[1]
        draw.text((wtx, wty), warn_text, font=font_warn, fill=orange)

    # Create subtle drop shadow from alpha channel for readability over bright footage
    if config.shadow_opacity > 0:
        alpha = fg.split()[3]
        shadow_alpha = alpha.point(lambda a: int(a * (config.shadow_opacity / 255.0)))
        shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        shadow.paste((0, 0, 0, 255), (0, 0), shadow_alpha)
        offset = max(1, int(round(2 * s)))
        shadow_shifted = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        shadow_shifted.paste(shadow, (offset, offset))
        shadow_shifted = shadow_shifted.filter(ImageFilter.GaussianBlur(radius=max(1.0, 2.0 * s)))
        out = Image.alpha_composite(shadow_shifted, fg)
        return out

    return fg
