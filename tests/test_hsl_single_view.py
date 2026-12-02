"""HSL & Looks editor lives inside the single-frame viewer (#viewer), not an overlay <dialog>."""
from html.parser import HTMLParser
import json
import re
import unittest

from tests.web_path import HTML_PATH


class _IdTreeParser(HTMLParser):
    """Collect element IDs along with their ancestor IDs and tag names."""
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack = []
        self.ids = {}  # id -> (tag, set_of_ancestor_ids)

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        el_id = d.get("id")
        if el_id:
            self.ids[el_id] = (tag, {aid for _, aid in self.stack if aid})
        if tag not in self.VOID:
            self.stack.append((tag, el_id))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


class HslSingleViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = HTML_PATH.read_text(encoding="utf-8")
        p = _IdTreeParser()
        p.feed(cls.html)
        cls.ids = p.ids

    def test_no_hsl_overlay_dialog(self):
        self.assertNotIn("hslDlg", self.ids)
        self.assertNotIn("hslBox", self.ids)
        self.assertNotIn("hslBefore", self.ids)
        self.assertNotIn("hslAfter", self.ids)

    def test_looks_and_hsl_editor_ids_inside_viewer(self):
        editor_ids = (
            "vHsl",
            "vHslPanel",
            "hslName",
            "hslCloseBtn",
            "hslUndo",
            "hslRedo",
            "hslEye",
            "hslBrightWrap",
            "hslBright",
            "hslTab0",
            "hslTab1",
            "hslPane0",
            "hslPane1",
            "hslCurName",
            "hslStrip",
            "hslIntensity",
            "hslIntensityOut",
            "hslEditBtn",
            "hslSaveLook",
            "hslDelLook",
            "hslSaveRow",
            "hslSaveName",
            "hslSaveOk",
            "hslSaveCancel",
            "hslAutoInDlg",
            "hslWheelWrap",
            "hslWheel",
            "hslAll",
            "hslTiles",
            "hslResetSec",
            "hslResetAll",
            "hslSlot",
            "hslToSlot",
            "hslFromSlot",
            "hslTiffWrap",
            "hslTiff",
            "hslApply",
            "hslMsg",
        )
        for el_id in editor_ids:
            self.assertIn(el_id, self.ids, f"Missing element #{el_id}")
            _, ancestors = self.ids[el_id]
            self.assertIn("viewer", ancestors, f"#{el_id} must be inside #viewer")

    def test_before_after_overlay_inside_viewer_image_box(self):
        for el_id in ("vHslCmp", "vHslClip", "vImgAfter", "hslHandle", "hslSlide"):
            self.assertIn(el_id, self.ids, f"Missing element #{el_id}")
            _, ancestors = self.ids[el_id]
            self.assertIn("vImgBox", ancestors, f"#{el_id} must be inside #vImgBox")
            self.assertIn("viewer", ancestors, f"#{el_id} must be inside #viewer")

    def test_i18n_keys_present(self):
        m = re.search(r"const I18N=\{en:\{(.*?)\}\};", self.html, re.S)
        self.assertIsNotNone(m, "I18N.en block not found")
        keys = set(re.findall(r'"([^"]+)"\s*:', m.group(1)))
        for k in ("hsl.custom", "hsl.waitBig", "hsl.previewThumb", "hsl.savingOriginal"):
            self.assertIn(k, keys, f"Missing I18N key {k}")


if __name__ == "__main__":
    unittest.main()
