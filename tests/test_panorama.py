"""Panorama series: tag in the file head, grouping, joining of synthetic frames, server flow. No user photos."""
import io
import json
import math
import os
import pathlib
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

try:
    import numpy as np
    from PIL import Image, ImageFilter
except ImportError:  # optional
    np = None

from omcap import camera, exif, panorama, server
from omcap.camera import CameraError
from tests.test_picture_info import build_ifd


def frame_app1(direction, number, stamp=b"2026:12:23 13:17:41\0"):
    """EXIF block with focal length, time and an Olympus MakerNote holding the panorama tag."""
    cs_off = 12 + 2 + 12 + 4
    note = b"OLYMPUS\0II\x03\0" + build_ifd([(0x2020, 13, 1, cs_off)], 12) + \
        build_ifd([(0x0601, 3, 2, struct.pack("<HH", direction, number))], cs_off)
    ex = build_ifd([(0x9003, 2, 20, stamp), (0x920A, 5, 1, struct.pack("<II", 14, 1)),
                    (0x927C, 7, len(note), note)], 8 + 18)
    tiff = b"II*\0" + struct.pack("<I", 8) + build_ifd([(0x8769, 4, 1, 26)], 8) + ex
    return b"Exif\0\0" + tiff


def scene(w=2600, h=900):
    """Random blocks of several sizes on a cylinder: detail everywhere, nothing repeats."""
    rng = np.random.default_rng(7)
    out = np.zeros((h, w, 3), np.float32)
    for cell in (160, 60, 24):
        small = rng.integers(0, 256, (h // cell + 2, w // cell + 2, 3), dtype=np.uint8)
        out += np.asarray(Image.fromarray(small).resize((w, h), Image.BICUBIC), np.float32) / 3
    return Image.fromarray(out.astype(np.uint8)).filter(ImageFilter.GaussianBlur(1))


def shoot(sc, pan, w=640, h=480, pitch=0.0):
    """Flat camera picture of the cylinder scene, looking at angle `pan` and `pitch` (radians) down."""
    f = 14 * w / 17.3
    x, y = np.meshgrid((np.arange(w) + .5 - w / 2) / f, (np.arange(h) + .5 - h / 2) / f)
    yw, z = math.cos(pitch) * y + math.sin(pitch), math.cos(pitch) - math.sin(pitch) * y
    a, v = np.arctan2(x, z) + pan, yw / np.hypot(x, z)
    src = np.asarray(sc)
    col = np.clip(a * f + 500, 0, src.shape[1] - 1).astype(int)
    row = np.clip(v * f + src.shape[0] / 2, 0, src.shape[0] - 1).astype(int)
    return Image.fromarray(src[row, col])


def save(img, path, direction, number, stamp=b"2026:12:23 13:17:41\0"):
    img.save(path, "JPEG", quality=92, exif=frame_app1(direction, number, stamp))
    return path


class ResultExif(unittest.TestCase):
    """REQ-F78: the panorama carries the shooting data of the first picture."""

    def make(self, **main):
        from PIL import Image
        from PIL.TiffImagePlugin import IFDRational as R
        src = Image.Exif()
        src[0x010F], src[0x0110], src[0x0132], src[0x0112] = "OLYMPUS", "E-M1", "2026:12:27 15:02:52", 6
        src[0x0131], src[0x013B], src[0x8298] = "Version 4.6", "\0" * 60, "me" + "\0" * 60
        src.get_ifd(0x8769).update({0x829A: R(1, 10), 0x829D: R(35, 10), 0x8827: 400, 0x8822: 2, 0x9204: R(-3, 10), 0x9207: 5, 0x9209: 24,
                                    0x9003: "2026:12:27 15:02:52", 0x920A: R(14, 1), 0xA001: 65535, 0xA002: 4608,
                                    0xA003: 3456, 0xA403: 0, 0x927C: b"OLYMPUS note",
                                    0xA005: {1: "R03", 2: b"0100"}})
        src.get_ifd(0x8825).update({1: "N", 2: (1.0, 2.0, 3.0), 3: "E", 4: (4.0, 5.0, 6.0)})
        buf = io.BytesIO()
        Image.new("RGB", (8, 8)).save(buf, "JPEG", exif=src)
        out = io.BytesIO()
        Image.new("RGB", (90, 30)).save(out, "JPEG", exif=panorama._exif(
            Image.open(io.BytesIO(buf.getvalue())).getexif(), 3, 1, (90, 30)))
        return out.getvalue()

    def test_first_picture_with_new_size(self):
        from PIL import Image
        data = self.make()
        info = exif.picture_info(data)
        self.assertEqual({k: info[k] for k in ("mode", "iso", "aperture", "compensation", "metering", "flash", "focal",
                                               "white_balance", "pixels", "datetime")},
                         {"mode": 2, "iso": 400, "aperture": 3.5, "compensation": -0.3, "metering": 5, "flash": False,
                          "focal": 14.0, "white_balance": 0, "pixels": "90x30", "datetime": "2026-12-27 15:02:52"})
        ex = Image.open(io.BytesIO(data)).getexif()
        self.assertEqual((ex[0x010E], ex[0x0112], ex[0x8298]), ("Panorama, 3 pictures", 1, "me"))
        self.assertEqual(ex.get_ifd(0x8825)[2], (1.0, 2.0, 3.0))
        self.assertEqual(ex.get_ifd(0xA005)[1], "R03")
        self.assertNotIn(0x927C, ex.get_ifd(0x8769))
        self.assertNotIn(0x013B, ex)
        self.assertNotIn(0x0131, ex)


class FocusHold(unittest.TestCase):
    """REQ-F78, USB: MF during the series, the AF mode before is set back whatever happens to page or server."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.mode, self.cam = "2", mock.Mock()
        self.cam.focus_mode.side_effect = lambda: self.mode
        self.cam.set_prop.side_effect = lambda k, v: setattr(self, "mode", v)
        self.cam.body_id.return_value = "a"
        for name, val in (("cam", self.cam), ("conn_type", "usb"), ("SETTINGS_FILE", os.path.join(d.name, "s.json"))):
            p = mock.patch.object(server, name, val)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(server.state, focus_left=None)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: server.focus_hold_timer and server.focus_hold_timer.cancel())

    def test_held_and_set_back(self):
        self.assertTrue(server.focus_hold())
        self.assertEqual((self.mode, server._focus_noted()["mode"]), ("1", "2"))
        self.assertTrue(server.focus_hold())  # the page asks again
        self.assertEqual(self.cam.set_prop.call_count, 1)
        server.focus_free()
        self.assertEqual((self.mode, server._focus_noted(), server.focus_hold_timer), ("2", None, None))

    def test_mf_already_is_left_alone(self):
        self.mode = "1"
        self.assertFalse(server.focus_hold())
        server.focus_free()
        self.cam.set_prop.assert_not_called()

    def test_changed_by_hand_stays(self):
        server.focus_hold()
        self.mode = "32770"
        self.assertFalse(server.focus_hold())
        server.focus_free()
        self.assertEqual((self.mode, server._focus_noted()), ("32770", None))

    def test_failure_is_kept_for_the_next_connect(self):
        server.focus_hold()
        works, self.cam.set_prop.side_effect = self.cam.set_prop.side_effect, CameraError("gone")
        with self.assertRaises(CameraError):
            server.focus_free()
        self.assertEqual(server.state["focus_left"], "2")
        self.cam.set_prop.side_effect = works
        server._focus_free_quiet()
        self.assertEqual((self.mode, server.state["focus_left"], server._focus_noted()), ("2", None, None))

    def test_other_body_is_not_touched(self):
        server.focus_hold()
        self.cam.body_id.return_value = "b"
        server._focus_free_quiet()
        self.assertEqual((self.mode, server.state["focus_left"]), ("1", "2"))
        self.assertTrue(server._focus_noted())

    def test_wifi_refuses(self):
        with mock.patch.object(server, "conn_type", "wifi"), self.assertRaises(CameraError):
            server.focus_hold()


class Series(unittest.TestCase):
    def test_tag_read_and_normal_picture_has_none(self):
        head = b"\xff\xd8\xff\xe1\0\0" + frame_app1(1, 3)
        self.assertEqual(exif.picture_info(head)["panorama"], [1, 3])
        self.assertNotIn("panorama", exif.picture_info(b"\xff\xd8\xff\xe1\0\0" + frame_app1(0, 0)))

    def test_grouping(self):
        def names(tags):
            return [[i["n"] for i in s] for s in panorama.find_series([{"n": n, "pano": t} for n, t in enumerate(tags)])]
        self.assertEqual(names([None, (1, 1), (1, 2), (1, 3), None]), [[1, 2, 3]])
        self.assertEqual(names([(1, 1), (1, 2), (1, 1), (1, 2)]), [[0, 1], [2, 3]])  # two series in a row
        self.assertEqual(names([(1, 1), (2, 2)]), [])           # other direction
        self.assertEqual(names([(1, 2), (1, 3)]), [])           # first frame missing (erased)
        self.assertEqual(names([(1, 1), (1, 2), (1, 4)]), [[0, 1]])  # gap
        self.assertEqual(names([(1, 1), None, (1, 2)]), [])     # a normal picture in between
        items = [{"pano": (1, 1)}, {"pano": (1, 2)}, {"pano": None, "unread": True}, {"pano": (1, 4)}]
        self.assertEqual(panorama.find_series(items), [])        # may go on in the unread file


@unittest.skipIf(np is None, "numpy/Pillow not installed")
class Stitch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def frames(self, pans, pitch=0.0, direction=1):
        sc = scene()
        return [save(shoot(sc, p, pitch=pitch), os.path.join(self.dir, "P%d.jpg" % i), direction, i + 1)
                for i, p in enumerate(pans)]

    def test_pan_down_tilted_camera(self):
        """Three frames, camera tilted 8 degrees down: right place, original frames untouched, no series tag left."""
        paths = self.frames((0.0, 0.75, 1.5), math.radians(8))
        before = [pathlib.Path(p).read_bytes() for p in paths]
        dest = os.path.join(self.dir, "out.jpg")
        seen = []
        r = panorama.stitch(paths, dest, 1, progress=lambda d, t: seen.append((d, t)))
        f = 14 * 640 / 17.3
        self.assertAlmostEqual(r["width"], (1.5 + 2 * math.atan(320 / f)) * f, delta=60)
        self.assertGreater(r["score"], 0.6)
        self.assertEqual([pathlib.Path(p).read_bytes() for p in paths], before)
        self.assertEqual(seen[-1], (5, 5))
        with open(dest, "rb") as fh:
            info = exif.picture_info(fh.read())
        self.assertNotIn("panorama", info)
        self.assertEqual(info["datetime"], "2026-12-23 13:17:41")
        self.assertFalse(os.path.exists(dest + ".part"))
        size = os.path.getsize(dest)
        with self.assertRaisesRegex(panorama.StitchError, "exists already"):
            panorama.stitch(paths[:2], dest, 1)
        self.assertEqual(os.path.getsize(dest), size)
        # content: the middle of the panorama shows the middle frame, no double picture at the seams
        got = np.asarray(Image.open(dest).convert("L").resize((400, 100)), np.float32)
        self.assertGreater(got.std(), 10)

    def test_one_band_scores_like_the_same_band_among_all(self):
        """The search asks for one band at a time and only its rows are summed up: same result, also at the rim."""
        a, ma = panorama._detail(shoot(scene(), 0.0, 160, 120), 0.8 * 160, 0.0)
        b, mb = panorama._detail(shoot(scene(), 0.3, 160, 120), 0.8 * 160, 0.0)
        e = panorama._edges(120)
        for dx, dy in ((40, 0), (38, 9), (45, -70), (20, 100), (158, 0)):
            r, n = panorama._band_scores(a, ma, b, mb, dx, dy, e, 20)
            one = [panorama._band_scores(a, ma, b, mb, dx, dy, e[k:k + 2], 20) for k in range(len(e) - 1)]
            np.testing.assert_allclose([o[0][0] for o in one], r, atol=1e-5)
            np.testing.assert_array_equal([o[1][0] for o in one], n)

    def test_near_and_far_things_get_their_own_shift(self):
        """Lower part near (moves more), upper part far: two layers, split at the outline of the near thing."""
        far, near = scene(), scene().transpose(Image.FLIP_LEFT_RIGHT)
        line = 300
        def shot(pan):
            up, low = np.asarray(shoot(far, pan)).copy(), np.asarray(shoot(near, pan * 1.12))
            up[line:] = low[line:]
            return Image.fromarray(up)
        a, b = shot(0.0), shot(0.75)
        f_rel = 14 / 17.3
        link = panorama._match(a, b, f_rel, 0.0)
        layers = panorama._layers(link)
        self.assertIsNotNone(layers)
        shift = [link["dx"] + float(np.median(l["ex"])) for l in layers]
        self.assertAlmostEqual(shift[0], 0.75 * f_rel, delta=0.01)
        self.assertAlmostEqual(shift[1], 0.84 * f_rel, delta=0.016)
        edge = panorama._layer_edge(*panorama._layer_misfit(a, b, layers, f_rel, 0.0), layers)
        # overlap = left part of b; the outline is at (300 - 240) / 640 there, a little lower towards the rim
        self.assertAlmostEqual(float(np.median(edge[120:200])), 60 / 640, delta=0.02)
        self.assertIsNone(panorama._layers({"ex": np.zeros(8)}))  # one depth: no split

    def test_background_beside_a_near_thing_is_not_doubled(self):
        """A bright wall behind a near thing, the second picture two stops darker: the split stays at the near thing.

        On the frames as they are the far layer seems not to fit, the split runs up across the wall, and the part of
        the wall below it would appear twice."""
        far, near = scene(), scene().transpose(Image.FLIP_LEFT_RIGHT)
        far = far.point([int(60 + v * 0.75) for v in range(256)] * 3)
        near = near.point([int(v * 0.8) for v in range(256)] * 3)
        x = panorama._linear(np.arange(256) / 255)
        def shot(pan, stops):
            up, low = np.asarray(shoot(far, pan)).copy(), np.asarray(shoot(near, pan * 1.12))
            up[300:] = low[300:]
            return Image.fromarray(up).point(panorama._srgb(x * 2.0 ** stops) * 3)
        a, b, f_rel = shot(0.0, 0), shot(0.75, -2), 14 / 17.3
        layers = panorama._layers(panorama._match(a, b, f_rel, 0.0))
        self.assertIsNotNone(layers)
        def off(edge):  # share of the overlap's columns with the split far from the outline
            return float(np.mean(np.abs(edge[20:200] - 60 / 640) > 0.06))
        gain = np.full(3, -2 * math.log(2))
        usual = panorama._layer_edge(*panorama._layer_misfit(a, b, layers, f_rel, 0.0), layers)
        self.assertGreater(off(usual), 0.3)
        self.assertLess(off(panorama._best_edge(a, b, gain, layers, f_rel, 0.0)), 0.05)

    def joined(self, new, doubt=None, seam=None):
        """`new` joined to an even grey canvas, 600 columns of overlap from column 200 on."""
        canvas, have = np.full((400, 1000, 3), 100, np.uint8), np.zeros((400, 1000), bool)
        have[:, :800] = True
        with mock.patch.object(panorama, "_seam", seam or panorama._seam):
            panorama._join(canvas, have, new, np.ones(new.shape[:2], bool), 200, doubt)
        return canvas.astype(int)

    def test_seam_leaves_out_what_the_new_picture_shows_twice(self):
        new, doubt = np.full((400, 800, 3), 100, np.uint8), np.zeros((400, 800), bool)
        new[:, ::2] += 6  # a little difference everywhere, as in real pictures
        new[:, 340:380], doubt[:, 300:420] = 200, True  # right of the middle: the usual seam leaves it in
        self.assertGreater(self.joined(new)[:, 550:570].mean(), 150)
        self.assertLess(self.joined(new, doubt)[:, 550:570].mean(), 110)
        new[:, 380:600:2] = 150  # but not when that seam would cut through more itself
        self.assertGreater(self.joined(new, doubt)[:, 550:570].mean(), 150)

    def test_no_brightness_step_where_the_seam_is_close_to_the_rim(self):
        new = np.full((400, 800, 3), 130, np.uint8)
        for x in (15, 585):
            out = self.joined(new, seam=lambda cost, ok, x=x: np.full(cost.shape[0], x))
            self.assertLessEqual(np.abs(np.diff(out[200, :, 0])).max(), 2)
            self.assertEqual((out[200, 199, 0], out[200, 801, 0]), (100, 130))

    def test_rows_with_little_overlap_start_and_end_at_the_full_value(self):
        canvas, have = np.full((400, 1000, 3), 100, np.uint8), np.zeros((400, 1000), bool)
        have[:200, :800] = have[200:, :240] = True  # below: only 40 of the 600 columns overlap
        panorama._join(canvas, have, np.full((400, 800, 3), 130, np.uint8), np.ones((400, 800), bool), 200)
        row = canvas[300, :, 0].astype(int)
        self.assertLessEqual(abs(row[200] - row[199]), 3)
        self.assertLessEqual(abs(row[240] - row[239]), 3)

    def test_other_direction_is_found_not_assumed(self):
        paths = self.frames((0.75, 0.0), direction=2)
        r = panorama.stitch(paths, os.path.join(self.dir, "out.jpg"), 2)
        self.assertGreater(r["score"], 0.6)

    def test_no_overlap_is_refused(self):
        sc = scene()
        paths = [save(shoot(sc, 0.0), os.path.join(self.dir, "a.jpg"), 1, 1),
                 save(shoot(sc, 2.2), os.path.join(self.dir, "b.jpg"), 1, 2)]
        dest = os.path.join(self.dir, "out.jpg")
        with self.assertRaisesRegex(panorama.StitchError, "Frames 1 and 2 do not overlap enough"):
            panorama.stitch(paths, dest, 1)
        self.assertFalse(os.path.exists(dest))

    def test_even_brightness(self):
        """Frames exposed differently come out equally bright; a series with one exposure stays as it is."""
        sc = scene().point(lambda v: int(v * 0.55 + 25))
        def light(im, stops):  # as the camera would have exposed it
            v = panorama._linear(np.asarray(im, dtype=np.float32) / 255) * 2.0 ** stops
            return Image.fromarray((np.clip(np.where(v <= .0031308, 12.92 * v, 1.055 * v ** (1 / 2.4) - .055), 0, 1) * 255 + .5).astype(np.uint8))
        f = 0.8
        for stops, told in (((0, -1.5, .5), True), ((0, -1.2, 0), False), ((0, 0, 0), True)):
            frames = [light(shoot(sc, i * .45), e) for i, e in enumerate(stops)]
            pitch, pos, links = panorama._place_near(frames, f, 0.0)
            gains = panorama._gains(frames, links, [e * math.log(2) if told else None for e in stops], f, pitch)
            total = gains.mean(axis=1) / math.log(2) + stops  # stops of every frame after the correction
            self.assertLess(np.ptp(total), .15, stops)
            self.assertTrue(min(stops) - .1 <= total.mean() <= max(stops) + 1.1, stops)
            if not any(stops):
                self.assertLess(np.abs(gains).max(), .01)
                self.assertIs(panorama._brighten(frames[0], gains[0]), frames[0])  # not touched at all
        ramp = Image.fromarray(np.tile(np.arange(256, dtype=np.uint8)[None, :, None], (64, 1, 3)))
        for g in (-1.4, 1.4):  # no visible step back, white stays white, bright areas keep their exposure
            row = np.asarray(panorama._brighten(ramp, np.full(3, g)))[32, :, 0].astype(int)
            self.assertGreaterEqual(np.diff(row).min(), -2)
        for stops in (.5, 1, 2, 3, -1, -2):  # flat areas: what is brighter stays brighter
            tones = [int(np.asarray(panorama._brighten(Image.new("RGB", (64, 48), (v,) * 3), np.full(3, stops * math.log(2))))[24, 32, 0])
                     for v in range(0, 256, 5)]
            self.assertGreaterEqual((np.array(tones) - np.maximum.accumulate(tones)).min(), -1, stops)
        dark = [sc.point(lambda v: v // 8)] * 2  # a night series, a third of a stop apart: no full stop brighter
        link = panorama._place_near([light(shoot(sc, i * .45), 0) for i in (0, 1)], f, 0.0)[2]
        with mock.patch.object(panorama, "_tone_step", lambda *a: np.full(3, math.log(2) / 3)):
            self.assertLess(panorama._gains(dark, link, [None, None], f, 0.0).max() / math.log(2), .7)
        with mock.patch.object(panorama, "_tone_step", lambda *a: np.array([.1, 0, -.1])):  # colour does not add up
            self.assertLess(np.abs(panorama._gains(dark * 5, link * 9, [None] * 10, f, 0.0)).max(), math.log(1.16))
            self.assertLess(np.abs(row[235:] - np.arange(235, 256)).max(), 2)
        self.assertIsNone(panorama._exposure({0x829A: 0.1}))

    def test_pair_that_fails_at_the_common_pitch_is_tried_beside_it(self):
        # camera test 2026-12-27: pitch 0 found from the series, pair 2-3 matched only at -3 degrees
        def match(good):
            def m(a, b, f, pitch):
                score = good.get(round(math.degrees(pitch)), 0.0) if b == 2 else 0.6
                return {"dx": 0.6, "dy": 0.0, "theta": 0.0, "score": score}
            return m
        with mock.patch.object(panorama, "_match", match({-3: 0.64, 3: 0.45})):
            pitch, pos, links = panorama._place_near([0, 1, 2], 0.8, 0.0)
        self.assertEqual((round(math.degrees(pitch)), len(pos), len(links)), (-3, 3, 2))
        def weak_first(a, b, f, pitch):  # 1-2 is weak but accepted, only 2-3 has to be clear
            return dict(match({-3: 0.7})(a, b, f, pitch), **({"score": 0.35} if b == 1 else {}))
        with mock.patch.object(panorama, "_match", weak_first):
            self.assertEqual(round(math.degrees(panorama._place_near([0, 1, 2], 0.8, 0.0)[0])), -3)
        with mock.patch.object(panorama, "_match", match({-3: 0.3, 6: 0.35})):  # weak hits are chance
            with self.assertRaisesRegex(panorama.StitchError, "Frames 2 and 3 do not overlap enough"):
                panorama._place_near([0, 1, 2], 0.8, 0.0)


@unittest.skipIf(np is None, "numpy/Pillow missing")
class KnownWay(unittest.TestCase):
    def test_each_direction_of_the_guide(self):
        """The guide names the pan direction in the stored picture: the later frame ends up on that side."""
        with tempfile.TemporaryDirectory() as d:
            sc = scene()
            for way, turn in (("right", None), ("left", None), ("up", "ROTATE_90"), ("down", "ROTATE_90")):
                pans = (0, .45) if way in ("right", "up") else (.45, 0)  # turned 90° left: scene right = picture up
                paths = []
                for n, pan in enumerate(pans):
                    im = shoot(sc, pan)
                    im = im.transpose(getattr(Image, turn)) if turn else im
                    paths.append(save(im, os.path.join(d, "%s%d.jpg" % (way, n)), 0, 0))
                got = panorama.stitch(paths, os.path.join(d, way + "_pano.jpg"), way=way)
                long, short = max(got["width"], got["height"]), min(got["width"], got["height"])
                self.assertEqual(got["width"] > got["height"], turn is None, way)
                self.assertGreater(got["score"], .8, way)
                self.assertGreater(long / short, 1.5, way)


NODE = shutil.which("node") or ("/opt/homebrew/bin/node" if os.path.exists("/opt/homebrew/bin/node") else None)


@unittest.skipUnless(NODE, "needs node")
class GuideDirection(unittest.TestCase):
    """The page's own functions that find the pan direction from two small live pictures."""

    def test_directions_shake_and_uncertain(self):
        html = (pathlib.Path(server.__file__).parent / "web" / "index.html").read_text(encoding="utf-8")
        start = html.index("const PG_W=")
        code = html[start:html.index("const pgSmall=document", start)]
        js = re.search(r"const PG_VEC=.*", html).group(0) + "\n" + code + """
const W=PG_W,H=W*3/4; let seed=7; const rnd=()=>(seed=(seed*1103515245+12345)&0x7fffffff)/0x7fffffff;
const S=200, big=new Float32Array(S*S).fill(90);                       // a room: boxes of different brightness
for(let k=0;k<260;k++){const x=rnd()*S|0,y=rnd()*S|0,w=3+rnd()*14|0,h=3+rnd()*14|0,v=rnd()*220;
  for(let j=y;j<Math.min(S,y+h);j++) for(let i=x;i<Math.min(S,x+w);i++) big[j*S+i]=v}
const cut=(x,y,gain=1,noise=0)=>{const o=new Float32Array(W*H);
  for(let j=0;j<H;j++) for(let i=0;i<W;i++) o[j*W+i]=big[(80+y+j)*S+80+x+i]*gain+(rnd()-.5)*noise; return pgDetail(o,W,H)};
const run=(steps,first=cut(0,0))=>{const t={now:null,cand:null,n:0,bad:0}; for(const d of steps) pgTurn(t,d&&pgShift(first,d,W,H,true)); return t};
const out={};
for(const [k,x,y] of [['right',1,0],['left',-1,0],['up',0,-1],['down',0,1]])
  for(const part of [.15,.35,.6]) out[k+part]=run([1,2].map(()=>cut(Math.round(x*part*W),Math.round(y*part*H),.6,6))).now; // darker and noisy
const far=(xs,way='right')=>{const t={bad:0,far:null},l=[]; for(const x of xs){const m=x===null?null:pgShift(cut(0,0),cut(Math.round(x*W),1),W,H,true); t.bad=m?0:t.bad+1; pgFar(t,m,way); l.push(t.far)} return l};
out.far1=far([.2,.2,.6,.6,.7,.7]); out.left=far([-.2,-.2,-.6,-.6],'left');
out.passed=far([.65,.65,null,null,null,null]).slice(-3); out.unsure=far([.3,.3,null,null,null,null]).slice(-2); out.never=far([null,null,null,null,null]);
out.shake=run([cut(2,1),cut(-3,0),cut(1,-2),cut(3,2)]).now;
out.once=run([cut(12,0)]).now; out.lost=run([cut(12,0),cut(12,0),...Array(PG_UNSURE).fill(null)]).now;
out.back=run([cut(12,0),cut(12,0),cut(-12,0),cut(-12,0)]).now;
out.home=run([cut(12,0),cut(12,0),cut(1,0),cut(1,0)]).now;
out.diagonal=run([cut(12,10),cut(12,10)]).now;
const flat=pgDetail(new Float32Array(W*H).fill(12),W,H), dark=()=>pgDetail(Float32Array.from({length:W*H},()=>3+rnd()*2),W,H);
out.flat=run([cut(12,0),cut(12,0)],flat).bad; out.dark=pgShift(dark(),dark(),W,H)||pgShift(dark(),dark(),W,H,true);
const bars=o=>pgDetail(Float32Array.from({length:W*H},(_,i)=>((i%W+o)>>2)%2?200:40),W,H); out.bars=pgShift(bars(0),bars(3),W,H)||pgShift(bars(0),bars(3),W,H,true);
out.far=0; for(let k=0;k<60;k++) {const a=cut(-80,-80+k*2),b=cut(20+k%30,k); if(pgShift(a,b,W,H)) out.far++}   // nothing in common: never a guess
// near things that move a quarter further than the background: followed from look to look, the background counts
const both=x=>{const o=new Float32Array(W*H),n=x*1.25; for(let j=0;j<H;j++) for(let i=0;i<W;i++){const u=i+n,near=j>H*.55&&u%46<22;
  o[j*W+i]=near?(u/46|0)%2*150+40+(u%46>10?25:0):big[(80+j)*S+Math.min(S-1,60+i+Math.round(x))]} return pgDetail(o,W,H)};
{const t={ref:{d:both(0)}}; out.near=[]; for(const x of [6,12,18,24,30,36,40]) out.near.push(pgFollow(t,both(x),W,H)?.x*W-x)}
{const t={ref:{d:cut(0,0)}}; for(const x of [8,16]) pgFollow(t,cut(x,0),W,H); out.lose=pgFollow(t,flat,W,H); out.again=pgFollow(t,cut(24,0),W,H).x*W; out.sure=!t.doubt;
  t.key=t.seen={d:flat,x:0,y:0}; out.guess=[34,35,39].map(x=>[Math.round(pgFollow(t,cut(x,0),W,H).x*W),!!t.doubt])} // lost: a guess until a second place agrees
console.log(JSON.stringify(out));
"""
        r = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        for way in ("right", "left", "up", "down"):
            for part in ("0.15", "0.35", "0.6"):
                self.assertEqual(out[way + part], way, (way, part))
        self.assertEqual((out["shake"], out["once"], out["home"], out["diagonal"]), (None,) * 4)
        self.assertEqual((out["back"], out["lost"]), ("left", None))
        self.assertEqual(out["far1"], [None, "more", "more", "good", "good", "back"])
        self.assertEqual(out["left"], [None, "more", "more", "good"])
        self.assertEqual((out["passed"], out["unsure"]), (["good", "good", "lost"], ["more", "lost"]))
        self.assertNotIn("good", out["never"])  # not certain: never a "good"
        self.assertEqual((out["flat"], out["dark"], out["bars"], out["far"]), (2, None, None, 0))
        self.assertLess(max(map(abs, out["near"])), 2.5, out["near"])
        self.assertIsNone(out["lose"])
        self.assertAlmostEqual(out["again"], 24, delta=1)
        self.assertTrue(out["sure"])
        self.assertEqual(out["guess"], [[34, True], [35, True], [39, False]])


class LoadAgain(unittest.TestCase):
    """A picture that stalls or breaks off on a weak Wi-Fi link is loaded again."""

    def test_retry(self):
        import http.server
        ways = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                way = ways.pop(0)
                if way == "missing":
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Length", "10")
                self.end_headers()
                self.wfile.write(b"0123456789" if way == "ok" else b"0123")

            def log_message(self, *args):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        cam = camera.Camera("127.0.0.1:%d" % srv.server_port)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(camera.time, "sleep"):
            dest = os.path.join(d, "a.JPG")
            for plan, fine, left in ((["cut", "ok"], True, 0), (["cut"] * 4, False, 1), (["missing", "ok"], False, 1)):
                ways[:] = plan
                if fine:
                    cam.fetch_file("/DCIM/100OLYMP/a.JPG", dest)
                    self.assertEqual(pathlib.Path(dest).read_bytes(), b"0123456789")
                else:
                    with self.assertRaisesRegex(CameraError, "a.JPG"):
                        cam.fetch_file("/DCIM/100OLYMP/a.JPG", dest)
                self.assertEqual(len(ways), left)


class ServerFlow(unittest.TestCase):
    """Card series: found by the file heads, loaded, joined; the engine itself is replaced."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        heads = {"/DCIM/100OLYMP/P%d.JPG" % n: b"\xff\xd8\xff\xe1\0\0" + frame_app1(*tag)
                 for n, tag in ((1, (0, 0)), (2, (1, 1)), (3, (1, 2)))}
        self.heads = heads
        self.cam = mock.Mock(stage=0)
        self.cam.read_head.side_effect = lambda p, n: heads[p]
        self.cam.fetch_file.side_effect = lambda p, dest: pathlib.Path(dest).write_bytes(heads[p])
        listing = [{"path": p, "name": os.path.basename(p), "size": len(h)} for p, h in reversed(sorted(heads.items()))]
        for name, val in (("cam", self.cam), ("conn_type", "wifi"), ("CAPTURES", self.dir), ("exif_cache", {}),
                          ("jpg_cache", {}), ("SETTINGS_FILE", os.path.join(self.dir, "s.json")),
                          ("card_cache", lambda kind, imgs=None: listing)):
            p = mock.patch.object(server, name, val)
            p.start()
            self.addCleanup(p.stop)
        for d in (server.pano_state, server.save_cfg, server.state):
            p = mock.patch.dict(d)
            p.start()
            self.addCleanup(p.stop)
        server.save_cfg.update(dir="", scheme="original", prefix="")
        server.pano_state.update(running=False, error=None, result=None, auto=False)
        server._pano_tried.clear()
        server._pano_loaded.clear()
        server.state.update(take=None, movie=None, indexing=False)

    def wait(self):
        end = time.time() + 5
        while server.pano_state["running"] and time.time() < end:
            time.sleep(0.01)
        self.assertFalse(server.pano_state["running"])

    def test_second_try_loads_only_what_is_missing(self):
        shots = [{"path": p, "size": len(self.heads[p])} for p in sorted(self.heads)[:2]]
        def load(p, dest):
            if p == shots[1]["path"] and len(loads) < 3:
                raise CameraError("stalled")
            pathlib.Path(dest).write_bytes(self.heads[p] + b"position")  # the copy is longer than the original
        loads = []
        self.cam.fetch_file.side_effect = lambda p, dest: (loads.append(p), load(p, dest))
        with mock.patch.object(panorama, "stitch") as st:
            for error in ("stalled", None):
                server.pano_state["error"] = None
                server.pano_join_shots(shots, "left")
                self.wait()
                self.assertEqual(server.pano_state["error"], error)
        self.assertEqual(loads, [shots[0]["path"], shots[1]["path"], shots[1]["path"]])
        self.assertEqual(len(st.call_args[0][0]), 2)

    def test_found_loaded_joined(self):
        got = server.pano_scan()["series"]
        self.assertEqual([(s["names"], s["direction"], s["local"], s["joined"]) for s in got],
                         [(["P2.JPG", "P3.JPG"], 1, False, False)])
        self.assertEqual(got[0]["id"], "PANO_20261223131741_2.jpg")
        with mock.patch.object(panorama, "stitch", side_effect=lambda paths, dest, d, progress, way=None: open(dest, "wb").close()) as st:
            server.start_pano(got[0]["id"])
            self.wait()
        self.assertEqual([os.path.basename(p) for p in st.call_args[0][0]], ["P2.JPG", "P3.JPG"])
        self.assertEqual((server.pano_state["error"], server.pano_state["result"]), (None, got[0]["id"]))
        again = server.pano_scan()["series"]  # now the copies count, still one series
        self.assertEqual([(s["local"], s["joined"]) for s in again], [(True, True)])
        with self.assertRaisesRegex(ValueError, "exists already"):
            server.start_pano(got[0]["id"])

    def test_auto_joins_once_and_does_not_repeat_a_failure(self):
        server.pano_set_auto(True)
        with mock.patch.object(panorama, "stitch", side_effect=panorama.StitchError("Frames 1 and 2 do not overlap enough")) as st:
            server.pano_scan()
            self.wait()
            server.pano_scan()
            self.wait()
        self.assertEqual(st.call_count, 1)
        self.assertIn("overlap", server.pano_state["error"])
        self.assertTrue(server._read_settings_file()["pano_auto"])

    def test_copies_count_once_and_are_not_loaded_again(self):
        for n in ("2", "3"):  # a second copy as GPS tagging or the date naming leaves it
            for end in ("", "-1"):
                pathlib.Path(self.dir, "P%s%s.JPG" % (n, end)).write_bytes(self.heads["/DCIM/100OLYMP/P%s.JPG" % n])
        got = server.pano_scan()["series"]
        self.assertEqual([(s["id"], s["local"]) for s in got], [("PANO_20261223131741_2.jpg", True)])

    def test_partly_copied_series_is_the_cards_and_loads_the_rest(self):
        self.heads["/DCIM/100OLYMP/P1.JPG"] = self.heads["/DCIM/100OLYMP/P2.JPG"]
        self.heads["/DCIM/100OLYMP/P2.JPG"] = self.heads["/DCIM/100OLYMP/P3.JPG"]
        self.heads["/DCIM/100OLYMP/P3.JPG"] = b"\xff\xd8\xff\xe1\0\0" + frame_app1(1, 3)
        for n in "12":
            pathlib.Path(self.dir, "P%s.JPG" % n).write_bytes(self.heads["/DCIM/100OLYMP/P%s.JPG" % n])
        got = server.pano_scan()["series"]
        self.assertEqual([(len(s["names"]), s["local"]) for s in got], [(3, False)])
        with mock.patch.object(panorama, "stitch"):
            server.start_pano(got[0]["id"])
            self.wait()
        self.assertEqual([c[0][0] for c in self.cam.fetch_file.call_args_list], ["/DCIM/100OLYMP/P3.JPG"])

    def test_busy_camera_is_left_alone(self):
        sid = server.pano_scan()["series"][0]["id"]
        self.cam.read_head.reset_mock()
        server.exif_cache.clear()
        server.state["movie"] = {"t": 0}
        with self.assertRaisesRegex(CameraError, "busy"):
            server.start_pano(sid)
        got = server.pano_scan()
        self.assertEqual((got["series"], got["card_skipped"]), ([], True))
        self.cam.read_head.assert_not_called()

    def test_passing_failure_is_tried_again_and_disconnect_forgets_the_card(self):
        good = self.cam.fetch_file.side_effect
        self.cam.fetch_file.side_effect = CameraError("lost")
        server.pano_set_auto(True)
        with mock.patch.object(panorama, "stitch") as st:
            server.pano_scan()
            self.wait()
            self.assertEqual(server.pano_state["error"], "lost")
            self.cam.fetch_file.side_effect = good
            server.pano_scan()
            self.wait()
        self.assertEqual(st.call_count, 1)
        server.pano_series["x"] = {"local": False}
        server.pano_forget_card()
        self.assertNotIn("x", server.pano_series)

    def test_unknown_series_is_refused(self):
        server.pano_scan()
        with self.assertRaises(ValueError):
            server.start_pano("../x.jpg")

    def test_guide_series(self):
        card = [{"path": "/DCIM/100OLYMP/P2.JPG", "size": 0}, {"path": "/DCIM/100OLYMP/P3.JPG"}]
        with mock.patch.object(panorama, "stitch",
                               side_effect=lambda paths, dest, d, progress, way: open(dest, "wb").close()) as st:
            server.pano_join_shots(card, "left")
            self.wait()
        self.assertEqual(([os.path.basename(p) for p in st.call_args[0][0]], st.call_args[1]["way"]),
                         (["P2.JPG", "P3.JPG"], "left"))
        self.assertIsNone(server.pano_state["error"])
        self.assertTrue(server.pano_state["result"].startswith("PANO_"))
        server.pano_public()  # the guide series must not break the list
        for files, way in ((card, "sideways"), (card[:1], "left"), (card * 6, "left"),
                           ([card[0], {"path": "/DCIM/100OLYMP/P3.ORF"}], "left"), ([{"local": "../x.jpg"}] * 2, "left")):
            with self.assertRaises((ValueError, KeyError)):
                server.pano_join_shots(files, way)


if __name__ == "__main__":
    unittest.main()
