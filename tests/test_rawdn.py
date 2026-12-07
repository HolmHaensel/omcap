"""Offline tests for RAW denoise (REQ-F58): tiling, brightness and download, no model file."""
import os
import tempfile
import unittest
import zipfile

import numpy as np

from omcap import ai, ai_models, rawdn


def fake_model(x):
    """Stand-in for the network: nearest-neighbour demosaic with an arbitrary output scale."""
    r, g1, _, b = x[0]
    rgb = np.stack([r, g1, b]).repeat(2, axis=1).repeat(2, axis=2)
    return (rgb * 1000.0)[None]


class RawDenoiseTest(unittest.TestCase):
    def mosaic(self, h, w):
        """BGGR like the E-M1 (red at 1,1), one flat value per colour."""
        cfa = np.empty((h, w), np.uint16)
        cfa[0::2, 0::2], cfa[0::2, 1::2] = 500, 700
        cfa[1::2, 0::2], cfa[1::2, 1::2] = 700, 600
        return cfa

    def test_flat_colours_survive_tiling_without_seams(self):
        cfa = self.mosaic(1900, 2000)  # 3 x 3 tiles
        out = rawdn.denoise_mosaic(cfa, (1, 1), 255, 4095, fake_model)
        self.assertEqual(out.shape, cfa.shape)
        self.assertLessEqual(int(np.abs(out.astype(int) - cfa.astype(int)).max()), 1)

    def test_strength_zero_keeps_the_input(self):
        cfa = self.mosaic(300, 400)
        cfa[10, 10] = 4000
        out = rawdn.denoise_mosaic(cfa, (1, 1), 255, 4095, fake_model, strength=0.0)
        self.assertLessEqual(int(np.abs(out.astype(int) - cfa.astype(int)).max()), 1)

    def test_download_keeps_only_the_wanted_file_from_the_zip(self):
        with tempfile.TemporaryDirectory() as d:
            archive, final = os.path.join(d, "m.zip"), os.path.join(d, "out.onnx")
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("x/model_bayer.onnx", b"weights")
                z.writestr("../evil.txt", b"no")
            ai_models._extract(archive, "model_bayer.onnx", final)
            with open(final, "rb") as f:
                self.assertEqual(f.read(), b"weights")
            self.assertEqual(sorted(os.listdir(d)), ["m.zip", "out.onnx"])

    def test_jpg_or_missing_model_does_not_use_the_raw_path(self):
        self.assertIsNone(ai._read_raw_denoised("a.jpg", 0.75, None, "auto"))
        self.assertIsNone(ai._read_raw_denoised("a.orf", 0.75, None, "auto"))


if __name__ == "__main__":
    unittest.main()
