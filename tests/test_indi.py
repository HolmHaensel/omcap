"""INDI server (omcap.indi): protocol messages and an exposure with a fake camera (no app, no camera)."""
import base64
import re
import socket
import threading
import time
import unittest
from unittest import mock

from omcap import indi


class FakeCamera:
    def __init__(self):
        self.shots = []
        self.isos = ["Auto", "200", "400"]
        self.cur = "200"

    def iso(self):
        return self.isos, self.cur

    def set_iso(self, v):
        if v not in self.isos:
            raise indi.ApiError("no")
        self.cur = v

    def shoot(self, seconds, abort):
        self.shots.append(seconds)
        return b"\xff\xd8JPEG\xff\xd9"


class Split(unittest.TestCase):
    def test_messages_and_rest(self):
        msgs, rest = indi.split_messages(b'<?xml version="1.0"?><getProperties version="1.7"/>'
                                         b'<newNumberVector device="x"><oneNumber name="a">1</oneNumber>'
                                         b'</newNumberVector><newSwitch')
        self.assertEqual(len(msgs), 2)
        self.assertTrue(msgs[1].endswith(b"</newNumberVector>"))
        self.assertEqual(rest, b"<newSwitch")


class Protocol(unittest.TestCase):
    def setUp(self):
        self.cam = FakeCamera()
        self.srv = indi.IndiServer(self.cam, "127.0.0.1", 0).start()
        self.s = socket.create_connection(self.srv.address, timeout=5)
        self.buf = b""

    def tearDown(self):
        self.s.close()
        self.srv.stop()

    def send(self, xml):
        self.s.sendall(xml.encode())

    def read_until(self, pattern, timeout=5):
        end = time.monotonic() + timeout
        while not re.search(pattern, self.buf, re.S):
            if time.monotonic() > end:
                self.fail("no %r in %r" % (pattern, self.buf[-400:]))
            self.buf += self.s.recv(65536)
        return self.buf

    def test_defs_connect_iso_and_exposure(self):
        dev = indi.DEVICE
        self.send('<getProperties version="1.7"/>')
        out = self.read_until(rb'name="CCD1"')
        self.assertIn(b'name="CCD_EXPOSURE"', out)
        self.assertIn(b'<defSwitch name="200" label="200">On</defSwitch>', out)
        # not connected yet: exposure refused
        self.send('<newNumberVector device="%s" name="CCD_EXPOSURE"><oneNumber name="CCD_EXPOSURE">2</oneNumber>'
                  '</newNumberVector>' % dev)
        self.read_until(rb'name="CCD_EXPOSURE" state="Alert"')
        self.assertEqual(self.cam.shots, [])
        self.send('<newSwitchVector device="%s" name="CONNECTION"><oneSwitch name="CONNECT">On</oneSwitch>'
                  '<oneSwitch name="DISCONNECT">Off</oneSwitch></newSwitchVector>' % dev)
        self.read_until(rb'<oneSwitch name="CONNECT">On</oneSwitch>')
        self.send('<newSwitchVector device="%s" name="CCD_ISO"><oneSwitch name="400">On</oneSwitch>'
                  '</newSwitchVector>' % dev)
        self.read_until(rb'name="CCD_ISO" state="Ok"><oneSwitch name="Auto">Off</oneSwitch>'
                        rb'<oneSwitch name="200">Off</oneSwitch><oneSwitch name="400">On</oneSwitch>')
        self.assertEqual(self.cam.cur, "400")
        self.buf = b""
        self.send('<newNumberVector device="%s" name="CCD_EXPOSURE"><oneNumber name="CCD_EXPOSURE">2.5</oneNumber>'
                  '</newNumberVector>' % dev)
        out = self.read_until(rb'name="CCD_EXPOSURE" state="Ok"')
        self.assertIn(b'state="Busy"', out)
        m = re.search(rb'size="(\d+)" format="\.jpg" enclen="(\d+)">([^<]+)</oneBLOB>', out)
        self.assertEqual(base64.b64decode(m.group(3)), b"\xff\xd8JPEG\xff\xd9")
        self.assertEqual(int(m.group(1)), 8)
        self.assertEqual(self.cam.shots, [2.5])

    def test_other_device_is_ignored(self):
        self.send('<getProperties version="1.7" device="Telescope"/>')
        self.send('<getProperties version="1.7"/>')
        out = self.read_until(rb'name="CCD1"')
        self.assertEqual(out.count(b'name="DRIVER_INFO"'), 1)


if __name__ == "__main__":
    unittest.main()


class AppCameraRules(unittest.TestCase):
    """Review findings: long exposure only in M, fast JPEG only when new, NR time budget."""

    class Client:
        def __init__(self, props, lastshot_seq, fast=b"JPG"):
            self.props, self.seq, self.fast, self.posts = props, list(lastshot_seq), fast, []

        def get_json(self, path, query=None, timeout=None):
            if path == "/api/status":
                return {"type": "usb"}
            if path == "/api/props":
                return self.props
            if path == "/api/lastshot":
                return self.seq.pop(0) if len(self.seq) > 1 else self.seq[0]
            raise AssertionError(path)

        def get_bytes(self, path, query=None, timeout=None, max_bytes=None):
            return 200, self.fast, {}

        def post_json(self, path, payload, timeout=None):
            self.posts.append((path, payload))
            return {}

    def _props(self, mode, shutter):
        return {"takemode": {"value": mode}, "shutspeedvalue": {"value": shutter}}

    def test_bulb_value_outside_m_takes_a_normal_shot(self):
        c = self.Client(self._props("A", "livebulb"), [{"path": None, "fast": 1}, {"path": None, "fast": 2}])
        cam = indi.AppCamera(client=c)
        self.assertEqual(cam.shoot(30, threading.Event()), b"JPG")
        self.assertEqual([p for p, _ in c.posts], ["/api/shoot"])

    def test_old_fast_jpeg_is_not_taken_as_new(self):
        c = self.Client(self._props("P", "250"), [{"path": None, "fast": 3}])
        cam = indi.AppCamera(client=c)
        with mock.patch.object(indi.time, "sleep"):
            with self.assertRaises(indi.ApiError):
                cam._new_jpeg(True, None, None, before_fast=3, wait=0)

    def test_bulb_in_m_waits_for_noise_reduction(self):
        c = self.Client(self._props("M", "livebulb"), [{"path": None, "fast": 1}])
        cam = indi.AppCamera(client=c)
        with mock.patch.object(cam, "_new_jpeg", return_value=b"J") as nj:
            cam.shoot(0.01, threading.Event())
        self.assertEqual([p for p, _ in c.posts], ["/api/take", "/api/take"])
        self.assertGreaterEqual(nj.call_args[0][4], indi.NR_BASE)
