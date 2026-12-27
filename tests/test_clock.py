"""REQ-F33: reading the camera clock over USB and setting it by itself after connecting."""
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from omcap import server, usb_camera


def cam(backend):
    c = object.__new__(usb_camera.UsbCamera)
    c._c = backend
    c._call = lambda f: f()
    return c


class Native:
    def get_prop_value(self, code):
        assert code == 0x5011
        return "20261221T222308"


class Widget:
    def get_value(self):
        return 1797888192


class Gphoto:
    def get_single_config(self, name):
        assert name == "datetime"
        return Widget()


class GetClock(unittest.TestCase):
    def test_native_string_is_local_time(self):
        self.assertEqual(cam(Native()).get_clock(), time.mktime((2026, 12, 21, 22, 23, 8, 0, 0, -1)))

    def test_libgphoto2_value_is_unix_time(self):
        self.assertEqual(cam(Gphoto()).get_clock(), 1797888192.0)


class FakeCam:
    allow_write, stage, gone = True, 0, False

    def __init__(self, off=0.0, fail=0):
        self.off, self.fail, self.reads, self.sets = off, fail, 0, 0

    def get_clock(self):
        self.reads += 1
        if self.fail:
            self.fail -= 1
            raise RuntimeError("PTP error")
        return time.time() + self.off

    def set_clock(self):
        self.sets += 1
        self.off = 0.0


class AutoClock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.on_sleep = lambda: None
        for p in (mock.patch.object(server, "SETTINGS_FILE", os.path.join(tmp.name, "s.json")),
                  mock.patch.object(server, "conn_type", "usb"),
                  mock.patch.object(server, "cam", None),
                  mock.patch.dict(server.clock_sync, auto=True, set_at=None, diff=None, error=None),
                  mock.patch.dict(server.state),
                  mock.patch.object(server, "time", SimpleNamespace(
                      time=time.time, monotonic=time.monotonic, sleep=lambda s: self.on_sleep()))):
            p.start()
            self.addCleanup(p.stop)

    def run_with(self, cam):
        server.cam = cam
        server._clock_sync_run(cam)
        return cam

    def test_sets_a_wrong_clock_once(self):
        cam = self.run_with(FakeCam(off=-25))
        self.assertEqual((cam.reads, cam.sets, server.clock_sync["diff"]), (1, 1, -25))
        self.assertIsNotNone(server.clock_sync["set_at"])

    def test_leaves_a_right_clock_alone(self):
        self.assertEqual(self.run_with(FakeCam(off=2)).sets, 0)
        self.assertIsNone(server.clock_sync["set_at"])

    def test_waits_while_the_camera_is_busy(self):
        cam = FakeCam(off=60)
        server.state["indexing"] = True
        waits = []

        def free():
            waits.append(cam.reads)
            if len(waits) == 3:
                server.state["indexing"] = False
        self.on_sleep = free
        self.run_with(cam)
        self.assertEqual((waits, cam.sets), ([0, 0, 0], 1))

    def test_a_sequence_that_starts_during_the_read_is_waited_for(self):
        cam = FakeCam(off=60)
        read, seen = cam.get_clock, []

        def get_clock():
            if not cam.reads:
                server.state["take"] = 1.0
            return read()

        def finish():
            seen.append(cam.sets)
            server.state["take"] = None
        cam.get_clock, self.on_sleep = get_clock, finish
        self.run_with(cam)
        self.assertEqual((seen, cam.sets), ([0], 1))

    def test_ends_when_disconnected_or_switched_off_while_waiting(self):
        for end in (lambda: setattr(server, "cam", None), lambda: server.clock_sync.update(auto=False)):
            server.state["indexing"], self.on_sleep = True, end
            self.assertEqual(self.run_with(FakeCam(off=60)).reads, 0)
            server.clock_sync["auto"] = True

    def test_one_error_is_tried_again_and_many_give_up(self):
        self.assertEqual(self.run_with(FakeCam(off=60, fail=1)).sets, 1)
        self.assertIsNone(server.clock_sync["error"])
        cam = self.run_with(FakeCam(off=60, fail=99))
        self.assertEqual((cam.reads, cam.sets), (server.CLOCK_TRIES, 0))
        self.assertEqual(server.clock_sync["error"], "PTP error")

    def test_starts_only_over_usb_with_write_access_and_switched_on(self):
        with mock.patch.object(server.threading, "Thread") as thread:
            for conn, write, auto, starts in (("usb", True, True, 1), ("wifi", True, True, 0),
                                              ("usb", False, True, 0), ("usb", True, False, 0)):
                thread.reset_mock()
                server.cam, server.conn_type = SimpleNamespace(allow_write=write), conn
                server.clock_sync["auto"] = auto
                server.start_clock_sync()
                self.assertEqual(thread.call_count, starts, (conn, write, auto))

    def test_option_is_kept_and_on_by_default(self):
        with mock.patch.object(server, "save_cfg", dict(server.save_cfg)):
            server.set_clock_auto(False)
            server.clock_sync["auto"] = True
            server.load_save_cfg()
            self.assertFalse(server.clock_sync["auto"])
            server._write_settings_file({"scheme": "original"})
            server.load_save_cfg()
            self.assertTrue(server.clock_sync["auto"])
        with self.assertRaises(ValueError):
            server.set_clock_auto("no")


if __name__ == "__main__":
    unittest.main()
