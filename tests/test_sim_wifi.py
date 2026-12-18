"""Wi-Fi camera simulator (omcap.sim_wifi) driven by the real Camera client, plus the clock sync (REQ-F33)."""
import socket
import time
import unittest

from omcap import sim_wifi
from omcap.camera import Camera, CameraError, WriteBlocked


class SimTestCase(unittest.TestCase):
    def setUp(self):
        self.srv, self.sim = sim_wifi.serve(cam=sim_wifi.SimCamera(pictures=2))
        self.host = "127.0.0.1:%d" % self.srv.server_address[1]

    def tearDown(self):
        self.sim.stop_liveview()
        self.srv.shutdown()
        self.srv.server_close()

    def cam(self, allow_write=True):
        return Camera(host=self.host, timeout=3, allow_write=allow_write)


class Basics(SimTestCase):
    def test_caminfo_commands_and_card(self):
        cam = self.cam(False)
        self.assertIn(b"E-M1", cam.get("get_caminfo"))
        self.assertTrue(cam.supports("set_utctimediff"))
        self.assertTrue(cam.supports("req_storegpsinfo"))
        self.assertIn(b"P1010001.JPG", cam.get("get_imglist", DIR="/DCIM/100OLYMP"))

    def test_props_only_in_rec(self):
        cam = self.cam()
        with self.assertRaises(CameraError):
            cam.get("get_camprop", com="desc", propname="desclist")
        cam.set_mode("rec")
        self.assertIn(b"takemode", cam.get("get_camprop", com="desc", propname="desclist"))

    def test_shot_adds_a_picture(self):
        cam = self.cam()
        cam.set_mode("shutter")
        cam.write("exec_shutter", com="1st2ndpush")
        cam.write("exec_shutter", com="2nd1strelease")
        cam.set_mode("play")
        self.assertIn(b"P1010003.JPG", cam.get("get_imglist", DIR="/DCIM/100OLYMP"))

    def test_live_view_frames_arrive(self):
        cam = self.cam()
        cam.set_mode("rec", "0640x0480")
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        s.settimeout(3)
        try:
            cam.start_liveview(s.getsockname()[1])
            pkt = s.recv(2048)
            self.assertEqual(pkt[0] & 0xC0, 0x80)  # RTP version 2
        finally:
            cam.stop_liveview()
            s.close()


class Clock(SimTestCase):
    def test_set_clock_sends_utc_and_offset(self):
        cam = self.cam()
        now = time.mktime((2026, 12, 18, 20, 30, 5, 0, 0, -1))
        sent = cam.set_clock(now)
        self.assertEqual(sent["utctime"], time.strftime("%Y%m%dT%H%M%S", time.gmtime(now)))
        self.assertRegex(sent["diff"], r"^[+-]\d{4}$")
        self.assertEqual(self.sim.utc, (sent["utctime"], sent["diff"]))
        self.assertEqual(self.sim.mode, "play")

    def test_set_clock_needs_write_permission(self):
        with self.assertRaises(WriteBlocked):
            self.cam(False).set_clock()
        self.assertIsNone(self.sim.utc)


if __name__ == "__main__":
    unittest.main()
