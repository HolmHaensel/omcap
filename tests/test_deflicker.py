"""Time lapse deflicker (omcap.deflicker): brightness jumps evened out, slow changes kept."""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

try:
    import imageio.v2 as imageio
    import numpy as np
except ImportError:  # optional extra "film"
    np = None

from omcap import deflicker, server


@unittest.skipIf(np is None, "numpy/imageio not installed")
class Deflicker(unittest.TestCase):
    def _series(self, folder, levels):
        y, x = np.mgrid[0:48, 0:64]
        base = np.stack([40 + x, 60 + y, 50 + (x + y) // 2], axis=-1).astype(np.int16)  # smooth: little JPEG loss
        paths = []
        for i, lv in enumerate(levels):
            p = os.path.join(folder, "P%03d.png" % i)
            imageio.imwrite(p, np.clip(base + lv, 0, 255).astype(np.uint8))
            paths.append(p)
        return paths

    def test_flicker_smoothed_and_movie_frames_numbered(self):
        src, dst = tempfile.mkdtemp(), tempfile.mkdtemp()
        levels = [0, 40, 0, 40, 0, 40, 0, 40, 0]  # auto exposure jumping between two values
        out = deflicker.deflicker(self._series(src, levels), dst, window=5)
        self.assertEqual([os.path.basename(p) for p in out][:2], ["00001.jpg", "00002.jpg"])
        before = [float(np.asarray(imageio.imread(p)).mean()) for p in deflicker.frames_in(src)]
        after = [float(np.asarray(imageio.imread(p)).mean()) for p in out]
        jump = lambda m: max(abs(a - b) for a, b in zip(m, m[1:]))  # noqa: E731
        self.assertGreater(jump(before), 35)
        self.assertLess(jump(after), jump(before) / 3)

    def test_identity_without_flicker(self):
        src, dst = tempfile.mkdtemp(), tempfile.mkdtemp()
        paths = self._series(src, [10] * 4)
        out = deflicker.deflicker(paths, dst, window=3, quality=100)
        a = np.asarray(imageio.imread(paths[1])).astype(int)
        b = np.asarray(imageio.imread(out[1])).astype(int)
        self.assertLess(np.abs(a - b).mean(), 2.0)  # only JPEG loss

    def _movie_size(self, path):
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height,nb_frames", "-of", "csv=p=0", path],
                           capture_output=True, text=True, check=True)
        return [int(v) for v in r.stdout.strip().split(",")]

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg not installed")
    def test_movie_sizes(self):
        src, dst = tempfile.mkdtemp(), tempfile.mkdtemp()
        deflicker.deflicker(self._series(src, [10] * 3), dst, window=3)
        for size, want in (("1080p", [1440, 1080, 3]), ("4k", [2880, 2160, 3])):
            out = deflicker.make_movie(dst, os.path.join(dst, size + ".mp4"), size=size)
            self.assertEqual(self._movie_size(out), want)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg not installed")
    def test_movie_has_the_usual_video_range(self):
        folder = tempfile.mkdtemp()
        for i in (1, 2):  # white: 255 in the JPG, 235 in the movie
            imageio.imwrite(os.path.join(folder, "%05d.jpg" % i), np.full((48, 64, 3), 255, np.uint8))
        out = deflicker.make_movie(folder, os.path.join(folder, "m.mp4"))
        info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=pix_fmt,color_range",
                               "-of", "csv=p=0", out], capture_output=True, text=True, check=True).stdout
        self.assertEqual(info.strip(), "yuv420p,tv")
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", out, "-frames:v", "1", "-f", "rawvideo", "-"],
                             capture_output=True, check=True).stdout
        self.assertAlmostEqual(raw[0], 235, delta=1)

    def test_upright_pictures_stay_upright(self):
        src, dst = tempfile.mkdtemp(), tempfile.mkdtemp()
        paths = []
        for i in range(2):
            p = os.path.join(src, "P%d.jpg" % i)
            imageio.imwrite(p, np.full((48, 64, 3), 90, np.uint8))
            with open(p, "rb") as f:
                data = f.read()
            tiff = b"II*\0\x08\0\0\0\x01\0\x12\x01\x03\0\x01\0\0\0\x06\0\0\0\0\0\0\0"  # orientation 6
            app1 = b"Exif\0\0" + tiff
            with open(p, "wb") as f:
                f.write(data[:2] + b"\xff\xe1" + (len(app1) + 2).to_bytes(2, "big") + app1 + data[2:])
            paths.append(p)
        out = deflicker.deflicker(paths, dst, window=3)
        self.assertEqual(np.asarray(imageio.imread(out[0])).shape[:2], (64, 48))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg not installed")
    def test_series_over_usb_and_wifi_becomes_a_4k_movie(self):
        src = tempfile.mkdtemp()
        pics = []
        for i in range(3):
            pics.append(os.path.join(src, "P%d.JPG" % i))
            imageio.imwrite(pics[-1], np.full((48, 64, 3), 90, np.uint8))
        cam = mock.Mock()
        cam.shoot.side_effect = lambda: [pics[len(server.series_frames)]]
        cam.fetch_file.side_effect = shutil.copyfile
        for conn in ("usb", "wifi"):
            folder = tempfile.mkdtemp()
            job = {**server.job, "running": True, "name": "Intervall"}
            with mock.patch.multiple(server, cam=cam, conn_type=conn, job=job, series_frames=[],
                                     captures_dir=lambda: folder, invalidate_device=mock.Mock(),
                                     pull_new=lambda seen: server.save_capture(cam.shoot()[0])), \
                    mock.patch.dict(server.state, transfer="both"):
                for _ in pics:
                    server.shot(set())
                self.assertEqual(len(server.series_frames), 3)
                job["running"] = False
                server.start_deflicker(size="4k")
                for _ in range(400):
                    if not server.deflicker_state["running"]:
                        break
                    time.sleep(0.05)
                self.assertIsNone(server.deflicker_state["error"])
                self.assertEqual(self._movie_size(server.deflicker_state["movie"]), [2880, 2160, 3])
                with self.assertRaises(ValueError):
                    server.start_deflicker(size="8k")

    def test_needs_two_frames(self):
        with self.assertRaises(ValueError):
            deflicker.deflicker([], tempfile.mkdtemp())


class MovieSize(unittest.TestCase):
    def test_keeps_the_aspect_ratio(self):
        self.assertEqual(deflicker.movie_size(4608, 3456), (1440, 1080))        # 4:3
        self.assertEqual(deflicker.movie_size(4608, 3456, "4k"), (2880, 2160))
        self.assertEqual(deflicker.movie_size(4608, 2592, "4k"), (3840, 2160))  # 16:9
        self.assertEqual(deflicker.movie_size(4608, 3072, "4k"), (3240, 2160))  # 3:2
        self.assertEqual(deflicker.movie_size(3456, 3456), (1080, 1080))        # 1:1
        self.assertEqual(deflicker.movie_size(3456, 4608, "4k"), (2160, 2880))  # upright

    def test_unknown_size(self):
        with self.assertRaises(ValueError):
            deflicker.movie_size(4608, 3456, "8k")


if __name__ == "__main__":
    unittest.main()
