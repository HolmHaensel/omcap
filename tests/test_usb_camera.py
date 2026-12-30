"""USB camera core unit tests: SCP value tables, mode dial events, live view size, and partial reads (no camera)."""
import threading
import time
import unittest
from unittest import mock

from omcap import usb_camera
from omcap.camera import CameraError, WriteBlocked


class Tables(unittest.TestCase):
    """USB Super Control Panel values mapped on the camera (2026-11-13)."""

    def test_aspect(self):
        self.assertEqual(usb_camera._aspect_names(["262147", "1048585", "196610", "65537"]),
                         {"262147": "4:3", "1048585": "16:9", "196610": "3:2", "65537": "1:1"})

    def test_only_mapped_values_named(self):
        names = usb_camera._table_names("d003")(["2", "32770", "1", "32769", "99"])
        self.assertEqual(names, {"2": "S-AF", "32770": "C-AF", "1": "MF", "32769": "S-AF+MF"})

    def test_white_balance_names(self):
        full = [str(i) for i in range(1, 14)]
        self.assertEqual(usb_camera._wb_names(full)["13"], "CWB")
        self.assertEqual(usb_camera._wb_names(["1"]), {"1": "AUTO"})  # Color Creator offers AUTO only

    def test_confirmed_values(self):
        t = usb_camera.USB_TABLES
        self.assertEqual((t["d004"]["2"], t["d00d"]["290"], t["d01a"]["32772"], t["d005"]["2"]),
                         ("Center weighted", "LN+RAW", "Face & L. Eye Priority On", "Flash Off"))
        self.assertEqual((t["d0ea"]["1"], t["d0ea"]["2"], t["d0ea"]["3"]), ("Off", "On1", "On2"))


class FromCameraDump(unittest.TestCase):
    """Values as libgphoto2 lists them for the E-M1 (maintainer's gphoto2 dump, 2026-11-13)."""

    def test_shutter_fractions_kept_and_named(self):
        dump = ["Composite", "65535/65533", "Bulb", "60", "32/10", "2", "13/10", "1", "10/13", "1/2", "10/25", "1/8000"]
        kept = [c for c in dump if usb_camera.SHUTTER_VALUE.fullmatch(c) and c not in usb_camera.LONG_LABELS]
        self.assertEqual(kept, ["60", "32/10", "2", "13/10", "1", "10/13", "1/2", "10/25", "1/8000"])
        self.assertEqual(usb_camera._shutter_names(kept),
                         {"60": '60"', "32/10": '3.2"', "2": '2"', "13/10": '1.3"', "1": '1"', "10/13": "1.3",
                          "1/2": "2", "10/25": "2.5", "1/8000": "8000"})

    def test_iso_by_value(self):
        self.assertEqual(usb_camera._iso_names(["Auto", "Low", "200"]), {"Auto": "AUTO", "Low": "LOW", "200": "200"})
        self.assertEqual(usb_camera._iso_names(["Low", "200"]), {"Low": "LOW", "200": "200"})

    def test_lens_limits(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        cam._value = {"d07f": "35", "d080": "220"}.get
        self.assertEqual(cam._within_lens_limits(["1.0", "3.5", "5.6", "22", "25", "91"]), ["3.5", "5.6", "22"])


class _FakeGp:
    GP_EVENT_TIMEOUT, GP_EVENT_FILE_ADDED, GP_EVENT_UNKNOWN = 0, 2, 1
    GP_FILE_TYPE_NORMAL = 1
    GP_FILE_TYPE_PREVIEW = 2
    GP_ERROR_NOT_SUPPORTED = -6
    GP_ERROR_TIMEOUT = -10

    class GPhoto2Error(Exception):
        def __init__(self, code=0):
            super().__init__(code)
            self.code = code


class Dial(unittest.TestCase):
    """USB: a mode dial turn (event 0xC003, param 3) is told apart from AF right after a shutter command."""

    def make(self, events):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)  # no USB session
        cam.gp, cam._lock, cam._hold, cam._hold_lock, cam.stage = _FakeGp, threading.Lock(), 0, threading.Lock(), 0
        cam._new_files, cam._pending, cam._event_log, cam.last_jpg, cam.last_press = (
            [], [], [], None, time.monotonic() - 3600)  # long ago, whatever the clock origin
        queue = list(events)

        class C:
            def wait_for_event(self, ms):
                return queue.pop(0) if queue else (_FakeGp.GP_EVENT_TIMEOUT, None)
        cam._c = C()
        return cam

    def take(self, start):
        cam = self.make([])
        cam.allow_write = True
        cam._is_bulb = lambda: False
        cam._events = lambda *a: False
        with mock.patch.object(cam, "_shutter"):
            if start:
                cam.take_start()
                cam._take_t0 -= 5  # a 5 s exposure
            else:
                cam._c.get_prop_value = lambda code: 4 if code == 0xD084 else 4294967293  # LIVE TIME, exposing, e.g. started before an app restart
            cam.take_stop()
        return cam

    def test_quiet_after_exposure(self):
        cam = self.take(start=True)
        self.assertGreater(cam.last_press, time.monotonic() + 3)  # noise reduction ~ exposure time
        self.assertFalse(cam.shooting)
        self.assertIsNone(cam._take_t0)

    def test_stop_without_exposure_keeps_dial_check(self):
        cam = self.take(start=False)
        self.assertLessEqual(cam.last_press, time.monotonic())

    def test_dial_event(self):
        self.assertTrue(self.make([(1, "PTP Event c003, Param1 00000003")]).dial_turned())

    def test_other_events(self):
        self.assertFalse(self.make([(1, "PTP Event c003, Param1 00000001"), (1, "PTP Event c001")]).dial_turned())

    def test_quiet_after_shutter(self):
        cam = self.make([(1, "PTP Event c003, Param1 00000003")])
        cam.last_press = time.monotonic()
        self.assertFalse(cam.dial_turned())

    def test_reason_names_time_since_last_command(self):
        cam = self.make([(1, "PTP Event c003, Param1 00000003")])
        cam.last_press = time.monotonic() - 10
        self.assertTrue(cam.dial_turned())
        self.assertRegex(cam.dial_reason, r"^1\d\.\d s after the last command$")

    def test_camera_body_shot_goes_to_card_list_only(self):
        class F:
            folder, name = "/store_00010001/DCIM/111OLYMP", "P1.JPG"
        cam = self.make([(_FakeGp.GP_EVENT_FILE_ADDED, F())])
        self.assertFalse(cam.dial_turned())
        self.assertEqual(cam._new_files, [])
        self.assertEqual(cam._pending, ["/store_00010001/DCIM/111OLYMP/P1.JPG"])

    def test_not_while_shooting(self):
        cam = self.make([(1, "PTP Event c003, Param1 00000003")])
        cam._hold_add(1)
        self.assertFalse(cam.dial_turned())


class _LvWidget:
    CHOICES = ["Off", "320x240", "640x480", "800x600", "1024x768", "1280x960"]

    def __init__(self):
        self.value = "1024x768"

    def count_choices(self):
        return len(self.CHOICES)

    def get_choice(self, i):
        return self.CHOICES[i]

    def set_value(self, v):
        self.value = v


class _LvCam:
    def __init__(self):
        self.w = _LvWidget()

    def get_single_config(self, name):
        return self.w

    def set_single_config(self, name, w):
        pass

    def exit(self):
        pass


class LvSize(unittest.TestCase):
    """USB live view size (REQ-F36): only offered when libgphoto2 has the widget 'liveviewsize'."""

    def make(self, allow_write=True, lvsize=True):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)  # no USB session
        cam.gp, cam._lock, cam._c, cam.allow_write = _FakeGp, threading.Lock(), _LvCam(), allow_write
        cam.features = usb_camera.FEATURES + (["lvsize"] if lvsize else [])
        cam.lvqty = None
        return cam

    def test_set_size(self):
        cam = self.make()
        cam.set_mode("rec", "1280x0960")
        self.assertEqual(cam._c.w.value, "1280x960")
        self.assertEqual(cam.lvqty, "1280x0960")

    def test_old_library_ignores_size(self):
        cam = self.make(lvsize=False)
        cam.set_mode("rec", "1280x0960")
        self.assertEqual(cam._c.w.value, "1024x768")
        self.assertIsNone(cam.lvqty)

    def test_needs_write_and_valid_size(self):
        with self.assertRaises(WriteBlocked):
            self.make(allow_write=False).set_mode("rec", "1280x0960")
        with self.assertRaises(CameraError):
            self.make().set_mode("rec", "big")

    def test_unknown_size_not_stored(self):
        cam = self.make()
        with self.assertRaises(CameraError):
            cam.set_mode("rec", "9999x9999")
        self.assertIsNone(cam.lvqty)

    def test_size_kept_after_session_rebuild(self):
        cam = self.make()
        cam.set_mode("rec", "1280x0960")
        with mock.patch.object(_FakeGp, "Camera", _LvCam, create=True):
            cam._open = lambda: None
            cam._reopen_locked("test")
        self.assertEqual(cam._c.w.value, "1280x960")


HEAD_PATH = "/store_00010001/DCIM/100OLYMP/P1010001.JPG"
HEAD_DATA = bytes(range(256)) * 40


class _FakeFile:
    def get_data_and_size(self):
        return HEAD_DATA


class _HeadCam:
    def __init__(self, partial=True, fail=False, code=-6):
        self.partial, self.fail, self.code, self.full_reads, self.part_reads = partial, fail, code, 0, 0
        if partial:
            self.file_read = self._file_read

    def _file_read(self, folder, name, kind, offset, buf):
        self.part_reads += 1
        if self.fail:
            raise _FakeGp.GPhoto2Error(self.code)
        n = min(len(buf), len(HEAD_DATA) - offset)
        buf[:n] = HEAD_DATA[offset:offset + n]
        return n

    def file_get(self, folder, name, kind):
        self.full_reads += 1
        return _FakeFile()


class Head(unittest.TestCase):
    """USB partial read with a fake gphoto2 camera object (no camera)."""

    def make(self, cam):
        u = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        u._lock = threading.Lock()
        u.gp = _FakeGp
        u._c = cam
        return u

    def test_partial(self):
        c = _HeadCam()
        self.assertEqual(self.make(c).read_head(HEAD_PATH, 100), HEAD_DATA[:100])
        self.assertEqual(c.full_reads, 0)

    def test_fallback_without_binding(self):
        c = _HeadCam(partial=False)
        self.assertEqual(self.make(c).read_head(HEAD_PATH, 100), HEAD_DATA[:100])
        self.assertEqual(c.full_reads, 1)

    def test_fallback_on_error_once(self):
        c = _HeadCam(fail=True)
        u = self.make(c)
        self.assertEqual(u.read_head(HEAD_PATH, 100), HEAD_DATA[:100])
        u.read_head(HEAD_PATH, 100)
        self.assertEqual(c.part_reads, 1)  # not retried after the first failure
        self.assertEqual(c.full_reads, 2)

    def test_passing_error_keeps_partial(self):
        c = _HeadCam(fail=True, code=_FakeGp.GP_ERROR_TIMEOUT)
        u = self.make(c)
        self.assertEqual(u.read_head(HEAD_PATH, 100), HEAD_DATA[:100])  # full read for this file only
        u.read_head(HEAD_PATH, 100)
        self.assertEqual(c.part_reads, 2)  # partial read tried again for the next file

    def test_path_check(self):
        for fn in (lambda u: u.read_head("/etc/passwd", 10), lambda u: u.thumbnail("/store_00010001/DCIM/../x"),
                   lambda u: u.fetch_file("/x", "/tmp/y"), lambda u: u.read_file("/x")):
            with self.assertRaises(CameraError):
                fn(self.make(_HeadCam()))


if __name__ == "__main__":
    unittest.main()
