"""Offline tests for REQ-F58 AI Denoise (E-M1 ISO profile + DRUNet ONNX) & Upscaler + MCP (AI & HSL)."""
import base64
import hashlib
import http.client
import io
import json
import os
import struct
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    np = None
    HAVE_NUMPY = False

try:
    from PIL import Image
    HAVE_PIL = True
except ImportError:
    Image = None
    HAVE_PIL = False

from omcap import ai_models, exif, mcp_server, server
if HAVE_NUMPY:
    from omcap import ai
else:
    ai = None
from tests.helpers import HTML_PATH


class _FakeMcpClient:
    def __init__(self, get_map=None, post_res=None):
        self.get_map = dict(get_map or {})
        self.post_res = dict(post_res or {})
        self.gets = []
        self.posts = []

    def get_json(self, path, timeout=10.0):
        self.gets.append(path)
        return self.get_map.get(path, {})

    def post_json(self, path, body, timeout=10.0):
        self.posts.append((path, body))
        return self.post_res.get(path, {"ok": True})


@unittest.skipUnless(HAVE_NUMPY, "requires numpy")
class TestAiCore(unittest.TestCase):
    def test_output_cap_allows_2x_of_full_em1_raw(self):
        # camera-tested 2026-12-03: 4640x3472 RAW x2 = 64.4 MP must not be refused
        self.assertGreaterEqual(ai.MAX_OUTPUT_PIXELS, 4640 * 3472 * 4)
        self.assertLess(ai.MAX_OUTPUT_PIXELS, 4640 * 3472 * 16)

    def test_em1_noise_profile_monotonic_and_interpolated(self):
        profs = ai.load_em1_noise_profile()
        self.assertEqual(len(profs), 23)
        s200 = ai.sigma_for_iso(200, 0.5)
        s1600 = ai.sigma_for_iso(1600, 0.5)
        s6400 = ai.sigma_for_iso(6400, 0.5)
        s25600 = ai.sigma_for_iso(25600, 0.5)
        self.assertLess(s200, s1600)
        self.assertLess(s1600, s6400)
        self.assertLess(s6400, s25600)
        # Strength 0 disables denoise; strength 1 doubles sigma (clamped <= 50)
        self.assertEqual(ai.sigma_for_iso(1600, 0.0), 0.0)
        self.assertGreater(ai.sigma_for_iso(1600, 1.0), s1600)
        self.assertLessEqual(ai.sigma_for_iso(25600, 1.0), 50.0)

    def test_jpg_sigma_follows_measured_noise_below_the_iso_profile(self):
        rng = np.random.default_rng(1)
        rgb = np.full((320, 320, 3), 0.5, np.float32) + rng.normal(0, 1.5 / 255, (320, 320, 1)).astype(np.float32)
        noise = ai.measure_noise(rgb)
        self.assertAlmostEqual(noise, 1.5, delta=0.25)
        self.assertAlmostEqual(ai.sigma_for_jpg(1600, 0.75, noise), noise, delta=0.01)
        self.assertLess(ai.sigma_for_jpg(1600, 0.75, noise), ai.sigma_for_iso(1600, 0.75))
        # smooth dark areas do not pull the value down
        dark = np.full((320, 320, 3), 0.08, np.float32)
        self.assertAlmostEqual(ai.measure_noise(np.concatenate([rgb, dark])), noise, delta=0.01)
        # never above the profile, off stays off, no usable block -> profile
        self.assertEqual(ai.sigma_for_jpg(1600, 0.75, 40.0), ai.sigma_for_iso(1600, 0.75))
        self.assertEqual(ai.sigma_for_jpg(1600, 0.0, noise), 0.0)
        self.assertIsNone(ai.measure_noise(np.zeros((64, 64, 3), np.float32)))
        self.assertEqual(ai.sigma_for_jpg(1600, 0.75, None), ai.sigma_for_iso(1600, 0.75))

    def test_sharpen_raw_steepens_edges_and_keeps_flat_areas(self):
        rgb = np.full((40, 60, 3), 0.3, np.float32)
        rgb[:, 30:] = 0.6
        out = ai.sharpen_raw(rgb)
        self.assertEqual((out.shape, out.dtype), (rgb.shape, np.float32))
        self.assertTrue(np.allclose(out[:, :20], 0.3, atol=1e-5) and np.allclose(out[:, 40:], 0.6, atol=1e-5))
        self.assertLess(out[20, 29, 0], 0.28)
        self.assertGreater(out[20, 30, 0], 0.62)

    @unittest.skipUnless(HAVE_PIL, "needs Pillow")
    def test_raw_is_sharpened_and_jpg_is_not(self):
        rgb = np.full((64, 64, 3), 0.5, np.float32)
        with tempfile.TemporaryDirectory() as tmp:
            for raw, calls in ((True, 1), (False, 0)):
                f = os.path.join(tmp, "x.orf" if raw else "x.jpg")
                open(f, "wb").close()
                ai._crop_cache.clear()
                with mock.patch.object(ai, "_read_rgb", return_value=(rgb, raw)), \
                        mock.patch.object(ai, "sharpen_raw", side_effect=lambda r, *a: r) as sh:
                    for run in (
                        lambda: ai.process_image(f, os.path.join(tmp, "out")),
                        lambda: ai.process_preview(f, max_width=64),
                        lambda: ai.process_preview(f, max_width=64, denoise=False),
                        lambda: ai.process_crop_preview(f, scale=1),
                        lambda: ai.process_crop_preview(f, scale=1, before=True),
                    ):
                        sh.reset_mock()
                        run()
                        self.assertEqual(sh.call_count, calls)
        ai._crop_cache.clear()

    @unittest.skipUnless(HAVE_PIL, "needs Pillow")
    def test_raw_preview_before_equals_after_at_strength_zero(self):
        rgb = np.random.default_rng(3).random((200, 300, 3), dtype=np.float32)
        with mock.patch.object(ai, "_read_rgb", return_value=(rgb, True)):
            before = ai.process_preview("x.orf", max_width=100, denoise=False)
            after = ai.process_preview("x.orf", max_width=100, strength=0.0, iso=1600)
        self.assertEqual(before, after)

    def test_read_iso_from_olympus_orf_header(self):
        # Minimal little-endian Olympus IIRO ORF: IFD0 at 8 -> ExifIFD (0x8769) at 26 -> ISO (0x8827) = 3200
        hdr = b"IIRO" + struct.pack("<I", 8)
        ifd0 = struct.pack("<H", 1) + struct.pack("<HHII", 0x8769, 4, 1, 26) + struct.pack("<I", 0)
        exif_ifd = struct.pack("<H", 1) + struct.pack("<HHIHH", 0x8827, 3, 1, 3200, 0) + struct.pack("<I", 0)
        raw_orf = hdr + ifd0 + exif_ifd
        self.assertEqual((exif.picture_info(raw_orf) or {}).get("iso"), 3200)
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "PB010001.ORF")
            with open(p, "wb") as f:
                f.write(raw_orf)
            self.assertEqual(ai.read_iso_from_file(p), 3200)

    def test_cli_refuses_captures_or_input_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "PB010001.JPG")
            with open(p, "wb") as f:
                f.write(b"\xff\xd8\xff\xd9")
            with self.assertRaises(SystemExit):
                ai.main([p, "--out", tmp])
            cap = os.path.join(tmp, "captures")
            os.makedirs(cap, exist_ok=True)
            with self.assertRaises(SystemExit):
                ai.main([p, "--out", cap])

    @unittest.skipUnless(HAVE_PIL, "needs Pillow")
    def test_fast_denoise_and_lanczos_upscale_preserve_shapes(self):
        rng = np.random.default_rng(42)
        rgb = np.clip(0.5 + rng.normal(0, 0.08, (64, 80, 3)), 0, 1).astype(np.float32)
        dn, eng = ai.denoise_rgb(rgb, sigma_255=18.0, models_dir=None, engine="fast")
        self.assertEqual(eng, "fast")
        self.assertEqual(dn.shape, rgb.shape)
        self.assertLess(float(np.std(dn)), float(np.std(rgb)))
        up, ueng = ai.upscale_rgb(dn, scale=2, models_dir=None, engine="lanczos")
        self.assertEqual(ueng, "lanczos")
        self.assertEqual(up.shape, (128, 160, 3))
        with self.assertRaises(ValueError):
            ai.upscale_rgb(dn, scale=3)

    def test_tiled_apply_handles_large_image_without_seams(self):
        rgb = np.full((600, 620, 3), 0.4, dtype=np.float32)
        out = ai._tiled_apply(rgb, lambda t: t, tile_size=256, overlap=32, scale=1)
        self.assertEqual(out.shape, rgb.shape)
        self.assertTrue(np.allclose(out, rgb, atol=1e-4))

    def test_read_rgb_uses_fixed_raw_brightness_lift_without_auto_bright(self):
        calls = []

        class _FakeRaw:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def postprocess(self, **kw):
                calls.append(kw)
                return np.full((8, 10, 3), 32768, dtype=np.uint16)

        fake_rawpy = mock.MagicMock()
        fake_rawpy.ColorSpace.sRGB = "sRGB"
        fake_rawpy.imread.return_value = _FakeRaw()
        with mock.patch.dict("sys.modules", {"rawpy": fake_rawpy}):
            rgb, is_raw = ai._read_rgb("PC060057.ORF", half_size=True)
        self.assertTrue(is_raw)
        self.assertEqual(rgb.shape, (8, 10, 3))
        self.assertEqual(len(calls), 1)
        kw = calls[0]
        self.assertTrue(kw["no_auto_bright"])
        self.assertEqual(kw["exp_shift"], 2.5)
        self.assertTrue(kw["half_size"])


@unittest.skipUnless(HAVE_PIL, "needs Pillow")
@unittest.skipUnless(HAVE_NUMPY, "requires numpy")
class TestAiServer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig = (
            server.CAPTURES, server.AI_OUT, server.AI_MODELS,
            set(server.allowed_hosts), server.lan.copy(),
        )
        server.CAPTURES = os.path.join(self.tmp.name, "captures")
        server.AI_OUT = os.path.join(self.tmp.name, "out", "ai")
        server.AI_MODELS = os.path.join(self.tmp.name, "models")
        os.makedirs(server.CAPTURES, exist_ok=True)
        os.makedirs(server.AI_MODELS, exist_ok=True)
        img = Image.fromarray(np.full((48, 64, 3), 128, dtype=np.uint8))
        img.save(os.path.join(server.CAPTURES, "PB010001.JPG"), format="JPEG")
        server.lan.update({"key": None, "url": None})
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.srv.server_address[1]
        server.allowed_hosts.add("127.0.0.1:%d" % self.port)
        self.t = threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.t.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        server.CAPTURES, server.AI_OUT, server.AI_MODELS, ah, ln = self._orig
        server.allowed_hosts.clear(); server.allowed_hosts.update(ah)
        server.lan.clear(); server.lan.update(ln)
        self.tmp.cleanup()

    def _req(self, method, path, body=None, extra_hdr=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        hdr = {"Content-Type": "application/json"} if body is not None else {}
        if extra_hdr:
            hdr.update(extra_hdr)
        raw = json.dumps(body).encode("utf-8") if body is not None else None
        c.request(method, path, raw, hdr)
        r = c.getresponse()
        ct = r.getheader("Content-Type", "")
        data = r.read()
        c.close()
        return r.status, ct, data

    def test_ai_status_preview_and_apply(self):
        code, _, raw = self._req("GET", "/api/ai/status")
        self.assertEqual(code, 200)
        st = json.loads(raw.decode("utf-8"))
        self.assertEqual(st["em1_iso_profiles"], 23)
        self.assertIn(st["denoise_engine"], ("drunet", "fast"))

        # Local preview writes nothing to AI_OUT
        with mock.patch.object(server, "_ai_model_dirs", return_value=[server.AI_MODELS]):
            code, ct, raw = self._req("POST", "/api/ai/preview", {
                "name": "PB010001.JPG", "denoise": True, "strength": 50, "scale": 2, "max_width": 128,
            })
            self.assertEqual(code, 200)
            self.assertIn("image/jpeg", ct)
            self.assertTrue(raw.startswith(b"\xff\xd8"))
            self.assertFalse(os.path.exists(server.AI_OUT))

            # Inline base64 preview also writes nothing
            buf = io.BytesIO()
            Image.new("RGB", (40, 30), (80, 120, 160)).save(buf, format="JPEG")
            b64 = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            code, ct, raw = self._req("POST", "/api/ai/preview", {
                "image": b64, "denoise": True, "strength": 40, "scale": 1, "max_width": 64,
            })
            self.assertEqual(code, 200)
            self.assertIn("image/jpeg", ct)
            self.assertFalse(os.path.exists(server.AI_OUT))

            # Apply writes only to out/ai/ and leaves original untouched; MCP logs output filename
            code, _, raw = self._req("POST", "/api/ai", {
                "name": "PB010001.JPG", "denoise": True, "strength": 60, "scale": 2, "iso": 3200,
            }, extra_hdr={"X-Client": "mcp"})
            self.assertEqual(code, 200)
            res = json.loads(raw.decode("utf-8"))
            self.assertEqual(res["name"], "PB010001_jpg_dn_2x.jpg")
            self.assertEqual(res["width"], 128)
            self.assertEqual(res["height"], 96)
            self.assertTrue(os.path.isfile(os.path.join(server.AI_OUT, "PB010001_jpg_dn_2x.jpg")))
            self.assertEqual(server.state["mcp_log"][-1]["body"].get("out"), "PB010001_jpg_dn_2x.jpg")

            # Serve from /out-ai/
            code, ct, raw = self._req("GET", "/out-ai/PB010001_jpg_dn_2x.jpg")
            self.assertEqual(code, 200)
            self.assertIn("image/jpeg", ct)

            # Strict validation rejects bad scale, denoise, iso, and tiff=True on JPG
            for bad in (
                {"name": "PB010001.JPG", "scale": 3},
                {"name": "PB010001.JPG", "scale": 0},
                {"name": "PB010001.JPG", "scale": ""},
                {"name": "PB010001.JPG", "denoise": "yes"},
                {"name": "PB010001.JPG", "iso": 999999},
                {"name": "PB010001.JPG", "denoise": True, "tiff": True},
            ):
                code, _, _ = self._req("POST", "/api/ai", bad)
                self.assertGreaterEqual(code, 400, msg=f"expected error for {bad}")


class TestAiAndHslMcp(unittest.TestCase):
    def test_write_endpoints_include_ai_and_hsl(self):
        for ep in ("/api/ai", "/api/hsl", "/api/hslauto"):
            self.assertIn(ep, mcp_server.WRITE_ENDPOINTS)

    def test_mcp_playback_ai_and_hsl_params(self):
        client = _FakeMcpClient(
            get_map={"/api/ai/status": {"denoise_engine": "drunet", "upscale_engine": "lanczos", "em1_iso_profiles": 23}},
            post_res={"/api/ai": {"name": "PB010001_orf_dn_2x.jpg", "seconds": 1.2}},
        )
        ctx = {}

        # ai_status
        res = mcp_server.tool_playback(client, {"action": "ai_status"}, ctx)
        self.assertEqual(client.gets, ["/api/ai/status"])
        self.assertEqual(json.loads(res[0]["text"])["em1_iso_profiles"], 23)

        # ai denoise + 2x upscale
        res = mcp_server.tool_playback(client, {
            "action": "ai", "name": "PB010001.ORF", "denoise": True, "strength": 65, "scale": 2, "iso": 3200, "tiff": True,
        }, ctx)
        self.assertEqual(client.posts[-1], ("/api/ai", {
            "name": "PB010001.ORF", "denoise": True, "strength": 65.0, "scale": 2, "iso": 3200, "tiff": True,
        }))
        self.assertTrue(json.loads(res[0]["text"])["ai_applied"])

        # hsl
        mcp_server.tool_playback(client, {
            "action": "hsl", "name": "PB010001.ORF", "profile": "Teal & orange", "tiff": True,
        }, ctx)
        self.assertEqual(client.posts[-1], ("/api/hsl", {
            "name": "PB010001.ORF", "profile": "Teal & orange", "tiff": True,
        }))

        # hsl_auto
        mcp_server.tool_playback(client, {
            "action": "hsl_auto", "enabled": True, "preset": "Teal & orange",
        }, ctx)
        self.assertEqual(client.posts[-1], ("/api/hslauto", {
            "enabled": True, "preset": "Teal & orange",
        }))

        # Validation guards
        with self.assertRaises(ValueError):
            mcp_server.tool_playback(client, {"action": "ai", "name": "PB010001.JPG", "denoise": False, "scale": 1}, ctx)
        with self.assertRaises(ValueError):
            mcp_server.tool_playback(client, {"action": "ai", "name": "PB010001.JPG", "scale": 3}, ctx)

    def test_web_ui_has_ai_viewer_panel_and_mcp_hooks(self):
        with open(HTML_PATH, encoding="utf-8") as f:
            html = f.read()
        for token in (
            'id="vAi"', 'id="vAiPanel"', 'id="vAiCmp"', 'id="vAiBefore"', 'aiCropOn', 'id="aiStrengthSeg"', 'id="aiModels"', '/api/ai/models/download', 'id="aiHandle"',
            'id="aiDenoise"', 'id="aiStrength"', 'id="aiScale"', 'id="aiApply"',
            '"ai.btn"', '"ai.title"', "p==='ai'", "p==='hsl'", "p==='hslauto'",
        ):
            self.assertIn(token, html)

    def test_fit_100_keeps_compare_slider_in_hsl_and_ai(self):
        with open(HTML_PATH, encoding="utf-8") as f:
            html = f.read()
        for token in (
            "function vFullScale()",
            "function vFitSync()",
            "vZoomTo(vFullScale(),0,0)",
        ):
            self.assertIn(token, html)
        self.assertNotIn("ai.cropNeedsFile", html)  # key went away with the old aiFitSync


@unittest.skipUnless(HAVE_NUMPY, "requires numpy")
class PreviewWithoutAi(unittest.TestCase):
    def test_preview_without_denoise_or_upscale_returns_plain_resized_picture(self):
        # the viewer asks for this as the RAW "Before" side (same neutral development as After)
        rgb = np.full((60, 120, 3), 0.25, dtype=np.float32)
        data = ai.process_preview(rgb, max_width=60, denoise=False, scale=1)
        im = Image.open(io.BytesIO(data))
        self.assertEqual(im.size[0], 60)
        self.assertAlmostEqual(np.asarray(im, dtype=np.float32).mean() / 255.0, 0.25, delta=0.02)


@unittest.skipUnless(HAVE_NUMPY, "requires numpy")
class CropPreview(unittest.TestCase):
    def test_crop_preview_is_100_percent_centre_and_scaled(self):
        big = np.zeros((1000, 1200, 3), dtype=np.float32)
        big[400:600, 500:700] = 1.0  # white square in the centre
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "x.orf")
            open(f, "wb").close()
            ai._crop_cache.clear()
            with mock.patch.object(ai, "_read_rgb", return_value=(big, True)) as rd:
                before1 = ai.process_crop_preview(f, scale=1, denoise=False, before=True)
                before2 = ai.process_crop_preview(f, scale=2, denoise=False, before=True)
                after2 = ai.process_crop_preview(f, scale=2, denoise=False, engine="lanczos")
            self.assertEqual(rd.call_count, 1)  # the developed picture is cached for the next preview
        self.assertEqual(Image.open(io.BytesIO(before1)).size, (480, 360))
        self.assertEqual(Image.open(io.BytesIO(before2)).size, (960, 720))
        self.assertEqual(Image.open(io.BytesIO(after2)).size, (960, 720))
        self.assertGreater(np.asarray(Image.open(io.BytesIO(before1)))[180, 240].mean(), 200)


@unittest.skipUnless(HAVE_NUMPY, "requires numpy")
class OutputCap(unittest.TestCase):
    def test_4x_of_big_picture_is_refused(self):
        big = np.zeros((4000, 4000, 3), dtype=np.float32)  # 16 MP, 4x = 256 MP
        with mock.patch.object(ai, "_read_rgb", return_value=(big, True)):
            with self.assertRaises(ValueError):
                ai.process_image("x.orf", tempfile.gettempdir(), scale=4)


_MODEL_BLOB = b"onnx-test-bytes" * 5000


class _ModelHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = _MODEL_BLOB if self.path == "/ok" else _MODEL_BLOB + b"x"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class TestAiModels(unittest.TestCase):
    """AI model download (REQ-F58): pinned SHA-256, no partial files, https only, nothing starts by itself."""

    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _ModelHandler)
        threading.Thread(target=cls.srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def model(self, path="/ok", sha=None, size=None):
        return {"id": "t", "file": "t.onnx", "label": "T", "license": "x", "url": self.base + path,
                "sha256": sha or hashlib.sha256(_MODEL_BLOB).hexdigest(), "size": size or len(_MODEL_BLOB)}

    def test_download_ok_checks_hash_and_leaves_no_part_file(self):
        with tempfile.TemporaryDirectory() as d:
            ai_models._cancel.clear()
            ai_models.fetch(self.model(), d, allow_insecure=True)
            self.assertEqual(sorted(os.listdir(d)), ["t.onnx"])
            self.assertEqual(Path(d, "t.onnx").read_bytes(), _MODEL_BLOB)
            self.assertEqual(ai_models._state["t"]["state"], "done")

    def test_wrong_hash_is_deleted(self):
        with tempfile.TemporaryDirectory() as d:
            ai_models._cancel.clear()
            with self.assertRaises(ValueError):
                ai_models.fetch(self.model(sha="0" * 64), d, allow_insecure=True)
            self.assertEqual(os.listdir(d), [])
            self.assertEqual(ai_models._state["t"]["state"], "error")

    def test_larger_than_expected_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            ai_models._cancel.clear()
            with self.assertRaises(ValueError):
                ai_models.fetch(self.model(path="/big"), d, allow_insecure=True)
            self.assertEqual(os.listdir(d), [])

    def test_plain_http_is_refused_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                ai_models.fetch(self.model(), d)
            self.assertEqual(os.listdir(d), [])

    def test_cancel_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            ai_models._cancel.set()
            try:
                with self.assertRaises(InterruptedError):
                    ai_models.fetch(self.model(), d, allow_insecure=True)
            finally:
                ai_models._cancel.clear()
            self.assertEqual(os.listdir(d), [])
            self.assertEqual(ai_models._state["t"]["state"], "cancelled")

    def test_pinned_catalog_is_https_with_sha256(self):
        for m in ai_models.MODELS:
            self.assertTrue(m["url"].startswith("https://"))
            self.assertEqual(len(m["sha256"]), 64)
            self.assertGreater(m["size"], 1_000_000)

    def test_listing_and_start_skip_installed_models(self):
        with tempfile.TemporaryDirectory() as d:
            m = self.model()
            with mock.patch.object(ai_models, "MODELS", (m,)):
                self.assertFalse(ai_models.listing([d])[0]["installed"])
                Path(d, "t.onnx").write_bytes(b"")
                self.assertTrue(ai_models.listing([d])[0]["installed"])
                with mock.patch.object(ai_models, "fetch") as f:
                    ai_models.start(["t"], d, [d])   # already there: nothing is fetched
                    time.sleep(0.1)
                    f.assert_not_called()
                with self.assertRaises(ValueError):
                    ai_models.start(["nope"], d, [d])


if __name__ == "__main__":
    unittest.main()
