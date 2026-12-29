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

![E-M1 Capture over USB: live view with the 9×9 AF grid, LV super control panel, the buttons for Star AF and Panorama, and the shutter buttons](design/screenshots/app-usb-live-view.jpg)

*The main screen over USB: live view, AF grid (AF target in green) and the LV super control panel. Shown with a simulated camera; photo: [Ales Krivec](https://commons.wikimedia.org/wiki/File:Clouds_mirrored_in_a_mountain_lake_%28Unsplash%29.jpg), CC0.*

## Why

The E-M1 Mark I is a great camera to learn photography with, and costs about 129 € used. Its software is no longer
maintained, and OM System / Olympus never offered Wi-Fi tethering to a computer for the E-M1 Mark I, although the phone
app always used Wi-Fi. So I built it myself, AI-assisted and with hardly any programming experience, to keep these
cameras taking pictures for many years.

## Highlights

- **Shoot from the computer, cable or no cable:** live view at 30 fps, tap to focus in about half a second, all main settings in the LV super control panel.
- **Star AF for the night sky:** measures star size live, focuses by itself over USB and locks the focus. The page turns dark red meanwhile.
- **Panorama guide:** the live view shows where the next picture has to start and the app takes it when the overlap is right, the computer joins the series.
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
.venv/bin/pip install ".[usb,panorama]"     # Wi-Fi only: ".[panorama]"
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
| Panorama guide, joined on the computer · focus held during the series | ✅ · – | ✅ · ✅ |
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

| Star AF in Astro Red | Panorama guide |
|---|---|
| ![Star AF: dark red page, a star marked in the live view, its size (HFR) and Auto Star AF below](design/screenshots/star-af-astro-red.jpg) | ![Panorama guide: the edge of the last picture lies over the live view, a green line and "Good, hold still"](design/screenshots/panorama-guide.jpg) |

![Panorama of three pictures, joined by the app](design/screenshots/panorama-joined.jpg)

*Three pictures, joined with **Finish and join**. All three shown with a simulated camera; the panorama pictures are cut from one photo. Photos: [Nathan Anderson](https://commons.wikimedia.org/wiki/File:Purple_Milky_Way_Silverthorne_%28Unsplash%29.jpg) (stars) and [Ales Krivec](https://commons.wikimedia.org/wiki/File:Clouds_mirrored_in_a_mountain_lake_%28Unsplash%29.jpg) (lake), both CC0.*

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
- It works **offline** and loads nothing from the internet by itself (internet is needed once for the installation; map tiles in the picture info and the AI model download load only after a click).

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

## Astro, clock, GPS and a camera simulator

- **KStars/Ekos:** start `em1-capture --allow-write`, then `em1-capture-indi` and add the INDI device "E-M1 Capture" at `localhost:7624`. Ekos then takes pictures and gets the JPEG. With Shutter speed BULB or LIVE TIME (mode M) the exposure lasts as long as Ekos asks; otherwise the camera's own shutter speed counts. Not tested on a real camera yet.
- **Camera clock:** `POST /api/clock` sets the camera clock to the computer's time (Wi-Fi: `set_utctimediff`, USB: PTP DateTime). Writes to the camera, so only with `--allow-write`. Tested over USB, not over Wi-Fi.
- **Clock set by itself (USB only):** after connecting, the app sets a camera clock that is 3 s or more off to the computer's time. It waits while the camera is busy. On by default, only with `--allow-write`; switch it off under **Options**. Wi-Fi has no command that reads the clock, so nothing happens there.
- **GPS in your photos:** under **Options**, "Write my GPS position into saved photos" (off by default; it stays on once you switch it on) uses the browser's location and writes it into the copies on the computer (JPG: XMP inside, ORF: `NAME.xmp` next to it). The camera is not changed. Browsers give the location only on `localhost` or https, so not on a phone over `--lan`.
- **Panorama:** shoot the series on the camera (mode dial SCN, Panorama), saved as JPG; Playback then lists it and **Join** puts the frames together as `PANO_<time>_<frames>.jpg` in the save folder (needs `numpy` and `Pillow`). Best results: turn the camera around the lens instead of moving it, and keep a distance to near things. The app cannot select SCN, neither over USB nor over Wi-Fi.
- **Panorama guide:** with the live view on, press **Panorama** and take the first picture with the shutter button of the app. Turn the camera in one direction (left, right, up or down): the app finds the direction (when it is not clear, it asks you to turn back to the last picture), shows the edge of that picture over the live view and says when the overlap is right. When it turns green, hold still: the app takes the next picture by itself (without the self-timer). When it says "Overlap not clear", for example at a plain wall, line up the strip and press the shutter button. **Finish and join** joins the series, **Cancel** stops it. Brightness differences are evened out when joining. Over USB the app switches to MF after the first picture, so the focus of the first picture stays (focus on what matters there), and sets the AF mode back at the end. **USB only:** over Wi-Fi the focus is not held. Keep some distance to near objects.
- **Time lapse deflicker:** after a Time lapse series with "Copy to computer", "Deflicker + movie" evens out brightness jumps (method of struffel/simple-deflicker) and writes `timelapse_<time>/` plus an MP4 in Full HD or 4K (aspect ratio as the pictures; needs `numpy`, `imageio` and ffmpeg). Also as `python3 -m omcap.deflicker IN OUT --movie out.mp4 --size 4k`.
- **No camera at hand:** `em1-capture-sim` starts a simulated E-M1 (Wi-Fi commands, card, live view). Then `em1-capture --host 127.0.0.1:8090 --allow-write`.

## Contributing

Camera test reports, bug reports, ideas, translations and code are welcome. See
[CONTRIBUTING.md](CONTRIBUTING.md) (including how to run the tests – no camera needed).

## Credits

- **Windows support and first E-M1 Mark II findings:** [bobczan](https://github.com/bobczan) ([pull request #6](https://github.com/HolmHaensel/omcap/pull/6)): Windows USB through the own PTP layer and libusb, Windows start and OM Workspace paths, the E-M1 Mark II Wi-Fi and USB findings (property table only in shooting mode, card capacity sentinel, extra data behind live view pictures). His tests ran on an E-M1 Mark II under Windows; we have not tested Windows or the Mark II ourselves, and adapted parts of the code after review.
- **Battery smoothing:** the median, moving-average and hysteresis steps in `omcap/battery.py` follow `main_batt.c` from [atx/fenykl](https://github.com/atx/fenykl) (MIT licence), re-written in Python.

- **Camera clock over Wi-Fi:** `Camera.set_clock` sends `set_utctimediff` in playback mode as [joergmlpts/olympus-wifi](https://github.com/joergmlpts/olympus-wifi) (MIT licence) does.
- **Time lapse deflicker:** `omcap/deflicker.py` follows the method of [struffel/simple-deflicker](https://github.com/struffel/simple-deflicker) (MIT licence), written anew in Python.
- **Map:** [Leaflet](https://leafletjs.com) 1.9.4 is bundled unchanged in `omcap/web/vendor/leaflet/` (BSD-2-Clause, licence file alongside). Map tiles © OpenStreetMap contributors, loaded only on click.
- **INDI server:** the protocol handling in `omcap/indi.py` follows the idea of `indi.py` from [n0p/om-tether](https://github.com/n0p/om-tether) (MIT licence), written anew.
- **Photos in the screenshots:** Lake Bohinj, Slovenia, by [Ales Krivec](https://commons.wikimedia.org/wiki/File:Clouds_mirrored_in_a_mountain_lake_%28Unsplash%29.jpg) ([Unsplash](https://unsplash.com/photos/gV-BfIHK1pE)); Milky Way over Silverthorne, USA, by [Nathan Anderson](https://commons.wikimedia.org/wiki/File:Purple_Milky_Way_Silverthorne_%28Unsplash%29.jpg) ([Unsplash](https://unsplash.com/photos/ohx4v80mJm8)). Both [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/), taken from Wikimedia Commons, cropped and shown as the live view.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).
