# SRTtoOSD

Convert DJI drone `.srt` telemetry files into a transparent DJI Goggles-style OSD overlay video (`.mp4`, `.mov`, or `.webm`).

## Features

- **DJI Goggles-style OSD**: Displays the slanted flight mode badge (`M`, `N`, `S`), altitude (`H`), distance from home (`D`), calculated horizontal and vertical speeds, and drone battery on the right.
- **Telemetry calculated from SRT**: Parses DJI `.srt` GPS coordinates and altitude (including DJI's `[longtitude: ...]` tag) to compute distance from home and horizontal/vertical speed with configurable smoothing.
- **Transparent video export**: Exports **Transparent MP4 (RGBA / PNG)** by default, plus **ProRes 4444 MOV**, **VP9 Alpha WebM**, and **Black-BG MP4** via FFmpeg.
- **Web UI + CLI**: Includes a local web interface with live transparent preview and timeline scrubbing, plus a command-line mode.

## Requirements

- Python 3.10+
- [Pillow](https://python-pillow.org/) (`pip install pillow`)
- [FFmpeg](https://ffmpeg.org/) on `PATH`

## Usage

### Web App

Double-click `start.bat` on Windows or run:

```bash
python app.py
```

This opens the converter UI at `http://127.0.0.1:8765`. Drop a DJI `.srt` file (or click **Load Sample SRT**), adjust settings, and export.

### CLI

```bash
python app.py --cli -i flight.srt -o osd_output.mp4
```

Optional flags:

- `--width 1920 --height 1080`
- `--fps 30`
- `--mode M` (`M`, `N`, or `S`)
- `--unit km/h` (`km/h`, `m/s`, or `mph`)
- `--format mp4_rgba` (`mp4_rgba`, `mov_prores`, `webm_vp9`, or `mp4_black`)
- `--scale 1.0`
- `--smoothing 0.5`
- `--battery-start 87 --battery-end 78` (or `--no-battery`)
- `--no-manual-warning` (hides the `"Manual mode. Fly with caution"` banner)
- `--manual-warning-pos above` (`above` or `left` of the battery icon)
