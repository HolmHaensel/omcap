"""Offline tests for RAW denoise (REQ-F58): tiling, brightness and download, no model file."""
import os
import tempfile
import unittest
import zipfile
from unittest import mock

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

    def test_rggb_origin_is_found_and_used(self):
        # RGGB (red at 0,0) and BGGR (red at 1,1) as rawpy colour indices (0 R, 1 G, 2 B, 3 G)
        self.assertEqual(rawdn._red_at([[0, 1], [3, 2]]), (0, 0))
        self.assertEqual(rawdn._red_at([[2, 3], [1, 0]]), (1, 1))
        cfa = np.empty((1900, 2000), np.uint16)
        cfa[0::2, 0::2], cfa[0::2, 1::2] = 600, 700
        cfa[1::2, 0::2], cfa[1::2, 1::2] = 700, 500
        out = rawdn.denoise_mosaic(cfa, (0, 0), 255, 4095, fake_model)
        self.assertLessEqual(int(np.abs(out.astype(int) - cfa.astype(int)).max()), 1)

    def test_wrong_output_shape_is_an_error_not_a_silent_fallback(self):
        if ai._ort_module() is None:
            self.skipTest("onnxruntime not installed")
        sess = mock.Mock()
        sess.get_inputs.return_value = [mock.Mock(name="in")]
        sess.run.return_value = [np.zeros((1, 3, 4, 4), np.float32)]
        with mock.patch.object(ai._ort_module(), "InferenceSession", return_value=sess):
            run = rawdn._session("fake_wrong_shape.onnx")
        rawdn._sessions.pop("fake_wrong_shape.onnx", None)
        with self.assertRaisesRegex(RuntimeError, "output shape"):
            run(np.zeros((1, 4, 8, 8), np.float32))

    def test_raw_result_has_no_sigma(self):
        picture = np.full((8, 10, 3), 0.5, np.float32)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(ai, "_read_raw_denoised", return_value=picture):
            res = ai.process_image("x.orf", d, iso=1600)
            self.assertIsNone(res["sigma"])
            self.assertTrue(res["name"].endswith("_orf_dn.jpg"))

    def test_crop_preview_develops_once_per_strength(self):
        picture = np.full((400, 500, 3), 0.5, np.float32)
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "x.orf")
            open(src, "wb").close()
            ai._raw_crop_cache.clear()
            with mock.patch.object(ai, "_read_raw_denoised", return_value=picture) as dev, \
                    mock.patch.object(ai, "_center_crop_100", return_value=(picture[:360, :480], True, None)):
                ai.process_crop_preview(src, scale=1, strength=0.75)
                ai.process_crop_preview(src, scale=1, strength=0.75)
                self.assertEqual(dev.call_count, 1)
                ai.process_crop_preview(src, scale=1, strength=0.5)
                self.assertEqual(dev.call_count, 2)

    def test_broken_model_file_gives_a_clear_error(self):
        if ai._ort_module() is None:
            self.skipTest("onnxruntime not installed")
        with tempfile.TemporaryDirectory() as d:
            model = os.path.join(d, "rawnind_bayer.onnx")
            with open(model, "wb") as f:
                f.write(b"not a model")
            with self.assertRaisesRegex(RuntimeError, "download the models again"):
                rawdn._session(model)

    def test_orf_uses_the_raw_path_and_skips_drunet(self):
        picture = np.full((8, 10, 3), 0.5, np.float32)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(ai, "_read_raw_denoised", return_value=picture), \
                mock.patch.object(ai, "denoise_rgb", side_effect=AssertionError("DRUNet used")):
            res = ai.process_image("x.orf", d, iso=1600)
            self.assertEqual(res["denoise_engine"], "raw (CPU)")
            ai.process_preview("x.orf", iso=1600)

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
