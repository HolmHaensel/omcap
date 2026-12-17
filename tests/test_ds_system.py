"""Design system 1.0 (Quiet Precision V4.0): tokens match Figma, icons resolve, /ds/ route is safe,
and the JS unit tests of the components pass (REQ-D06)."""
import json
import os
import re
import shutil
import subprocess
import unittest

import omcap.server as server

DS = os.path.join(os.path.dirname(server.__file__), "web", "ds")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Theme System V1.0, Figma node 32:482 (read 2026-11-27)
FIGMA = {
    "dark": dict(ground="#141414", surface="#282828", text="#F1EFE8", muted="#BDBDB7",
                 accent="#D4AA62", focus="#7EB89A", recording="#D65C5C", readonly="#969696", disabled="#858585"),
    "daylight": dict(ground="#F5F4F0", surface="#E7E5DF", text="#181818", muted="#595959",
                     accent="#87560F", focus="#256847", recording="#AD3434", readonly="#606060", disabled="#707070"),
    "astro": dict(ground="#080000", surface="#210606", text="#E45A5A", muted="#D25252",
                  accent="#FF7777", focus="#E45A5A", recording="#FF7777", readonly="#D25252", disabled="#B84A4A"),
}


def camera_dir():
    """camera/ is local only (not in git); a worktree finds it next to the main checkout."""
    here = os.path.join(ROOT, "camera")
    if os.path.isdir(here):
        return here
    try:
        common = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=ROOT, capture_output=True,
                                text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return here
    return os.path.join(os.path.dirname(os.path.abspath(os.path.join(ROOT, common))), "camera")


def read(name):
    with open(os.path.join(DS, name), encoding="utf-8") as f:
        return f.read()


class Tokens(unittest.TestCase):
    def blocks(self):
        css = read("tokens.css")
        out = {}
        for theme in FIGMA:
            sel = r':root,\s*\[data-qp-theme="dark"\]' if theme == "dark" else rf'\[data-qp-theme="{theme}"\]'
            m = re.search(sel + r"\s*\{(.*?)\n\}", css, re.S)
            self.assertIsNotNone(m, theme)
            out[theme] = dict(re.findall(r"--qp-([a-z-]+):\s*([^;]+);", m.group(1)))
        return out

    def test_three_themes_match_figma(self):
        for theme, block in self.blocks().items():
            for k, v in FIGMA[theme].items():
                self.assertEqual(block.get(k, "").upper(), v, f"{theme} {k}")

    def test_same_token_names_in_every_theme(self):
        b = self.blocks()
        names = {t: {k for k in b[t] if k in FIGMA["dark"] or k.startswith("capture")} for t in b}
        self.assertEqual(names["dark"], names["daylight"])
        self.assertEqual(names["dark"], names["astro"])

    def test_astro_capture_is_outlined(self):
        b = self.blocks()
        self.assertEqual(b["astro"]["capture-fill"], "var(--qp-surface)")
        self.assertEqual(b["dark"]["capture-fill"], "var(--qp-text)")

    def test_readonly_contrast_at_least_4_5(self):
        """State Contrast V1.1 (Figma 83:2123): read-only values stay legible on ground and surface in every theme."""
        def lum(h):
            def ch(c):
                c = int(h[c:c + 2], 16) / 255
                return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            return 0.2126 * ch(1) + 0.7152 * ch(3) + 0.0722 * ch(5)
        def ratio(a, b):
            la, lb = sorted((lum(a), lum(b)), reverse=True)
            return (la + 0.05) / (lb + 0.05)
        for theme, block in self.blocks().items():
            for bg in ("ground", "surface"):
                self.assertGreaterEqual(ratio(block["readonly"], block[bg]), 4.5, f"{theme} readonly on {bg}")

    def test_capture_disabled_fill(self):
        # Figma variable Capture/Disabled Fill: disabled colour in Dark and Daylight, surface in Astro Red
        b = self.blocks()
        self.assertEqual(b["dark"]["capture-disabled-fill"], "var(--qp-disabled)")
        self.assertEqual(b["daylight"]["capture-disabled-fill"], "var(--qp-disabled)")
        self.assertEqual(b["astro"]["capture-disabled-fill"], "var(--qp-surface)")
        # no state opacity: opacity only as a ValueState pending cue, busy cue or the divider's closing preview
        import re as _re
        for line in read("components.css").splitlines():
            if _re.search(r"(?<!-)opacity:\s*[.\d]", line) and "qp-astro-brightness" not in line:
                self.assertTrue(any(k in line for k in ("qp-state-pending", "aria-busy", "data-closing")), line)

    def test_astro_red_is_red_only(self):
        """No green, blue or white UI paint in Astro Red: every colour token has red dominant, green = blue."""
        for k, v in self.blocks()["astro"].items():
            if not v.startswith("#"):
                continue
            r, g, b = (int(v[i:i + 2], 16) for i in (1, 3, 5))
            self.assertTrue(r > g and r > b and abs(g - b) <= 4, f"{k} {v}")

    def test_typography_v11_tokens(self):
        css = read("tokens.css")
        want = {"track-label-l": "0.07em", "track-label-m": "0.06em", "track-label-s": "0.05em",
                "track-display": "-0.01em", "track-value": "0", "track-prefix": "0.05em", "track-scale": "0"}
        for k, v in want.items():
            self.assertRegex(css, rf"--qp-{k}:\s*{re.escape(v)};", k)
        self.assertIn("300 70px", css)                               # Color Controls value kept at 70 px
        for size in ("64px", "48px"):
            self.assertRegex(css, rf"--qp-display-\w+: 300 {size}")
        # Gallery 1.1: the main value follows the density role (80 px on the desktop)
        self.assertRegex(css, r"--qp-display-xl: 300 var\(--qp-main-size\)")
        self.assertRegex(css, r'\[data-density="desktop"\]\s*\{\s*--qp-main-size: 80px')
        for size in ("32px", "28px", "24px", "22px"):
            self.assertRegex(css, rf"--qp-value-\w+: 400 {size}")
        # tabular figures must survive a later `font:` shorthand: doubled class selector
        self.assertIn(".qp-num.qp-num", css)

    def test_inter_is_bundled_with_its_licence(self):
        with open(os.path.join(DS, "fonts", "InterVariable.woff2"), "rb") as f:
            self.assertEqual(f.read(4), b"wOF2")
        self.assertIn("SIL Open Font License", read("fonts/Inter-OFL.txt"))
        self.assertIn('url("fonts/InterVariable.woff2")', read("tokens.css"))

    def test_components_use_tokens_not_raw_colours(self):
        css = read("components.css")
        raw = [h for h in re.findall(r"#[0-9a-fA-F]{3,8}\b", css) if h.lower() not in ("#000",)]
        self.assertEqual(raw, [])


class Icons(unittest.TestCase):
    def test_sprite_is_well_formed_xml(self):
        # One malformed comment ("--" inside <!-- -->) makes the browser drop every symbol of the sprite
        import xml.etree.ElementTree as ET
        ET.fromstring(read("icons.svg"))

    def test_gallery_icons_exist_in_sprite(self):
        ids = set(re.findall(r'<symbol id="i-([a-z0-9-]+)"', read("icons.svg")))
        self.assertEqual(len(ids), 129)                              # 128 + chevron-down (Gallery 1.1, return A)
        gallery = re.search(r"const ICONS = \[(.*?)\];", read("gallery.html"), re.S).group(1)
        used = set(re.findall(r'"([a-z0-9-]+)"', gallery))
        self.assertEqual(used - ids, set())
        fixture = json.loads(read("fixtures/em1-capabilities-sample.json"))
        drive = {v["icon"] for g in fixture["drive"]["groups"] for v in g["values"]}
        self.assertEqual(drive - ids, set(), "fixture drive icons")
        pic = {v["icon"] for g in fixture["picture"]["groups"] for v in g["values"] if "icon" in v}
        self.assertEqual(pic - ids, set(), "fixture picture mode icons")
        art = {v["icon"] for v in fixture["art"]["values"]}
        self.assertEqual(art - ids, set(), "fixture art filter icons")
        for mod in ("precision.js", "panel.js"):
            js = set(re.findall(r'icon\("([a-z0-9-]+)"', read(mod)))
            self.assertEqual(js - ids, set(), mod)

    def symbol(self, name):
        return re.search(r'<symbol id="i-%s"(.*?)</symbol>' % name, read("icons.svg"), re.S).group(1)

    def test_aspect_ratio_v42_master(self):
        # Icon Audit V4.2 (Figma 18:31): 3:2 landscape and 2:3 portrait outlines, radius 0.75, stroke 1.5
        sym = self.symbol("aspect")
        self.assertIn('viewBox="0 0 24 24"', sym)
        self.assertIn('stroke-width="1.5"', sym)
        rects = re.findall(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)" rx="([\d.]+)"/>', sym)
        self.assertEqual(rects, [("3", "6", "18", "12", ".75"), ("6", "3", "12", "18", ".75")])

    def test_cwb_is_one_line_and_keeps_its_id(self):
        # CWB replaces WB/K (Figma 24:62): one outlined text line, no second "WB" line; id i-wb-kelvin kept
        sym = self.symbol("wb-kelvin")
        paths = re.findall(r'<path [^>]*d="([^"]+)"', sym)
        self.assertEqual(len(paths), 1)
        ys = [float(y) for y in re.findall(r"[ ,HVLCMZ]?-?\d+\.?\d*[ ,](-?\d+\.?\d*)", paths[0])]
        self.assertTrue(min(ys) > 15 and max(ys) < 25, (min(ys), max(ys)))  # one line, centred in 40 x 40
        for n in (1, 2, 3, 4):  # stored WB slots 1-4 stay their own glyphs
            self.assertNotEqual(self.symbol("wb-custom-%d" % n), sym)
        self.assertIn('id="i-wb-auto"', read("icons.svg"))

    def test_optical_exceptions_kept(self):
        # Group AF 1.2 px and ESP inner grid 1 px are deliberate (Icon Audit V4.2), not normalised away
        self.assertIn('stroke-width="1.2"', self.symbol("af-group"))
        self.assertIn('stroke-width="1"', self.symbol("metering-esp"))

    def test_aspect_variants_are_the_figma_originals(self):
        # Icon Audit V4.2: the five single Aspect Ratio variants are kept (Figma 24:260-24:280), 40 x 40, geometry
        # proportional to the ratio
        for ratio, (w, h) in {"4-3": (22.4, 16.8), "3-2": (24, 16), "16-9": (25.6, 14.4), "1-1": (19.2, 19.2), "3-4": (16.8, 22.4)}.items():
            sym = self.symbol("aspect-" + ratio)
            self.assertIn('viewBox="0 0 40 40"', sym)
            d = re.search(r' d="([^"]+)"', sym).group(1)
            xs = [float(x) for x in re.findall(r"H(-?\d+\.?\d*)", d)]  # straight edges between the 0.8 px corners
            ys = [float(y) for y in re.findall(r"V(-?\d+\.?\d*)", d)]
            self.assertAlmostEqual(max(xs) - min(xs) + 1.6, w, places=1, msg=ratio)
            self.assertAlmostEqual(max(ys) - min(ys) + 1.6, h, places=1, msg=ratio)

    def test_sprite_uses_current_colour_only(self):
        svg = read("icons.svg")
        self.assertNotIn("#F1EFE8", svg)
        self.assertNotIn("clip-path", svg)


class Route(unittest.TestCase):
    def test_serves_known_files(self):
        for name in ("tokens.css", "components.css", "precision.js", "panel.js", "views.js", "detent.js", "icons.svg", "gallery.html",
                     "fixtures/em1-capabilities-sample.json", "fonts/InterVariable.woff2", "fonts/Inter-OFL.txt"):
            self.assertTrue(server.ds_path(name), name)

    def test_refuses_traversal_and_unknown_types(self):
        for bad in ("../server.py", "../../README.md", "/etc/passwd", "../web/index.html", "nope.css", "x.py"):
            self.assertIsNone(server.ds_path(bad), bad)


class Fixture(unittest.TestCase):
    def test_values_are_the_cameras_own(self):
        import json
        import xml.etree.ElementTree as ET
        fx = json.loads(read("fixtures/em1-capabilities-sample.json"))
        xml = os.path.join(camera_dir(), "desclist.xml")
        if not os.path.exists(xml):
            self.skipTest("camera/desclist.xml is local only")
        cam = {d.findtext("propname"): (d.findtext("enum") or "").split() for d in ET.parse(xml).getroot().iter("desc")}
        for k, v in fx["props"].items():
            self.assertEqual(v["values"], cam[k], k)


class DriveFixture(unittest.TestCase):
    def test_drive_list_is_the_bodys_own(self):
        """One drive parameter: the grouped list holds exactly the camera's drivemode values (no invented timer steps)."""
        import json
        import xml.etree.ElementTree as ET
        fx = json.loads(read("fixtures/em1-capabilities-sample.json"))
        xml = os.path.join(camera_dir(), "desclist.xml")
        if not os.path.exists(xml):
            self.skipTest("camera/desclist.xml is local only")
        cam = {d.findtext("propname"): (d.findtext("enum") or "").split() for d in ET.parse(xml).getroot().iter("desc")}
        ours = [v["value"] for g in fx["drive"]["groups"] for v in g["values"]]
        self.assertEqual(sorted(ours), sorted(cam["drivemode"]))
        self.assertEqual(sorted(fx["modes"]["labels"]), sorted(["iAuto", "P", "A", "S", "M", "ART", "movie"]))
        self.assertEqual(sorted(fx["modes"]["labels"]), sorted(cam["takemode"]))


class KelvinFixture(unittest.TestCase):
    def test_custom_wb_list_is_the_bodys_usb_list(self):
        import json
        fx = json.loads(read("fixtures/em1-capabilities-sample.json"))
        summ = os.path.join(camera_dir(), "summary.txt")
        if not os.path.exists(summ):
            self.skipTest("camera/summary.txt is local only")
        with open(summ, encoding="utf-8", errors="replace") as f:
            m = re.search(r"d00e rw u16\): Enumeration \[([^\]]*)\]", f.read())
        self.assertEqual(fx["wb"]["custom_kelvin"]["values"], [int(x) for x in m.group(1).split(",")])
        self.assertIsNone(fx["wb"]["correction"]["range"])  # not mapped: nothing invented


@unittest.skipUnless(shutil.which("node"), "node not installed")
class NodeTests(unittest.TestCase):
    def test_modules_resolve_their_imports(self):
        """Every ds module imports what it uses (a missing import only fails when a component is mounted)."""
        ds = DS
        for name in ("precision.js", "panel.js", "views.js", "detent.js"):
            src = read(name)
            used = set(re.findall(r"\b(createDetent|createFeedback|createCommandGate)\(", src))
            defined = set(re.findall(r"export function (\w+)", src)) | set(
                n.strip() for m in re.findall(r"import \{([^}]*)\}", src) for n in m.split(","))
            self.assertEqual(used - defined, set(), name)

    def test_component_logic(self):
        r = subprocess.run(["node", "--test", os.path.join(ROOT, "tests", "ds")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
