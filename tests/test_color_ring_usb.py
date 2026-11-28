"""Offline tests for USB colour rings on modded firmware vs stock bodies (REQ-F74, REQ-F42). No camera, no sockets."""
import json
import re
import shutil
import subprocess
import threading
import unittest
from pathlib import Path
from unittest import mock

from omcap import mcp_server, ptp_gphoto as pg, server, usb_camera
from omcap.camera import CameraError, WriteBlocked

HTML = Path(server.__file__).with_name("web") / "index.html"
HAVE_OSA = bool(shutil.which("osascript"))


def _base_usb_props(mode=2, pic=34049):
    """Minimal E-M1 USB property descriptors needed by UsbCamera.props()."""
    return {
        0xD006: {"type": 4, "writable": False, "value": mode, "enum": [1, 2, 3, 4, 8]},
        0xD01C: {"type": 6, "writable": True, "value": 1 << 16 | 250,
                 "enum": [0xFFFFFFFA, 0xFFFFFFFD, 0xFFFFFFFC, 1 << 16 | 250]},
        0xD002: {"type": 4, "writable": True, "value": 28, "enum": [28, 40, 56]},
        0xD07F: {"type": 4, "writable": False, "value": 28, "enum": [28]},
        0xD080: {"type": 4, "writable": False, "value": 220, "enum": [220]},
        0xD008: {"type": 4, "writable": True, "value": 0, "enum": [65236, 0, 300]},
        0xD007: {"type": 4, "writable": True, "value": 200, "enum": [65535, 200, 800]},
        0xD01E: {"type": 4, "writable": True, "value": 0, "enum": list(range(len(usb_camera.WB_NAMES)))},
        0xD009: {"type": 4, "writable": True, "value": 1, "enum": [1, 2, 4]},
        0xD010: {"type": 4, "writable": True, "value": pic, "enum": list(usb_camera.PICTURE_VALUES)},
        0xD003: {"type": 4, "writable": True, "value": 2, "enum": [2, 32770, 1, 32769]},
        0xD004: {"type": 4, "writable": True, "value": 32769, "enum": [32769, 2, 4]},
        0xD005: {"type": 4, "writable": True, "value": 2, "enum": [1, 3, 2]},
        0xD00D: {"type": 4, "writable": True, "value": 290, "enum": [258, 32, 290]},
        0xD01B: {"type": 6, "writable": True, "value": 4 << 16 | 3, "enum": [4 << 16 | 3, 16 << 16 | 9]},
        0xD01D: {"type": 4, "writable": True, "value": 1, "enum": [0, 1, 4]},
        0xD01A: {"type": 4, "writable": True, "value": 0, "enum": [0, 32769]},
    }


def _stock_rows():
    """Stock E-M1 4.6 rows: d0b3..d0b5 are PixelSet2..4 with small enums."""
    return {
        0xD0B3: {"type": 4, "writable": True, "value": 1, "enum": [1, 2]},
        0xD0B4: {"type": 4, "writable": True, "value": 1, "enum": [1]},
        0xD0B5: {"type": 4, "writable": True, "value": 3, "enum": [3]},
    }


def _modded_rows(pc=0, hue=0, sat=0):
    """Body 2 (E1099999_pc.BIN) rows: d0b3 Partial Color 0..17, d0b4 CC hue 0..29, d0b5 CC sat -4..+3."""
    return {
        0xD0B3: {"type": 4, "writable": True, "value": pc, "enum": list(range(18))},
        0xD0B4: {"type": 4, "writable": True, "value": hue, "range": (0, 29, 1)},
        0xD0B5: {"type": 4, "writable": True, "value": sat & 0xFFFF,
                 "enum": [65532, 65533, 65534, 65535, 0, 1, 2, 3]},
    }


class FakeUsbPtp:
    """In-memory PTP session tracking descriptor reads (0x1014), live reads (0x1015), and writes (0x1016)."""

    def __init__(self, rows, mode=2, pic=34049):
        self.props = {**_base_usb_props(mode=mode, pic=pic), **rows}
        # Live values (0x1015 GetDevicePropValue) can diverge from stale session-start descriptors (0x1014)
        self.live = {code: d["value"] for code, d in self.props.items()}
        self.ops = []
        self.readback_override = {}

    def prop_desc(self, code):
        self.ops.append(("desc", code))
        return dict(self.props[code])

    def prop_value(self, code, dtype):
        self.ops.append(("get", code))
        return self.live[code]

    def set_prop(self, code, value, dtype):
        self.ops.append(("set", code, value, dtype))
        self.live[code] = self.readback_override.get(code, value)


def _make_usb_cam(rows, allow_write=True, mode=2, pic=34049):
    fake = FakeUsbPtp(rows, mode=mode, pic=pic)
    c = pg.Camera()
    c._ptp = fake
    cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
    cam.gp, cam._c, cam._lock = pg, c, threading.Lock()
    cam.allow_write = allow_write
    cam.gone = False
    cam.last_press = 0.0
    return cam, fake


class UsbColorRingsDetectionAndSafety(unittest.TestCase):
    def test_stock_body_hides_all_three_and_refuses_writes(self):
        cam, fake = _make_usb_cam(_stock_rows())
        props = cam.props()
        for hidden in ("colorcreatorhue", "colorcreatorsat", "colorphase"):
            self.assertNotIn(hidden, props)

        fake.ops.clear()
        for prop, val in (("colorcreatorhue", 10), ("colorcreatorsat", 2), ("colorphase", "step6")):
            with self.assertRaises(CameraError):
                cam.set_prop(prop, val)
        # Never write to PixelSet2/3/4 on a stock body
        self.assertEqual([op for op in fake.ops if op[0] == "set"], [])

    def test_descriptor_gating_cases(self):
        ro = _modded_rows()
        ro[0xD0B4]["writable"] = False
        half = _modded_rows()
        half[0xD0B5] = {"type": 4, "writable": True, "value": 1, "enum": [1, 2]}
        cc_only = _modded_rows()
        cc_only[0xD0B3] = {"type": 4, "writable": True, "value": 1, "enum": [1]}

        cases = [
            ("missing", {}, False, False),
            ("stock", _stock_rows(), False, False),
            ("readonly_d0b4", ro, False, True),
            ("mismatched_d0b5", half, False, True),
            ("cc_only", cc_only, True, False),
            ("full_mod", _modded_rows(), True, True),
        ]
        for label, rows, want_cc, want_pc in cases:
            with self.subTest(case=label):
                cam, fake = _make_usb_cam(rows)
                props = cam.props()
                self.assertEqual("colorcreatorhue" in props, want_cc)
                self.assertEqual("colorcreatorsat" in props, want_cc)
                self.assertEqual("colorphase" in props, want_pc)
                if not want_cc:
                    fake.ops.clear()
                    with self.assertRaises(CameraError):
                        cam.set_prop("colorcreatorhue", 5)
                    self.assertEqual([op for op in fake.ops if op[0] == "set"], [])

    def test_failed_descriptor_check_is_not_cached(self):
        cam, _ = _make_usb_cam(_modded_rows())

        def fail(*_):
            raise usb_camera.CameraError("USB: busy")

        cam._call = fail
        self.assertFalse(cam._has_color_creator())
        self.assertFalse(cam._has_partial_color_hue())
        self.assertIsNone(cam._cc_ok)
        self.assertIsNone(cam._pc_ok)
        for _ in range(usb_camera.RING_CHECK_TRIES - 1):
            cam._has_color_creator()
            cam._has_partial_color_hue()
        self.assertEqual((cam._cc_ok, cam._pc_ok), (False, False))

    def test_descriptor_check_cached_per_session_and_reset_on_rebuild(self):
        cam, fake = _make_usb_cam(_modded_rows())
        ring_codes = {0xD0B3, 0xD0B4, 0xD0B5}
        p1 = cam.props()
        self.assertIn("colorcreatorhue", p1)
        self.assertIn("colorphase", p1)
        self.assertTrue(cam._cc_ok)
        self.assertTrue(cam._pc_ok)

        # Subsequent props() polls in the same session perform 0 descriptor reads for d0b3..d0b5,
        # while still re-reading live 0x1015 values on every poll.
        fake.ops.clear()
        for _ in range(2):
            p = cam.props()
            self.assertIn("colorcreatorhue", p)
            self.assertIn("colorphase", p)
        descs = [code for op, code in (x[:2] for x in fake.ops) if op == "desc" and code in ring_codes]
        gets = [code for op, code in (x[:2] for x in fake.ops) if op == "get" and code in ring_codes]
        self.assertEqual(descs, [])
        self.assertEqual(len(gets), 6)

        # set_prop reuses cache (d0b5 is not queried when writing d0b4)
        fake.ops.clear()
        self.assertEqual(cam.set_prop("colorcreatorhue", 7), "7")
        self.assertNotIn(("desc", 0xD0B5), fake.ops)

        # Resetting cache (as on _open / release / _reopen_locked) re-runs the descriptor check once
        cam._reset_ring_cache()
        fake.ops.clear()
        cam.props()
        cam.props()
        descs_after = [code for op, code in (x[:2] for x in fake.ops) if op == "desc" and code in ring_codes]
        self.assertEqual(sorted(descs_after), [0xD0B3, 0xD0B4, 0xD0B5])

        # release() clears the cache too
        cam.release()
        self.assertIsNone(cam._cc_ok)
        self.assertIsNone(cam._pc_ok)

        # Stock body cached False refuses set_prop without touching USB
        stock_cam, stock_fake = _make_usb_cam(_stock_rows())
        stock_cam.props()
        stock_fake.ops.clear()
        with self.assertRaises(CameraError):
            stock_cam.set_prop("colorcreatorhue", 5)
        self.assertEqual(stock_fake.ops, [])

    def test_modded_body_reads_live_0x1015_when_panel_opens(self):
        # Descriptor (0x1014) still holds session-start 0s, while body changed to hue 10, sat -2, step 12
        cam, fake = _make_usb_cam(_modded_rows(pc=0, hue=0, sat=0))
        fake.live[0xD0B4] = 10
        fake.live[0xD0B5] = 65534  # -2 in u16
        fake.live[0xD0B3] = 12
        fake.ops.clear()

        props = cam.props()
        self.assertEqual(props["colorcreatorhue"]["value"], "10")
        self.assertEqual(props["colorcreatorhue"]["enum"], [str(i) for i in range(30)])
        self.assertEqual(props["colorcreatorsat"]["value"], "-2")
        self.assertEqual(props["colorcreatorsat"]["enum"], ["-4", "-3", "-2", "-1", "0", "1", "2", "3"])
        self.assertEqual(props["colorphase"]["value"], "step12")
        self.assertEqual(props["colorphase"]["enum"], ["step%d" % i for i in range(18)])
        self.assertEqual(props["colorphase"]["names"]["step0"], "Yellow")

        gets = [code for op, code in (x[:2] for x in fake.ops) if op == "get"]
        for code in (0xD0B4, 0xD0B5, 0xD0B3):
            self.assertIn(code, gets)

    def test_writes_clamped_enum_value_not_index_and_reread_0x1015(self):
        cam, fake = _make_usb_cam(_modded_rows())

        # Color Creator hue (d0b4): firmware has no range check -> app clamps to 0..29
        self.assertEqual(cam.set_prop("colorcreatorhue", -5), "0")
        self.assertEqual(cam.set_prop("colorcreatorhue", 10), "10")
        self.assertEqual(cam.set_prop("colorcreatorhue", 99), "29")
        hue_sets = [op[2] for op in fake.ops if op[0] == "set" and op[1] == 0xD0B4]
        self.assertEqual(hue_sets, [0, 10, 29])

        # Color Creator saturation (d0b5): write enum VALUE (65532..65535, 0..3), NEVER index 0..7!
        fake.ops.clear()
        self.assertEqual(cam.set_prop("colorcreatorsat", -9), "-4")
        self.assertEqual(cam.set_prop("colorcreatorsat", "-2"), "-2")
        self.assertEqual(cam.set_prop("colorcreatorsat", -1), "-1")
        self.assertEqual(cam.set_prop("colorcreatorsat", "±0"), "0")
        self.assertEqual(cam.set_prop("colorcreatorsat", "+2"), "2")
        self.assertEqual(cam.set_prop("colorcreatorsat", 9), "3")
        sat_sets = [op[2] for op in fake.ops if op[0] == "set" and op[1] == 0xD0B5]
        self.assertEqual(sat_sets, [65532, 65534, 65535, 0, 2, 3])

        # Partial Color hue (d0b3): clamped to 0..17, accepts stepN or integer
        fake.ops.clear()
        self.assertEqual(cam.set_prop("colorphase", -3), "step0")
        self.assertEqual(cam.set_prop("colorphase", "step6"), "step6")
        self.assertEqual(cam.set_prop("colorphase", 12), "step12")
        self.assertEqual(cam.set_prop("colorphase", 18), "step17")
        self.assertEqual(cam.set_prop("colorphase", "step42"), "step17")
        pc_sets = [op[2] for op in fake.ops if op[0] == "set" and op[1] == 0xD0B3]
        self.assertEqual(pc_sets, [0, 6, 12, 17, 17])

        # Every set is immediately followed by a 0x1015 GetDevicePropValue read-back
        fake.ops.clear()
        fake.readback_override[0xD0B3] = 5  # simulate camera reporting 5 on 0x1015 read-back
        self.assertEqual(cam.set_prop("colorphase", "step9"), "step5")
        relevant = [op[:2] for op in fake.ops if op[0] in ("set", "get")]
        self.assertEqual(relevant, [("set", 0xD0B3), ("get", 0xD0B3)])

    def test_invalid_types_and_readonly_blocked_without_usb_writes(self):
        cam, fake = _make_usb_cam(_modded_rows())
        for prop in ("colorcreatorhue", "colorcreatorsat", "colorphase"):
            for bad in (True, False, "banana", "1.5", float("nan"), float("inf")):
                with self.assertRaises(CameraError):
                    cam.set_prop(prop, bad)
        self.assertEqual([op for op in fake.ops if op[0] == "set"], [])

        ro_cam, ro_fake = _make_usb_cam(_modded_rows(), allow_write=False)
        for prop, val in (("colorcreatorhue", 5), ("colorcreatorsat", 1), ("colorphase", "step3")):
            with self.assertRaises(WriteBlocked):
                ro_cam.set_prop(prop, val)
        self.assertEqual(ro_fake.ops, [])

        # Disconnected camera (self.gone) surfaces "USB: camera not found", not "Not available on this camera"
        gone_cam, gone_fake = _make_usb_cam(_modded_rows())
        gone_cam.gone = True
        for prop, val in (("colorcreatorhue", 5), ("colorcreatorsat", 1), ("colorphase", "step3")):
            with self.assertRaisesRegex(CameraError, "camera not found"):
                gone_cam.set_prop(prop, val)
        self.assertEqual(gone_fake.ops, [])

    def test_libgphoto2_float_range_widget_compatibility(self):
        """python-gphoto2 GP_WIDGET_RANGE returns float from get_value() and requires float in set_value()."""
        class StrictFloatRangeWidget:
            def __init__(self):
                self.val = 7.0

            def get_readonly(self):
                return 0

            def get_type(self):
                return pg.GP_WIDGET_RANGE

            def get_range(self):
                return (0.0, 29.0, 1.0)

            def get_value(self):
                return self.val

            def set_value(self, v):
                if not isinstance(v, float):
                    raise TypeError("GP_WIDGET_RANGE requires float, got %r" % (type(v),))
                self.val = v

        rw = StrictFloatRangeWidget()
        sw = pg.Widget("d0b5", "65535", usb_camera.CC_SAT_RAW, False, pg.GP_WIDGET_RADIO)

        class GphotoBackend:
            def get_single_config(self, name):
                if name == "d0b4":
                    return rw
                if name == "d0b5":
                    return sw
                raise pg.GPhoto2Error("not mocked")

            def set_single_config(self, name, w):
                pass

        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        cam.gp, cam._c, cam._lock = pg, GphotoBackend(), threading.Lock()
        cam.allow_write, cam.gone, cam.last_press = True, False, 0.0
        self.assertTrue(cam._has_color_creator())
        self.assertEqual(cam.set_prop("colorcreatorhue", 19), "19")
        self.assertEqual(rw.val, 19.0)

    def test_server_set_returns_readback_and_blocks_wifi_color_creator(self):
        h = server.Handler.__new__(server.Handler)
        cam, _ = _make_usb_cam(_modded_rows())
        old = (server.cam, server.conn_type, server.state["props_rev"])
        try:
            server.cam, server.conn_type, server.state["props_rev"] = cam, "usb", 0
            res = h._action("/api/set", {"prop": "colorcreatorsat", "value": "-3"})
            self.assertEqual(res, {"value": "-3"})
            self.assertEqual(server.state["props_rev"], 1)

            server.cam, server.conn_type = mock.MagicMock(), "wifi"
            with self.assertRaises(CameraError):
                h._action("/api/set", {"prop": "colorcreatorhue", "value": "10"})
            server.cam.set_prop.assert_not_called()
        finally:
            server.cam, server.conn_type, server.state["props_rev"] = old


@unittest.skipUnless(HAVE_OSA, "needs the JavaScript engine of macOS (osascript)")
class WebColorRingLogic(unittest.TestCase):
    def test_show_rules_for_usb_and_wifi_modes(self):
        h = HTML.read_text(encoding="utf-8")
        snippet = "\n".join([
            re.search(r"^const inMode=.*$", h, re.M).group(0),
            re.search(r"^const inMovie=.*$", h, re.M).group(0),
            re.search(r"^const either=.*$", h, re.M).group(0),
            re.search(r"^const ART_NAMES=.*$", h, re.M).group(0),
            re.search(r"^const isPartColor=.*$", h, re.M).group(0),
            re.search(r"^const isColorCreator=.*$", h, re.M).group(0),
            "var lens=null,APERTURE_MIN=22,trNoCard=false;",
            h[h.index("const FEATURES={"):h.index("\nlet lastProps=null")],
        ])
        code = """(function(){
          %s
          function vis(mode, ct, af){
            var p={takemode:{value:mode}, colortone:{value:ct}, artfilter:{value:af}};
            return [FEATURES.colorcreatorhue.show(p), FEATURES.colorcreatorsat.show(p), FEATURES.colorphase.show(p)];
          }
          return JSON.stringify({
            usb_cc: vis('P', '34049', '34305'),
            usb_nat: vis('P', '2', '34305'),
            usb_pc_pasm: vis('A', '34318', '34318'),
            usb_movie_cc: vis('movie', '34049', '34318'),
            wifi_art_pc: vis('ART', 'natural', 'partcolor'),
            wifi_art_pop: vis('ART', 'natural', 'popart'),
            wifi_pasm_pc: vis('M', 'partcolor', 'popart')
          });
        })()""" % snippet
        r = subprocess.run(["osascript", "-l", "JavaScript", "-e", code], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout.strip())
        self.assertEqual(got["usb_cc"], [True, True, False])
        self.assertEqual(got["usb_nat"], [False, False, False])
        self.assertEqual(got["usb_pc_pasm"], [False, False, True])
        self.assertEqual(got["usb_movie_cc"], [False, False, False])
        self.assertEqual(got["wifi_art_pc"], [False, False, True])
        self.assertEqual(got["wifi_art_pop"], [False, False, False])
        self.assertEqual(got["wifi_pasm_pc"], [False, False, True])

    def test_ring_and_saturation_drag_coalesce_newest_and_use_readback(self):
        h = HTML.read_text(encoding="utf-8")
        controls = h[h.index("let ringDrag=false;"):h.index("function renderProps(")]
        code = """var result='';
        (async function(){
          var canWrite=true, lastProps={colorcreatorhue:{value:'0'}, colorcreatorsat:{value:'0'}}, msgs=[], sentCalls=[], pending=[];
          function tr(k){return k}
          function valName(k,v){return v}
          function msg(t,e){msgs.push([t,!!e])}
          function api(path, body){
            sentCalls.push([path, body.prop, body.value]);
            var p={res:null, rej:null};
            pending.push(p);
            return new Promise(function(resolve, reject){p.res=resolve; p.rej=reject});
          }
          function mkEl(tag){
            var listeners={}, attrs={}, cls=new Set();
            return {
              tag:tag, style:{}, children:[], options:[], value:'', disabled:false,
              classList:{toggle:function(c,on){if(on)cls.add(c);else cls.delete(c)}, contains:function(c){return cls.has(c)}},
              setAttribute:function(k,v){attrs[k]=v}, getAttribute:function(k){return attrs[k]},
              append:function(){for(var i=0;i<arguments.length;i++){var x=arguments[i], j=this.children.indexOf(x); if(j>=0)this.children.splice(j,1); this.children.push(x)}},
              insertBefore:function(a){var j=this.children.indexOf(a); if(j>=0)this.children.splice(j,1); this.children.push(a)},
              addEventListener:function(ev,fn){(listeners[ev]=listeners[ev]||[]).push(fn)},
              removeEventListener:function(ev,fn){listeners[ev]=(listeners[ev]||[]).filter(function(f){return f!==fn})},
              emit:function(ev,e){(listeners[ev]||[]).slice().forEach(function(fn){fn(e||{})})},
              getBoundingClientRect:function(){return {left:0,top:0,width:100,height:100}},
              setPointerCapture:function(){this._cap=true}, hasPointerCapture:function(){return !!this._cap}
            };
          }
          var window=mkEl('window');
          var document={createElementNS:function(_,t){return mkEl(t)}, createElement:function(t){return mkEl(t)}};
          %s
          // 1) 30-step Color Creator hue ring: drag across 3 positions while 1st request is in flight -> only 1st + newest sent
          var opts=[]; for(var i=0;i<30;i++) opts.push(String(i));
          var sel={value:'0', options:opts.map(function(o){return {text:'Hue '+o}})};
          var svg=colorRing('0', opts, sel, 'colorcreatorhue');
          svg.emit('pointerdown', {button:0, pointerId:1, clientX:90, clientY:50, preventDefault:function(){}});
          var dragDuring=ringDrag;
          svg.emit('pointermove', {pointerId:1, clientX:50, clientY:90}); // step 15 (skipped!)
          svg.emit('pointermove', {pointerId:1, clientX:10, clientY:50}); // step 23 (newest!)
          svg.emit('pointerup', {});
          pending[0].res({ok:true, value:sentCalls[0][2]}); await 0; await 0;
          pending[1].res({ok:true, value:'21'}); await 0; await 0; // simulate 0x1015 read-back reporting 21

          // 2) Saturation slider (-4..+3): clamps out-of-bounds, ignores right-click, releases via window, coalesces newest
          var satOpts=['-4','-3','-2','-1','0','1','2','3'];
          var satSel={value:'0'};
          var satInp=colorSatRange('0', satOpts, satSel);
          satInp.emit('pointerdown', {button:2});
          var dragRightClick=ringDrag;
          satInp.emit('pointerdown', {button:0});
          satInp.value='-9'; satInp.emit('input', {}); // clamped to -4, sent first
          satInp.value='1'; satInp.emit('input', {});  // skipped while -4 in flight
          satInp.value='9'; satInp.emit('input', {});  // clamped to 3, newest!
          window.emit('pointerup', {});                // released outside slider -> window listener clears ringDrag
          var dragAfterWindowUp=ringDrag;
          pending[2].res({ok:true, value:'-4'}); await 0; await 0;
          pending[3].res({ok:true, value:'2'}); await 0; await 0; // 0x1015 read-back says 2

          // 3) API errors on ring and slider are not overwritten by done() and revert UI to confirmed value
          msgs.length=0;
          svg.emit('pointerdown', {button:0, pointerId:2, clientX:90, clientY:50, preventDefault:function(){}});
          svg.emit('pointerup', {});
          pending[4].rej(new Error('offline')); await 0; await 0;
          var ringErrMsg=msgs.at(-1), ringRevert=sel.value;

          msgs.length=0;
          satInp.emit('pointerdown', {button:0});
          satInp.value='-2'; satInp.emit('input', {});
          window.emit('pointerup', {});
          pending[5].rej(new Error('busy')); await 0; await 0;
          var satErrMsg=msgs.at(-1), satRevert=[satSel.value, satInp.value];

          console.log('JSON:' + JSON.stringify({
            segCount: svg.children.length - 1,
            dragDuring: dragDuring,
            dragRightClick: dragRightClick,
            dragAfterWindowUp: dragAfterWindowUp,
            ringDragAfter: ringDrag,
            sentCalls: sentCalls.slice(0, 4),
            hueFinal: [lastProps.colorcreatorhue.value, ringRevert],
            satFinal: [lastProps.colorcreatorsat.value, satRevert[0], satRevert[1]],
            ringErrMsg: ringErrMsg,
            satErrMsg: satErrMsg
          }));
        })()""" % controls
        r = subprocess.run(["osascript", "-l", "JavaScript", "-e", code], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = next(ln for ln in r.stderr.splitlines() if "JSON:" in ln)
        got = json.loads(line.split("JSON:", 1)[1].removesuffix(" */"))
        self.assertEqual(got["segCount"], 30)
        self.assertTrue(got["dragDuring"])
        self.assertFalse(got["dragRightClick"])
        self.assertFalse(got["dragAfterWindowUp"])
        self.assertFalse(got["ringDragAfter"])
        self.assertEqual(got["sentCalls"], [
            ["/api/set", "colorcreatorhue", "8"],
            ["/api/set", "colorcreatorhue", "23"],
            ["/api/set", "colorcreatorsat", "-4"],
            ["/api/set", "colorcreatorsat", "3"],
        ])
        self.assertEqual(got["hueFinal"], ["21", "21"])
        self.assertEqual(got["satFinal"], ["2", "2", "2"])
        self.assertEqual(got["ringErrMsg"], ["prop.colorcreatorhue: offline", True])
        self.assertEqual(got["satErrMsg"], ["prop.colorcreatorsat: busy", True])


class McpColorRings(unittest.TestCase):
    MODDED_PROPS = {
        "takemode": {"value": "P", "writable": False, "enum": []},
        "colortone": {"value": "34049", "writable": True, "enum": ["2", "34049", "34318"],
                      "names": {"2": "Natural", "34049": "Color Creator", "34318": "Partial Color"}},
        "colorcreatorhue": {"value": "0", "writable": True, "enum": [str(i) for i in range(30)],
                            "names": dict(usb_camera.CC_HUE_NAMES)},
        "colorcreatorsat": {"value": "0", "writable": True, "enum": [str(s) for s in range(-4, 4)],
                            "names": dict(usb_camera.CC_SAT_NAMES)},
        "colorphase": {"value": "step0", "writable": True, "enum": ["step%d" % i for i in range(18)],
                       "names": dict(usb_camera.COLORPHASE_NAMES)},
    }

    def _call(self, json_map, tool, args, allow_write=True):
        from tests.test_mcp_server import FakeClient, _call, _json_payload
        client = FakeClient(json_map=json_map, allow_write=allow_write)
        res = _call(client, tool, args, allow_write=allow_write)
        return client, res, _json_payload(res) if not res.get("isError") else res["content"][0]["text"]

    def test_choices_offers_rings_only_when_detected_and_mode_matches(self):
        # Single source of truth for colour ring name tables
        self.assertIs(mcp_server.DEFAULT_NAMES["colorphase"], usb_camera.COLORPHASE_NAMES)
        self.assertIs(mcp_server.DEFAULT_NAMES["colorcreatorhue"], usb_camera.CC_HUE_NAMES)
        self.assertIs(mcp_server.DEFAULT_NAMES["colorcreatorsat"], usb_camera.CC_SAT_NAMES)

        # Modded USB in Color Creator (34049): Color Creator offered, removed from body_only; Partial Color hidden
        _, _, cc = self._call({"/api/props": self.MODDED_PROPS}, "camera_settings", {"choices": True}, allow_write=False)
        self.assertIn("colorcreatorhue", cc["selectable"])
        self.assertIn("colorcreatorsat", cc["selectable"])
        self.assertNotIn("colorphase", cc["selectable"])
        self.assertNotIn("Color Creator hue and saturation", cc["body_only"])

        # Modded USB in Partial Color (34318): Partial Color offered; Color Creator hidden
        pc_props = {**self.MODDED_PROPS, "colortone": {**self.MODDED_PROPS["colortone"], "value": "34318"}}
        _, _, pc = self._call({"/api/props": pc_props}, "camera_settings", {"choices": True}, allow_write=False)
        self.assertIn("colorphase", pc["selectable"])
        self.assertEqual(pc["selectable"]["colorphase"]["names"]["step6"], "Magenta")
        self.assertNotIn("colorcreatorhue", pc["selectable"])
        self.assertNotIn("colorcreatorsat", pc["selectable"])

        # Stock USB (no d0b3..d0b5 in /api/props): none offered, Color Creator remains in body_only
        stock_props = {k: v for k, v in self.MODDED_PROPS.items()
                       if k not in ("colorcreatorhue", "colorcreatorsat", "colorphase")}
        _, _, st = self._call({"/api/props": stock_props}, "camera_settings", {"choices": True}, allow_write=False)
        self.assertNotIn("colorcreatorhue", st["selectable"])
        self.assertNotIn("colorphase", st["selectable"])
        self.assertIn("Color Creator hue and saturation", st["body_only"])

    def test_configure_dry_run_and_apply_for_modded_and_stock(self):
        usb_status = {"type": "usb", "allow_write": True}
        # Dry-run in Color Creator resolves human labels ("Hue 10", "+2") without posting
        client, res, plan = self._call(
            {"/api/status": usb_status, "/api/props": self.MODDED_PROPS},
            "camera_configure",
            {"settings": {"colorcreatorhue": "Hue 10", "colorcreatorsat": "+2"}},
        )
        self.assertFalse(res["isError"])
        self.assertTrue(plan["dry_run"])
        self.assertEqual(client.posts, [])
        self.assertEqual({c["prop"]: c["target"] for c in plan["changes"]},
                         {"colorcreatorhue": "10", "colorcreatorsat": "2"})

        # Switching Picture Mode to Color Creator and setting hue/sat in one apply=true call orders colortone first
        nat_props = {**self.MODDED_PROPS, "colortone": {**self.MODDED_PROPS["colortone"], "value": "2"}}
        client, res, applied = self._call(
            {"/api/status": usb_status, "/api/props": nat_props},
            "camera_configure",
            {"settings": {"colorcreatorhue": 10, "colorcreatorsat": -2, "colortone": "Color Creator"}, "apply": True},
        )
        self.assertFalse(res["isError"])
        self.assertTrue(applied["applied"])
        self.assertEqual(client.posts, [
            ("/api/set", {"prop": "colortone", "value": "34049"}),
            ("/api/set", {"prop": "colorcreatorhue", "value": "10"}),
            ("/api/set", {"prop": "colorcreatorsat", "value": "-2"}),
        ])

        # Partial Color over USB accepts colour name ("Magenta") or step number (6)
        pc_props = {**self.MODDED_PROPS, "colortone": {**self.MODDED_PROPS["colortone"], "value": "34318"}}
        client, res, pc_app = self._call(
            {"/api/status": usb_status, "/api/props": pc_props},
            "camera_configure",
            {"settings": {"colorphase": 6}, "apply": True},
        )
        self.assertFalse(res["isError"])
        self.assertEqual(client.posts, [("/api/set", {"prop": "colorphase", "value": "step6"})])

        # Refused when Picture Mode is Natural and colortone is not switched
        client, res, _ = self._call(
            {"/api/status": usb_status, "/api/props": nat_props},
            "camera_configure",
            {"settings": {"colorcreatorhue": 10}, "apply": True},
        )
        self.assertTrue(res["isError"])
        self.assertEqual(client.posts, [])

        # Refused on stock body (props absent)
        stock_props = {k: v for k, v in self.MODDED_PROPS.items()
                       if k not in ("colorcreatorhue", "colorcreatorsat", "colorphase")}
        client, res, _ = self._call(
            {"/api/status": usb_status, "/api/props": stock_props},
            "camera_configure",
            {"settings": {"colorcreatorhue": 10}, "apply": True},
        )
        self.assertTrue(res["isError"])
        self.assertEqual(client.posts, [])


if __name__ == "__main__":
    unittest.main()
