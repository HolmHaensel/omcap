"""Portrait live view (REQ-F32): camera orientation -> page rotation, and the screen/picture maths."""
import os
import shutil
import subprocess
import unittest

from omcap.liveview import LiveView
from omcap.usb_camera import CameraError, UsbCamera, UsbLive

HTML = os.path.join(os.path.dirname(__file__), "..", "omcap", "web", "index.html")


def usb_cam(values):
    cam = UsbCamera.__new__(UsbCamera)
    reads = []

    class Ptp:
        def get_prop_value(self, code):
            reads.append(code)
            v = values.pop(0)
            if isinstance(v, Exception):
                raise v
            return v

    cam._c = Ptp()
    cam._hold, cam.shooting, cam.gone = 0, False, False
    cam.stage = 0
    cam._call = lambda fn, *a: fn(*a)
    cam.ROT_POLL_S = 0
    return cam, reads


class Orientation(unittest.TestCase):
    def test_usb_values(self):
        cam, reads = usb_cam([4, 2, 1, 7])
        self.assertEqual([cam.live_rotation() for _ in range(4)], [-90, 90, 0, 0])
        self.assertEqual(set(reads), {0xD057})

    def test_usb_keeps_the_last_value_when_busy_or_failing(self):
        cam, reads = usb_cam([4, CameraError("busy")])
        self.assertEqual(cam.live_rotation(), -90)
        self.assertEqual(cam.live_rotation(), -90)
        cam._hold = 1
        self.assertEqual(cam.live_rotation(), -90)
        self.assertEqual(len(reads), 2)

    def test_usb_gives_up_after_three_failures(self):
        cam, reads = usb_cam([CameraError("no")] * 4)
        self.assertEqual([cam.live_rotation() for _ in range(4)], [0, 0, 0, 0])
        self.assertEqual(len(reads), 3)

    def test_usb_is_throttled(self):
        cam, reads = usb_cam([2, 4])
        cam.ROT_POLL_S = 60
        self.assertEqual((cam.live_rotation(), cam.live_rotation(), len(reads)), (90, 90, 1))

    def test_wifi_frame_entry_4(self):
        lv = LiveView.__new__(LiveView)
        for ext, deg in (({4: [6]}, 90), ({4: [8]}, -90), ({4: [1]}, 0), ({4: [3]}, 0), ({}, 0), (None, 0)):
            lv.ext = ext
            self.assertEqual(lv.rotation(), deg, ext)

    def test_usb_live_reports_it(self):
        lv = UsbLive(object())
        self.assertEqual(lv.rotation(), 0)
        lv.rot = 90
        self.assertEqual(lv.rotation(), 90)


@unittest.skipUnless(shutil.which("osascript"), "needs the JavaScript engine of macOS (osascript)")
class ScreenMaths(unittest.TestCase):
    def js(self, scenario):
        with open(HTML, encoding="utf-8") as f:
            h = f.read()
        region = h[h.index("let lvRot=0, lvRotCam=0;"):h.index("const lvEv=")].replace("let lvRot", "var lvRot")
        # a 3:4 box of 300x400 at (100, 50)
        stubs = "var vp={getBoundingClientRect:function(){return {left:100,top:50,width:300,height:400}}};"
        out = subprocess.run(["osascript", "-l", "JavaScript", "-e", stubs + region + scenario],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def picture_point(self, rot, x, y):
        return self.js("lvRot=%d;var r=lvRect(vp.getBoundingClientRect()),p=lvPt({clientX:%d,clientY:%d});"
                       "[r.width,r.height,(p.clientX-r.left)/r.width,(p.clientY-r.top)/r.height].join()" % (rot, x, y))

    def test_corners(self):
        # turned clockwise: the picture's top left corner is at the top right of the screen
        self.assertEqual(self.picture_point(90, 400, 50), "400,300,0,0")
        self.assertEqual(self.picture_point(90, 100, 50), "400,300,0,1")
        # turned counter-clockwise: it is at the bottom left
        self.assertEqual(self.picture_point(-90, 100, 450), "400,300,0,0")
        self.assertEqual(self.picture_point(-90, 100, 50), "400,300,1,0")
        self.assertEqual(self.picture_point(0, 100, 50), "300,400,0,0")


if __name__ == "__main__":
    unittest.main()
