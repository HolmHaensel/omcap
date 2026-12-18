# Setup and everyday use

Install, start and stop, connect over Wi-Fi or USB, and use E-M1 Capture on a phone or as a webcam. Short version: [Quick start](../README.md#quick-start).

### Requirements

| | Wi-Fi | USB |
|---|---|---|
| Camera | OM-D E-M1 Mark I (tested: firmware 4.6) | same |
| Computer | macOS (tested), Python 3.9 or newer; Linux and Windows should work (not tested) | macOS (tested); Linux over libgphoto2 (not tested); Windows through the own PTP layer (code by [bobczan](https://github.com/bobczan), reported working on an E-M1 Mark II, **not tested by us**) |
| Extra software | none (Python standard library only) | macOS and Linux: `pip install ".[usb]"` (gphoto2 package with libgphoto2 and libusb); Windows: `pip install libusb-package` (as reported by bobczan, not tested by us) |
| Connection | the camera's own Wi-Fi | USB cable |

### Start and stop

**Start:** double-click `E-M1 Capture.command` (macOS) or `E-M1 Capture.bat` (Windows: code by bobczan, not tested by us; Wi-Fi and USB).
Or in the Terminal (Linux too):

```sh
cd omcap
.venv/bin/em1-capture --allow-write     # without --allow-write: read only
```

- Keep the window open while you use the app.
- Starting a second time just opens the browser again (*E-M1 Capture is already running*). To switch between
  read only and `--allow-write`, stop the running app first.
- As long as the app runs, <http://127.0.0.1:8765/> keeps working, also after closing the browser tab.

**Stop:** click **Quit E-M1 Capture** (top right, also on the start screen) twice – the camera connection is closed and the page
says you can close the tab. Or press **Ctrl+C** in the app's window, or close it (Windows: close the window of
`E-M1 Capture.bat`). Without a window (started in the background):

```sh
pkill -f 'omcap\.server|bin/em1-capture'
```

**Options**

| Option | What it does |
|---|---|
| `--allow-write` | allow taking pictures and changing settings |
| `--lan` | let a phone in the home network open the app ([On a phone](#on-a-phone)) |
| `--usb-backend auto\|ptp\|gphoto2` | USB layer: `auto` (macOS default: own layer, libgphoto2 if it cannot connect), `ptp` (own layer only), `gphoto2` (libgphoto2 only, Linux default); `GET /api/status` shows the one in use |
| `--data-dir DIR` | where pictures saved to the computer go (default `captures/` in the current folder) |
| `--no-browser` | start without opening the browser |
| `--timing` | print how long each request takes |

### Using Wi-Fi

1. Camera: **Setup Menu → Wi-Fi Settings → Wi-Fi Connect Settings → Private** (once).
   Remote control only works with Private, not One-Time.
2. Camera: **Playback Menu → Connection to Smartphone**. The monitor shows SSID and password.
3. Computer: join that Wi-Fi network (it connects by itself next time).
4. Start the app and choose **Wi-Fi connection**.

**Tips**

- **Live view size:** 640×480 is the smoothest, 800×600 (default) the best balance, 1024×768 and 1280×960 for checking details and focus (see [Speed](speed.md)). On a phone the app picks the size itself and steps down when frames come slowly ("Auto · 800×600").
- Keep the camera within a few metres and do not cover the grip – the Wi-Fi antenna is inside it (manual p. 124).
  Microwaves and cordless phones nearby slow the connection down.
- Wi-Fi drains the battery faster; start with a full battery or use the AC adapter.
- On the Mac, in the details of the camera's network (System Settings → Wi-Fi): **Private Wi-Fi address: Off** and
  **Limit IP address tracking: Off**. Keep other background network features to a minimum.
- The camera network has no internet. Turn off **Auto-Join** for other known networks so the computer does not switch
  away while you shoot. A cable network can stay connected for internet at the same time.
- Live view arrives as UDP on port 5555. If the macOS firewall is on, allow incoming connections for Python when
  asked; otherwise the live view shows "no signal".
- Opening Playback switches the camera to playback mode (live view pauses) for fast medium-size previews; previews are cached.

### Using USB

**macOS**

1. Quit the **Photos** app (it grabs the camera).
2. Camera: **Custom Menu → USB Mode → Auto** (or the computer + camera setting).
3. Connect the cable; in the camera's USB menu choose the **third entry (computer + camera icon)**.
4. Start the app and choose **USB connection**. The app stops the macOS service `ptpcamerad`, which would otherwise hold the camera.

**Good to know**

- Connecting takes about 5 s, also with a full card. The card index follows in the background in short steps
  (*Reading the card in the background: x of y files*); live view and shooting work meanwhile, **Stop reading the
  card** ends it and the next connect goes on from there. With libgphoto2 the index is read in one go (about 1 min).
- The shooting mode follows the mode dial during live view. The own PTP layer polls the camera's changed settings
  and shows a turn in under a second; with libgphoto2 each turn reconnects the camera (8–10 s). Other settings changed on the camera itself come in with **reload**
  in the LV super control panel (about 9 s with libgphoto2).
- Cable pulled while connected? The live view shows *Camera not found. Is the cable plugged in?* Plug it in and choose
  the computer + camera entry again – the app reconnects by itself after a few seconds. Only if that fails, stop the
  app and start it again.

**Linux (possible, not tested yet)**

USB runs over libgphoto2; the `gphoto2` Python package ships it for Linux (x86_64, aarch64). Install with `".[usb]"`, then:

- File managers (GVFS/KDE) may mount the camera first: unmount it or stop the mounting service
  (e.g. `gvfs-gphoto2-volume-monitor`).
- Your user needs access to the USB device: libgphoto2's udev rules (package `libgphoto2` / `libgphoto2-6`) do this,
  or a udev rule for vendor `07b4`, product `0130`.
- Steps 2 and 3 above apply; step 1 and `ptpcamerad` are macOS only.

Reports from Linux users are welcome (open an issue with distribution, camera firmware and what worked).

#### Art filters and colour rings (USB)

Art filters are in the Picture Mode list. Partial Color and Color Creator show the colour ring like the camera does; over USB the rings appear only when the camera firmware exposes their settings; stock bodies hide them ([FEATURES.md](../FEATURES.md#camera-settings)).

| Art filter (Pop Art) | Partial Color (orange) | Color Creator (hue 4) |
|---|---|---|
| ![Live view with the Pop Art filter](../design/screenshots/live-view-art-filter.jpg) | ![Partial Color ring with orange selected, the rest in grey](../design/screenshots/partial-color-wheel.jpg) | ![Color Creator hue ring with a warm hue](../design/screenshots/color-creator-wheel.jpg) |

#### Larger USB live view (libgphoto2)

Only needed for the libgphoto2 fallback – on macOS the app's own USB layer already offers sizes up to 1280×960.
libgphoto2 2.5.34 (bundled with the `gphoto2` package) fixes the USB live view at 1024×768; the development
version (2.5.34.1 or later) keeps a chosen size. Until a release contains it, build it yourself (macOS, Homebrew):

```sh
brew install autoconf automake libtool gettext pkgconf libusb libexif
git clone https://github.com/gphoto/libgphoto2.git ~/src/libgphoto2 && cd ~/src/libgphoto2
autoreconf -is && ./configure --prefix="$HOME/.local/libgphoto2-dev" && make -j4 && make install
```

Then, in your `omcap` folder:

```sh
PKG_CONFIG_PATH="$HOME/.local/libgphoto2-dev/lib/pkgconfig" .venv/bin/pip install --force-reinstall --no-cache-dir --no-binary gphoto2 gphoto2
.venv/bin/python -c "import gphoto2 as gp; print(gp.gp_library_version(gp.GP_VERSION_SHORT)[0])"   # 2.5.34.1 or later
```

### On a phone

Start the app with `--lan` (for example `.venv/bin/em1-capture --allow-write --lan`). On the computer click **Phone**
(start screen or header) and scan the QR code with the phone's camera.

- The computer stays connected to the camera (Wi-Fi or USB); the phone stays in the home Wi-Fi.
- The phone gets a key that is new at every start and lasts 12 hours; other devices only see a note to scan the code.
  Without `--lan` the app answers only on the computer.
- In Playback: pinch zooms a picture (double tap: 1× / 2.5×), a sideways swipe shows the next or previous picture,
  pinch changes the Index display size. Turning the phone switches between portrait and landscape layout.

### Use as webcam (OBS)

Works over Wi-Fi and USB. Start the app, connect and press **Start live view** (the live view must keep running). Then:

1. Open **More views ▾** and press **Webcam (OBS)** next to **Second monitor**. It opens the webcam view and copies its link. In OBS add a
   **Browser Source** with `http://127.0.0.1:8765/?view=webcam` (optional letterbox size:
   `?view=webcam&w=1280&h=720`, with the same width and height in the source).
2. In OBS press **Start Virtual Camera**; Zoom, Teams and browsers then list "OBS Virtual Camera".
3. Sound is not part of the camera picture: add a microphone as an audio source in OBS.

Over USB at 1024×768 the webcam gets the full 30 fps.

### Use as webcam (macOS Camera Extension)

Experimental. A system camera **E-M1 Capture** for every app, without OBS. It needs a one-time build with Xcode and a
paid Apple Developer team: see [macos/webcam/README.md](../macos/webcam/README.md). Then start the app and the live
view as above and pick **E-M1 Capture** as camera. A camera held in portrait is turned upright (the OBS webcam view
keeps the landscape frame).

### Use as webcam (Windows)

Experimental. A virtual camera **DirectShow Softcam** ([tshino/softcam](https://github.com/tshino/softcam), MIT) for
apps that use DirectShow (Zoom, Teams, OBS, Chrome, Edge; not the Windows Camera app).

1. Once: download the `softcam-x64` artifact of the latest
   [webcam workflow run](https://github.com/HolmHaensel/omcap/actions/workflows/webcam.yml), unpack it as `softcam\`
   in the app folder and run as administrator: `softcam\softcam_installer.exe register softcam\softcam.dll`.
   Install Pillow once: `.venv\Scripts\python -m pip install Pillow`.
2. Start E-M1 Capture and the live view, then double-click **E-M1 Webcam.bat** (or `python -m omcap.webcam_win`).
3. Pick **DirectShow Softcam** in the other app. Close the window or press Ctrl+C to end it.

Remove it with `softcam\softcam_installer.exe unregister softcam\softcam.dll` (as administrator).
