"""Server-side HSL (omcap.server hsl_apply and the HTTP routes) with synthetic images only."""
import base64
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np

import omcap.server as server


class HslWebTests(unittest.TestCase):
    def setUp(self):
        import imageio.v2 as imageio
        self.tmp = tempfile.TemporaryDirectory()
        self.old = (server.CAPTURES, server.HSL_OUT, dict(server.hsl_auto), set(server.allowed_hosts))
        server.CAPTURES = os.path.join(self.tmp.name, "captures")
        server.HSL_OUT = os.path.join(self.tmp.name, "out", "hsl")
        os.makedirs(server.CAPTURES)
        rng = np.random.RandomState(3)
        img = (rng.rand(24, 32, 3) * 255).astype(np.uint8)
        imageio.imwrite(os.path.join(server.CAPTURES, "a.jpg"), img)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.host = "127.0.0.1:%d" % self.srv.server_address[1]
        server.allowed_hosts.add(self.host)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        server.CAPTURES, server.HSL_OUT = self.old[0], self.old[1]
        server.hsl_auto.clear()
        server.hsl_auto.update(self.old[2])
        server.allowed_hosts.clear()
        server.allowed_hosts.update(self.old[3])
        with server.hsl_lock:
            server._hsl_preview_cache.clear()
        self.tmp.cleanup()

    def call(self, path, body=None):
        req = urllib.request.Request("http://" + self.host + path,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_presets_and_apply(self):
        code, b = self.call("/api/hsl/presets")
        self.assertEqual(code, 200)
        names = json.loads(b)["presets"]
        self.assertIn("Neutral", names)
        code, b = self.call("/api/hsl", {"name": "a.jpg", "profile": names[1]})
        self.assertEqual(code, 200)
        out = json.loads(b)["name"]
        self.assertEqual(out, "a_JPG_hsl.jpg")
        self.assertTrue(os.path.isfile(os.path.join(server.HSL_OUT, out)))
        self.assertEqual(os.listdir(server.CAPTURES), ["a.jpg"])   # nothing next to the source
        code, b = self.call("/out-hsl/" + out)
        self.assertEqual((code, b[:2]), (200, b"\xff\xd8"))

    def test_path_safety_and_errors(self):
        code, _ = self.call("/out-hsl/..%2F..%2Fetc%2Fpasswd")
        self.assertNotEqual(code, 200)
        code, _ = self.call("/api/hsl", {"name": "nothere.jpg", "profile": "Neutral"})
        self.assertEqual(code, 502)
        code, _ = self.call("/api/hsl", {"name": "a.jpg", "profile": "No such preset"})
        self.assertEqual(code, 502)

    def test_auto_on_save(self):
        code, _ = self.call("/api/hslauto", {"enabled": True, "preset": "Neutral"})
        self.assertEqual(code, 200)
        server.hsl_auto_run(os.path.join(server.CAPTURES, "a.jpg"))
        target = os.path.join(server.HSL_OUT, "a_JPG_hsl.jpg")
        for _ in range(100):
            if os.path.isfile(target):
                break
            threading.Event().wait(0.05)
        self.assertTrue(os.path.isfile(target))

    def test_preview_endpoint(self):
        code, b = self.call("/api/hsl/preview", {
            "name": "a.jpg", "profile": "Teal & orange", "intensity": 0.5, "max_width": 64
        })
        self.assertEqual((code, b[:2]), (200, b"\xff\xd8"))
        # Editor sends an inline profile dict as well
        code, b = self.call("/api/hsl/preview", {
            "name": "a.jpg",
            "profile": {"name": "Custom", "sectors": {"red": {"h": 2, "s": 3, "l": -1}}},
            "intensity": 0.8, "max_width": 64,
        })
        self.assertEqual((code, b[:2]), (200, b"\xff\xd8"))

    def test_preview_local_and_inline_writes_nothing(self):
        code, b = self.call("/api/hsl/preview", {
            "name": "a.jpg", "profile": "Neutral", "max_width": 64
        })
        self.assertEqual((code, b[:2]), (200, b"\xff\xd8"))
        self.assertFalse(os.path.exists(server.HSL_OUT))  # preview never writes to out/hsl
        with open(os.path.join(server.CAPTURES, "a.jpg"), "rb") as f:
            data_url = "data:image/jpeg;base64," + base64.b64encode(f.read()).decode("ascii")
        code, b2 = self.call("/api/hsl/preview", {
            "image": data_url, "profile": "Teal & orange", "intensity": 0.7, "max_width": 64
        })
        self.assertEqual((code, b2[:2]), (200, b"\xff\xd8"))
        self.assertFalse(os.path.exists(server.HSL_OUT))
        code, _ = self.call("/api/hsl/preview", {"profile": "Neutral"})
        self.assertEqual(code, 502)

    def test_my_looks_and_slots(self):
        p = {"name": "Sunset", "sectors": {"orange": {"h": 1, "s": 4, "l": 1}}}
        code, b = self.call("/api/hsl/looks", {"action": "save", "look": p})
        self.assertEqual(code, 200)
        looks = json.loads(b)["my_looks"]
        self.assertEqual(len(looks), 1)
        self.assertEqual(looks[0]["name"], "Sunset")
        code, b = self.call("/api/hsl", {"name": "a.jpg", "profile": "Sunset", "intensity": 0.5})
        self.assertEqual(code, 200)
        code, b = self.call("/api/hsl/slots", {"slot": 1, "profile": p})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(b)["slots"][1]["sectors"]["orange"]["s"], 4)
        code, b = self.call("/api/hsl/presets")
        data = json.loads(b)
        self.assertEqual(len(data["my_looks"]), 1)
        self.assertEqual(data["slots"][1]["sectors"]["orange"]["s"], 4)
        code, b = self.call("/api/hsl/looks", {"action": "delete", "id": looks[0]["id"]})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(b)["my_looks"], [])

    def test_film_tone_kept_in_my_looks_slots_and_presets(self):
        tone = {"contrast": 2, "fade": 1, "grain": 3, "mono": 1}
        p = {"name": "My B&W", "sectors": {"red": {"h": 0, "s": 0, "l": 2}}, "tone": tone}
        code, b = self.call("/api/hsl/looks", {"action": "save", "look": p})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(b)["my_looks"][0]["tone"], tone)
        code, b = self.call("/api/hsl/slots", {"slot": 0, "profile": p})
        self.assertEqual(json.loads(b)["slots"][0]["tone"], tone)
        data = json.loads(self.call("/api/hsl/presets")[1])
        self.assertEqual(data["my_looks"][0]["tone"], tone)
        self.assertEqual(data["slots"][0]["tone"], tone)
        groups = {l["name"]: l.get("group") for l in data["looks"]}
        self.assertEqual(groups["Golden Hour"], "Film")
        self.assertEqual(groups["B&W Classic"], "Monochrome")
        self.assertNotIn("Classic Chrome", groups)  # brand name of another maker
        code, b = self.call("/api/hsl/preview", {"name": "a.jpg", "profile": "My B&W", "max_width": 64})
        self.assertEqual((code, b[:2]), (200, b"\xff\xd8"))

    def test_validation_and_corrupt_stores(self):
        # non-dict JSON body must return 502, never 409 Not connected
        code, _ = self.call("/api/hsl", ["not", "an", "object"])
        self.assertEqual(code, 502)
        # path traversal via profile string must be rejected
        f = os.path.join(self.tmp.name, "secret.json")
        with open(f, "w", encoding="utf-8") as fh:
            json.dump({"name": "Leak", "sectors": {}}, fh)
        code, _ = self.call("/api/hsl", {"name": "a.jpg", "profile": f})
        self.assertEqual(code, 502)
        # Built-in preset names cannot be overwritten as user looks
        code, _ = self.call("/api/hsl/looks", {"action": "save", "look": {"name": "Neutral", "sectors": {}}})
        self.assertEqual(code, 502)
        # slot index out of bounds
        code, _ = self.call("/api/hsl/slots", {"slot": 3, "profile": {"name": "X", "sectors": {}}})
        self.assertEqual(code, 502)
        # corrupt JSON files in HSL_OUT fall back safely
        os.makedirs(server.HSL_OUT, exist_ok=True)
        for fn in ("my_looks.json", "hsl_slots.json"):
            with open(os.path.join(server.HSL_OUT, fn), "w", encoding="utf-8") as fh:
                fh.write("{corrupt")
        code, b = self.call("/api/hsl/presets")
        self.assertEqual(code, 200)
        data = json.loads(b)
        self.assertEqual(data["my_looks"], [])
        self.assertEqual(len(data["slots"]), 3)
        self.assertTrue(os.path.isfile(os.path.join(server.HSL_OUT, "my_looks.json.bad")))
        self.assertTrue(os.path.isfile(os.path.join(server.HSL_OUT, "hsl_slots.json.bad")))

    def test_duplicate_look_name_reuses_id(self):
        code, b = self.call("/api/hsl/looks", {"action": "save", "look": {"name": "Warm", "sectors": {"red": {"s": 2}}}})
        self.assertEqual(code, 200)
        first = json.loads(b)["my_looks"]
        self.assertEqual(len(first), 1)
        # saving with a different id and different casing updates the same look instead of duplicating
        code, b = self.call("/api/hsl/looks", {"action": "save", "look": {"id": "other_id", "name": "warm", "sectors": {"red": {"s": 5}}}})
        self.assertEqual(code, 200)
        second = json.loads(b)["my_looks"]
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0]["id"], first[0]["id"])
        self.assertEqual(second[0]["sectors"]["red"]["s"], 5)

    def test_mcp_legacy_payload_and_clamp01(self):
        # MCP playback tool posts only {name, profile, tiff} without intensity/auto_bright
        code, b = self.call("/api/hsl", {"name": "a.jpg", "profile": "Teal & orange", "tiff": False})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(b)["name"], "a_JPG_hsl.jpg")
        # /api/hslauto clamps intensity into [0, 1] and preserves omitted keys (MCP sends {enabled, preset} only)
        code, b = self.call("/api/hslauto", {"enabled": True, "preset": "Neutral", "intensity": 0.65, "auto_bright": True})
        self.assertEqual(code, 200)
        code, b = self.call("/api/hslauto", {"enabled": True, "preset": "Teal & orange"})
        self.assertEqual(code, 200)
        auto = json.loads(b)["auto"]
        self.assertEqual(auto["preset"], "Teal & orange")
        self.assertAlmostEqual(auto["intensity"], 0.65)
        self.assertTrue(auto["auto_bright"])
        code, b = self.call("/api/hslauto", {"enabled": True, "preset": "Neutral", "intensity": 2.5})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(b)["auto"]["intensity"], 1.0)
        code, b = self.call("/api/hslauto", {"enabled": False, "preset": "Neutral", "intensity": -0.4})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(b)["auto"]["intensity"], 0.0)

    def test_preview_crop_100(self):
        import io
        import numpy as np
        from PIL import Image
        # Save an 800x600 JPEG with dark outer border and bright red centre patch so we verify true centre cropping
        arr = np.full((600, 800, 3), 20, dtype=np.uint8)
        arr[200:400, 300:500] = (220, 40, 40)
        big = os.path.join(server.CAPTURES, "big.jpg")
        Image.fromarray(arr).save(big, quality=95)
        # Normal preview first, then crop=True must not hit the downscaled cache
        code, b_pre = self.call("/api/hsl/preview", {"name": "big.jpg", "profile": "Neutral", "max_width": 600})
        self.assertEqual(code, 200)
        self.assertEqual(Image.open(io.BytesIO(b_pre)).size, (600, 450))
        code, b = self.call("/api/hsl/preview", {"name": "big.jpg", "profile": "Neutral", "crop": True})
        self.assertEqual(code, 200)
        self.assertTrue(b.startswith(b"\xff\xd8"))
        im = Image.open(io.BytesIO(b))
        self.assertEqual(im.size, (480, 360))
        px = np.asarray(im)
        # Centre of the 480x360 crop must be the bright red patch; corner must be the dark border
        self.assertGreater(int(px[180, 240, 0]), 180)
        self.assertLess(int(px[10, 10, 0]), 50)
        # Reverse cache coexistence: normal max_width right after crop must work without TypeError
        code, b2 = self.call("/api/hsl/preview", {"name": "big.jpg", "profile": "Neutral", "max_width": 500})
        self.assertEqual(code, 200)
        self.assertEqual(Image.open(io.BytesIO(b2)).size, (500, 375))
        # Grain on a >1200 px wide image uses full_width cell scaling (>1 px blocks) in 100 % crop
        wide = os.path.join(server.CAPTURES, "wide.jpg")
        Image.new("RGB", (2400, 1800), (128, 128, 128)).save(wide, quality=95)
        from omcap import hsl
        crop_rgb, _, full_w = hsl.read_crop_preview_source(wide)
        self.assertEqual((crop_rgb.shape[:2], full_w), ((360, 480), 2400))
        grain_prof = {"name": "Grain", "sectors": {}, "tone": {"grain": 7}}
        out_crop = hsl.apply_hsl(crop_rgb, grain_prof, full_width=full_w)
        # 2400 / 1200 = 2 px cells -> adjacent pixels in each 2x2 block match
        self.assertTrue(np.allclose(out_crop[0, 0], out_crop[0, 1]))
        self.assertTrue(np.allclose(out_crop[0, 0], out_crop[1, 0]))
        # Image smaller than 480x360 returns its full size
        small = os.path.join(server.CAPTURES, "small.jpg")
        Image.new("RGB", (200, 150), (40, 90, 160)).save(small, quality=92)
        code, b_sm = self.call("/api/hsl/preview", {"name": "small.jpg", "profile": "Neutral", "crop": True})
        self.assertEqual(code, 200)
        self.assertEqual(Image.open(io.BytesIO(b_sm)).size, (200, 150))
        # Non-boolean crop is rejected
        code, b3 = self.call("/api/hsl/preview", {"name": "big.jpg", "profile": "Neutral", "crop": "yes"})
        self.assertEqual(code, 502)
        self.assertIn("crop", json.loads(b3)["error"])


if __name__ == "__main__":
    unittest.main()
