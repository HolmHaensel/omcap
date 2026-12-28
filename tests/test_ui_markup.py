"""Static markup and JS checks for omcap/web/index.html (live view aids and Partial Color ring drag)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests.helpers import read_html

AIDS_KEYS = ["lv.hist", "lv.histRgb", "lv.clip", "lv.peak", "lv.peakColor",
             "lv.peakWhite", "lv.peakBlack", "lv.peakRed", "lv.peakYellow"]


NODE = shutil.which("node") or ("/opt/homebrew/bin/node" if os.path.exists("/opt/homebrew/bin/node") else None)


@unittest.skipUnless(NODE, "node missing")
class Syntax(unittest.TestCase):
    def test_page_script_parses(self):
        script = max(re.findall(r"<script>(.*?)</script>", read_html(), re.S), key=len)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "page.js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(script)
            r = subprocess.run([NODE, "--check", path], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[:500])


@unittest.skipUnless(NODE, "node missing")
class PanoramaFix(unittest.TestCase):
    """What stops a running series: no live view, the magnified view, RAW only (USB), another focal length."""

    def test_reasons(self):
        html = read_html()
        i = html.index("const pgFocal=")
        code = html[i:html.index("const pgFixText=", i)]
        js = """
let st={live:true}, loupe=false, shots=[], isUsb=true, lastProps=null; const pgLoupe=()=>loupe, pgKept=()=>shots; const out=[];
%s
const at=mm=>{st={live:true,lvinfo:mm&&{focal:[12,40,mm]}}};
at(40); out.push(pgFix()); shots=[{focal:40}]; out.push(pgFix()); at(25); out.push(pgFix());
at(null); out.push(pgFix()); shots=[{focal:null}]; at(25); out.push(pgFix());
lastProps={recordmode:{value:'289'}}; out.push(pgFix()); lastProps={recordmode:{value:'32'}}; out.push(pgFix());
isUsb=false; out.push(pgFix()); isUsb=true;
loupe=true; out.push(pgFix()); st.live=false; out.push(pgFix());
console.log(JSON.stringify(out))""" % code
        r = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[:500])
        self.assertEqual(json.loads(r.stdout), [None, None, "pg.focal", None, None, None, "pg.rawOnly", None, "pg.loupe", "pg.needLive"])


@unittest.skipUnless(NODE, "node missing")
class PanoramaCount(unittest.TestCase):
    """Only pictures the camera has saved are counted, and joining shows no other number of pictures."""

    def test_numbers(self):
        html = read_html()
        cut = lambda a, b: html[html.index(a):html.index(b, html.index(a))]
        js = """
const tr=(k,v)=>k+JSON.stringify(v); const out=[];
%s
%s
const f={path:'a'};
out.push(pgText([],'x'),pgText([{file:null}],'x'),pgText([{file:f},{file:null}],'x'),pgText([{file:f},{file:f}],'x'));
out.push(panoBusy({id:'P',done:4,total:8,series:[{id:'P',names:['1','2','3']}]}));
console.log(JSON.stringify(out))""" % (cut("function pgText(", "\nfunction pgSay("), cut("function panoBusy(", "\nfunction panoShow("))
        r = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[:500])
        self.assertEqual(json.loads(r.stdout), [
            "x", 'pg.saving{"n":0,"tip":"x"}', 'pg.saving{"n":1,"tip":"x"}', 'pg.count{"n":2,"tip":"x"}',
            'pano.busy{"n":3,"pct":50}'])


@unittest.skipUnless(NODE, "node missing")
class LocalExif(unittest.TestCase):
    """The preview reads the shooting data of a picture on the computer by name; a panorama names its pictures."""

    def test_local(self):
        html = read_html()
        cut = lambda a, b: html[html.index(a):html.index(b, html.index(a))]
        js = """
const tr=(k,v)=>k+(v?v.n:''), isJpg=f=>/jpe?g$/i.test(f.name), exifCache=new Map(), asked=[];
const api=async u=>{asked.push(u); return {exif:{iso:200}}};
%s
%s
(async()=>{
  const f={name:'PANO_20260101120000_3.jpg',local:'PANO_20260101120000_3.jpg'};
  const x=await exifOf(f); await exifOf({name:'A.JPG',path:'/DCIM/A.JPG'}); const none=await exifOf({name:'last.jpg'});
  console.log(JSON.stringify([x,none,asked,panoFrames(f),panoFrames({local:'A.JPG'})]));
})()""" % (cut("async function exifOf(", "\nconst fnum="), cut("function panoFrames(", "\nfunction exifRows("))
        r = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[:500])
        self.assertEqual(json.loads(r.stdout), [
            {"iso": 200}, None, ["/api/exif?name=PANO_20260101120000_3.jpg", "/api/exif?path=%2FDCIM%2FA.JPG"],
            "exif.panoOf3", None])


@unittest.skipUnless(NODE, "node missing")
class ViewerPan(unittest.TestCase):
    """A zoomed picture can be moved to its own edges, never into the empty part of the box."""

    def test_stops_at_the_picture(self):
        html = read_html()
        i = html.index("function vZoomClamp(){")
        code = html[i:html.index("addEventListener('resize'", i)]
        js = """
const out=[]; let im, vZoom; const $=id=>id==='#vImg'?im:{getBoundingClientRect:()=>({width:1000,height:600})};
%s
for(const [w,h] of [[9744,2946],[4608,3456],[3456,4608]]) for(const s of [1,1.5,3]){
  im={naturalWidth:w,naturalHeight:h}; vZoom={s,x:-1e5,y:1e5}; vZoomClamp(); out.push([vZoom.x,vZoom.y].map(v=>Math.round(v)+0));
}
console.log(JSON.stringify(out))""" % code
        r = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[:500])
        self.assertEqual(json.loads(r.stdout), [[0, 0], [-250, 0], [-1000, 154],     # panorama
                                                [0, 0], [-100, 150], [-700, 600],    # 4:3
                                                [0, 0], [0, 150], [-175, 600]])      # upright


class AstroColours(unittest.TestCase):
    def test_every_colour_token_has_an_astro_value(self):
        html = read_html()
        root = html[html.index(":root {"):html.index("/* Type */")]
        astro = html[html.index("body.astro {"):]
        names = set(re.findall(r"(--[\w-]+):", root))
        self.assertGreater(len(names), 15)
        self.assertEqual(names - set(re.findall(r"(--[\w-]+):", astro[:astro.index("}")])), set())


@unittest.skipUnless(NODE, "node missing")
class AstroSwitch(unittest.TestCase):
    """Red with Star AF, also while a panorama pauses it; normal otherwise."""

    def test_states(self):
        html = read_html()
        i = html.index("function astroUi(){")
        code = html[i:html.index("const ASTRO=", i)]
        i = html.index("const starOn=")
        code += html[i:html.index("function isStarLocked(", i)]
        js = """
let connected=true, st={live:true}; const drawAf=()=>{}, isMovie=()=>false, box={checked:false}, $=()=>box, cl=new Set(), out=[];
const document={body:{classList:{contains:c=>cl.has(c),toggle:(c,v)=>v?cl.add(c):cl.delete(c)}}};
const see=()=>{astroUi(); out.push([cl.has('astro'),isStarActive()])};
%s
see(); box.checked=true; see(); cl.add('pano'); see(); st.live=false; see(); st.live=true;
cl.delete('pano'); see(); box.checked=false; see(); cl.add('pano'); see();
console.log(JSON.stringify(out))""" % code
        r = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[:500])
        self.assertEqual(json.loads(r.stdout), [
            [False, False], [True, True], [True, False], [True, False], [True, True], [False, False], [False, False]])
        self.assertNotRegex(html[html.index("$('#panoGo').onclick"):html.index("async function pgWait")], "starAfOn")  # the switch is never touched


class LiveAids(unittest.TestCase):
    """Live view aids: functions and texts are present in index.html (no node needed)."""

    def test_functions_exist(self):
        html = read_html()
        for fn in ("lumaHistogram", "rgbHistogram", "clipMask", "edgeMagnitude", "edgeThreshold"):
            self.assertRegex(html, r"function %s\(" % fn)

    def test_i18n_keys_present_and_used(self):
        html = read_html()
        en = html[html.index("const I18N={en:{"):html.index("const LANG=")]
        for k in AIDS_KEYS:
            self.assertRegex(en, r'"%s": "' % re.escape(k))
            self.assertIn('data-i18n="%s"' % k, html)

    def test_toggles_exist(self):
        html = read_html()
        for i in ("aidHist", "aidRgb", "aidClip", "aidPeak", "aidPeakCol", "aidCv", "histCv"):
            self.assertIn('id="%s"' % i, html)
        self.assertIn("omcap.aids", html)


class RingDrag(unittest.TestCase):
    """Partial Color ring: press and drag changes the colour live; only the newest colour is sent, one request at a time."""

    def setUp(self):
        self.html = read_html()
        i = self.html.index("function colorRing(")
        self.ring = self.html[i:self.html.index("function renderProps(", i)]

    def test_drag_sends_the_newest_colour_one_at_a_time(self):
        for needle in ("pointerdown", "pointermove", "setPointerCapture", "while(want!==null&&want!==sent)",
                       "touchAction='none'", "lostpointercapture", "e.button!==0", "e.detail===0"):
            self.assertIn(needle, self.ring)

    def test_no_rebuild_while_dragging(self):
        self.assertIn("const editing=ringDrag||", self.html)


if __name__ == "__main__":
    unittest.main()
