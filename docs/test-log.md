# Test log

Full change notes with test details (camera body, lens, connection, date, measurements) for 0.8.0 and later.
Short version: [CHANGELOG.md](../CHANGELOG.md).

## Unreleased

- Sync suggestions after connecting (REQ-F33, REQ-F67; build `d1c1ab8`). Camera-tested 2026-12-21, body 2, USB, mode M: the camera clock read gave 0 s difference and no clock suggestion appeared; the location suggestion appeared, Turn on, Not now and the two options worked. With the camera clock set 2 min back on purpose, the suggestion showed "2 min behind", Set clock brought it back (read back with gphoto2: same second). Not tested: browser geolocation (denied in the test browser), Wi-Fi.
- Camera clock and GPS tag (REQ-F33, REQ-F67; build `5974704`). Camera-tested 2026-12-21, body 2, USB, mode M, M.14-42 EZ: `POST /api/clock` took the camera from 25 s behind the computer to within 1 s (read back with gphoto2). GPS: a card JPG saved to the computer got the position, Location row and map shown in the viewer; position posted by hand (test coordinates). Then one release from the app (JPG, saved to the computer): EXIF time 22:26:45 matched the computer to the second, GPS tag readable by macOS. Not tested: browser geolocation (denied in the test browser), ORF, Wi-Fi.
- USB quick recovery: Device Reset 0x66 + OpenSession, PC control and poll lists checked, before the full rebuild (REQ-F30). Camera-tested 2026-12-18, body 2, USB, live view running: 3 resets 0.62–0.72 s each, live view and both polls go on (fps 15 → 30 after the reset, cause open); full rebuild for comparison 2.64 s. Not tested: a real wedged pipe.
- USB light poll 0x948B/0x948A every 0.1 s next to the 0.6 s change poll (REQ-F30). Camera-tested 2026-12-18, body 2, USB: ~8 polls/s, median ~8 ms; AF state follows half presses (d084 7 → 1 → 2 → 7, d05c 1 with frame); A/B with 14 half presses each: live view fps the same with and without the light poll. Not tested: AF failure, other AF modes, the other 11 light codes; Wi-Fi has no equivalent.
- Fix: USB Live View Boost value names: 1 = Off, 2 = On1, 3 = On2 (Off and On1 were swapped, REQ-F24). Seen 2026-12-14 on body 2 on D0E7 (M row) in the manufacturer software; P/A/S row `d0ea` camera-tested in the app 2026-12-14 (body 2, USB, A, 14-42 mm, exposure comp -3: live view median luma 149 with On1, 25 with Off); On2 not re-tested.
- Tests: browser tests of the page in Chromium at 1280 and 390 px against a simulated server (`tests/ui`, own CI workflow, no camera); found that the Star AF checkbox covers Stop live view at 390 px (REQ-Q08).
- Fix: at 390 px a tap on "Stop live view" no longer turns Star AF on instead (the hidden checkbox stays inside its button, REQ-F24).

## 0.10.0 – 2026-12-12

- Looks & HSL: **Fit / 100 %** now switches local files to a true 100 % centre crop preview (`480 × 360`, Before and After synced, matching AI Denoise; card-only shots keep synced CSS zoom); grain cell size matches the saved file (same size, not the same pattern), the first 100 % on a RAW decodes the full image once and takes a few seconds, and a big image arriving while the RAW "before" is shown no longer replaces it. Browser-tested without camera 2026-12-12 at 1280 and 390 px (REQ-I01).
- USB Focus BKT (`focusbkt`, REQ-F38): plain Focus BKT series without in-camera stacking (`d0a6=1`, `d0cb=1`, `d0ce=2`) now available alongside Focus Stacking in P/A/S/M (LV super control panel & MCP; hidden on bodies without `d0ce` or without a card; hides long exposures and app AE BKT while On, flash/drive follow the camera's writable flag; collects full series events). Camera-tested 2026-12-12 over USB on body 2 (14-42 EZ, mode P): On/Off, Stacking ↔ BKT, 12 of 12 shots arrived, refused without a card, body AE BKT kept on Off; A/S/M and flash in A/S/M not tested.
- Wi-Fi live view reconnect after a drop shortened (`REQ-Q14`): stall threshold 5 → 3 s, watchdog check 2 → 1 s, backoff 2…30 s (without adding stall time after a failed restart), backoff resets when a lost camera answers again, and a transient HTTP 520 on `switch_cammode` retries once after 0.5 s (outside the long-exposure noise-reduction window; a 520 on the `get_connectmode` probe stays passive). Camera-tested 2026-12-12 over Wi-Fi on body 2 (M.14-42 EZ): after a Mac Wi-Fi drop of about 8 s the message came 6.6 s after the last frame and the live view restarted by itself (20 s without frames), no clicks, no frame gap during settings writes and the card list; body-started exposure and Playback not tested (the Wi-Fi screen blocks the body buttons).
- Looks & HSL: 9 film and B&W looks, filter pills (All / Film / Monochrome / Look / My looks), Contrast, Fade and Grain sliders saved with own looks and `COLOR1–3` slots; B&W looks remove all colour. Offline-tested, browser-tested without camera 2026-12-11 (REQ-I01).
- USB movie settings (REQ-F11): Shooting mode, Record mode, Frame rate (24p/25p/30p), Image stabilizer, AF mode (Movie), also in MCP; AF Area and grid follow the movie AF mode, focus ring (MF) hidden in Movie until camera-tested; read-only test 2026-12-08 OK; writes camera-tested 2026-12-11 over USB (each value shown on the body, rows hidden in P); not tested while recording.
- AI Denoise: ORF files are now denoised on the RAW sensor data (RawNIND model from darktable-ai, new entry in the model download; JPG keeps DRUNet). 9 s instead of 66 s for 16 MP on an Apple M5; offline-tested, panel browser-tested without camera 2026-12-07, real model download tested without camera 2026-12-07 (REQ-F58).
- RAW denoise: clear error with pip hint for a broken or wrong model (no silent DRUNet fallback); the 100 % crop is cached per file and strength; no sigma for RAW; a re-downloaded model replaces the cached one (REQ-F58, offline-tested).
- README: AI Denoise & Upscale highlighted with local processing and measured times (docs only, REQ-F58).
- README: screenshot of the film and B&W looks (docs only, REQ-I01).
- README: screenshots of Looks & HSL, the HSL color wheel, AI Denoise, the Pop Art art filter and the Partial Color and Color Creator rings (docs only).

## 0.9.0 – 2026-12-06

- Viewer: **Fit / 100 %** keeps the Before/After divider in Looks & HSL and AI Denoise (REQ-I01, REQ-F58; browser-tested without camera, card-only AI untested).
- Wi-Fi: after a BULB/LIVE TIME stop the live view restarts every second during noise reduction (8 s + 1.2 x exposure); gap after a 3 s BULB 16-18 s -> 12 s (REQ-F31; Wi-Fi-tested 2026-12-06).
- USB: every full card listing, Playback **Reload** and MCP `list_card_images(fresh=true)` reload the PTP card index, so body and long-exposure shots appear; `last_shot` follows the newest card JPG (REQ-F31, REQ-F35; USB-tested 2026-12-06).
- USB long exposure stop returns `new_files`, corner picture and auto-copy; it waits for noise reduction (8 s + 1.2 x exposure, max 60 s); a second stop meanwhile is ignored (REQ-F31; USB-tested 2026-12-06).
- MCP `camera_settings` (REQ-F35): outside A/M, `focalvalue` carries `aperture_live` (Wi-Fi live view) and a note when no fresh live view runs (camera-tested over Wi-Fi in P 2026-12-06: f/3.5 as on the display; other modes untested).
- MCP `camera_configure` over USB: when the camera answers Device Busy (0x2019, e.g. LIVECOMP still running) the answer carries a recovery hint (camera-tested over USB 2026-12-06, REQ-F35).
- MCP `camera_shoot stop_job` also ends a running BULB, LIVE TIME or LIVECOMP that the app started and returns `new_files`; a merely prepared LIVECOMP needs `long_exposure` step `stop` (REQ-F35, REQ-F31; USB- and Wi-Fi-tested 2026-12-06).
- AI Denoise RAW read only (HSL path unchanged) uses a fixed gain 2.5× (+1.32 EV), offline-checked against the camera JPG, not camera-tested; the noise profile was measured unlifted, so sigma may under-predict lifted RAW noise at ISO 800/1600 (REQ-F58).
- Looks & HSL: RAW **Brightness like camera JPG** follows and updates auto-HSL when enabled, otherwise keeps the saved user choice (offline-tested, REQ-I01).
- UI tidy-up (layout only): Info on / Info minimal / Info off (manual p.62), **Pick color** only on the Color tab, **Open in …** behind ▾ next to Save to computer, **Display aids ▾** and **More views ▾** in the live view bar (REQ-I01, REQ-F16; USB-tested 2026-12-06, Wi-Fi and phone layout not checked).
- MCP over USB without a card: `camera_shoot` shot (A), BULB about 2 s and `interval` 3 x 5 s (M) camera-tested 2026-12-06 (build main f7ba0b4, M.14-42mm); each saved JPG+ORF to the computer (REQ-F35, REQ-F61).
- MCP `camera_shoot long_exposure` over Wi-Fi with a card, camera-tested 2026-12-06 (body 2, M): BULB and LIVE TIME save to the card, LIVECOMP starts and stops but saves no file (REQ-F35, REQ-F31).
- MCP over USB with a card (body 2): BULB, LIVE TIME, LIVECOMP, `interval` and `bracket` camera-tested 2026-12-06; `movie` and `card_erase` offline-tested only (REQ-F35, REQ-F31).
- Locked card over USB (REQ-F61): the camera accepts the release without an error code or event, no file arrives and the app times out after 20 s with its generic message; no code change (retested 2026-12-06).
- Shoot without a card over USB (REQ-F61): RAW only, self-timer, held half press, interval, BULB/LIVE TIME/LIVECOMP stop and Sequential L/H camera-tested 2026-12-06 (body 2); over Wi-Fi the camera refuses a connection without a card.
- Live view corner picture after **Take picture** opens the single-frame view again, also without a card entry yet or for a JPG saved on the computer (REQ-F16, REQ-F56; USB-tested 2026-12-03 and 2026-12-06).
- AI Denoise panel: the model download box is hidden until needed, and a picture that is only on the card waits and retries instead of giving up silently (REQ-F58; offline-tested).
- Viewer previews (Looks & HSL, AI Denoise) were soft: the preview was shrunk by dropping pixels (aliasing) and always 960 px wide. Now Lanczos and as wide as the picture area in device pixels (960–1600 px). Browser-tested without camera 2026-12-06 (REQ-I01, REQ-F58).
- Playback & **On the computer**: **Open with** external photo editor, menu label **Open in …**: OM Workspace default, free choice of installed editors from an allowlist, remembered in `omcap-settings.json` (REQ-F57, REQ-F17; offline-tested, camera test pending).
- AI Denoise & Upscale in the single-frame view and MCP `playback` `ai`/`ai_status` (REQ-F58): E-M1 ISO noise profile (strength 50/75/100, default 75), optional DRUNet/SPAN ONNX via Download button (SHA-256 checked) or built-in fallback, 2×/4× up to 70 MP, before/after divider, saves only to `out/ai/`; offline- and browser-tested without camera 2026-12-06, card-only pictures untested (follow-up parked).
- Windows and E-M1 Mark II support from PR #6 (bobczan), without its interface part (REQ-G06, REQ-G07, REQ-G08): Windows and Mark II not tested by us; Mark I over USB on macOS camera-tested 2026-12-03, Wi-Fi not tested.
- Looks & HSL editor integrated into the single-frame viewer: side panel, synced zoom, inline preview, auto-save of the original on Apply, local files from **On the computer** (REQ-I01, REQ-I04; browser-tested without camera 2026-12-06, camera test pending).
- Looks & HSL color wheel: look cards, intensity, 12-sector wheel (H/S/L −7…+7, All, Undo/Redo, LCh eyedropper), `COLOR1–3` slots, My looks, RAW "Brightness like camera JPG", MCP `hsl_auto` `intensity`/`auto_bright` (REQ-I01, REQ-I04; browser-tested without camera 2026-12-06, camera test pending).

## 0.8.2 – 2026-11-30

- Playback **Overall display**: focus distance and depth of field of the shot, read from the Olympus MakerNote FocusInfo (`0x2050`, tag `0x0305`, centimetres; infinity shown as ∞, then the near limit is the hyperfocal distance; values under 1 m in cm) with the shot's focal length and aperture (circle of confusion 0.015 mm, as ExifTool). Read-only, same on USB and Wi-Fi; not shown when the lens records no distance (REQ-F75).
- Wi-Fi: **Electric Zoom** for power zoom lenses (hold W − / T +, release to stop; W| / |T to an end), with a server safety stop (10 s, retried; the page warns if it fails); a tap-focus frame is released before zooming; hidden after repeated refusals; no USB command on the E-M1 Mark I (REQ-F22). Camera-tested 2026-11-29 on the 14–42 EZ; USB focal length with live view running camera-tested 2026-11-30; Movie mode and zoom after a tap-focus camera-tested 2026-11-30; not yet tried in ART mode or with prime lenses.
- USB: current focal length read via PTP `GetDevicePropValue` (`0x1015`) on `d04a` (throttled so the live view loop is not slowed) and shown in the header and Star AF hyperfocal readout alongside Wi-Fi (display only, no USB zoom; own PTP backend, REQ-F08). Offline-tested; live ring movement during a running USB session not camera-tested yet.
- USB: white balance shows AUTO instead of "1" in Picture Mode Color Creator, where the camera offers only this value (REQ-F74). USB camera-tested 2026-11-28.
- Colour rings over USB where the firmware exposes them: **Color Creator** hue (`d0b4`, 0–29) and saturation (`d0b5`, −4…+3) in Picture Mode Color Creator, **Partial Color** hue (`d0b3`, 18 colours) with Partial Color, live read-back (`0x1015`), clamped writes and MCP support; hidden on stock bodies (REQ-F74, REQ-F42). USB camera-tested 2026-11-28 on a body whose firmware exposes these settings; stock body not tested.
- Star AF by ear: **HFR tone** (smaller star = higher tone, two beeps at the best value) and the words Sharper / Softer – turn back / At best while you turn the focus ring (USB and Wi-Fi, REQ-F24). USB camera-tested 2026-11-26, Wi-Fi not tested.

## 0.8.1 – 2026-11-26

- Tests tidied: duplicates dropped, USB/Wi-Fi flag table, 6 source-text checks now run the code; suite 15.5 → 13.9 s (REQ-F24, REQ-F35, REQ-F53, REQ-Q10). No behaviour change.
- Partial Color: press and drag around the colour ring, the camera follows live (Wi-Fi about 0.1 s per colour, measured 2026-11-24); only the newest colour is sent (REQ-F42). Browser-tested without camera.
- MCP actions show on the page: the control the MCP used looks pressed for a moment and the value changes, as if an invisible user worked the app; a message "MCP: …" and a list of the last 10 actions, failures in red (REQ-F35). Offline- and browser-tested, not camera-tested.
- Wi-Fi zoom stays sharp while focusing: with Auto the sharp live view size (1024/1280) falls back only when the picture nearly stands (under 4 fps), not at the usual 8–15 fps of 1280×960 (REQ-F55). Offline-tested.
- Settings changed by the MCP server look tapped on the page for 1.5 s, so you see what changed (REQ-F35). Wi-Fi camera-tested (ISO and exposure compensation).
- MCP `camera_settings`: in P, A and other modes where the camera picks the time, `shutspeedvalue` carries `shutter_live` (time in use from the Wi-Fi live view) and a note; without a fresh live view (USB, live view off) `shutter_live` is null with a note (REQ-F35). Offline-tested.
- Settings changed by the MCP server (or another page) appear on the open page within about 2 s: `/api/state` carries `props_rev`; not while busy or a setting list is open (REQ-F35). Wi-Fi camera-tested.
- Wi-Fi: outer AF grid fields focus where tapped instead of 1–2 fields further in; the camera accepts points outside its touch area (REQ-F04). Wi-Fi camera-tested (corners at 800×600 and 1280×960, Take picture at an outer field).
- HSL over USB tested: HSL button (JPG 2.1 s, ORF + 16-bit TIFF 2.6 s) and the automatic copy on save (REQ-I01, I04).

## 0.8.0 – 2026-11-24

- MCP full control (REQ-F35): with `--allow-write`, `--allow-shutter`, `--allow-erase` an assistant can focus, run live view, Playback, connect, shoot, record and erase; every camera change is a dry-run first and needs `confirm=true`. USB- and Wi-Fi-tested; time lapse, AE BKT, long exposure and erase offline-tested.
- MCP: any wish in words (scene, look, problem) becomes a settings plan from what the camera offers now (`camera_settings choices=true`, body-only steps), pro M-mode thinking, a verdict on the attached lens and which lens fits better; WB in kelvin also over Wi-Fi (REQ-F35) USB-tested.
- README easier to read: grouped highlights, short feature table; all details moved to FEATURES.md.
- Star AF (REQ-F24): live star-size (HFR) focus aid and hyperfocal readout in photo modes (USB and Wi-Fi), plus USB Auto Star AF (auto-switches to MF, tap-on-star focuses and auto-locks focus) and Live View Boost (Others, P/A/S). 9×9 grid and AF Area hidden while Star AF is on and in MF; "★AF" shown in the live view value strip. Camera-tested over USB 2026-11-23.
- MCP Photo Coach server (`em1-capture-mcp`): read-only tools and coach prompts; `--allow-write` adds a dry-run `camera_configure` (REQ-F35). USB- and Wi-Fi-tested.
- MCP cross-review fixes: WB in USB Movie, movie exposure by name, Focus stacking "ON" and Off first, 0.8 s wait after a Wi-Fi mode change (REQ-F35).
- USB mode dial shows in under 1 s: change poll 0x9489/0x9486 as OM Capture, no session rebuild; rebuild stays the fallback (REQ-F30). USB-tested.
- USB Focus Stacking sets itself up: Bracketing (d0a6), Focus BKT, stacking; no d020; waits while the camera merges; Off retries while busy; one-frame note (REQ-F69). USB-tested.
- Quit and Open in OM Workspace only from the computer itself, hidden on a phone (REQ-Q10).
- Disconnect during a request answers "Not connected" instead of an error; status poll no longer piles up.
- HSL copy in float32 (half the memory); `develop.py` moved to `tools/`.
- Test suite 42 s → 15 s.
