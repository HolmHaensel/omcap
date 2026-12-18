"""USB quick recovery: Device Reset (0x66) and a new session instead of a rebuilt one, no camera."""
import struct
import threading
import unittest
from unittest import mock

from omcap import ptp, ptp_gphoto as pg, usb_camera
from tests.test_ptp import FakeTransport, pkt
from tests.test_ptp_gphoto import camera
from tests.test_usb_light_poll import LIGHT_INFO, LightFake


class ResetTransport(FakeTransport):
    def __init__(self, replies):
        super().__init__(replies)
        self.resets = 0

    def reset(self):
        self.resets += 1


class Transport(unittest.TestCase):
    def test_reset_then_open_session(self):
        t = ResetTransport([None, pkt(ptp.RESP, ptp.RC_OK, 1)])
        ptp.PtpCamera(t).reset()
        self.assertEqual(t.resets, 1)
        self.assertEqual(struct.unpack_from("<IHHII", t.sent[0]), (16, ptp.CMD, ptp.OP_OPEN, 1, 1))

    def test_session_still_open_is_fine(self):
        t = ResetTransport([None, pkt(ptp.RESP, ptp.RC_SESSION_OPEN, 1)])
        ptp.PtpCamera(t).reset()


class RecoverFake(LightFake):
    def __init__(self, control=1, fail=False):
        super().__init__()
        self.control, self.fail, self.resets, self.pc = control, fail, 0, []

    def reset(self):
        if self.fail:
            raise ptp.PtpError("USB device reset failed (-4)", code=-4)
        self.resets += 1

    def prop_value(self, code, dtype):
        return self.control if code == ptp.DPC_CONTROL_MODE else 0

    def pc_mode(self, on=True, wait=5.0):
        self.pc.append(on)
        return True


class Backend(unittest.TestCase):
    def make(self, fake):
        c = camera(fake)
        c.polling = c._start_poll(fake, LIGHT_INFO)
        c.light_polling = c._start_light(fake, LIGHT_INFO)
        fake.poll_list = fake.light_list = None
        return c

    def test_recover_sends_poll_lists_again(self):
        fake = RecoverFake()
        self.make(fake).recover()
        self.assertEqual(fake.resets, 1)
        self.assertEqual(fake.pc, [])  # PC control kept: not written again
        self.assertTrue(fake.poll_list and fake.light_list)

    def test_recover_turns_polls_back_on(self):
        fake = RecoverFake()
        c = self.make(fake)
        c.polling = c.light_polling = False  # stopped by the failures before the reset
        c.recover()
        self.assertTrue(c.polling and c.light_polling and fake.poll_list and fake.light_list)

    def test_recover_turns_pc_control_back_on(self):
        fake = RecoverFake(control=2)
        self.make(fake).recover()
        self.assertEqual(fake.pc, [True])

    def test_recover_failure_is_gphoto2_error(self):
        with self.assertRaises(pg.GPhoto2Error):
            self.make(RecoverFake(fail=True)).recover()


class Camera(unittest.TestCase):
    def make(self, fake):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        cam.gp, cam._lock, cam._hold, cam._hold_lock, cam.stage = pg, threading.Lock(), 0, threading.Lock(), 0
        cam._c = camera(fake)
        cam._c.polling = cam._c._start_poll(fake, LIGHT_INFO)
        return cam

    def test_quick_recover(self):
        with mock.patch("builtins.print") as log:
            self.assertTrue(self.make(RecoverFake()).quick_recover())
            self.assertFalse(self.make(RecoverFake(fail=True)).quick_recover())
        self.assertIn("quick recovery failed", log.call_args_list[-1][0][0])

    def test_not_while_held(self):
        cam = self.make(RecoverFake())
        cam._hold_add(1)
        self.assertFalse(cam.quick_recover())
        cam._hold_add(-1)


class Rebuild(unittest.TestCase):
    def run_rebuild(self, quick_ok, times=1):
        calls = []

        class Cam:
            gone = False

            def quick_recover(self):
                calls.append("quick")
                return quick_ok

            def reopen(self, reason):
                calls.append("reopen")
                return True
        live = usb_camera.UsbLive.__new__(usb_camera.UsbLive)
        live.camera, live._backoff, live._retry_at, live._back_since, live._quick_tried = Cam(), 0.0, 0.0, None, False
        with mock.patch.object(usb_camera, "detect_name", return_value="E-M1"):
            for _ in range(times):
                self.assertTrue(live._rebuild())
        return calls

    def test_quick_recovery_replaces_rebuild(self):
        self.assertEqual(self.run_rebuild(True), ["quick"])

    def test_failed_quick_recovery_rebuilds(self):
        self.assertEqual(self.run_rebuild(False), ["quick", "reopen"])

    def test_quick_only_once_per_run_of_failures(self):
        self.assertEqual(self.run_rebuild(True, times=2), ["quick", "reopen"])


if __name__ == "__main__":
    unittest.main()
