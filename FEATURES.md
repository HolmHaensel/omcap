# E-M1 Capture – all features

Every feature over Wi-Fi and USB, with test status and details. Short overview: [README](README.md#what-it-can-do).

✅ works (tested on the camera) · 🟡 built, not tested on the camera yet · – not possible or not built (reason in the note)

### Live view

| Feature | Wi-Fi | USB | Note |
|---|---|---|---|
| Live view with zoom, Displayed Grid and overlay | ✅ | ✅ | |
| Zoom (USB): 1× and ×3–×14 are the camera's own Zoom AF and replace the screen zoom; click = focus, drag = move, wheel/pinch = smooth zoom that snaps to the camera's ratios at rest and turns sharp (Wi-Fi has its own screen zoom, next row) | – | 🟡 | no Wi-Fi command (the Wi-Fi zoom command only drives power zoom lenses); AF in the zoomed view uses the screen centre, and the camera has no AF with Four Thirds lenses while zoomed (manual p.56, untested); USB both layers; camera-checked by hand 2026-11-16 (on/off, ratios, arrows); smooth zoom (drag, wheel, overview map, pinch on the phone) tried with the camera 2026-11-18; click focus not camera-tested (REQ-F54) |
| Zoom (Wi-Fi): smooth screen zoom 1×–4× in the app (wheel, trackpad, pinch about the pointer; drag pans; 1×/2×/4× buttons; overview map; click = AF target, also zoomed) | ✅ | – | picture zoom only, no camera command (the live view is at most 1280×960); on the phone, and on the computer (also with a size picked by hand: that size is the 1× size, "Auto" next to Size only adds the adaptive size at 1×), the live view size goes up while zoomed (1024×768 up to 2.5×, 1280×960 above) and back at 1× (if too slow: sharp only while focusing); tried over Wi-Fi with the camera 2026-11-18 (wheel, drag, overview map, phone pinch); read-only USB not tested; a focus action while zoomed above 1.5× brings 1280×960 for 5 s, the Size select shows the size in use with Auto; tried over Wi-Fi 2026-11-22 (2×/4×, explicit size, tap AF, Halfway): a tap AF is refused ("Release Press halfway first") while Halfway is held, and Halfway does not change the size; on the computer the Size select is hidden while Auto is ticked (untick Auto to pick a size) |
| Electric Zoom (power zoom lenses, e.g. M.Zuiko 14–42 EZ): hold W − / T + to zoom, release to stop, W\| / \|T to drive to the wide or tele end, with lost-release protection and server-side 10 s safety stop | 🟡 | – | Wi-Fi only (needs `--allow-write` and live view; the E-M1 Mark I has no USB zoom command); `W\|` / `\|T` end moves hold the camera request lock until the lens arrives (~3 s on 14–42 EZ), so they cannot be stopped mid-move and other Wi-Fi commands wait or are refused (UDP live view keeps running); hidden for prime lenses (`min == max`), shown for zoom lenses because the camera has no power-zoom flag (hides itself after repeated refusals until live view restarts or the focal range changes); script camera-tested 2026-11-28 and app controls camera-tested 2026-11-29 on 14–42 EZ (W − / T +, end buttons; tap-focus refusal fixed); also 2026-11-30 (`3f49cd9`): Movie mode and a zoom right after a tap-focus (fix `a268aa1`) work; open: ART mode (app showed M, not confirmed), prime and mechanical lenses (REQ-F22) |
| Live view size (up to 1280×960) | ✅ | ✅ | USB: with the app's own USB layer (macOS default); with libgphoto2 see [Larger USB live view](docs/setup.md#larger-usb-live-view-libgphoto2) |
| Histogram, Highlight&Shadow, Peaking | ✅ | ✅ | Peaking follows the focus best at a live view size of 640×480 or more |
| Frames per second shown next to the live view size (and "libgphoto2" when USB uses the slower fallback) | ✅ | 🟡 | same page code; not yet looked at over USB |
| Live view turns with the camera in portrait ("Rotate portrait" under "Options") | ✅ | 🟡 | from the camera's own orientation value; USB camera-tested 2026-12-16 (both portrait positions, AF tap, level gauge); USB: own USB layer only, not with libgphoto2; the webcam view keeps the landscape frame |
| Level gauge (horizon line and tilt dot, "Level ✓", optional sound, "Hold angle") | – | ✅ | the camera sends no tilt over Wi-Fi; USB: own USB layer only, not with libgphoto2 |
| Free card space in the header | ✅ | ✅ | |
| Battery level in the header | – | 🟡 | USB: coarse level on stock bodies (100 or 50; grip charge not reported), plus smoothed % and voltage on bodies that expose battery voltage over USB (sags under load, no load correction); Wi-Fi: not available (no Wi-Fi counterpart) |
| Current focal length in header and hyperfocal readout | ✅ | 🟡 | Wi-Fi: sent with every live view frame; USB: display only, read from the camera (own USB layer, throttled so live view is not slowed; live ring movement during a running USB session untested, REQ-F08) |
| ISO with ISO Auto ("now 800"); shutter speed and aperture the camera uses in auto modes | ✅ | – | sent with the Wi-Fi live view; no live USB value found |
| Camera clock set by itself after connecting when it is 3 s or more off (on by default, switch under "Options") | – | ✅ | USB only, labelled in the app: no Wi-Fi command reads the clock (REQ-F33) |
| GPS position in saved photos (off by default; once switched on it works by itself) | 🟡 | ✅ | written on the computer, both connections; browser location not tested (REQ-F67) |

### Focus

| Feature | Wi-Fi | USB | Note |
|---|---|---|---|
| Tap the 9×9 AF grid to focus, AF target in green | ✅ | ✅ | grid in the camera's real size (read 2026-11-22); Wi-Fi: outer fields focus where tapped (the camera takes points outside its touch area) |
| AF frame on tap (white focusing, green in focus, red no focus) | ✅ | ✅ | |
| Focus tone in the app after a tap focus (high = in focus, low = no focus; switch "Focus tone" under "Options", off by default) | ✅ | – | over USB the camera beeps itself on the half press (menu "Beep"), so no app tone; over Wi-Fi a tap sets the AF frame without a camera beep, a half press would need mode "shutter" and pause the live view; tried over Wi-Fi 2026-11-22 (user: works) (REQ-F59) |
| "In focus" / "No focus" chip | ✅ | ✅ | Wi-Fi after a tap; USB also after Press halfway and Take picture. With S-AF the camera only releases in focus |
| AF Area (All Targets, Single Target, Small Target, Group Target) | – | ✅ | no Wi-Fi command |
| Focus ring (MF): Near/Far in three step sizes | – | ✅ | AF mode MF or S-AF+MF; no Wi-Fi command |
| Star AF (manual): live star-size (HFR) focus aid, clipping/bright warning and hyperfocal readout, HFR tone and Sharper/Softer words while turning the ring (photo modes) | 🟡 | ✅ | browser-side live view measurement on computer and phone; while Star AF is on, tapping the live view picks the star instead of an AF target; 9×9 grid and AF Area hidden while Star AF is on and in MF (also over Wi-Fi); USB camera-tested 2026-11-23 (tone and words 2026-11-26), Wi-Fi not tried; page in Astro Red while Star AF is on (USB and Wi-Fi, simulator only 2026-12-27) (REQ-F24) |
| Star AF (automatic) & Focus Lock: auto-switches to MF, tap a star or click Auto Star AF (Speed/Accuracy, ×10 zoom, temporary Live View Boost), auto-locks focus when sharp | – | ✅ | needs photo mode and `--allow-write` (no Wi-Fi focus drive command); triggerable from a phone over `--lan`; click `Focus locked` to unlock; USB-tested 2026-11-23; Four Thirds lenses at ×10 untested (REQ-F24) |
| Focus Stacking On/Off (8 frames, merged in the camera, P/A/S/M) | – | ✅ | no Wi-Fi command; USB sets Bracketing, Focus BKT and stacking together; needs a card, hidden without one |
| Focus BKT On/Off (plain series without in-camera merge, P/A/S/M; REQ-F38) | – | 🟡 | no Wi-Fi command; USB sets Bracketing, Focus BKT and the stacking setting together; hidden on bodies that do not offer the stacking setting over USB, or without a card; hides long exposures (BULB/LIVE TIME/LIVECOMP) and app AE BKT while On (flash mode and drive follow what the camera allows; manual p.173 allows flash 1/13 s or slower; in P the camera itself offers only Flash Off and one drive value while On); camera-tested 2026-12-12 over USB, body 2, 14-42 EZ, mode P: On/Off, Stacking ↔ BKT, 12 of 12 shots with `shooting` held until the end, refused without a card, body-set AE BKT kept on Off; not tested: A/S/M, long exposure, flash in A/S/M |

### Shooting

| Feature | Wi-Fi | USB | Note |
|---|---|---|---|
| Take picture, Press halfway (hold focus, then take picture) | ✅ | ✅ | focuses on the tapped AF point; Wi-Fi: long exposures and Movie use the shutter button route; USB: the Press halfway button not re-tested since its redesign |
| Shutter blackout: short black frame over the live view on Take picture | ✅ | ✅ | |
| Self-timer (Off, 2 s, 12 s, cancel while it runs) | ✅ | ✅ | |
| New picture in the corner and in the Index display right after the shot | ✅ | ✅ | Wi-Fi about 8 s (7 s of it is the camera's shot), USB 5–6 s after the click |
| The corner picture fades out after 6 s | 🟡 | 🟡 | still clickable after the fade (`#lastShot`); opens the single-frame view; no card, USB, 2026-12-06 after self-timer and BULB |
| M mode quick select: BULB, LIVE TIME, LIVECOMP | ✅ | ✅ | Wi-Fi 2026-12-06 (with card): BULB and LIVE TIME save to the card, `stop_job` ends all three; LIVECOMP starts and stops but no file arrives (REQ-F31); USB 2026-12-06 (body 2): BULB, LIVE TIME, LIVECOMP save; `stop_job` and step `stop` end LIVECOMP and report `new_files`; Wi-Fi: live view back about 12 s after a BULB 3 s stop |
| Movie: Start/Stop recording, movie shooting mode P/A/S/M | ✅ | ✅ | Wi-Fi: the app switches to Movie mode and back (MCP does not: Movie mode must be set first) (movie record mode cannot be changed over Wi-Fi); USB works like the REC button (not in PHOTO STORY and some SCN modes); needs a card: REC hidden over USB without one |
| Movie settings (shooting mode P/A/S/M, record mode, frame rate, M-IS, movie AF) | ✅ (P/A/S/M only) | 🟡 | Wi-Fi: P/A/S/M writable, record mode/frame rate read-only; USB: P/A/S/M, record mode (FHD/HD F/N), frame rate (24p/25p/30p per slot), M-IS (Off/1/2), movie AF (S-AF/C-AF/MF/S-AF+MF), also over MCP; USB camera test: read 2026-12-08, writes 2026-12-11 OK (shown on the body), rows hidden in P; writes while recording untested (REQ-F11) |
| Time lapse, AE BKT | 🟡 | ✅ | Wi-Fi: with "Copy to computer" the time lapse waits until each picture has arrived, so 5 s became 6 to 15 s (5 pictures, 2026-12-29); over USB 5 s held |
| Time lapse movie with deflicker, Full HD or 4K in the aspect ratio of the pictures | ✅ | ✅ | made on the computer from the JPGs saved during the series ("Copy to computer"), so the same over Wi-Fi and USB; needs `numpy`, `imageio`, ffmpeg |
| Switch "Copy to computer" (the camera always writes to the card); save folder and file names | ✅ | ✅ | USB-tested 2026-11-22 (card: copy; no card: direct store; card change). A click into the Folder field opens the system folder dialog (on the computer only; a phone over `--lan` types the path; Windows/Linux untried, REQ-F62). USB without a card: no switch, note "No card: photos go to the computer". Wi-Fi: always the switch (the camera always needs a card). Files stored without a card are named `E-M1_<time>`: the prefix scheme applies, "datetime" adds nothing, the original name does not exist |

### Camera settings

| Feature | Wi-Fi | USB | Note |
|---|---|---|---|
| LV super control panel: shutter speed, aperture, exposure compensation, ISO, WB, drive, Picture Mode | ✅ | ✅ | |
| Art filter | ✅ | 🟡 | USB: not tested in ART mode |
| Partial Color colour ring (ART and Picture Mode Partial Color; 18 colours, laid out like the camera's ring; press and drag, the camera follows live) | ✅ | 🟡 | USB: only shown when the camera offers this setting over USB, hidden otherwise; clamped 0–17, live read-back, camera-tested 2026-11-28 in P (Picture Mode; ART dial not tested); with Focus Stacking On the camera offers no art filters (Focus BKT art-filter behaviour to be checked on USB; REQ-F42, REQ-F74) |
| Color Creator colour ring and saturation (Picture Mode Color Creator in P/A/S/M; 30 hues 0–29 + saturation −4…+3, press and drag) | – | 🟡 | Wi-Fi: no camera command known (the Wi-Fi colour command is Partial Color only); USB: only shown when the camera offers these settings over USB, hidden otherwise; clamped, live read-back, camera-tested 2026-11-28 on a body that offers them, a body without them not tested (REQ-F74) |
| Shooting mode | ✅ | – | USB: set by the mode dial; the app follows the dial and reloads the values (tested; iAUTO, ART, SCN, PHOTO STORY show as P; turn shown in 0.1–0.7 s without reconnect, USB-tested 2026-11-23) |
| AF mode, Metering, Flash mode, Record mode, Aspect ratio, Image stabilizer, Face priority | – | ✅ | no Wi-Fi command |
| CWB temperature, WB compensation A–B / G–M, Keep Warm Color (P/A/S/M; REQ-F10) | – | ✅ | no Wi-Fi command; Keep Warm Color with WB AUTO; compensation writable for AUTO, 5300K, 7500K, 5500K Flash and One-touch 4, read-only for the other presets |
| Flash modes Red-eye reduction and Manual, flash intensity control, manual flash level (P/A/S/M; REQ-F10) | – | ✅ | no Wi-Fi command; Slow and rear-curtain modes not mapped |
| Live View Boost (Off / On1 / On2, Others row: P/A/S) | – | ✅ | no Wi-Fi command; M / Bulb / Live Composite rows pending camera mapping; P/A/S and restore USB-tested 2026-11-23 (REQ-F24) |
| Aperture list limited to the attached lens | ✅ | ✅ | USB after the first picture of the session |
| Read-only values: Anti-Shock, Silent, Noise Reduct., BULB/TIME Timer, Digital Tele-converter | ✅ | – | no USB property known |
| Turn off camera (click twice) | ✅ | – | Wi-Fi only |

### Playback

| Feature | Wi-Fi | USB | Note |
|---|---|---|---|
| Index display, Calendar display, single-frame view, save to computer | ✅ | ✅ | |
| Card list saved on the computer, shown at once when you connect | ✅ | ✅ | |
| Shooting data (Overall display = "Info on" on the viewer's info button), line on thumbnails | ✅ | ✅ | |
| Focus distance and depth of field of a shot (Overall display; an app addition, the camera's own info display (E-M1 manual p.62) has no such rows; from the file's MakerNote, near/far limit with c = 0.015 mm; at infinity the near limit is the hyperfocal distance) | 🟡 | ✅ | USB: camera-tested in the app 2026-11-29 (user: all rows there); Wi-Fi not tried (same file read, same code); offline-tested on cached previews (Lumix 14-140); no value when the lens records no distance; Olympus and manual lenses not checked |
| Panorama: series shot on the camera (SCN, Panorama) are found and joined on the computer; "Join automatically" off by default (REQ-F78) | 🟡 | ✅ | Wi-Fi: simulator only; USB: camera-tested 2026-12-23 with a 3-frame series, "Join automatically" only with the simulator. SCN cannot be selected from the app on either connection. Direction 1 = left to right verified; other directions are tried out by matching |
| Panorama guide: edge of the last picture over the live view, automatic release when the overlap is right, join at the end (REQ-F78) | ✅ | ✅ | Automatic release and following the turn from look to look: camera-tested over USB and Wi-Fi 2026-12-27 (one series of 3 each); over Wi-Fi a release without a picture is noticed by the missing file: simulator only. Wi-Fi: camera-tested 2026-12-27 (two series of 3 pictures to the right in mode M, one to the left from mode P with the exposure held, one with the reduced controls in mode P); USB: camera-tested 2026-12-27 (fixed direction to the right, 2 and 3 pictures, no card in the camera). Overlap measuring and hints on the live picture: camera-tested over USB and Wi-Fi 2026-12-27. Controls under the live view stay visible except Star AF, lens zoom during a series stops the shutter with a message: simulator only (2026-12-27). Record mode RAW stops the shutter with a message: **USB only**, camera-tested 2026-12-28; Wi-Fi cannot read the record mode, but with RAW the camera wrote a JPG as well in both releases of 2026-12-28, so the picture counts. Focus held during the series: **USB only** (AF mode MF, set back at the end; camera-tested 2026-12-27). Wi-Fi has no AF mode value (`desclist.xml`), and `starttake` focuses at every picture. Instead the guide warns there when the focus jumped visibly between two pictures (read from the new JPG): simulator only. "Hold settings" was removed 2026-12-27: brightness is evened out when joining, the camera settings stay as they are. |
| Pinch zoom and swipe between pictures (phone, trackpad, Magic Mouse, Shift + wheel) | ✅ | 🟡 | same page code; not tried separately over USB |
| Open with external photo editor (OM Workspace default on install, free choice of installed editors, remembered workflow; computer only, REQ-F17, REQ-F57) | 🟡 | 🟡 | OM Workspace (`REQ-F17`) USB-tested; multi-editor picker, remembered workflow and editor list (`REQ-F57`) offline-tested only |
| Looks & HSL color wheel editor in the single-frame view (look cards with film and B&W looks and filter pills, intensity, Contrast / Fade / Grain, 12-sector wheel, Undo/Redo, LCh eyedropper, `COLOR1–3` slots, own looks, RAW "Brightness like camera JPG", Fit / 100 % = true 100 % centre crop (480 × 360) for files on the computer, before/after synced; card-only shots keep the synced zoom, live preview also for card shots, auto-copy on save) | 🟡 | 🟡 | old HSL tested on both (Wi-Fi 2026-11-11, USB 2026-11-24); integrated single-frame editor browser-tested without camera (2026-12-06, film looks 2026-12-11, 100 % crop 2026-12-12); runs on the computer (`COLOR1–3` slots and looks are stored by the app on the computer, not in the camera – the E-M1 has no per-color HSL, REQ-I01, REQ-I04) |
| AI Denoise & Upscale in the single-frame view (ORF: RawNIND RAW denoise on the CPU, offline-tested 2026-12-07; JPG: E-M1 23-stop ISO noise profile, optional DRUNet/SPAN ONNX via `onnxruntime`, built-in fallback; ORF without the RAW model: same method as JPG; card-only shots: preview from the camera JPG, saved copy uses RAW denoise; 2×/4× up to 70 MP, synced before/after divider (kept by Fit / 100 %), MCP `playback` `ai`/`ai_status`, `REQ-F58`) | n/a | n/a | computer-side only (writes to `out/ai/`, originals untouched, 16-bit TIFF RAW-only); RAW read uses a fixed 2.5× gain (+1.32 EV), no brightness switch (HSL keeps its own), not camera-tested; browser-tested without camera 2026-12-07, camera test pending |
| Share Order: show, save all, reset | ✅ | – | no USB counterpart known |
| Erase selected pictures from the card (Select → Erase, JPG and ORF together, asks first) | – | ✅ | no Wi-Fi command; protected pictures are refused by the camera and kept; tested with the own USB layer, libgphoto2 not tested |
| Fast last-shot picture right after the release (REQ-F60) | ✅ | ✅ | Wi-Fi: the camera's review picture. USB: picture read straight from the camera, shown before the card lists the file; camera-tested once without a card: JPEG 0.9 s after the release; with card, RAW-only, held button pending; own USB layer only (libgphoto2 keeps the card path); independent of the Rec View setting (E-M1 manual p.91); not for self-timer, Focus Stacking, Focus BKT, Bulb/Time/Live Composite, movie |
| Shoot without a card: pictures go straight to the computer (REQ-F61) | – (camera refuses Wi-Fi without a card, 2026-12-06) | ✅ | Wi-Fi: the camera refuses Wi-Fi without a card, so there is no no-card case; with a card "Copy to computer" saves to the computer. USB: the picture is read from the camera after the release, ORF then JPG saved as `E-M1_YYYYMMDD-HHMMSS`; own USB layer only (libgphoto2 keeps the card path); with a card nothing changes; works for single shots, Bulb/Time/Live Composite and held button (no more failure after 21 s); Focus Stacking and Focus BKT are refused without a card; camera-tested without a card (JPG only, RAW+JPEG) and with a card (unchanged); camera-tested 2026-12-06 (body 2, USB, no card, build a02e6b5): RAW only, self-timer 2 s, half press held about 24 s then shot, interval 3 x 5 s, BULB stop (3 s), LIVE TIME and LIVECOMP start/stop (4 s, JPG arrived, live view keeps running); Sequential L/H via app click (one JPG each) and locked card (the camera accepts the release with no error code and no event, no file arrives and the app times out after 20 s; the camera shows Write Protect (German display: "Schreibschutz"), the USB answer does not reveal it; no direct store; camera-tested 2026-12-06, retested 2026-12-06, build f7ba0b4, M); Wi-Fi with a card, camera-tested 2026-12-06: BULB and LIVE TIME save to the card, LIVECOMP saves no file, one click in Sequential L/H gives a burst (USB: one picture); hardware shutter without card saves nothing (USB); untested: real burst over USB, movie (needs a card) |
| Movie length in the single-frame view | ✅ | – | not built for USB |

### Phone, second monitor and webcam

| Feature | Wi-Fi | USB | Note |
|---|---|---|---|
| Open the app on a phone in the home network (QR code behind **Phone**) | ✅ | 🟡 | start with `--lan`, see [On a phone](docs/setup.md#on-a-phone) |
| Phone view: live view size picked by itself, no computer-only windows | ✅ | 🟡 | Wi-Fi follows the screen and the signal; USB always 1024×768 at 30 fps |
| Second monitor (live view or last picture in its own window) | ✅ | ✅ | live view window tested 2026-11-15 |
| Webcam (OBS) | ✅ | ✅ | webcam view tested; the **Webcam (OBS)** button itself not tested; see [Use as webcam](docs/setup.md#use-as-webcam-obs) |
| Windows webcam without OBS (Softcam) | 🟡 | 🟡 | experimental, builds in CI, not run on a PC yet; see [Use as webcam (Windows)](docs/setup.md#use-as-webcam-windows). macOS: OBS (a Camera Extension needs a paid Apple Developer team) |
| AI Photo Coach (MCP for Claude Desktop / Claude Code): read-only tools, prompts & `camera_configure` dry-run | ✅ | ✅ | Demo 2026-11-23 over USB and Wi-Fi: all 5 read tools and a dry-run plan (nothing written); wish-to-settings USB-tested 2026-11-23; see [MCP server](docs/mcp.md#ai-photo-coach-mcp) (REQ-F35) |
| Full MCP camera & app control in safety tiers: `camera_focus`, `live_view`, `playback`, `app_control` (`--allow-write`), `camera_shoot` (`--allow-shutter`), `card_erase` (`--allow-erase`) | 🟡 | 🟡 | Follows the app's USB/Wi-Fi and shooting-mode gating; dry-run by default for capture, erase and camera-state actions (focus, live view start, Playback, connect, refresh, disconnect, Turn off camera); over Wi-Fi a movie only in Movie mode (MCP never switches the mode); USB & Wi-Fi live-tested 2026-11-23 (`connect`, `live_view`, `camera_focus`, USB `loupe`, `camera_configure` apply/restore, `camera_shoot` single shot, `playback`, `disconnect`, Wi-Fi `poweroff` dry-run); Wi-Fi 2026-12-06 (body 2, with card, M): `long_exposure` BULB and LIVE TIME save to the card, LIVECOMP starts and stops but saves no file; USB 2026-12-06 (body 2, with card, M, A for bracket): `long_exposure` BULB, LIVE TIME and LIVECOMP, `interval` 3 x 5 s (M) and `bracket` -1/0/+1 EV all save to the card; after the LIVECOMP stop the camera keeps running LIVECOMP while USB is connected (shutter speed then answers Device Busy); USB without a card 2026-12-06 (card out, M.14-42mm, A for `shot`, M for the rest): `shot`, BULB about 2 s and `interval` 3 x 5 s each save JPG+ORF to the computer; `movie` and `card_erase` offline-tested only, `shutter_live` in iAUTO/ART/Movie untested (REQ-F35, REQ-F61) `camera_settings` `aperture_live` outside A/M (Wi-Fi live view only, no USB value; Wi-Fi-tested in P, other modes untested); `camera_configure` over USB: Device Busy hint (USB-tested 2026-12-06). |

### Connection

| Feature | Wi-Fi | USB | Note |
|---|---|---|---|
| Start by double-click, browser opens by itself | ✅ | ✅ | |
| Start screen connects by itself to the camera used last time (**Stay here** stops it) | ✅ | 🟡 | |
| Camera lost and back (cable pulled, camera off, Wi-Fi dropped): waits quietly and goes on by itself | 🟡 | ✅ | Wi-Fi: the live view restarts once the camera answers again (restart not yet seen on the camera) |
| Two connect requests at once make one connection (two tabs, a phone) | 🟡 | ✅ | |
| Quit E-M1 Capture button | ✅ | 🟡 | USB tested from the start screen, not while connected |

**Not possible with the E-M1 Mark I:** the level gauge over Wi-Fi (no tilt data); AF Area, the movie record mode, Focus Stacking, Focus BKT and the
focus ring over Wi-Fi; setting the shooting mode and Electric Zoom over USB (the current focal length is shown, but cannot be changed) – the camera offers no command for it. Color Creator hue/saturation over Wi-Fi:
no Wi-Fi command known. USB colour rings for Partial Color and Color Creator appear only when the camera offers
those settings over USB; otherwise they stay hidden.

**Planned:** Mac app with a menu bar icon, Windows (Wi-Fi and USB, not tested by us),
subject detection in the live view on the computer (face/eye, later animals and birds) with "Focus on subject",
and film looks. Ideas and wishes are welcome in [Discussions](https://github.com/HolmHaensel/omcap/discussions).

The interface is in English; all texts are in one translation table (`I18N` in `omcap/web/index.html`),
so more languages can be added.
