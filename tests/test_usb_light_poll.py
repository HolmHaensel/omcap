"""USB light poll 0x948B/0x948A next to the heavy change poll (Backlog "Light poll"), no camera."""
import struct
import threading
import unittest
from unittest import mock

from omcap import ptp, ptp_gphoto as pg, usb_camera
from tests.test_ptp import FakeTransport, pkt
from tests.test_ptp_gphoto import camera
from tests.test_usb_change_poll import INFO, REAL_948A, PollFake

LIGHT_INFO = {"operations": INFO["operations"] + [0x948A, 0x948B],
              "properties": INFO["properties"] + list(ptp.LIGHT_CODES)}


class Transactions(unittest.TestCase):
    def test_set_light_list_sends_count_and_codes(self):
        t = FakeTransport([pkt(ptp.RESP, ptp.RC_OK, 1)])
        ptp.PtpCamera(t).set_light_list([0xD05C, 0xD084])
        self.assertEqual(struct.unpack_from("<IHHI", t.sent[0]), (12, ptp.CMD, 0x948B, 1))
        self.assertEqual(t.sent[1], pkt(ptp.DATA, 0x948B, 1, struct.pack("<IHH", 2, 0xD05C, 0xD084)))

    def test_default_list_is_om_capture_order(self):
        self.assertEqual(len(ptp.LIGHT_CODES), 17)
        self.assertEqual((ptp.LIGHT_CODES[0], ptp.LIGHT_CODES[-1]), (0xD057, 0xD064))

    def test_light_props_parses_real_answer(self):
        t = FakeTransport([pkt(ptp.DATA, 0x948A, 1, REAL_948A), pkt(ptp.RESP, ptp.RC_OK, 1)])
        d = ptp.PtpCamera(t).light_props()
        self.assertEqual(struct.unpack_from("<IHHI", t.sent[0]), (12, ptp.CMD, 0x948A, 1))
        self.assertEqual(sorted(d), sorted(ptp.LIGHT_CODES))
        self.assertEqual(d[0xD084]["value"], 7)


class LightFake(PollFake):
    def __init__(self, refuse_light=False):
        super().__init__()
        self.refuse_light, self.light_list, self.light_fail = refuse_light, None, False
        self.light = {0xD05C: 3, 0xD05D: 0, 0xD05E: 0, 0xD074: 0, 0xD075: 0, 0xD084: 7, 0xD057: 1}

    def set_light_list(self, codes):
        if self.refuse_light:
            raise ptp.PtpError("PTP 0x948B answered 0x2005", code=0x2005)
        self.light_list = list(codes)

    def light_props(self):
        if self.light_fail:
            raise ptp.PtpError("timeout", code=-7)
        return {c: {"code": c, "type": 4, "writable": False, "value": v}
                for c, v in self.light.items() if c in self.light_list}


class Backend(unittest.TestCase):
    def test_light_list_with_listed_codes(self):
        fake = LightFake()
        c = camera(fake)
        self.assertTrue(c._start_light(fake, LIGHT_INFO))
        self.assertEqual(fake.light_list, list(ptp.LIGHT_CODES))

    def test_missing_ops_fall_back(self):
        fake = LightFake()
        self.assertFalse(camera(fake)._start_light(fake, INFO))  # 0x948A/0x948B not listed
        self.assertIsNone(fake.light_list)

    def test_refused_light_list_falls_back(self):
        fake = LightFake(refuse_light=True)
        with mock.patch("builtins.print"):
            self.assertFalse(camera(fake)._start_light(fake, LIGHT_INFO))

    def test_light_values_stay_out_of_reads(self):
        fake = LightFake()
        c = camera(fake)
        c.polling = c._start_poll(fake, LIGHT_INFO)
        c._start_light(fake, LIGHT_INFO)
        c.light_props()
        self.assertNotIn(0xD05C, c._polled)  # d05d/d05e reads after AF keep asking the camera


class UsbCameraLight(unittest.TestCase):
    def make(self, fake=None, light=True):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)  # no USB session
        cam.gp, cam._lock, cam._hold, cam._hold_lock, cam.stage = pg, threading.Lock(), 0, threading.Lock(), 0
        fake = fake or LightFake()
        cam._c = camera(fake)
        cam._c.polling = cam._c._start_poll(fake, LIGHT_INFO)
        cam._c.light_polling = light and cam._c._start_light(fake, LIGHT_INFO)
        return cam, fake

    def test_af_state_from_light_poll(self):
        cam, fake = self.make()
        self.assertFalse(cam.poll_light())  # first look sets the state
        self.assertEqual((cam.af_light["status"], cam.af_light["state"]), (3, 7))
        self.assertFalse(cam.poll_light())
        fake.light.update({0xD05C: 1, 0xD05D: 344, 0xD05E: 512, 0xD074: 124, 0xD075: 84, 0xD084: 2})
        self.assertTrue(cam.poll_light())
        af = cam.af_light
        self.assertEqual((af["status"], af["x"], af["y"], af["w"], af["h"], af["state"]), (1, 344, 512, 124, 84, 2))
        self.assertEqual(cam.light_values[0xD057], 1)

    def test_release_drops_old_af_state(self):
        cam, _ = self.make()
        cam.poll_light()
        cam.release()
        self.assertIsNone(cam.af_light)
        self.assertIsNone(cam.light_values)

    def test_no_light_poll_means_none(self):
        cam, _ = self.make(light=False)
        self.assertFalse(cam.can_light_poll)
        self.assertIsNone(cam.poll_light())
        self.assertTrue(cam.can_poll)  # heavy poll unaffected

    def test_not_while_held(self):
        cam, fake = self.make()
        cam._hold_add(1)
        self.assertFalse(cam.poll_light())
        self.assertIsNone(cam.af_light)
        cam._hold_add(-1)

    def test_failures_switch_only_light_off(self):
        cam, fake = self.make()
        fake.light_fail = True
        with mock.patch("builtins.print") as log:
            for _ in range(3):
                self.assertIsNone(cam.poll_light())
        self.assertEqual(log.call_count, 2)  # first failure, then "off"
        self.assertFalse(cam.can_light_poll)
        self.assertTrue(cam.can_poll)


class LiveLoop(unittest.TestCase):
    def run_once(self, light):
        calls = []

        class Cam:
            hold = stage = 0
            shooting = gone = False
            last_press = 0.0
            can_poll = True
            can_light_poll = light
            mode_changed_at = None

            def poll_mode(self):
                calls.append("poll")
                return False

            def poll_light(self):
                calls.append("light")
                return False

            def dial_turned(self):
                return False

            def preview_frame(self):
                live._run = False
                return b"jpeg"
        live = usb_camera.UsbLive(Cam())
        live._run = True
        live._loop()
        return calls

    def test_light_and_heavy_poll(self):
        self.assertEqual(self.run_once(True), ["poll", "light"])

    def test_heavy_only_without_light(self):
        self.assertEqual(self.run_once(False), ["poll"])


if __name__ == "__main__":
    unittest.main()
