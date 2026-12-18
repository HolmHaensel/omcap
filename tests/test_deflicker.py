"""Time lapse deflicker (omcap.deflicker): brightness jumps evened out, slow changes kept."""
import os
import tempfile
import unittest

try:
    import imageio.v2 as imageio
    import numpy as np
except ImportError:  # optional extra "film"
    np = None

from omcap import deflicker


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

    def test_needs_two_frames(self):
        with self.assertRaises(ValueError):
            deflicker.deflicker([], tempfile.mkdtemp())


if __name__ == "__main__":
    unittest.main()
