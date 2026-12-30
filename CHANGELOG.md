# Changelog

What changed for you in each version. ✅ tested on the camera · 🟡 not tested on the camera yet (offline or browser only).
Full notes with test details for 0.8.0 and later: [docs/test-log.md](docs/test-log.md).

## Unreleased

### Fixed
- **Stop could take a picture (USB):** Stop for LIVE TIME and LIVECOMP pressed the shutter button even when no exposure was running, most easily through Claude (MCP), and Disconnect or Quit during a Stop pressed it again. Now the app presses once and asks the camera first whether it exposes (not possible with the libgphoto2 connection); Stop is refused during a movie, a series or while the shutter button is held. Disconnect and Quit wait for the picture of a running Stop. With libgphoto2 a LIVE TIME or LIVECOMP exposure has to be ended on the camera after a failed Stop or an app restart. ✅ (Disconnect and Quit during a Stop: 🟡) (REQ-S02, REQ-F35)
- **Claude (MCP) could not leave Playback** over Wi-Fi: it took Playback itself for "busy". ✅ (REQ-F35)
- **KStars/Ekos over Wi-Fi** could get an old picture as the new one when the card list was not readable for a moment. The app now takes no picture then and says so. An abort before the release is kept (USB and Wi-Fi). 🟡
- **Self-timer over USB:** the app no longer fetches the quick preview with the self-timer, it could be the picture before. The picture comes from the card as usual. ✅
- **Read only over USB without a card:** a picture still in the camera is no longer fetched before the write check. 🟡 (REQ-S02, REQ-F61)
- **Damaged files:** a damaged ORF gives a message in Looks & HSL and AI Denoise instead of no answer; damaged picture data no longer breaks "Copy to computer" with GPS switched on. Same over USB and Wi-Fi. 🟡
- Stricter checks of numbers and file names in requests, of damaged picture data, of the Wi-Fi live view and of two starts at once (series, long exposure, movie). 🟡

## 0.12.3 – 2026-12-30

### Security
- **Phone over `--lan`:** tighter checks for what another device on the network may change and fetch; the copy folder is now chosen only on the computer itself. Same over USB and Wi-Fi. 🟡 (REQ-F47)

## 0.12.2 – 2026-12-30

### Fixed
- **AI Denoise made pictures too soft:** for JPG the strength now follows the noise in the picture, not only the ISO; ORF files are sharpened lightly after denoising (also in "Before" and the 16-bit TIFF). Same over USB and Wi-Fi, it runs on the computer. 🟡 (REQ-F58)

## 0.12.1 – 2026-12-29

### Added
- **Keyboard:** choose the AF target with the arrow keys and focus with Enter; with Star AF the arrows move the star mark. Playback, the picture view, selecting and the calendar work by keyboard. The focus goes into Playback and back to where you were. ✅ AF target (with Single Target)
- **Start page:** short help for USB and Wi-Fi while no camera is found. 🟡
- **Movie mode:** Start / Stop recording is the main button; Take picture is smaller beside it. ✅

### Changed
- **Time lapse movie in Full HD or 4K:** choose the size next to "Deflicker + movie"; Full HD is preset and your choice is remembered. The movie keeps the aspect ratio set for the pictures (4:3: 1440 × 1080 or 2880 × 2160, 16:9: 1920 × 1080 or 3840 × 2160), nothing is cut. Before, it had the full picture size. Runs on the computer, for series taken over USB and Wi-Fi. ✅ over USB and Wi-Fi (one series of 5 each, 4:3)
- **Options** replaces "Customize layout" in the header: camera clock (USB only), GPS, Rotate portrait, Focus tone (Wi-Fi only; over USB the camera beeps itself) and the layout are there now, also on the phone. 🟡
- **Take picture stays on screen:** the live view takes the height that is really left. At 1280×720 to 1440×900 the button was partly or fully below the window. The header fits into one row from 1280 px on over Wi-Fi. ✅
- **Live view size (Wi-Fi):** Size stays in its place when Auto is switched, and shows the size in use. ✅
- **Panorama guide:** the direction is always found by itself. When it is not clear the app asks you to turn back to the last picture; the four arrow buttons are gone. (REQ-F78) ✅ USB, turned to the left; not the "not clear" case
- **Camera gone:** the old picture is greyed out and the message line no longer says "Live view running" ✅. The dot in the header turns red, and Take picture and Start recording are dimmed and send nothing until the camera is back ✅ (Wi-Fi).
- **Screen readers:** messages are read out, chosen buttons say so, every field has a name. 🟡
- **Panorama guide releases by itself:** from the second picture on the app takes the picture when the overlap is right and the camera stands still, one try per place and without the self-timer. The first picture and **Finish and join** stay yours, the shutter button still works. ✅ over USB and Wi-Fi (one series of 3 each) (REQ-F78)
- **Panorama guide, overlap:** the app follows the turn from one live picture to the next, so near objects that move differently from the background (parallax) disturb less. When it is not certain it says "Overlap not clear" and does not release. ✅ over USB and Wi-Fi (REQ-F78) The start hint now names a distance: at least 2 m to the nearest object.
- **Panorama guide over Wi-Fi, focus:** Wi-Fi cannot hold the focus, so the app now says when it jumped so far between two pictures that the panorama changes its sharpness visibly. **Leave out last** then lets you take that picture again; without it the series goes on as before. The limit comes from 34 real picture pairs at 14 mm; the message was seen on the camera once (1.5 m to 0.48 m) ✅ (REQ-F78)
- **Camera clock sets itself:** when the camera connects over USB and its clock is 3 s or more off, the app sets it to the computer's time and says so. On by default; switch it off under **Options**. **USB only** (Wi-Fi cannot read the clock), needs write access. Replaces the question after connecting. ✅ over USB (REQ-F33)
- **GPS in saved pictures is off by default** and the app no longer asks about it after connecting. Switched on once under **Options**, it stays on and works by itself over USB and Wi-Fi. 🟡 (REQ-F67)

### Fixed
- **Space or Enter in the picture view could take a picture:** the keyboard focus stayed on Take picture behind it. ✅
- **Panorama guide over Wi-Fi** could stay at "0 taken, saving…" after a picture when the card held an older Adobe RGB file (name with _). Found on the camera. The new search works there over Wi-Fi (3 pictures) ✅; the case with the older file is checked in the browser only 🟡
- A failed release said "Picture taken: No focus"; it now says "No picture taken". 🟡
- The zoom overview covered mode, shutter speed and aperture. The mode names iAUTO and Movie were cut off in narrow windows. 🟡
- A finished time lapse says so (before: "started" stayed). "1 shots saved" is now "1 shot saved". 🟡
- **Time lapse movie, upright pictures:** a series taken with the camera turned upright no longer lies on its side. 🟡
- **Disconnect stays disconnected:** with a second tab (or the phone) open, that page connected to the camera again a few seconds later. Now no page connects by itself after **Disconnect** until you connect again or restart the app. ✅ over USB, Wi-Fi 🟡
- **Panorama guide over Wi-Fi:** a release that took no picture (mostly: no focus) no longer counts. The guide waits until the file is on the card, says so when none comes, and goes on from the picture before; before, such a series could not be joined. ✅ over Wi-Fi for the first picture of a series (REQ-F78)
- **Panorama guide with RAW only:** joining needs JPGs, but over USB the guide kept releasing with "0 taken, saving…" and said so only at the end. It now asks for a record mode with JPG and does not release before; a record mode changed on the camera is noticed. **USB only:** over Wi-Fi the camera added a JPG to the RAW in our test, so the guide works there. ✅ over USB (REQ-F78)
- **Panorama guide, wrong way:** when you turn back past the last picture, the arrow now points forward along the series; it pointed further back. ✅ over USB (REQ-F78)
- **Panorama, joining:** with a large brightness step between two pictures, the background beside near things could appear twice; the line between near and far is now also looked for on equally bright pictures. Checked with 15 real series on the computer; near things at very different distances can still show a visible edge. 🟡 (REQ-F78)
- **Panorama, doubled edges:** where the line between near and far cuts through a thing, one picture shows its edge twice; the seam now goes around it when that costs nothing elsewhere. The faint vertical brightness step beside a seam is gone. Checked with 17 real series on the computer (USB and Wi-Fi pictures); near things can still show a seam. 🟡 (REQ-F78)

## 0.12.0 – 2026-12-27

### Added
- **Panorama guide in the live view:** press **Panorama**, take the first picture and turn the camera. The app finds the direction, shows the edge of the last picture over the live view and says when the overlap is right; **Finish and join** joins up to 10 pictures on the computer. Brightness and colour are matched, the shooting data of the first picture is kept, the originals stay unchanged. Needs numpy and Pillow (`pip install ".[usb,panorama]"`). ✅ over USB and Wi-Fi with up to 4 pictures, left and right; upright camera, up and down 🟡 (REQ-F78)
  - **USB only:** the focus of the first picture is held (AF mode MF, set back at the end). ✅ Over Wi-Fi the camera focuses for every picture, so a seam can show on near things.
  - A picture counts once the camera has saved it; joining shows a percentage. ✅ over USB, Wi-Fi 🟡
  - A changed lens zoom stops the shutter with a message; over Wi-Fi a picture that stalls while loading is loaded again. 🟡
- **Panoramas shot in the camera's SCN mode** are found in Playback and joined with **Join**, or by themselves with "Join automatically" (off by default). ✅ over USB (one series of 3), Wi-Fi and "Join automatically" 🟡 (REQ-F78)
- **Star AF in Astro Red:** the page turns dark red while Star AF is on, live view and pictures keep their colours. ✅ over USB, Wi-Fi 🟡 (REQ-F24)
- **Camera clock:** the app offers to set a clock that is 3 s or more off (**USB only**: Wi-Fi cannot read the clock); nothing without a click, can be switched off. `POST /api/clock` sets it over both connections. ✅ over USB, Wi-Fi 🟡 (REQ-F33)
- **GPS in saved pictures:** your position goes into the copies on the computer (EXIF and XMP in JPG, `.xmp` next to ORF), the camera is not changed. The picture info shows the place on a map (OpenStreetMap, loaded only after a click). ✅ over USB with a position set by hand; the browser's own location, ORF and Wi-Fi 🟡 (REQ-F40, REQ-F67)
- **Shooting data for pictures on the computer:** also for joined panoramas and without a camera. 🟡 (REQ-F40, REQ-F78)
- **Camera simulator** `em1-capture-sim`: try the app without a camera (Wi-Fi commands, card, live view).

### Experimental
Built and tested offline, never used with a real camera, telescope software or Windows PC. Reports are welcome. All 🟡
- **KStars/Ekos:** `em1-capture-indi` offers the E-M1 as a CCD camera (INDI).
- **Time lapse deflicker:** "Deflicker + movie" evens out brightness jumps and writes an MP4 (needs numpy, imageio, ffmpeg).
- **Astro sessions:** frames sorted into lights, darks, flats and biases, stacked with Siril or DeepSkyStacker; Coach workflows `aurora_session` and `night_series`.
- **Coach:** `critique_last_shot` can use photographi-mcp on the copy on the computer ([docs/mcp.md](docs/mcp.md)).
- **Windows webcam without OBS:** `E-M1 Webcam.bat` with the "DirectShow Softcam" camera.

### Changed
- **USB quick recovery:** when the live view keeps failing, a device reset comes first (0.6–0.7 s instead of 2.6 s). ✅ on a healthy session, a real hang not provoked (REQ-F30)
- **USB:** AF frame and AF state are read every 0.1 s (before 0.6 s). ✅ (REQ-F30)

### Fixed
- **Viewer:** a zoomed picture moves only to its own edges, and the 100 % view ends at the picture. 🟡
- **Viewer:** the GPS position of pictures opened from "On the computer" was not shown. 🟡

## 0.11.0 – 2026-12-16

### Added
- **USB battery icon & percent:** compact battery icon in the top bar (fill level; neutral ≥ 20 %, orange 10–20 %, red < 10 %), with smoothed % and voltage in the tooltip on bodies that expose voltage over USB (2S Li-ion curve, median-5 + EMA + 1 % hysteresis after `fenykl` `main_batt.c`, MIT licence); stock firmware shows coarse icon only; over Wi-Fi the camera reports no battery, so no icon. Percent needs the optional [em1-fwmod](https://github.com/HolmHaensel/em1-fwmod) patch `usb-d0de-vbat`. ✅ on two E-M1 Mark I bodies, patched and stock, including a shot without a card (REQ-F19)
- **USB white balance:** CWB temperature, A–B and G–M compensation (AUTO, 5300K, 7500K, 5500K Flash, One-touch 4; other presets read-only), Keep Warm Color. ✅ with AUTO and CWB (REQ-F10)
- **USB flash:** Red-eye reduction and Manual mode, flash intensity control, manual flash level. ✅ (REQ-F10)
- **Portrait live view:** the picture turns with the camera, with AF targets, grid and zoom; off with "Rotate portrait". The change swings in and is named. Also in the second monitor window, not in the webcam view. ✅ over USB; swing and name, Wi-Fi 🟡 (REQ-F32)

### Fixed
- USB **start with a full card**: connecting no longer waits until the camera has listed every file on the card (with many pictures this took minutes; after formatting it was fast). The app reads the card in the background in short steps, live view and shooting work meanwhile; the page shows "x of y files" and a button to stop. What was read is kept, the next connect goes on from there. Pictures taken during a session go into that cache when the session ends. 🟡 (REQ-F28)
- USB `auto` (macOS default) tries the app's own USB layer three times before it falls back to libgphoto2, which reads the whole card at every connect. 🟡 (REQ-F28)
- USB **Live View Boost**: Off and On1 were swapped (1 = Off, 2 = On1). ✅ (REQ-F24)
- At 390 px a tap on **Stop live view** no longer turns Star AF on. 🟡 (REQ-F24)

### Changed
- Browser tests of the page at 1280 and 390 px, no camera needed. (REQ-Q08)
- README shorter: details moved to `docs/` (setup, image tools, MCP, speed); changelog in short lines, test notes in `docs/test-log.md`.

## 0.10.0 – 2026-12-12

### Added
- **USB Focus BKT:** a plain focus bracketing series next to Focus Stacking, P/A/S/M. ✅ (REQ-F38)
- **USB movie settings:** shooting mode, record mode, frame rate, stabilizer, movie AF. ✅ (REQ-F11)
- **Looks & HSL:** 9 film and B&W looks, filter pills, Contrast / Fade / Grain sliders. 🟡 (REQ-I01)
- **RAW AI Denoise for ORF:** works on the sensor data, 9 s instead of 66 s for 16 MP. 🟡 (REQ-F58)

### Changed
- Looks & HSL: **Fit / 100 %** shows a true 100 % crop for files on the computer. 🟡 (REQ-I01)
- Wi-Fi live view restarts by itself sooner after a drop (about 20 s without frames; before up to 47 s). ✅ (REQ-Q14)
- README: AI Denoise highlighted, screenshots of Looks & HSL, colour rings and art filters.

### Fixed
- RAW denoise: clear error for a broken model instead of a silent fallback. 🟡 (REQ-F58)

## 0.9.0 – 2026-12-06

### Added
- **AI Denoise & Upscale** in the single-frame view and over MCP, only on your computer. 🟡 (REQ-F58)
- **Looks & HSL color wheel editor** beside the picture, with look cards and `COLOR1–3` slots. 🟡 (REQ-I01, REQ-I04)
- **Open with** your photo editor (OM Workspace by default, choice remembered). 🟡 (REQ-F57, REQ-F17)
- **Windows and E-M1 Mark II** support from bobczan (not tested by us). (REQ-G06–G08)
- MCP: `stop_job` ends a running BULB, LIVE TIME or LIVECOMP; live aperture outside A/M. ✅ (REQ-F35, REQ-F31)

### Changed
- Wi-Fi live view back sooner after BULB / LIVE TIME (gap 16–18 s → 12 s). ✅ (REQ-F31)
- USB: card list reload shows shots taken on the body; long-exposure stop returns the new files. ✅ (REQ-F31, REQ-F35)
- Shoot without a card over USB: RAW, self-timer, interval, long exposures and sequential shooting. ✅ (REQ-F61)
- Tidier live view bar: **Display aids ▾**, **More views ▾**, **Open in …** behind ▾. ✅ (REQ-I01, REQ-F16)
- Sharper previews in Looks & HSL and AI Denoise. 🟡 (REQ-I01, REQ-F58)

### Fixed
- The corner picture after **Take picture** opens the single-frame view again. ✅ (REQ-F16, REQ-F56)
- MCP over USB: a busy camera now returns a recovery hint. ✅ (REQ-F35)

## 0.8.2 – 2026-11-30

### Added
- **Focus distance and depth of field** of a shot in the Overall display. (REQ-F75)
- **Electric Zoom** over Wi-Fi for power zoom lenses (e.g. 14–42 EZ). ✅ (REQ-F22)
- Current focal length over USB in the header and Star AF readout. 🟡 (REQ-F08)
- **Colour rings over USB** for Color Creator and Partial Color, where the firmware exposes them. ✅ (REQ-F74, REQ-F42)
- **Star AF by ear:** a tone that rises as the star gets smaller. ✅ USB (REQ-F24)

### Fixed
- USB white balance shows AUTO in Color Creator. ✅ (REQ-F74)

## 0.8.1 – 2026-11-26

### Added
- **MCP actions show on the page:** the control looks pressed, plus a list of the last 10 actions. 🟡 (REQ-F35)
- Settings changed by MCP or another page appear within about 2 s. ✅ (REQ-F35)
- Partial Color: drag around the ring, the camera follows live. 🟡 (REQ-F42)
- HSL over USB: JPG in 2.1 s, ORF + 16-bit TIFF in 2.6 s. ✅ (REQ-I01, REQ-I04)

### Changed
- Wi-Fi zoom stays sharp while focusing. 🟡 (REQ-F55)
- Tests tidied, suite 15.5 → 13.9 s. (REQ-Q10)

### Fixed
- Wi-Fi: outer AF grid fields focus where tapped. ✅ (REQ-F04)

## 0.8.0 – 2026-11-24

### Added
- **AI Photo Coach (MCP):** read-only tools and coach prompts, then full control in opt-in safety tiers. ✅ (REQ-F35)
- **Wish in words → settings plan**, with a verdict on the attached lens. ✅ USB (REQ-F35)
- **Star AF:** live star-size focus aid, USB Auto Star AF with Focus Lock, Live View Boost. ✅ (REQ-F24)

### Changed
- USB mode dial shows in under 1 s, without a reconnect. ✅ (REQ-F30)
- USB Focus Stacking sets itself up and waits while the camera merges. ✅ (REQ-F69)
- Quit and Open in OM Workspace only on the computer, not on a phone. (REQ-Q10)
- README easier to read; all details moved to FEATURES.md.

### Fixed
- Disconnect during a request answers "Not connected" instead of an error.

<details>
<summary>0.1.0 – 0.7.9 (2026-11-09 to 2026-11-22)</summary>

## 0.7.9 – 2026-11-22

- Save to: click the Folder field for the folder dialog; one "Copy to computer" switch; short path; HSL hint (REQ-F62). USB-tested.
- USB without a card: pictures go straight to the computer; Focus Stacking and REC hidden (REQ-F61). USB-tested.
- USB: card change detected after reconnect (REQ-F61). USB-tested.
- USB: camera JPEG shown right after the shot (REQ-F60). USB-tested once.
- AF 9×9 grid in its real size, read from the camera; Wi-Fi outer fields focus at the touch-frame edge (REQ-F04). Tested.
- USB: Press halfway shows the real focus point (REQ-F34). Tested.
- Wi-Fi: focus tone for tap focus (REQ-F59). Tested.
- Wi-Fi zoom: sharp size on focus, Auto size on the computer too (REQ-F55). Tested.
- Wi-Fi: clear messages while Press halfway is held (REQ-F55). Tested.
- USB connect: waits for a busy camera instead of falling back (REQ-F61).

## 0.7.8 – 2026-11-21

Smooth zoom: over USB the camera's own Zoom AF (×3–×14) with drag, wheel and pinch, over Wi-Fi a smooth screen zoom; peaking that follows the focus ring; Erase over USB; Partial Color ring; Focus Stacking flag over USB.

- Wi-Fi smooth zoom (REQ-F55): wheel, trackpad and pinch zoom 1×–4× about the pointer, drag pans, an overview map shows the view; on a phone the live view gets sharper while zoomed. No camera command.
- USB smooth zoom (REQ-F54): zoom control 1× and ×3/×5/×7/×10/×14 (the camera's Zoom AF); drag, wheel and pinch move the crop, a click focuses (click focus not camera-tested; no AF with Four Thirds lenses while zoomed, manual p.56). Not offered while the camera is busy. Several open pages no longer fight over the zoom. Crop geometry measured on the camera.
- USB AF grid and tapped AF target were wrong after Zoom AF; both are right now (REQ-F54).
- Peaking reacts to the focus ring again (REQ-F52). Over Wi-Fi it needs a live view size of 640×480 or more.
- USB battery shows a rough level ("high" / "half or less") instead of a misleading percentage. It is the body battery: with an HLD-7 battery grip in use its charge is not reported over USB. Wi-Fi shows none, its value was not the battery (REQ-F19).
- USB Focus Stacking also sets the camera's stacking flag; camera-tested 2026-11-16, 8 frames plus the merged JPG (REQ-F38).
- Partial Color as a colour ring in the super control panel, Wi-Fi only; camera-checked (REQ-F42).
- After a Wi-Fi drop the app shows "Camera not found" and restarts the live view by itself; message camera-tested; the restart was seen working once on 2026-11-15, but only after 47 s (wait to be shortened) (REQ-Q14).
- Phone over Wi-Fi starts the live view at 800×600 at most (about 21 fps) (REQ-F45).
- Live view status line shows the displayed fps and "libgphoto2" on the slower USB fallback (REQ-F51).
- Playback: Erase deletes selected pictures over USB (JPG and ORF, confirm first, needs `--allow-write`); camera-tested 2026-11-15 with the own USB layer (libgphoto2 fallback untested). Not available over Wi-Fi (REQ-F50).
- Playback on a phone: pinch out of 5×5 opens Calendar display and back (REQ-F48).
- Faster, steadier live view: the next frame is requested while one decodes (USB 1024×768 29.9 fps, Wi-Fi 640×480 29.8 fps); webcam and second-monitor windows use the same loop and recover after a bad frame or reconnect; no "Broken pipe" log noise (REQ-Q13).
- README rewritten for easier reading; speed tables updated with the 2026-11-15 measurements (USB 30 fps up to 1024×768; Wi-Fi 640×480 30 fps, 800×600 about 21, 1024×768 about 12, 1280×960 about 8).

## 0.7.7 – 2026-11-15

A steadier USB connection and a cleaner phone view.

- USB: the connect log line gives the time of each step; measured 2026-11-15: session 0.3–0.7 s, card index 0.1 s, PC control about 5 s (the camera's own time) (REQ-Q12).
- Two connect requests at once (auto-connect plus a click, or two tabs) make one connection; Disconnect during a slow connect waits for it. Camera-tested over USB 2026-11-15; Wi-Fi not tried (REQ-Q12).
- Level gauge right after connecting: no failed request and no false "Level ✓". Camera-tested 2026-11-15 (REQ-F23).
- USB: a vanished camera (cable pulled, switched off) no longer makes the app rebuild the session in a loop, which blocked other apps. It shows "Camera not found. Is the cable plugged in?" and reconnects by itself, retrying after 5, 10 … 60 s. Camera-tested 2026-11-15: live view back about 9 s after plugging in (REQ-Q11).
- Phone view (REQ-F49): the app picks the live view size itself (Wi-Fi adaptive, USB 1024×768) and hides the second-monitor and webcam windows. Tried on an iPhone 2026-11-15.

## 0.7.6 – 2026-11-14

Playback on a phone: pinch to zoom, swipe between pictures, pinch for the Index display size.

- Single-frame view: pinch zooms up to 6×, one finger pans, double tap toggles 1× / 2.5×, a sideways swipe or wheel shows the next or previous picture. Swipe tried 2026-11-14 (REQ-F48).
- Index display on a phone: pinch changes the grid (S 5×5, M 3×3, L 2×2). Tried on an iPhone 2026-11-14 (REQ-F48).
- Calendar display on a phone: the badge shows only the number of shots, so the day stays visible (REQ-F48).
- The **Phone** button (with `--lan`) is also on the start screen (REQ-F47).
- Turning the phone resets a leftover page zoom and redraws the level gauge; the rotation fix is not confirmed yet (REQ-F48).

## 0.7.5 – 2026-11-14

The app on a phone, a start screen that connects by itself, and a live view size that follows the phone.

- Wi-Fi on phone width: the live view size starts to fit the screen and steps down one size when frames come too slowly (under 12 fps or over 18 % lost for 4 s); a chip "Auto · 800×600" shows it. Camera-tested at phone width 2026-11-14 (800×600 → 640×480, 27–30 fps); the 4 s wait is not camera-tested yet. Desktop and USB keep the manual size (REQ-F45).
- Start screen connects by itself to the connection used last time after a 2 s countdown ("Stay here" stops it). Camera-tested over Wi-Fi 2026-11-14; USB not tested (REQ-F46).
- Open the app on a phone (start with `--lan`): the **Phone** button shows a QR code; the phone gets a key that is new at every start (cookie, 12 hours), other devices see only a note. Tried with a phone 2026-11-14 over Wi-Fi (REQ-F47).

## 0.7.4 – 2026-11-14

- Level gauge feedback (USB): within 0.3° of level the line turns green and a chip says "Level ✓"; an optional sound (off by default). "Hold angle" keeps the current horizon and tilt as target for repeat shots and shows the deviation until "Clear angle". Tried by the user 2026-11-14 (REQ-F44).

## 0.7.3 – 2026-11-14

- USB level gauge: the live view shows the camera's tilt ("Horizon" and "Tilt" as in the manual, p.37), read live under PC control and polled every 0.15 s while shown; live view stays at 30 fps. Own PTP layer only, not over Wi-Fi (no tilt in its data). Off by default, switch "Level gauge". Camera-tested 2026-11-14 (REQ-F23).

## 0.7.2 – 2026-11-14

- AF frame on tap without the grid: with "Show AF targets" off a tap still shows the chosen frame for about 4 s (white focusing, green in focus, red no focus). Camera-tested over Wi-Fi 2026-11-14, tried over USB the same day (REQ-F41).
- ISO AUTO over Wi-Fi: the ISO the camera picks now shows small under AUTO ("now 800"), not in Movie mode. Not over USB (no live value). Camera-tested over Wi-Fi 2026-11-14 (REQ-F29).
- Wi-Fi smoke test of the 0.7 page 2026-11-14: live view 19 fps without gaps, tap focus, shutter blackout, Take picture with the last-shot picture.

## 0.7.1 – 2026-11-14

Fixes in the browser page found while using 0.7.0.

- Calendar display: the day is large and bold, the number of shots a yellow badge.
- HSL window grows with the before/after picture; the comparison is a line with a handle in the picture. Camera-tested 2026-11-14.
- No ghost copy of the picture when dragging in the live view or the HSL comparison.
- INFO button in the single-frame view cycles Overall display, Simplified display, Image only.
- Live view off: the picture area turns dark instead of keeping the last frame.
- The live view overlay is switched off for now (a guide picture was mistaken for a multiple exposure); it returns as a real multiple exposure (REQ-F43).

## 0.7.0 – 2026-11-14

Faster USB, closer to Wi-Fi: the app's own PTP layer, USB settings, focus ring, movie and Focus Stacking over USB, and live view and focus fixes found at the camera.

### USB backend and performance
- New USB backend on the app's own PTP layer (`omcap/ptp.py`) with a gphoto2-compatible shim. Option `--usb-backend auto|ptp|gphoto2`: `auto` (default on macOS) uses the PTP layer and falls back to libgphoto2; elsewhere libgphoto2 stays the default. Camera-tested on macOS 2026-11-13 (REQ-F28).
- Card index with a disk cache: about 2950 files take 44.8 s on the first connect and 6.9–9.2 s later (libgphoto2: about 9 s plus a 51–72 s index in the background).
- Measured: live view 1024×768 at 19.5–26.4 fps (libgphoto2 14–20.6), 1280×960 at 15 fps without the self-built libgphoto2 (REQ-F36); tap focus 0.4–0.6 s (libgphoto2 1.3–1.5 s); Take picture 4.5–4.8 s.
- Fix: USB live view stayed black after the camera was switched off and on; the PTP layer now sets 1024×768 when the live view size is 0. Camera-tested 2026-11-13 (REQ-F28).
- Fix: USB live view went black for seconds after a shot or a written setting because the camera's mode-dial event came late; the event now counts only 6 s after a command. Camera-tested 2026-11-13 (REQ-F30).
- Fix: USB focus said "In focus" when the camera had not focused. The app now reads the camera's own focus result, answers "no focus" at once and Take picture in S-AF answers after about 1 s instead of 20 s (REQ-F34).
- Main live view fetches one frame per request instead of MJPEG, which could stay black after a hiccup; the `?view=` windows (webcam, OBS) keep MJPEG. Camera-tested over USB 2026-11-13, not yet over Wi-Fi.
- Camera-tested with the PTP backend: BULB, LIVE TIME, LIVECOMP (REQ-F31), mode dial (REQ-F30), interval shooting, AE bracketing and a full browser session. Not tested: Linux.

### Shooting and settings
- The last-shot picture fades out after 6 s; a red "No focus" chip shows for 4 s when AF fails (Wi-Fi after a tap only) (REQ-F34).
- Shutter blackout: Take picture shows a short black frame (about 0.18 s) over the live view, USB and Wi-Fi (REQ-F39).
- Fix: clicking the last-shot picture opened no single-frame view. Camera-tested 2026-11-13.
- USB Focus Stacking: On/Off in the LV super control panel, P/A/S/M only (manual p.82, 174); the camera switches by itself to Silent Sequential H, electronic shutter and flash off, and Take picture waits for the merged picture. Camera-tested 2026-11-13: 16 frames plus the merged JPG in 17.7 s. Drive, Flash and AE bracketing are hidden while it is on (not camera-tested). Not over Wi-Fi (REQ-F38).
- USB movie recording: Start/Stop presses the camera's REC button, so it records in every shooting mode (manual p.26), not only Movie mode. PHOTO STORY and some SCN modes read as P, so the camera does not record there although the button shows. Camera-tested 2026-11-13. Movie settings over USB not yet (REQ-F37).
- USB focus ring (MF): Near 3/2/1 and Far 1/2/3 in the AF section, shown with AF mode MF or S-AF+MF. Camera-tested 2026-11-13, about 0.1 s per step. Not over Wi-Fi (REQ-F28).
- USB LV super control panel: AF mode, Metering mode, Flash mode, Record mode, Aspect ratio, Image stabilizer, Face priority, only in P/A/S/M (manual p.24). Read and write tested 2026-11-13. Not over Wi-Fi (REQ-F10).
- USB: fractional shutter speeds, ISO AUTO/LOW, read-only flags and the lens-limited aperture list are named like on the camera (REQ-F10); Take picture focuses on the tapped AF field (REQ-F34).

### App and docs
- CI: the Python 3.9 job runs on `ubuntu-24.04`; `main` was red since 0.6.0 (REQ-Q08).
- The app releases the camera when stopped with Ctrl+C or `kill`.
- README: USB on Linux works over libgphoto2 (not tested); a user runs the app with a PEN-F (REQ-G08).
- 182 offline tests pass (2026-11-14); CI green on Ubuntu 24.04 (Python 3.9, 3.12) and macOS (3.12).

### Not in 0.7 (moved to 0.7.x / 0.8)
- Camera changes without rebuilding the USB session, `getrecview` over Wi-Fi, capture target over USB, flash compensation, movie settings over USB, Focus BKT without stacking.

### Known issues
- Single-frame live view not yet tested over Wi-Fi.
- Focus Stacking: hiding Drive, Flash and AE BKT, and refusing it at BULB / LIVE TIME / LIVECOMP, not camera-tested.
- A touch AF target set on the camera monitor overrides the app's AF field.
- USB movie: the app does not check that the camera really records.
- LIVECOMP: a stop press 4–8 s after the start is ignored by the camera; the app does not show that the exposure still runs.
- Mode dial over USB: each turn rebuilds the session (8–10 s).
- Wi-Fi drops out on the Mac now and then; once "No route to host" from the launcher (Local Network permission suspected).
- USB with libgphoto2 (Linux): live view pauses up to about 70 s while the card list is read.
- USB, All Targets + Halfway: the green AF field may not match the camera's focus.
- A lens change is only noticed with the next photo.

## 0.6.0 – 2026-11-13

- Wi-Fi Take picture uses `exec_takemotion` with the tapped AF point: the live view keeps running and a shot takes 1.2–1.5 s instead of about 7 s. Long exposures, self-timer and Movie mode keep the old route (REQ-F34). Camera-tested.
- USB: LIVE TIME is recognised when libgphoto2 reports a raw fraction; "Off" in the M-mode quick select falls back to 1/60 s. Camera-tested over USB (REQ-F31).
- Single-frame view: "Open in OM Workspace" (only when installed) opens the ORF, otherwise the JPG (REQ-F17).
- Playback thumbnails open the single-frame view; Playback lies above the shutter bar in narrow windows (REQ-F27).
- USB live view size choice up to 1280×960 with libgphoto2 2.5.34.1 or later; measured 13.8 fps (REQ-F36).
- CI on GitHub: offline tests on every push and pull request (Ubuntu with Python 3.9 and 3.12, macOS 3.12) (REQ-Q08).
- "Quit E-M1 Capture" button (second click confirms) (REQ-Q10).
- Clearer messages: second start says how to stop the running app, USB connect failure says what to check, missing gphoto2 says how to install it; README has a "Stop" section.
- USB live view: fixed a stall after connecting; the mode-dial check runs every 3 s. Measured 14.3 fps, Take picture 4.7–5.3 s.
- Controls appear only in the shooting modes where the camera allows them (manual logic); in Movie mode the exposure controls follow the movie exposure mode (manual p.71).
- USB: turning the mode dial is detected and the app rebuilds the session by itself; iAUTO, ART, SCN and PHOTO STORY show as P (REQ-F30).
- M mode: quick select BULB / LIVE TIME / LIVECOMP and Off. Camera-tested on Wi-Fi and USB (REQ-F31).
- The "not running" hint names the command that works in every installation.

## 0.5.0 – 2026-11-12

- Wi-Fi live view reads the camera's RTP extension data (`GET /api/lvext`): free shots, AF result, shutter speed, aperture, exposure compensation, ISO and focal length; no level gauge or face frames (REQ-F29).
- Faster start: the card list is saved on the computer and shown at once, the camera's list follows. Wi-Fi measured: live view after 1.7 s instead of 10 s (REQ-F27).
- Turn off camera and Reset Share Order ask for a second click on the page, because embedded browsers suppress browser dialogs.
- Wi-Fi after Take picture: only the newest folder is read, and the next picture is asked by its DCF name. Measured: picture in the index 8.4 s after the click instead of 24 s (REQ-F16, REQ-F27).
- USB: the saved card list shows while the camera reads its index (about 1 min) and the camera list loads by itself (REQ-F27).
- `--timing` prints every request with its duration.
- Wi-Fi: live view start retries on a 520 right after switching to shooting mode; the header shows battery, free shots and focal length, and the value strip the ISO and exposure the camera uses in auto modes (REQ-F29).

## 0.4.0 – 2026-11-11

- New design (REQ-D01, REQ-D03): dark theme with tokens from `design/tokens.css`, header chips, live view with value strip, focus status chip and histogram, toolbar with toggle chips under the image, LV super control panel with mode control and value tiles, shutter block with self-timer control; functions a connection cannot do are hidden; disabled with a reason only in read-only mode (REQ-G02); phone layouts and 44 px touch targets.
- Playback (REQ-F27): Index display grouped by day (S/M/L, multi-select to save), Calendar display, optional shooting data line on thumbnails.
- Picture information (REQ-F26): single-frame view with the INFO cycle (Image only / Simplified display / Overall display with histogram and shooting data, Fit / 100 %); new `GET /api/exif` (codes, translated in the page); over USB each JPG is read from the card only once and the info starts on Image only.
- Back to the start screen when the session is gone (409).
- USB: `/store_…/DCIM` path check on file access (REQ-F26).
- iAUTO detected from EXIF program 5; no "0.0 MB" size shown.
- Live view and Take picture are always visible together (REQ-D02).
- USB: shooting data on thumbnails and in Index display, read from the first bytes of each JPG (REQ-F26).

## 0.3.0 – 2026-11-11

- Webcam (OBS) button next to Second monitor: opens the webcam view and copies its link to the clipboard (REQ-D05).
- Save to: choose the folder on the computer and the file naming (original / date_time_original / prefix + original); stored in `omcap-settings.json` in the data folder; never overwrites (REQ-F17).
- HSL in the web app (USB and Wi-Fi): HSL button per computer file and in the single-frame view, preset dialog with before/after slider, results in `out/hsl/`, optional auto-apply when saving to the computer (REQ-I01, REQ-I04).
- Wi-Fi: the last shot appears reliably; the app waits up to a minute for the camera's card list (REQ-F16).
- Tested with the camera over Wi-Fi (webcam link, save folder and naming, HSL).

## 0.2.1 – 2026-11-10

- Easy start: double-click `E-M1 Capture.command` (macOS) or `E-M1 Capture.bat` (Windows, Wi-Fi only, untested); the browser opens by itself (`--no-browser` to skip).
- Starting a second time no longer fails with "Address already in use": it opens the browser and says the app is already running; another program on the port gets a hint to use `--port`.
- Clear message with the start command instead of "Failed to fetch" when the app is not running, also under the USB/Wi-Fi choice when `index.html` was opened as a file.
- The tapped AF field is marked at once while the camera focuses (Wi-Fi and USB).
- README: everyday start and stop, offline use.

## 0.2.0 – 2026-11-09

- Header shows free card space (Wi-Fi and USB) and battery level (USB); read-only camera settings Anti-Shock, Silent, Noise Reduct., BULB/TIME Timer and Digital Tele-converter under the LV super control panel (Wi-Fi).
- Playback over Wi-Fi: Share Order filter with count, Save all to computer and Reset Share Order; movie length in the single-frame view.
- Wi-Fi: Turn off camera button in the header (`exec_pwoff`, with confirmation); returns to the start screen.
- Live view aids computed in the browser: Histogram (luma, optional RGB), Highlight&Shadow warning and Peaking with color choice.
- Software HSL colour profiles modelled on the PEN-F COLOR dial (`omcap.hsl`: 12 sectors, H/S/L −7…+7, 3 slots, CLI for ORF/JPG).
- Self-timer (Off / 2 s / 12 s) next to Take picture with a countdown over the live view; click again to cancel.
- Last shot thumbnail in the live view corner after Take picture (click opens the single-frame view; Wi-Fi and USB).
- Webcam view `/?view=webcam` (live image only, black background, optional `&w=&h=`) for an OBS Browser Source; README section "Use as webcam (OBS)".

- USB: card index read after connecting (first picture fast), AF grid and focus position in the right grid, lens name, picture list loads automatically, "P Program / iAUTO" (the camera reports both as P), live view no longer drops during AF.
- Code comments in English for contributors; read-only USB property listener `tools/usb_props.py`.

### Known issues
- USB, All Targets + Press halfway: the green AF field may not match where the camera focused.

## 0.1.0 – first release

First public version of E-M1 Capture for the Olympus OM-D E-M1 Mark I (firmware 4.6).

- Wi-Fi (OI.Share protocol 2.60) and USB (libgphoto2) from one start screen; shows the detected camera.
- Live view with size choice (Wi-Fi), zoom, Displayed Grid, overlay and a second monitor window.
- 9×9 AF grid: click to focus; Wi-Fi reports the AF target from `assignafframe`.
- Shutter button: Take picture and Press halfway (take a picture with the held focus).
- LV super control panel from the camera's settings list; aperture limited to the attached lens (EXIF).
- Movie over Wi-Fi: Start/Stop recording, Recording time, movie shooting mode P/A/S/M, Record mode shown.
- Playback with Index display, Calendar display and single-frame view; previews load in two stages
  (thumbnail, then medium size in playback mode), with disk and browser cache.
- Save to card only or card and computer; previews use the JPG of a shot when there is one.
- English interface with a translation table for further languages.

</details>
