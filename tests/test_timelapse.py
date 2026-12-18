"""Offline tests for REQ-F77 time-lapse MP4 export with deflicker (no camera)."""
import http.client
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

try:
    import numpy as np
    from PIL import Image
    HAVE_DEPS = True
except ImportError:
    HAVE_DEPS = False

from omcap import server
from tests.helpers import ServerTestCase

HAVE_FFMPEG = bool(shutil.which("ffmpeg"))


def _scene(w=320, h=240):
    """A smooth gradient scene with some structure."""
    y, x = np.mgrid[0:h, 0:w]
    r = 40 + 150 * x / w
    g = 30 + 120 * y / h
    b = 60 + 60 * np.sin(x / 17.0) * np.cos(y / 23.0) + 60
    return np.stack([r, g, b], -1)


def _flicker_frames(folder, n=20, seed=1):
    rng = np.random.default_rng(seed)
    gains = 1.0 + rng.choice([-0.18, 0.0, 0.18], size=n)  # A-mode exposure steps of about 1/4 stop
    base = _scene()
    names = []
    for i, gain in enumerate(gains):
        img = np.clip(base * gain, 0, 255).astype(np.uint8)
        name = "TL%03d.JPG" % i
        Image.fromarray(img).save(os.path.join(folder, name), quality=95)
        names.append(name)
    return names, gains


def _means(path, w, h):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h * w).mean(axis=1)


@unittest.skipUnless(HAVE_DEPS, "numpy and Pillow needed")
class DeflickerMath(unittest.TestCase):
    def test_lut_maps_brighter_frame_back(self):
        from omcap import timelapse as tl
        base = np.clip(_scene(), 0, 255).astype(np.uint8)
        bright = np.clip(_scene() * 1.2, 0, 255).astype(np.uint8)
        lut = tl.match_lut(tl.histograms(bright), tl.histograms(base))
        fixed = tl.apply_lut(bright, lut)
        self.assertLess(abs(fixed.mean() - base.mean()), 1.5)
        self.assertGreater(abs(bright.mean() - base.mean()), 10)

    def test_identity_when_histograms_equal(self):
        from omcap import timelapse as tl
        img = np.clip(_scene(), 0, 255).astype(np.uint8)
        h = tl.histograms(img)
        lut = tl.match_lut(h, h)
        used = np.unique(img)
        for c in range(3):
            used = np.unique(img[..., c])
            self.assertTrue(np.all(np.abs(lut[c][used].astype(int) - used) <= 1))

    def test_rolling_window_clipped_at_ends(self):
        from omcap import timelapse as tl
        hists = np.zeros((5, 3, 256))
        for i in range(5):
            hists[i, :, i] = 1.0
        t = tl.rolling_targets(hists, 3)
        self.assertAlmostEqual(t[0, 0, 0], 0.5)    # frames 0..1
        self.assertAlmostEqual(t[2, 0, 2], 1 / 3)  # frames 1..3

    def test_fit_frame_16_9(self):
        from omcap import timelapse as tl
        out = tl.fit_frame(np.zeros((300, 400, 3), np.uint8), (1280, 720))
        self.assertEqual(out.shape, (720, 1280, 3))

    def test_validation(self):
        from omcap import timelapse as tl
        with self.assertRaises(ValueError):
            tl.build(["a.jpg"], "x.mp4")
        with self.assertRaises(ValueError):
            tl.build(["a.jpg", "b.jpg"], "x.mp4", size="8k")
        with self.assertRaises(ValueError):
            tl.build(["a.jpg", "b.jpg"], "x.mp4", fps=23)
        with self.assertRaises(ValueError):
            tl.build(["a.jpg", "b.jpg"], "x.mp4", window=1)
        with mock.patch.object(tl, "ffmpeg_path", return_value=None):
            with self.assertRaisesRegex(ValueError, "ffmpeg not found"):
                tl.build(["a.jpg", "b.jpg"], "x.mp4")


@unittest.skipUnless(HAVE_DEPS and HAVE_FFMPEG, "numpy, Pillow and ffmpeg needed")
class BuildMovie(unittest.TestCase):
    def test_deflicker_reduces_frame_to_frame_jumps(self):
        from omcap import timelapse as tl
        with tempfile.TemporaryDirectory() as d:
            names, _ = _flicker_frames(d)
            frames = [os.path.join(d, n) for n in names]
            raw = tl.build(frames, os.path.join(d, "raw.mp4"), size="720p", deflicker=False)
            fixed = tl.build(frames, os.path.join(d, "fixed.mp4"), size="720p", window=9)
            self.assertEqual(raw["frames"], 20)
            self.assertEqual(fixed["size"], [1280, 720])
            jump_raw = np.abs(np.diff(_means(raw["path"], 1280, 720))).mean()
            jump_fixed = np.abs(np.diff(_means(fixed["path"], 1280, 720))).mean()
            self.assertGreater(jump_raw, 8)
            self.assertLess(jump_fixed, jump_raw / 4)
            self.assertFalse(os.path.exists(fixed["path"] + ".part.mp4"))


@unittest.skipUnless(HAVE_DEPS and HAVE_FFMPEG, "numpy, Pillow and ffmpeg needed")
class TimelapseApi(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.cap = tempfile.mkdtemp()
        self.out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.cap, True)
        self.addCleanup(shutil.rmtree, self.out, True)
        for p in (mock.patch.object(server, "captures_dir", return_value=self.cap),
                  mock.patch.object(server, "TL_OUT", self.out),
                  mock.patch.object(server, "_tl_job", None)):
            p.start()
            self.addCleanup(p.stop)

    def _req(self, method, path, body=None):
        c = http.client.HTTPConnection(self.host, timeout=30)
        c.request(method, path, json.dumps(body) if body is not None else None,
                  {"Content-Type": "application/json"} if body is not None else {})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_build_status_and_download(self):
        names, _ = _flicker_frames(self.cap, n=6)
        code, data = self._req("GET", "/api/timelapse/status")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(data)["ffmpeg"])
        code, data = self._req("POST", "/api/timelapse", {"names": names[::-1], "fps": 24, "size": "720p",
                                                          "out_name": "test"})
        self.assertEqual(code, 200, data)
        for _ in range(300):
            st = json.loads(self._req("GET", "/api/timelapse/status")[1])
            if not st["running"]:
                break
            time.sleep(0.05)
        self.assertIsNone(st["error"])
        self.assertEqual(st["result"]["name"], "test.mp4")
        self.assertIsNone(st["result"]["path"])  # no local paths to the page
        code, mp4 = self._req("GET", "/out-timelapse/test.mp4")
        self.assertEqual(code, 200)
        self.assertEqual(mp4[4:8], b"ftyp")

    def test_bad_names_rejected(self):
        code, _ = self._req("POST", "/api/timelapse", {"names": ["../../etc/passwd", "x.jpg"]})
        self.assertNotEqual(code, 200)
        code, _ = self._req("GET", "/out-timelapse/..%2F..%2Fsecret.mp4")
        self.assertNotEqual(code, 200)


if __name__ == "__main__":
    unittest.main()
