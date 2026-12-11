"""Tests for omcap.hsl with synthetic images (no photos)."""
import os
import tempfile
import unittest

import numpy as np

from omcap import hsl


def patch(rgb):
    return np.array([[list(rgb)]], dtype=np.float64)


def prof(**kw):
    p = hsl.neutral_profile()
    for name, vals in kw.items():
        p["sectors"][name].update(vals)
    return p


def lch(rgb):
    L, C, h = hsl.srgb_to_lch(patch(rgb))
    return float(L[0, 0]), float(C[0, 0]), float(h[0, 0])


class HslTests(unittest.TestCase):
    def test_neutral_is_identity(self):
        rng = np.random.RandomState(1)
        img = rng.rand(40, 40, 3)
        out = hsl.apply_hsl(img, hsl.neutral_profile())
        self.assertLess(np.abs(out - img).max(), 1 / 65535)  # float32 math: under 1 LSB of 16 bit
        self.assertEqual(out.shape, img.shape)

    def test_float32_matches_float64_within_one_lsb(self):
        # smooth ramps, saturated corners, near-black and near-white, random noise
        rng = np.random.RandomState(7)
        g = np.linspace(0, 1, 64)
        ramp = np.stack(np.meshgrid(g, g, g[::8], indexing="ij"), axis=-1).reshape(-1, 3)
        img = np.concatenate([ramp, rng.rand(20000, 3), rng.rand(2000, 3) * 0.01,
                              1 - rng.rand(2000, 3) * 0.01]).reshape(1, -1, 3)
        p = prof(red={"h": 5, "s": 7, "l": -7}, green={"h": -7, "s": -7, "l": 7},
                 blue={"h": 3, "s": 4, "l": 4}, yellow={"h": -4, "s": 6, "l": -3})
        new = hsl.apply_hsl(img, p)
        old = hsl.apply_hsl(img, p, dtype=np.float64)
        self.assertEqual(new.dtype, np.float32)
        u16 = lambda x: np.clip(x.astype(np.float64), 0, 1) * 65535
        self.assertLessEqual(np.abs(np.rint(u16(new)) - np.rint(u16(old))).max(), 1)

    def test_greys_unchanged(self):
        g = np.linspace(0, 1, 33)
        img = np.stack([g, g, g], axis=-1)[None]
        p = hsl.set_all(hsl.neutral_profile(), h=7, s=7, l=-7)
        self.assertLess(np.abs(hsl.apply_hsl(img, p) - img).max(), 1e-6)
        p = hsl.load_profile("Teal & orange")
        self.assertLess(np.abs(hsl.apply_hsl(img, p) - img).max(), 1e-6)

    def test_red_hue_shift_direction_blue_untouched(self):
        red, blue = (0.8, 0.1, 0.1), (0.1, 0.2, 0.8)
        p = prof(red={"h": 3})
        r_out = hsl.apply_hsl(patch(red), p)[0, 0]
        b_out = hsl.apply_hsl(patch(blue), p)[0, 0]
        h0, h1 = lch(red)[2], lch(tuple(r_out))[2]
        # positive = towards rose = falling LCh angle, about 9 degrees
        self.assertLess(h1, h0)
        self.assertAlmostEqual(h0 - h1, 9.0, delta=1.5)
        self.assertLess(np.abs(b_out - np.array(blue)).max(), 1e-4)

    def test_saturation_only_yellow(self):
        yel, blue, red = (0.75, 0.7, 0.4), (0.1, 0.2, 0.8), (0.8, 0.1, 0.1)
        p = prof(yellow={"s": 7})
        c_before = lch(yel)[1]
        c_after = lch(tuple(hsl.apply_hsl(patch(yel), p)[0, 0]))[1]
        self.assertGreater(c_after, c_before * 1.2)
        for other in (blue, red):
            out = hsl.apply_hsl(patch(other), p)[0, 0]
            self.assertLess(np.abs(out - np.array(other)).max(), 1e-4)

    def test_json_round_trip(self):
        p = prof(teal={"h": -2, "s": 5, "l": 7})
        p["name"] = "X"
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "p.json")
            hsl.save_profile(f, p)
            self.assertEqual(hsl.load_profile(f), p)
            sf = os.path.join(d, "slots.json")
            hsl.save_slots(sf, [p, hsl.neutral_profile(), hsl.neutral_profile("C")])
            self.assertEqual(hsl.load_profile(sf), p)
            self.assertEqual(hsl.load_profile(sf + "#3")["name"], "C")
            with self.assertRaises(ValueError):
                hsl.save_slots(sf, [p] * 4)

    def test_presets_load(self):
        presets = hsl.load_presets()
        self.assertGreaterEqual(len(presets), 12)
        for n in ("Neutral", "Warm skin / muted greens", "Teal & orange",
                  "Warm Portrait Film", "Muted Chrome", "Vivid Slide",
                  "Cool Consumer Film", "Golden Hour", "Tungsten Night",
                  "Faded Vintage", "B&W Dramatic", "B&W Classic"):
            p = hsl.load_profile(n)
            self.assertEqual(p["name"], n)
            self.assertIn(p.get("group"), ("Look", "Film", "Monochrome"))
        with self.assertRaises(ValueError):
            hsl.load_profile("nope")

    def test_tone_contrast_fade_grain(self):
        # Contrast S-curve darkens shadows and brightens highlights while keeping mid-grey & endpoints stable
        ramp = np.array([[[0.0, 0.0, 0.0], [0.25, 0.25, 0.25], [0.75, 0.75, 0.75], [1.0, 1.0, 1.0]]], dtype=np.float32)
        p_con = {"name": "C", "sectors": {}, "tone": {"contrast": 5, "fade": 0, "grain": 0}}
        out = hsl.apply_hsl(ramp, p_con)
        self.assertLess(out[0, 1, 0], ramp[0, 1, 0])
        self.assertGreater(out[0, 2, 0], ramp[0, 2, 0])
        self.assertAlmostEqual(float(out[0, 0, 0]), 0.0, places=4)
        self.assertAlmostEqual(float(out[0, 3, 0]), 1.0, places=4)
        # Fade lifts pure black while keeping white at 1.0
        p_fade = {"name": "F", "sectors": {}, "tone": {"contrast": 0, "fade": 5, "grain": 0}}
        out_f = hsl.apply_hsl(ramp, p_fade)
        self.assertGreater(float(out_f[0, 0, 0]), 0.02)
        self.assertAlmostEqual(float(out_f[0, 3, 0]), 1.0, places=4)
        # Grain is deterministic, strongest in midtones, and zero at intensity=0
        mid = np.full((32, 32, 3), 0.5, dtype=np.float32)
        p_grain = {"name": "G", "sectors": {}, "tone": {"contrast": 0, "fade": 0, "grain": 4}}
        g1 = hsl.apply_hsl(mid, p_grain)
        g2 = hsl.apply_hsl(mid, p_grain)
        np.testing.assert_array_equal(g1, g2)
        self.assertGreater(float(np.std(g1)), 0.01)
        np.testing.assert_array_equal(hsl.apply_hsl(mid, p_grain, intensity=0.0), mid)
        # Validation rejects out-of-range or unknown tone keys
        for bad in ({"fade": -1}, {"grain": 8}, {"contrast": 1.5}, {"contrast": True}, {"vignette": 2}):
            with self.assertRaises(ValueError):
                hsl.validate_profile({"name": "x", "sectors": {}, "tone": bad})

    def test_grain_same_on_preview_and_full_size(self):
        p = {"name": "G", "sectors": {}, "tone": {"grain": 4}}
        small = hsl.apply_hsl(np.full((60, hsl.GRAIN_REF_WIDTH, 3), 0.5, np.float32), p)
        big = hsl.apply_hsl(np.full((120, 2 * hsl.GRAIN_REF_WIDTH, 3), 0.5, np.float32), p)
        np.testing.assert_array_equal(big[0, 0], big[1, 1])  # one grain cell = 2x2 pixels
        # seen at the same screen size, the full-size grain is as strong as the preview grain
        down = big[..., 0].reshape(60, 2, hsl.GRAIN_REF_WIDTH, 2).mean(axis=(1, 3))
        self.assertAlmostEqual(float(np.std(down)), float(np.std(small[..., 0])), delta=0.003)
        # group comes only from the built-in presets, never from a posted profile
        self.assertNotIn("group", hsl.validate_profile({"name": "x", "sectors": {}, "group": "Film"}))

    def test_mono_removes_colour(self):
        # B&W looks must be grey at full intensity; sector lightness still acts as a colour filter
        rgb = np.array([[[0.8, 0.2, 0.2], [0.2, 0.6, 0.2], [0.2, 0.3, 0.8]]], dtype=np.float32)
        for n in ("B&W Dramatic", "B&W Classic"):
            p = dict(hsl.load_profile(n))
            p["tone"] = dict(p["tone"], grain=0)
            out = hsl.apply_hsl(rgb, p)
            self.assertLess(float(np.max(np.ptp(out, axis=-1))), 0.01, n)
        half = hsl.apply_hsl(rgb, {"name": "m", "sectors": {}, "tone": {"mono": 1}}, intensity=0.5)
        self.assertGreater(float(np.max(np.ptp(half, axis=-1))), 0.1)
        for bad in (2, -1, 0.5):
            with self.assertRaises(ValueError):
                hsl.validate_profile({"name": "x", "sectors": {}, "tone": {"mono": bad}})

    def test_range_validation(self):
        for bad in (8, -8, 1.5, "1", True):
            with self.assertRaises(ValueError):
                hsl.validate_profile({"name": "x", "sectors": {"red": {"s": bad}}})
        with self.assertRaises(ValueError):
            hsl.validate_profile({"sectors": {"purple": {"s": 1}}})
        with self.assertRaises(ValueError):
            hsl.set_all(hsl.neutral_profile(), s=9)
        hsl.validate_profile({"sectors": {"red": {"s": 7, "h": -7, "l": 7}}})

    def test_wheel_chart_and_cli(self):
        before, after = hsl.wheel_chart(prof(red={"s": 7}), size=64)
        self.assertEqual(before.shape, (64, 64, 3))
        self.assertGreater(np.abs(before - after).max(), 0.01)
        import imageio.v2 as imageio
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "src", "a.jpg")
            os.makedirs(os.path.dirname(src))
            rng = np.random.RandomState(2)
            imageio.imwrite(src, (rng.rand(32, 48, 3) * 255).astype(np.uint8))
            out = os.path.join(d, "o")
            self.assertEqual(hsl.main([src, "--profile", "Teal & orange", "--out", out, "--sheet"]), 0)
            self.assertEqual(sorted(os.listdir(out)),
                             ["a_hsl.jpg", "a_hsl_sheet.jpg", "a_hsl_wheel.jpg"])

    def test_intensity_blend_and_validation(self):
        img = patch((0.7, 0.3, 0.3))
        p = prof(red={"h": 4})
        out0 = hsl.apply_hsl(img, p, intensity=0.0)
        self.assertLess(np.abs(out0 - img).max(), 1e-6)
        out_half = hsl.apply_hsl(img, p, intensity=0.5)
        out_full = hsl.apply_hsl(img, p, intensity=1.0)
        h0, h_half, h_full = lch(img[0, 0])[2], lch(tuple(out_half[0, 0]))[2], lch(tuple(out_full[0, 0]))[2]
        self.assertAlmostEqual(h0 - h_half, (h0 - h_full) * 0.5, delta=0.5)
        for bad in (-0.1, 1.1, True, "0.5"):
            with self.assertRaises(ValueError):
                hsl.apply_hsl(img, p, intensity=bad)

    def test_preview_downscale_and_render(self):
        import imageio.v2 as imageio
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "big.jpg")
            rng = np.random.RandomState(4)
            imageio.imwrite(src, (rng.rand(120, 240, 3) * 255).astype(np.uint8))
            small, is_raw = hsl.read_preview_source(src, max_width=80)
            self.assertFalse(is_raw)
            self.assertEqual(small.shape, (40, 80, 3))
            u8 = hsl.render_preview(small, prof(red={"s": 5}), intensity=0.5)
            self.assertEqual(u8.dtype, np.uint8)
            self.assertEqual(u8.shape, (40, 80, 3))


if __name__ == "__main__":
    unittest.main()
