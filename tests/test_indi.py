"""INDI server (omcap.indi): protocol messages and an exposure with a fake camera (no app, no camera)."""
import base64
import re
import socket
import threading
import time
import unittest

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
