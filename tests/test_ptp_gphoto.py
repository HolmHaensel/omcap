"""Offline tests of the gphoto2-compatible layer on the own PTP layer (omcap/ptp_gphoto.py)."""
import os
import tempfile
import threading
import unittest
from unittest import mock

from omcap import ptp, ptp_gphoto as pg, usb_camera

STORE = 0x00010001


def info(name, parent, folder=False, size=100):
    return {"storage": STORE, "format": 0x3001 if folder else 0x3801, "size": size, "width": 0, "height": 0,
            "parent": parent, "folder": folder, "name": name, "captured": "20261113T142530",
            "modified": ""}


class FakePtp:
    """Card: DCIM(1)/100OLYMP(2)/P1010001.JPG(3), P1010001.ORF(4); 101OLYMP(5)."""

    def __init__(self):
        self.objects = {1: info("DCIM", 0, True), 2: info("100OLYMP", 1, True), 3: info("P1010001.JPG", 2),
                        4: info("P1010001.ORF", 2, size=999), 5: info("101OLYMP", 1, True)}
        self.props = {
            0xD01C: {"type": 6, "writable": True, "value": 1 << 16 | 250,
                     "enum": [0xFFFFFFFA, 0xFFFFFFFD, 0xFFFFFFFC, 600 << 16 | 10, 32 << 16 | 10, 1 << 16 | 250]},
            0xD002: {"type": 4, "writable": True, "value": 35, "enum": [35, 40, 220]},
            0xD008: {"type": 4, "writable": True, "value": 65236, "enum": [60536, 65236, 0, 300]},
            0xD007: {"type": 4, "writable": True, "value": 65533, "enum": [65535, 65533, 200]},
            0xD06D: {"type": 6, "writable": True, "value": 1024 << 16 | 768,
                     "enum": [0, 640 << 16 | 480, 1024 << 16 | 768, 1280 << 16 | 960]},
            0xD006: {"type": 4, "writable": False, "value": 1, "enum": [1, 2, 3, 4, 8]},
            0xD04A: {"type": 4, "writable": False, "value": 14, "range": (14, 140, 1)},
            0x5001: {"type": 2, "writable": False, "value": 80},
        }
        self.calls = []
        self.queue = []
        self.info_calls = 0

    def handles(self):
        return list(self.objects)

    def object_info(self, h):
        self.info_calls += 1
        return self.objects[h]

    def prop_desc(self, code):
        return dict(self.props[code])

    def set_prop(self, code, value, dtype):
        self.calls.append(("set", code, value, dtype))
        self.props[code]["value"] = value

    def transact(self, code, params=()):
        self.calls.append(("op", code, params))

    def event(self, timeout):
        return self.queue.pop(0) if self.queue else None

    def get_partial(self, h, offset, size):
        raise ptp.PtpError("not supported", code=0x2005)


def camera(fake, cache=None):
    c = pg.Camera()
    c._index = pg.CardIndex(cache)
    c._ptp = fake
    return c


class Values(unittest.TestCase):
    def test_texts_like_libgphoto2(self):
        c = camera(FakePtp())
        w = c.get_single_config("shutterspeed")
        self.assertEqual(w.get_value(), "1/250")
        self.assertEqual(list(w.get_choices()), ["Composite", "65535/65533", "Bulb", "60", "32/10", "1/250"])
        self.assertEqual(c.get_single_config("aperture").get_value(), "3.5")
        self.assertEqual(list(c.get_single_config("exposurecompensation").get_choices()), ["-5", "-0.3", "0", "0.3"])
        self.assertEqual(list(c.get_single_config("iso").get_choices()), ["Auto", "Low", "200"])
        self.assertEqual(c.get_single_config("liveviewsize").get_value(), "1024x768")
        self.assertEqual(list(c.get_single_config("liveviewsize").get_choices()), ["640x480", "1024x768", "1280x960"])
        self.assertEqual(c.get_single_config("batterylevel").get_value(), "80%")
        self.assertTrue(c.get_single_config("d006").get_readonly())
        self.assertEqual(c.get_single_config("d04a").get_range(), (14, 140, 1))

    def test_long_exposure_labels_known_to_the_app(self):
        texts = [pg.shutter_text(v) for v in (0xFFFFFFFA, 0xFFFFFFFD, 0xFFFFFFFC)]
        self.assertTrue(all(t in usb_camera.LONG_LABELS for t in texts))

    def test_set_by_text_and_raw(self):
        fake = FakePtp()
        c = camera(fake)
        for name, text in (("exposurecompensation", "-0.3"), ("liveviewsize", "1280x960"), ("d01c", "4294967290")):
            w = c.get_single_config(name)
            w.set_value(text)
            c.set_single_config(name, w)
        self.assertEqual([x[2] for x in fake.calls], [65236, 1280 << 16 | 960, 0xFFFFFFFA])

    def test_unknown_named_value_is_refused(self):
        c = camera(FakePtp())
        for name, text in (("aperture", "1.2"), ("liveviewsize", "800x600"), ("d00c", "Auto")):
            fake = c._ptp
            fake.props.setdefault(0xD00C, {"type": 4, "writable": True, "value": 1})
            w = c.get_single_config(name)
            w.set_value(text)
            with self.assertRaises(pg.GPhoto2Error):
                c.set_single_config(name, w)

    def test_busy_set_is_retried(self):
        fake = FakePtp()
        calls = []
        real = fake.set_prop

        def busy_once(code, value, dtype):
            calls.append(code)
            if len(calls) == 1:
                raise ptp.PtpError("busy", code=ptp.RC_BUSY)
            real(code, value, dtype)
        fake.set_prop = busy_once
        c = camera(fake)
        w = c.get_single_config("iso")
        w.set_value("200")
        with mock.patch.object(pg.time, "sleep"):
            c.set_single_config("iso", w)
        self.assertEqual(len(calls), 2)
        self.assertEqual(fake.props[0xD007]["value"], 200)

    def test_file_paths_for_resync(self):
        c = camera(FakePtp())
        self.assertEqual(sorted(c.file_paths()), ["/store_00010001/DCIM/100OLYMP/P1010001.JPG",
                                                  "/store_00010001/DCIM/100OLYMP/P1010001.ORF"])

    def test_opcode_runs_operation(self):
        fake = FakePtp()
        c = camera(fake)
        w = c.get_single_config("opcode")
        w.set_value("0x9481,0x3")
        c.set_single_config("opcode", w)
        self.assertEqual(fake.calls, [("op", 0x9481, (3,))])

    def test_ptp_error_becomes_gphoto2_error(self):
        c = camera(FakePtp())
        c._ptp.prop_desc = mock.Mock(side_effect=ptp.PtpError("busy", 0x2019))
        with self.assertRaises(pg.GPhoto2Error):
            c.get_single_config("d00c")


class Events(unittest.TestCase):
    def test_dial_event_text_matches_the_app(self):
        fake = FakePtp()
        fake.queue = [(0xC003, (3,))]
        kind, data = camera(fake).wait_for_event(100)
        self.assertEqual(kind, pg.GP_EVENT_UNKNOWN)
        self.assertTrue(usb_camera.DIAL_EVENT.search(data))

    def test_object_added_gives_path(self):
        fake = FakePtp()
        c = camera(fake)
        c.folder_list_folders("/")  # index loaded
        fake.objects[6] = info("P1010002.JPG", 5)
        fake.queue = [(0xC002, (6,))]
        kind, data = c.wait_for_event(100)
        self.assertEqual(kind, pg.GP_EVENT_FILE_ADDED)
        self.assertEqual((data.folder, data.name), ("/store_00010001/DCIM/101OLYMP", "P1010002.JPG"))

    def test_timeout(self):
        self.assertEqual(camera(FakePtp()).wait_for_event(1)[0], pg.GP_EVENT_TIMEOUT)


class Card(unittest.TestCase):
    def test_listing_and_info(self):
        c = camera(FakePtp())
        self.assertEqual(c.folder_list_folders("/").get_name(0), "store_00010001")
        self.assertEqual(list(c.folder_list_folders("/store_00010001/DCIM")._names), ["100OLYMP", "101OLYMP"])
        files = c.folder_list_files("/store_00010001/DCIM/100OLYMP")
        self.assertEqual(files._names, ["P1010001.JPG", "P1010001.ORF"])
        self.assertEqual(c.file_get_info("/store_00010001/DCIM/100OLYMP", "P1010001.ORF").file.size, 999)
        with self.assertRaises(pg.GPhoto2Error):
            c.file_get_info("/store_00010001/DCIM/100OLYMP", "nope.JPG")

    def test_partial_read_not_supported(self):
        c = camera(FakePtp())
        with self.assertRaises(pg.GPhoto2Error) as e:
            c.file_read("/store_00010001/DCIM/100OLYMP", "P1010001.JPG", pg.GP_FILE_TYPE_NORMAL, 0,
                        memoryview(bytearray(10)))
        self.assertEqual(e.exception.code, pg.GP_ERROR_NOT_SUPPORTED)

    def test_cache_reused_and_checked(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "idx.json")
            first = FakePtp()
            camera(first, path).folder_list_folders("/")
            self.assertEqual(first.info_calls, 5)
            second = FakePtp()
            camera(second, path).folder_list_folders("/")
            self.assertEqual(second.info_calls, 2)  # only the spot check
            other = FakePtp()  # another card: same handles and names, other size
            other.objects[4]["size"] = 1234
            camera(other, path).folder_list_folders("/")
            self.assertEqual(other.info_calls, 2 + 5)


class FakeLib:
    """libusb stand-in for UsbTransport: bulk reads from a script of (rc, bytes)."""

    def __init__(self, reads):
        self.reads = reads

    def libusb_bulk_transfer(self, h, ep, buf, size, got, timeout):
        rc, data = self.reads.pop(0)
        ctypes_memmove(buf, data, len(data))
        got._obj.value = len(data)
        return rc


def ctypes_memmove(buf, data, n):
    import ctypes
    ctypes.memmove(buf, data, n)


class Transport(unittest.TestCase):
    def transport(self, reads):
        t = ptp.UsbTransport.__new__(ptp.UsbTransport)
        t.lib, t.h, t.ep_in, t._buf = FakeLib(reads), 1, 0x82, None
        t._events, t._irq, t._irq_live = [], None, False
        return t

    def test_timeout_after_some_bytes_keeps_them(self):
        t = self.transport([(-7, b"abc"), (-7, b"")])
        self.assertEqual(t.read(timeout=200), b"abc")
        with self.assertRaises(ptp.PtpError):
            t.read(timeout=200)

    def test_late_callback_after_close_is_ignored(self):
        t = self.transport([])
        t._irq_live = True
        t._on_irq(None)
        self.assertFalse(t._irq_live)


class MfDrive(unittest.TestCase):
    def cam(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        fake = FakePtp()
        cam.gp, cam._c, cam._lock, cam.allow_write = pg, camera(fake), threading.Lock(), True
        return cam, fake

    def test_steps_like_libgphoto2(self):
        cam, fake = self.cam()
        cam.mf_drive("near", 1)
        cam.mf_drive("far", 3)
        self.assertEqual(fake.calls, [("op", 0x9487, (1, 0x03)), ("op", 0x9487, (2, 0x3C))])

    def test_refused(self):
        cam, fake = self.cam()
        with self.assertRaises(usb_camera.CameraError):
            cam.mf_drive("up", 1)
        cam.allow_write = False
        with self.assertRaises(usb_camera.WriteBlocked):
            cam.mf_drive("near", 1)
        self.assertEqual(fake.calls, [])


class Movie(unittest.TestCase):
    def test_button_press_and_release(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        fake = FakePtp()
        cam.gp, cam._c, cam._lock, cam.allow_write = pg, camera(fake), threading.Lock(), True
        cam._new_files, cam._pending, cam._event_log, cam.last_jpg = ["x"], [], [], None
        cam.movie_start()
        self.assertTrue(cam.shooting)  # no session rebuild while recording
        cam._events = lambda *a: False  # no camera events in this test
        cam.movie_stop()
        self.assertFalse(cam.shooting)
        self.assertEqual([c for c in fake.calls if c[0] == "op"], [("op", 0x948C, (1,)), ("op", 0x948C, (0,))] * 2)
        self.assertEqual(cam._new_files, [])


class MovieServer(unittest.TestCase):
    def test_stop_without_recording_does_not_press(self):
        from omcap import server
        cam = mock.Mock()
        with mock.patch.object(server, "cam", cam), mock.patch.object(server, "conn_type", "usb"), \
                mock.patch.dict(server.state, {"movie": None}):
            with self.assertRaises(usb_camera.CameraError):
                server.Handler._action(server.Handler.__new__(server.Handler), "/api/movie", {"action": "stop"})
        cam.movie_stop.assert_not_called()


class FocusStacking(unittest.TestCase):
    def test_on_sets_bracketing_and_focus_bkt_and_off_restores(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        fake = FakePtp()
        fake.props[0xD020] = {"type": 2, "writable": True, "value": 1, "enum": [2, 1, 3, 0]}
        fake.props[0xD0A6] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}  # Bracketing main switch
        fake.props[0xD0CB] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}
        fake.props[0xD0CE] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}  # Focus Stacking
        cam.gp, cam._c, cam._lock, cam.allow_write = pg, camera(fake), threading.Lock(), True
        cam.refresh = mock.Mock()
        cam.set_prop("focusstacking", "1")
        self.assertEqual((fake.props[0xD020]["value"], fake.props[0xD0CB]["value"], fake.props[0xD0CE]["value"]), (1, 1, 1))  # d020 = RC Group A: untouched
        self.assertEqual(fake.props[0xD0A6]["value"], 1)  # Bracketing On
        self.assertTrue(cam._stacking_on())
        only = {"focusstacking": ("d0cb", None)}
        with mock.patch.object(usb_camera.UsbCamera, "PROPS", only), \
                mock.patch.object(usb_camera.UsbCamera, "_value", lambda self, n: "6" if n == "d006" else self._call(lambda: self._c.get_single_config(n).get_value())):
            self.assertEqual(cam.props()["focusstacking"]["value"], "1")
            fake.props[0xD0CE]["value"] = 2  # Focus BKT alone is a plain series
            self.assertEqual(cam.props()["focusstacking"]["value"], "2")  # the switch shows Off
            fake.props[0xD0CE]["value"] = 1
        cam.set_prop("focusstacking", "2")
        self.assertEqual((fake.props[0xD020]["value"], fake.props[0xD0CB]["value"], fake.props[0xD0CE]["value"]), (1, 2, 2))  # earlier kind back
        self.assertEqual(fake.props[0xD0A6]["value"], 2)  # Bracketing back to Off
        self.assertEqual(cam.refresh.call_count, 2)

    def test_failed_stack_flag_leaves_no_plain_series(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        fake = FakePtp()
        fake.props[0xD020] = {"type": 2, "writable": True, "value": 1, "enum": [2, 1, 3, 0]}
        fake.props[0xD0A6] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}  # Bracketing main switch
        fake.props[0xD0CB] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}
        fake.props[0xD0CE] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}
        cam.gp, cam._c, cam._lock, cam.allow_write = pg, camera(fake), threading.Lock(), True
        cam.refresh = mock.Mock()
        real = cam._set

        def flaky(name, value):
            if name == "d0ce":
                raise usb_camera.CameraError("refused")
            real(name, value)
        with mock.patch.object(cam, "_set", side_effect=flaky):
            with self.assertRaises(usb_camera.CameraError):
                cam.set_prop("focusstacking", "1")
        self.assertEqual((fake.props[0xD020]["value"], fake.props[0xD0CB]["value"]), (1, 2))  # earlier kind, Focus BKT off

    def test_body_without_d0ce_keeps_working(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        fake = FakePtp()
        fake.props[0xD020] = {"type": 2, "writable": True, "value": 0, "enum": [2, 1, 3, 0]}
        fake.props[0xD0CB] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}
        cam.gp, cam._c, cam._lock, cam.allow_write = pg, camera(fake), threading.Lock(), True
        cam.refresh = mock.Mock()
        cam.set_prop("focusstacking", "1")
        self.assertEqual(fake.props[0xD0CB]["value"], 1)
        self.assertTrue(cam._stacking_on())

    def test_panel_without_focus_stacking(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        cam.gp, cam._lock = pg, threading.Lock()
        cam._c = mock.Mock()

        def widget(name):
            if name == "d0cb":
                raise pg.GPhoto2Error("not supported", pg.GP_ERROR_NOT_SUPPORTED)
            w = mock.Mock()
            w.get_value.return_value = "1"
            w.get_choices.return_value = ["1"]
            w.get_readonly.return_value = 0
            return w
        cam._c.get_single_config.side_effect = widget
        with mock.patch.object(cam, "_within_lens_limits", side_effect=lambda c: c):
            props = cam.props()
        self.assertNotIn("focusstacking", props)
        self.assertNotIn("focusbkt", props)
        self.assertIn("metering", props)

    def test_focus_bkt_plain_series(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        fake = FakePtp()
        fake.props[0xD0A6] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}  # Bracketing main switch
        fake.props[0xD0CB] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}  # Focus BKT
        fake.props[0xD0CE] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}  # Focus Stacking
        cam.gp, cam._c, cam._lock, cam.allow_write = pg, camera(fake), threading.Lock(), True
        cam.refresh = mock.Mock()
        cam.set_prop("focusbkt", "1")
        self.assertEqual((fake.props[0xD0A6]["value"], fake.props[0xD0CB]["value"], fake.props[0xD0CE]["value"]), (1, 1, 2))
        self.assertTrue(cam._focus_bkt_on())
        self.assertFalse(cam._stacking_on())
        self.assertEqual(cam._no_fast_picture(), "focus bkt")
        only = {"focusstacking": ("d0cb", None), "focusbkt": ("d0cb", None)}
        with mock.patch.object(usb_camera.UsbCamera, "PROPS", only), \
                mock.patch.object(usb_camera.UsbCamera, "_value", lambda self, n: "6" if n == "d006" else self._call(lambda: self._c.get_single_config(n).get_value())):
            p = cam.props()
            self.assertEqual(p["focusbkt"]["value"], "1")
            self.assertEqual(p["focusstacking"]["value"], "2")
        # Switching directly from Focus BKT to Focus Stacking keeps _bkt_main_before=2
        cam.set_prop("focusstacking", "1")
        self.assertEqual((fake.props[0xD0A6]["value"], fake.props[0xD0CB]["value"], fake.props[0xD0CE]["value"]), (1, 1, 1))
        self.assertEqual(cam._bkt_main_before, "2")
        # Turning off focusbkt while focusstacking is On must NOT turn off focusstacking
        cam.set_prop("focusbkt", "2")
        self.assertEqual((fake.props[0xD0A6]["value"], fake.props[0xD0CB]["value"], fake.props[0xD0CE]["value"]), (1, 1, 1))
        self.assertTrue(cam._stacking_on())
        # Turning off focusstacking restores everything to Off
        cam.set_prop("focusstacking", "2")
        self.assertEqual((fake.props[0xD0A6]["value"], fake.props[0xD0CB]["value"], fake.props[0xD0CE]["value"]), (2, 2, 2))
        self.assertFalse(cam._focus_bkt_on())
        self.assertFalse(cam._stacking_on())
        self.assertEqual(cam.refresh.call_count, 3)

    def test_focus_bkt_rollback_and_guards(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        fake = FakePtp()
        fake.props[0xD0A6] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}
        fake.props[0xD0CB] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}
        fake.props[0xD0CE] = {"type": 2, "writable": True, "value": 1, "enum": [2, 1]}
        cam.gp, cam._c, cam._lock, cam.allow_write = pg, camera(fake), threading.Lock(), True
        cam.refresh = mock.Mock()
        # Rollback d0cb and d0a6 and call refresh() when d0ce write fails
        with mock.patch.object(cam, "_set_stack_flag", side_effect=usb_camera.CameraError("d0ce rejected")):
            with self.assertRaises(usb_camera.CameraError):
                cam.set_prop("focusbkt", "1")
        self.assertEqual((fake.props[0xD0A6]["value"], fake.props[0xD0CB]["value"]), (2, 2))
        self.assertEqual(cam.refresh.call_count, 1)
        # Off when Focus BKT is already Off must NOT touch a body-set AE BKT (d0a6=1, d0cb=2)
        fake.props[0xD0A6]["value"], fake.props[0xD0CB]["value"], fake.props[0xD0CE]["value"] = 1, 2, 2
        cam.set_prop("focusbkt", "2")
        self.assertEqual(fake.props[0xD0A6]["value"], 1)
        self.assertEqual(cam.refresh.call_count, 1)
        # 0x2019 mid-Off (after d0cb=2 succeeded) must still retry and finish d0a6=2 + refresh()
        fake.props[0xD0A6]["value"], fake.props[0xD0CB]["value"], fake.props[0xD0CE]["value"] = 1, 1, 2
        calls = [0]
        orig_bkt = cam._set_bkt_main
        def flaky_bkt(v):
            calls[0] += 1
            if calls[0] == 1:
                raise usb_camera.CameraError("Device Busy 0x2019")
            return orig_bkt(v)
        with mock.patch.object(cam, "_set_bkt_main", side_effect=flaky_bkt), \
                mock.patch.object(usb_camera.time, "sleep"):
            cam.set_prop("focusbkt", "2")
        self.assertEqual((fake.props[0xD0A6]["value"], fake.props[0xD0CB]["value"]), (2, 2))
        self.assertEqual(cam.refresh.call_count, 2)
        # 0x2019 on reading d0cb right after a series must retry (not be treated as "already Off")
        fake.props[0xD0A6]["value"], fake.props[0xD0CB]["value"], fake.props[0xD0CE]["value"] = 1, 1, 2
        read_calls = [0]
        orig_prop_now = cam._prop_now
        def flaky_read(code):
            if code == "d0cb" and read_calls[0] == 0:
                read_calls[0] += 1
                raise usb_camera.CameraError("Device Busy 0x2019")
            return orig_prop_now(code)
        with mock.patch.object(cam, "_prop_now", side_effect=flaky_read), \
                mock.patch.object(usb_camera.time, "sleep"):
            cam.set_prop("focusbkt", "2")
        self.assertEqual(read_calls[0], 1)
        self.assertEqual((fake.props[0xD0A6]["value"], fake.props[0xD0CB]["value"]), (2, 2))
        self.assertEqual(cam.refresh.call_count, 3)

    def test_focus_bkt_shoot_refused_without_card_and_collects_series(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        fake = FakePtp()
        fake.props[0xD0A6] = {"type": 2, "writable": True, "value": 1, "enum": [2, 1]}
        fake.props[0xD0CB] = {"type": 2, "writable": True, "value": 1, "enum": [2, 1]}
        fake.props[0xD0CE] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}
        fake.props[0xD003] = {"type": 4, "writable": True, "value": 2, "enum": [2]}
        cam.gp, cam._c, cam._lock, cam.allow_write = pg, camera(fake), threading.Lock(), True
        cam._hold, cam._hold_lock, cam.gone, cam._event_log = 0, threading.Lock(), False, []
        cam._shutter = mock.Mock()
        cam._fast_picture = mock.Mock()
        cam._fast_note = "skipped: focus bkt"
        # _shoot() refuses Focus BKT when no card is inserted (even though stacking=False is passed)
        with mock.patch.object(cam, "_direct_capable", return_value=True), \
                mock.patch.object(cam, "_card_state", return_value=False):
            with self.assertRaises(usb_camera.CameraError):
                cam._shoot()
        cam._shutter.assert_not_called()
        # _shoot() with a card uses _series_events and collects all frames before returning
        batches = [["/a/1.JPG"], ["/a/2.JPG"], ["/a/3.JPG"], []]
        def fake_events(_sec, stop=None):
            if batches:
                cam._new_files.extend(batches.pop(0))
            return False
        with mock.patch.object(cam, "_direct_capable", return_value=False), \
                mock.patch.object(cam, "_events", side_effect=fake_events), \
                mock.patch.object(usb_camera, "FOCUS_BKT_QUIET", 0.0):
            files = cam._shoot()
        self.assertEqual(files, ["/a/1.JPG", "/a/2.JPG", "/a/3.JPG"])
        self.assertFalse(cam.shooting)

    def test_focus_bkt_hidden_and_refused_without_d0ce(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        fake = FakePtp()
        fake.props[0xD0A6] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}
        fake.props[0xD0CB] = {"type": 2, "writable": True, "value": 2, "enum": [2, 1]}
        cam.gp, cam._c, cam._lock, cam.allow_write = pg, camera(fake), threading.Lock(), True
        only = {"focusstacking": ("d0cb", None), "focusbkt": ("d0cb", None)}
        with mock.patch.object(usb_camera.UsbCamera, "PROPS", only), \
                mock.patch.object(usb_camera.UsbCamera, "_value", lambda self, n: "6" if n == "d006" else self._call(lambda: self._c.get_single_config(n).get_value())):
            p = cam.props()
            self.assertIn("focusstacking", p)
            self.assertNotIn("focusbkt", p)
        with self.assertRaises(usb_camera.CameraError):
            cam.set_prop("focusbkt", "1")

    def test_focus_bkt_mcp_plan_and_exclusivity(self):
        from omcap import mcp_server
        props = {
            "takemode": {"value": "M", "writable": False, "enum": []},
            "focusstacking": {"value": "1", "writable": True, "enum": ["1", "2"], "names": {"1": "On", "2": "Off"}},
            "focusbkt": {"value": "2", "writable": True, "enum": ["1", "2"], "names": {"1": "On", "2": "Off"}},
            "flashmode": {"value": "0", "writable": True, "enum": ["0", "1"], "names": {"0": "Off", "1": "Fill-in"}},
            "shutspeedvalue": {"value": "1/60", "writable": True, "enum": ["livebulb", "1/60"], "names": {"livebulb": "BULB", "1/60": "1/60"}},
        }
        status = {"type": "usb"}
        # Switching Focus Stacking Off + Focus BKT On must order Off before On
        ch, _, _, inv, _ = mcp_server._plan_settings(status, props, {"focusstacking": "Off", "focusbkt": "On"})
        self.assertEqual([(c["prop"], c["target"]) for c in ch], [("focusstacking", "2"), ("focusbkt", "1")])
        self.assertEqual(inv, [])
        _, _, _, inv_both, _ = mcp_server._plan_settings(status, props, {"focusstacking": "On", "focusbkt": "On"})
        self.assertTrue(any(i["prop"] == "focusbkt" for i in inv_both))
        # Flash stays allowed with plain Focus BKT (manual p.173); BULB is still rejected
        ch_fl, _, _, inv_fl, _ = mcp_server._plan_settings(status, props, {"focusstacking": "Off", "focusbkt": "On", "flashmode": "Fill-in"})
        self.assertEqual(inv_fl, [])
        self.assertIn(("flashmode", "1"), [(c["prop"], c["target"]) for c in ch_fl])
        _, _, _, inv_bulb, _ = mcp_server._plan_settings(status, props, {"focusstacking": "Off", "focusbkt": "On", "shutspeedvalue": "livebulb"})
        self.assertTrue(any(i["prop"] == "shutspeedvalue" for i in inv_bulb))


class Level(unittest.TestCase):
    def cam(self, values):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        fake = FakePtp()
        fake.props[0xD053] = {"type": 4, "writable": False, "value": 0}
        fake.props[0xD055] = {"type": 4, "writable": False, "value": 0}
        fake.prop_value = lambda code, dtype: values[code]
        cam.gp, cam._c, cam._lock = pg, camera(fake), threading.Lock()
        cam._hold, cam.shooting = 0, False
        return cam

    def test_live_tilt_signed(self):
        cam = self.cam({0xD053: 65532, 0xD055: 25})  # -0.4 and +2.5 degrees
        self.assertEqual(cam.level(), {"a": -0.4, "b": 2.5})

    def test_last_value_while_shooting(self):
        values = {0xD053: 10, 0xD055: 0}
        cam = self.cam(values)
        cam.level()
        cam.shooting, values[0xD053] = True, 50
        self.assertEqual(cam.level()["a"], 1.0)

    def test_first_call_while_shooting_does_not_read(self):
        cam = self.cam({})  # any camera read would fail with KeyError
        cam.shooting = True
        self.assertIsNone(cam.level())

    def test_needs_ptp_backend(self):
        cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        cam._c = object()
        with self.assertRaises(usb_camera.CameraError):
            cam.level()


class Backend(unittest.TestCase):
    def test_auto_falls_back_to_libgphoto2(self):
        with mock.patch.object(usb_camera.UsbCamera, "_open") as op, \
                mock.patch.object(usb_camera.UsbCamera, "CARD_SETTLE", (0.0, 0.0, 0.0)), \
                mock.patch.object(usb_camera, "_gp") as gp:
            op.side_effect = [usb_camera.CameraError("no PTP"), None, None]
            gp.return_value.Camera.return_value.get_single_config.side_effect = Exception("no widget")
            gp.return_value.GPhoto2Error = Exception
            cam = usb_camera.UsbCamera(backend="auto")
        self.assertEqual(cam.backend, "gphoto2")

    def test_ptp_does_not_fall_back(self):
        with mock.patch.object(usb_camera.UsbCamera, "_open", side_effect=usb_camera.CameraError("no PTP")):
            with self.assertRaises(usb_camera.CameraError):
                usb_camera.UsbCamera(backend="ptp")


if __name__ == "__main__":
    unittest.main()
