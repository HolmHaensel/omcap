"""HSL & Looks editor lives inside the single-frame viewer (#viewer), not an overlay <dialog>."""
from html.parser import HTMLParser
import json
import os
import re
import shutil
import subprocess
import unittest

from tests.web_path import HTML_PATH

_NODE = shutil.which("node") or next(
    (p for p in ("/opt/homebrew/bin/node", "/usr/local/bin/node") if os.path.isfile(p)),
    None,
)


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
            "hslFilter",
            "hslStrip",
            "hslIntensity",
            "hslIntensityOut",
            "hslContrast",
            "hslContrastOut",
            "hslFade",
            "hslFadeOut",
            "hslGrain",
            "hslGrainOut",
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
        for k in ("hsl.custom", "hsl.waitBig", "hsl.previewThumb", "hsl.savingOriginal", "hsl.brightTip"):
            self.assertIn(k, keys, f"Missing I18N key {k}")

    def test_hsl_bright_helper_used_and_tooltip_wired(self):
        self.assertIn('id="hslBrightWrap" class="mut" data-i18n-title="hsl.brightTip"', self.html)
        self.assertIn("function hslBrightInit()", self.html)
        # Both initial RAW detection and JPG->ORF lookup in hslSyncShot must use hslBrightInit()
        start = self.html.index("async function hslSyncShot(")
        end = self.html.index("async function hslOpen(", start)
        sync_body = self.html[start:end]
        self.assertEqual(sync_body.count("hslBrightInit()"), 2)

    @unittest.skipUnless(_NODE, "needs node")
    def test_hsl_bright_onchange_and_shot_switch_behavior(self):
        # Extract the real helpers and #hslBright.onchange handler from index.html and run them in node.
        pref_m = re.search(r"function hslBrightPref\(\)\{[^\n]+\}", self.html)
        init_m = re.search(r"function hslBrightInit\(\)\{[^\n]+\}", self.html)
        chg_m = re.search(r"\$\('#hslBright'\)\.onchange=\(\)=>\{[\s\S]*?\n\};", self.html)
        self.assertIsNotNone(pref_m)
        self.assertIsNotNone(init_m)
        self.assertIsNotNone(chg_m)

        js = f"""
const store = new Map();
const localStorage = {{
  getItem: k => store.has(k) ? store.get(k) : null,
  setItem: (k, v) => store.set(k, String(v)),
}};
const box = {{ checked: true, onchange: null }};
const $ = sel => sel === '#hslBright' ? box : {{}};
let hslAutoCfg = {{ enabled: false, auto_bright: false }};
const autoSent = [];
let loads = 0, previews = 0, thumbs = 0;
function hslAutoSend() {{ autoSent.push({{ ...hslAutoCfg }}); }}
function hslLoadBefore() {{ loads++; }}
function hslSchedulePreview() {{ previews++; }}
function hslRenderThumbs() {{ thumbs++; }}
{pref_m.group(0)}
{init_m.group(0)}
{chg_m.group(0)}

function assertEq(a, b, msg) {{ if (a !== b) throw new Error(msg + ': ' + a + ' !== ' + b); }}

// 1. Auto-HSL off: default on, untick saves pref, switching shot keeps box off, no hslAutoSend
assertEq(hslBrightInit(), true, 'default off-auto');
box.checked = false;
box.onchange();
assertEq(store.get('omcap.hslBright'), '0', 'saved pref 0');
assertEq(autoSent.length, 0, 'no auto send when auto-HSL off');
box.checked = hslBrightInit(); // simulate shot switch
assertEq(box.checked, false, 'stays off after shot switch');

// 2. Auto-HSL on: follows auto_bright, toggling edits hslAutoCfg and calls hslAutoSend, survives shot switch
hslAutoCfg = {{ enabled: true, auto_bright: false }};
box.checked = hslBrightInit();
assertEq(box.checked, false, 'follows auto_bright=false');
box.checked = true;
box.onchange();
assertEq(hslAutoCfg.auto_bright, true, 'updated auto_bright to true');
assertEq(autoSent.length, 1, 'called hslAutoSend once');
assertEq(autoSent[0].auto_bright, true, 'sent auto_bright=true');
assertEq(store.get('omcap.hslBright'), '0', 'localStorage pref untouched while auto-HSL on');
box.checked = hslBrightInit(); // simulate shot switch
assertEq(box.checked, true, 'stays true after shot switch with auto-HSL on');

// Toggle back off with auto-HSL on
box.checked = false;
box.onchange();
assertEq(hslAutoCfg.auto_bright, false, 'updated auto_bright to false');
assertEq(autoSent.length, 2, 'called hslAutoSend twice');
assertEq(autoSent[1].auto_bright, false, 'sent auto_bright=false');
box.checked = hslBrightInit();
assertEq(box.checked, false, 'stays false after shot switch with auto-HSL on');
assertEq(loads, 3, 'hslLoadBefore called');
assertEq(previews, 3, 'hslSchedulePreview called');
assertEq(thumbs, 3, 'hslRenderThumbs called');
"""
        res = subprocess.run([_NODE, "-e", js], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, f"node failed:\n{res.stderr}\n{res.stdout}")

    def test_fit_100_crop_wired_for_hsl(self):
        self.assertIn("else if(!$('#vHslPanel').hidden&&hslFile) full=hslCropOn;", self.html)
        self.assertIn(
            "if(!$('#vHslPanel').hidden&&hslFile){hslCropOn=!hslCropOn;vZoomReset();vFitSync();hslLoadBefore();hslSchedulePreview();return}",
            self.html,
        )
        self.assertIn("if(cropMode) body.crop=true; else body.max_width=prevPx();", self.html)


if __name__ == "__main__":
    unittest.main()
