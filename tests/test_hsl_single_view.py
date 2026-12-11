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

    @unittest.skipUnless(_NODE, "needs node")
    def test_fit_100_crop_wired_for_hsl(self):
        # Extract the real vFitSync, #vFit.onclick, vZoomApply, hslClose, and hslLoadBefore from index.html and run in node.
        fit_sync_m = re.search(r"function vFitSync\(\)\{[\s\S]*?\n\}", self.html)
        fit_click_m = re.search(r"\$\('#vFit'\)\.onclick=\(\)=>\{[\s\S]*?\};", self.html)
        zoom_apply_m = re.search(r"function vZoomApply\(\)\{[^\n]+\}", self.html)
        close_m = re.search(r"function hslClose\(\)\{[\s\S]*?\n\}", self.html)
        load_bef_m = re.search(r"async function hslLoadBefore\(\)\{[\s\S]*?\n\}", self.html)
        for name, m in (("vFitSync", fit_sync_m), ("vFit.onclick", fit_click_m),
                        ("vZoomApply", zoom_apply_m), ("hslClose", close_m), ("hslLoadBefore", load_bef_m)):
            self.assertIsNotNone(m, f"Missing {name}")

        js = f"""
const els = {{
  '#vFit': {{ disabled: false, title: '', textContent: '', onclick: null }},
  '#vAiPanel': {{ hidden: true }},
  '#vHslPanel': {{ hidden: false }},
  '#viewer': {{ hidden: false }},
  '#vImgBox': {{ classList: {{ _s: new Set(), contains: c => els['#vImgBox'].classList._s.has(c), remove: c => els['#vImgBox'].classList._s.delete(c), toggle: c => els['#vImgBox'].classList._s.has(c) ? els['#vImgBox'].classList._s.delete(c) : els['#vImgBox'].classList._s.add(c) }} }},
  '#vImg': {{ src: 'thumb.jpg' }},
  '#vHsl': {{ classList: {{ remove() {{}} }} }},
  '#hslEye': {{ setAttribute() {{}} }},
  '#hslSaveRow': {{ hidden: true }},
  '#hslMsg': {{ className: '', textContent: '' }},
  '#hslBright': {{ checked: false }},
}};
const $ = s => els[s];
const tr = k => k;
let vToken = 1, aiFile = null, aiCropOn = false;
let hslFile = 'a.jpg', hslIsRaw = false, hslCropOn = false, hslBusy = false, hslEye = false;
let hslBefCtrl = null, hslBefUrl = null, hslBefOrig = null, hslThumbUrls = [];
const vZoom = {{ s: 1, x: 0, y: 0 }};
let zoomResets = 0, previews = 0, revoked = [], fetches = [];
const URL = {{ revokeObjectURL: u => revoked.push(u) }};
function vFullScale() {{ return 2.5; }}
function vSetTransform() {{}}
function vZoomReset() {{ zoomResets++; vZoom.s = 1; }}
function vZoomTo(s) {{ vZoom.s = s; }}
function prevPx() {{ return 960; }}
function hslSchedulePreview() {{ previews++; }}
function vHslClearCmp() {{ hslBefUrl = null; hslBefOrig = null; }}
async function hslFetchPreview(body) {{ fetches.push(body); return 'blob:crop-' + fetches.length; }}

{fit_sync_m.group(0)}
{fit_click_m.group(0)}
{zoom_apply_m.group(0)}
{close_m.group(0)}
{load_bef_m.group(0)}

function assertEq(a, b, msg) {{ if (a !== b) throw new Error(msg + ': ' + JSON.stringify(a) + ' !== ' + JSON.stringify(b)); }}

(async () => {{
  // 1. Local JPG: Fit -> 100 % loads crop before & schedules preview, saves hslBefOrig
  vFitSync();
  assertEq(els['#vFit'].textContent, 'view.fit', 'initial fit');
  els['#vFit'].onclick();
  await Promise.resolve(); await Promise.resolve();
  assertEq(hslCropOn, true, 'crop enabled');
  assertEq(els['#vFit'].textContent, 'view.full', 'label 100%');
  assertEq(fetches.length, 1, 'crop before fetched');
  assertEq(fetches[0].crop, true, 'crop flag sent');
  assertEq(hslBefOrig, 'thumb.jpg', 'orig saved');
  assertEq(els['#vImg'].src, 'blob:crop-1', 'before crop applied');
  assertEq(previews, 1, 'after preview scheduled');

  // 2. Pinch zoom in local HSL must NOT alter #vFit label
  vZoom.s = 2.0;
  vZoomApply();
  assertEq(els['#vFit'].textContent, 'view.full', 'zoom keeps 100% label');

  // 3. Toggle back to Fit restores orig and clears hslBefOrig so later big.jpg upgrade is not clobbered
  els['#vFit'].onclick();
  await Promise.resolve();
  assertEq(hslCropOn, false, 'crop disabled');
  assertEq(els['#vFit'].textContent, 'view.fit', 'label fit');
  assertEq(els['#vImg'].src, 'thumb.jpg', 'orig restored');
  assertEq(hslBefOrig, null, 'hslBefOrig cleared');
  assertEq(hslBefUrl, null, 'hslBefUrl cleared');
  assertEq(revoked.includes('blob:crop-1'), true, 'blob revoked');

  // Simulate big.jpg arriving while in Fit mode, then re-entering 100 % -> captures big.jpg
  els['#vImg'].src = 'big.jpg';
  els['#vFit'].onclick();
  await Promise.resolve(); await Promise.resolve();
  assertEq(hslBefOrig, 'big.jpg', 'new big.jpg captured as orig');

  // 4. hslBusy guards #vFit and hslLoadBefore
  hslBusy = true;
  els['#vFit'].onclick();
  assertEq(hslCropOn, true, 'hslBusy blocks toggle');
  hslBusy = false;

  // 5. hslClose resets hslCropOn
  hslClose();
  assertEq(hslCropOn, false, 'hslClose resets hslCropOn');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
        res = subprocess.run([_NODE, "-e", js], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, f"node failed:\n{res.stderr}\n{res.stdout}")


if __name__ == "__main__":
    unittest.main()
