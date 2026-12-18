"""Windows webcam: sends the E-M1 Capture live view to a virtual DirectShow camera (tshino/softcam, MIT).

Run next to a running E-M1 Capture:  python -m omcap.webcam_win [--dll path\\to\\softcam.dll]
Zoom, Teams, OBS and browsers that use DirectShow then list "DirectShow Softcam".
softcam.dll must be registered once as administrator (softcam_installer.exe register softcam.dll),
see docs/setup.md "Use as webcam (Windows)". Needs Pillow for JPEG decoding.

Frames come from /live.jpg?seq=N (long poll, X-Rotate for a portrait camera), so this runs as its own
process and never touches the camera link of the app. Without a live view it shows a black card.
"""
import argparse
import ctypes
import os
import sys
import time
import urllib.error
import urllib.request

WIDTH, HEIGHT, FPS = 1280, 720, 30.0
STALE_AFTER = 3.0  # seconds without a new frame before the "no live view" card


def default_dll():
    """softcam.dll next to the repository (softcam\\softcam.dll), else on PATH."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = os.path.join(here, "softcam", "softcam.dll")
    return p if os.path.exists(p) else "softcam.dll"


def fit_frame(img, rotate=0, width=WIDTH, height=HEIGHT):
    """PIL image -> top-down BGR24 bytes of width x height: turned upright (rotate is clockwise degrees,
    like the app's X-Rotate) and letterboxed/pillarboxed on black."""
    from PIL import Image

    img = img.convert("RGB")
    if rotate in (90, -90, 180):
        img = img.rotate(-rotate, expand=True)  # PIL turns counter-clockwise
    s = min(width / img.width, height / img.height)
    w, h = max(1, round(img.width * s)), max(1, round(img.height * s))
    if (w, h) != img.size:
        img = img.resize((w, h), Image.BILINEAR)
    out = Image.new("RGB", (width, height))
    out.paste(img, ((width - w) // 2, (height - h) // 2))
    r, g, b = out.split()
    return Image.merge("RGB", (b, g, r)).tobytes()  # softcam wants BGR


def black_frame(width=WIDTH, height=HEIGHT):
    return bytes(width * height * 3)


class Softcam:
    """ctypes wrapper of the Softcam Sender API (softcam.h)."""

    def __init__(self, dll_path, width=WIDTH, height=HEIGHT, fps=FPS):
        self.dll = ctypes.CDLL(dll_path)
        self.dll.scCreateCamera.restype = ctypes.c_void_p
        self.dll.scCreateCamera.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_float]
        self.dll.scDeleteCamera.argtypes = [ctypes.c_void_p]
        self.dll.scSendFrame.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.dll.scIsConnected.restype = ctypes.c_bool
        self.dll.scIsConnected.argtypes = [ctypes.c_void_p]
        self.cam = self.dll.scCreateCamera(width, height, fps)
        if not self.cam:
            raise RuntimeError("softcam: no camera (is another sender running?)")

    def connected(self):
        return bool(self.dll.scIsConnected(self.cam))

    def send(self, bgr):
        buf = ctypes.create_string_buffer(bgr, len(bgr))
        self.dll.scSendFrame(self.cam, buf)  # waits to keep the frame rate

    def close(self):
        if self.cam:
            self.dll.scDeleteCamera(self.cam)
            self.cam = None


def fetch(base, seq, timeout=6):
    """(new_seq, jpeg bytes, rotate) or (seq, None, 0) when no new frame or the app is not running."""
    try:
        with urllib.request.urlopen("%s/live.jpg?seq=%d" % (base, seq), timeout=timeout) as r:
            if r.status != 200:
                return seq, None, 0
            return int(r.headers.get("X-Seq") or 0), r.read(), int(r.headers.get("X-Rotate") or 0)
    except (urllib.error.URLError, OSError, ValueError):
        time.sleep(1)
        return seq, None, 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Send the E-M1 Capture live view to a Softcam virtual webcam.")
    ap.add_argument("--dll", default=default_dll(), help="path to softcam.dll (64-bit)")
    ap.add_argument("--port", type=int, default=8765, help="port of E-M1 Capture")
    a = ap.parse_args(argv)
    if sys.platform != "win32":
        sys.exit("Windows only. On macOS use macos/webcam (Camera Extension) or OBS.")
    import io
    from PIL import Image

    cam = Softcam(a.dll)
    base = "http://127.0.0.1:%d" % a.port
    print("Webcam \"DirectShow Softcam\" is active. Ctrl+C ends it.")
    seq, frame, last = 0, black_frame(), 0.0
    try:
        while True:
            if not cam.connected():  # nobody watches: do not poll the app
                time.sleep(0.5)
                continue
            new_seq, jpg, rot = fetch(base, seq)
            if jpg:
                seq, last = new_seq, time.monotonic()
                frame = fit_frame(Image.open(io.BytesIO(jpg)), rot)
            elif time.monotonic() - last > STALE_AFTER:
                frame = black_frame()
            cam.send(frame)
    except KeyboardInterrupt:
        pass
    finally:
        cam.close()


if __name__ == "__main__":
    main()
