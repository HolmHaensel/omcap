![E-M1 Capture – a new life for a classic camera. USB + Wi-Fi, mobile and desktop, Star AF, MCP connector](design/banner.webp)

# E-M1 Capture

[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](pyproject.toml)
[![macOS tested](https://img.shields.io/badge/macOS-tested-success)](docs/setup.md#requirements)

**Control your Olympus OM-D E-M1 (Mark I) from your computer – over the camera's own Wi-Fi or a USB cable.**
Big live view, tap to focus, all main settings and playback, in your browser, offline, on your own computer.

> Unofficial project. Not affiliated with, endorsed by or supported by OM Digital Solutions or
> Olympus. "Olympus", "OM-D" and "OI.Share" are trademarks of their respective owners.
> Use at your own risk.

![E-M1 Capture over USB: live view with the 9×9 AF grid and the focused field in green, LV super control panel, AF target, movie, shooting options and the shutter buttons](design/screenshots/app-usb-live-view.jpg)

*E-M1 Capture with the E-M1 Mark I over USB: live view, AF grid (focused field in green) and the LV super control panel.*

## Why

The E-M1 Mark I is a great camera to learn photography with, and costs about 129 € used. Its software is no longer
maintained, and OM System / Olympus never offered Wi-Fi tethering to a computer for the E-M1 Mark I, although the phone
app always used Wi-Fi. So I built it myself, AI-assisted and with hardly any programming experience, to keep these
cameras taking pictures for many years.

## Highlights

- **Shoot from the computer, cable or no cable:** live view at 30 fps, tap to focus in about half a second, all main settings in the LV super control panel.
- **Star AF for the night sky:** measures star size live, focuses by itself over USB and locks the focus.
- **No card? No problem:** over USB pictures go straight to the computer.
- **Looks & HSL color wheel and RAW AI Denoise** – 100 % on your computer, no cloud, no account.
- **Phone, second monitor and webcam for OBS**, Zoom and Teams.
- **AI Photo Coach:** Claude and other assistants look at the live view and your last shot and suggest settings.
- **Optional firmware patches** ([em1-fwmod](https://github.com/HolmHaensel/em1-fwmod)): battery in percent over USB, higher 1080p bitrate, Focus Stacking with any lens and more.

## Quick start

```sh
git clone https://github.com/HolmHaensel/omcap.git
cd omcap
python3 -m venv .venv
.venv/bin/pip install ".[usb]"     # Wi-Fi and USB (Wi-Fi only: .venv/bin/pip install .)
```

1. Connect the camera [over Wi-Fi](docs/setup.md#using-wi-fi) or [over USB](docs/setup.md#using-usb).
2. **Double-click** `E-M1 Capture.command` (macOS). The browser opens at `http://127.0.0.1:8765`.
3. Click **Connect** – or wait: the app connects by itself to the camera used last time.

## What it can do

✅ tested on the camera · 🟡 built, not tested on the camera yet · – not possible

| | Wi-Fi | USB |
|---|---|---|
| Live view, tap to focus, histogram, peaking, grid | ✅ | ✅ |
| LV super control panel (exposure, ISO, WB, Picture Mode, drive) | ✅ | ✅ |
| Take picture, self-timer, BULB / LIVE TIME / LIVECOMP, movie | ✅ | ✅ |
| Star AF focus aid · automatic Star AF with Focus Lock | 🟡 · – | ✅ · ✅ |
| Focus ring, Focus Stacking, AF Area, level gauge | – | ✅ |
| Playback, shooting data, save to computer | ✅ | ✅ |
| Shoot without a card, straight to the computer | – | ✅ |
| Phone view, second monitor, webcam (OBS) | ✅ | ✅ |
| Looks & HSL, AI Denoise & Upscale (on the computer) | ✅ | ✅ |
| AI Photo Coach (read-only) · camera control by MCP | ✅ · 🟡 | ✅ · 🟡 |
| Battery icon · percent and voltage (with the firmware patch) | – (camera reports none) | ✅ · ✅ |

Every feature, what the camera cannot do over each connection, and the test notes: **[FEATURES.md](FEATURES.md)**.
Built and tested on the E-M1 Mark I; a user runs it with a **PEN-F**. Tell us about your body in
[Discussions](https://github.com/HolmHaensel/omcap/discussions).

## Gallery

| Looks & HSL | HSL color wheel | Film and B&W looks |
|---|---|---|
| ![Looks & HSL in the viewer: look cards, intensity and a before/after divider](design/screenshots/looks-and-hsl.jpg) | ![The 12-sector HSL color wheel with hue, saturation and lightness](design/screenshots/hsl-color-wheel.jpg) | ![Film and B&W looks with Contrast, Fade and Grain sliders](design/screenshots/film-looks-bw.jpg) |
| **AI Denoise** | **Art filter (Pop Art)** | **Partial Color ring** |
| ![AI Denoise & Upscale panel with strength presets and a before/after divider](design/screenshots/ai-denoise.jpg) | ![Live view with the Pop Art filter](design/screenshots/live-view-art-filter.jpg) | ![Partial Color ring with orange selected, the rest in grey](design/screenshots/partial-color-wheel.jpg) |

## Speed

E-M1 Mark I (firmware 4.6) and a Mac, measured 2026-11-12 to 2026-11-15.

| | Wi-Fi | USB |
|---|---|---|
| Connect | about 1 s | about 5 s (about 45 s the very first time) |
| Live view | 30 fps at 640×480 | 30 fps up to 1024×768 |
| Focus by tap | about 0.4 s | 0.4–0.6 s |
| Take picture | 1.2–1.5 s | about 4.5 s |

All measurements: [docs/speed.md](docs/speed.md).

## Safety

- The app **never writes firmware**.
- It starts **read only**. Taking pictures and changing settings needs `--allow-write` (the double-click launchers start with it).
- It only listens on `127.0.0.1` (with `--lan` also in the home network, with a key) and refuses requests from other web pages.
- It works **offline** and loads nothing from the internet (internet is needed once for the installation).

## Optional firmware patches

The app works with the stock firmware 4.6. If you want more, the companion project
**[em1-fwmod](https://github.com/HolmHaensel/em1-fwmod)** patches **your own copy** of the original E-M1 Mark I 4.6
firmware file. Nine patches, each tested on two bodies: battery voltage over USB (the app then shows percent),
1080p bitrate up to 75 Mbps, Focus Stacking with any lens, Color Creator and Partial Color over USB, Sleep 15 sec,
LCD Backlight 5 sec, freely assignable → and ▼ buttons, video without the 29:59 timer.

**Flashing firmware is at your own risk.** The tool only writes a file; it checks the input byte by byte and refuses
anything but the exact original. You flash it yourself from the card, and the way back to the original is tested.
Steps: [INSTALL.md](https://github.com/HolmHaensel/em1-fwmod/blob/main/INSTALL.md).

## Documentation

| Topic | Where |
|---|---|
| Requirements, start and stop, options, Wi-Fi, USB, Linux, phone, webcam | [docs/setup.md](docs/setup.md) |
| Looks & HSL color profiles, AI Denoise & Upscale | [docs/image-tools.md](docs/image-tools.md) |
| AI Photo Coach (MCP) and its safety tiers | [docs/mcp.md](docs/mcp.md) |
| Every feature with test status | [FEATURES.md](FEATURES.md) |
| Changes per version | [CHANGELOG.md](CHANGELOG.md) |

**Planned:** Mac app with a menu bar icon, Windows tested on a real PC, subject detection (face/eye) and film looks.
Wishes are welcome in [Discussions](https://github.com/HolmHaensel/omcap/discussions).

## Contributing

Camera test reports, bug reports, ideas, translations and code are welcome. See
[CONTRIBUTING.md](CONTRIBUTING.md) (including how to run the tests – no camera needed).

## Credits

- **Windows support and first E-M1 Mark II findings:** [bobczan](https://github.com/bobczan) ([pull request #6](https://github.com/HolmHaensel/omcap/pull/6)): Windows USB through the own PTP layer and libusb, Windows start and OM Workspace paths, the E-M1 Mark II Wi-Fi and USB findings (property table only in shooting mode, card capacity sentinel, extra data behind live view pictures). His tests ran on an E-M1 Mark II under Windows; we have not tested Windows or the Mark II ourselves, and adapted parts of the code after review.
- **Battery smoothing:** the median, moving-average and hysteresis steps in `omcap/battery.py` follow `main_batt.c` from [atx/fenykl](https://github.com/atx/fenykl) (MIT licence), re-written in Python.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).
