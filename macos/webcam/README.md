# E-M1 Webcam for macOS (Camera Extension)

Adds a system camera **"E-M1 Capture"** that every app sees (Zoom, Teams, FaceTime, QuickTime, Safari, Chrome, OBS).
It shows the live view of a running E-M1 Capture: the extension reads `http://127.0.0.1:8765/live.jpg` itself,
so no OBS and no extra app has to run. 1280×720, 30 fps; 4:3 frames get black side bars, a camera held in
portrait is turned upright. Without a live view the camera shows a "No live view" card.

Status: **experimental, not yet tested on a Mac.**

## Build (once)

Needs macOS 13+, Xcode, [XcodeGen](https://github.com/yonaskolb/XcodeGen) (`brew install xcodegen`) and a
**paid Apple Developer Program team**: the system extension entitlement is not available to a free Apple ID.

```sh
OMCAP_TEAM_ID=ABCDE12345 macos/webcam/build.sh
```

This builds `E-M1 Webcam.app` and copies it to `/Applications` (camera extensions only install from there).

## Use

1. Open `/Applications/E-M1 Webcam.app`, press **Install camera** and allow it in
   System Settings → General → Login Items & Extensions → Camera Extensions.
2. Start E-M1 Capture, connect the camera and start the live view.
3. Pick **E-M1 Capture** as camera in the other app (restart that app if it was already open).

**Remove camera** in the same app uninstalls it. Sound is not part of the camera: pick a microphone in the other app.

## How it works

`Extension/Provider.swift` is a CoreMediaIO camera with one source stream; a 30 fps timer draws the newest frame
from `Extension/FrameFetcher.swift` (long poll on `/live.jpg?seq=N`, the same endpoint the app's own views use).
The extension runs sandboxed with only the network client entitlement and polls only while an app shows the camera.
Credits: [NOTICE.md](NOTICE.md).
