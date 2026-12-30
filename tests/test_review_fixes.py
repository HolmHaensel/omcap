"""Fixes from the external review of 0.12.3 (offline, fakes only)."""
import io
import json
import os
import socket
import struct
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from omcap import geotag, indi, mcp_server, rawfile, server, usb_camera
from omcap.camera import CameraError, WriteBlocked
from omcap.liveview import MAX_FRAME, LiveView


def usb(state=None, write=True, shutter="1/250"):
    """UsbCamera without a camera: the shutter presses are listed in cam.ops, d084 answers `state`."""
    cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
    cam.allow_write, cam.shooting, cam._take_t0, cam.stage = write, False, None, 0
    cam._direct_wait, cam._new_files, cam.last_press, cam.gone, cam.ops = False, [], 0.0, False, []
    cam._lock, cam.gp = threading.Lock(), mock.Mock(GPhoto2Error=OSError)
    cam._c = types.SimpleNamespace(get_prop_value=lambda code: state) if state is not None else object()
    cam._call = lambda f, *a: f(*a)
    cam._hold_add = lambda n: None
    cam._events = lambda *a: False
    cam._value = lambda name: shutter
    cam._opcode = lambda code, *p: cam.ops.append(p[0])
    return cam


class LongExposureStop(unittest.TestCase):
    """USB: Stop outside an exposure must not take a picture."""

    def test_idle_camera_is_not_pressed(self):
        cam = usb(7)
        with self.assertRaisesRegex(CameraError, "No long exposure"):
            cam.take_stop()
        self.assertEqual(cam.ops, [])

    def test_unknown_or_unreadable_state_is_not_pressed(self):
        for state in (1, 5, None):
            cam = usb(state)
            with self.assertRaisesRegex(CameraError, "on the camera"):
                cam.take_stop()
            self.assertEqual(cam.ops, [])

    def test_exposure_from_before_an_app_restart_is_stopped(self):
        cam = usb(4)
        cam.take_stop()
        self.assertEqual(cam.ops, [usb_camera.OP_FULL, usb_camera.OP_RELEASE])

    def test_own_exposure_is_stopped_without_asking(self):
        cam = usb(None)
        cam.shooting, cam._take_t0 = True, time.monotonic()
        cam.take_stop()
        self.assertEqual(cam.ops, [usb_camera.OP_FULL, usb_camera.OP_RELEASE])

    def test_movie_or_picture_running_is_not_pressed(self):
        cam = usb(4)
        cam.shooting = True  # as set by movie_start and _shoot
        with self.assertRaisesRegex(CameraError, "No long exposure"):
            cam.take_stop()
        self.assertEqual((cam.ops, cam.shooting), ([], True))

    def test_failed_stop_can_be_repeated(self):
        for state, want in ((None, [usb_camera.OP_FULL, usb_camera.OP_RELEASE]), (7, [])):
            cam = usb(state)
            cam.shooting, cam._take_t0 = True, time.monotonic()
            with mock.patch.object(cam, "_pulse", side_effect=CameraError("USB")), self.assertRaises(CameraError):
                cam.take_stop()
            self.assertFalse(cam.shooting)  # a lost session can still be rebuilt
            if want:
                cam.take_stop()
            else:  # the camera ended the exposure itself
                self.assertRaisesRegex(CameraError, "No long exposure", cam.take_stop)
            self.assertEqual((cam.ops, cam._take_t0), (want, None))

    def test_bulb_is_always_released(self):
        cam = usb(None, shutter="Bulb")
        cam.take_stop()
        self.assertEqual(cam.ops, [usb_camera.OP_RELEASE])


class ReadOnly(unittest.TestCase):
    def test_leftover_picture_is_not_fetched(self):
        for action in (lambda c: c.press(2), lambda c: c.take_start(), lambda c: c._pre_release()):
            cam = usb(7, write=False)
            cam._direct_capable = lambda: self.fail("must not ask the camera")
            with self.assertRaises(WriteBlocked):
                action(cam)


class SelfTimer(unittest.TestCase):
    def test_no_fast_picture_with_self_timer(self):
        for value, want in (("5", "self-timer"), ("20", "self-timer"), ("1", "")):
            cam = usb()
            cam._stacking_on = cam._focus_bkt_on = lambda: False

            def read(name, v=value):  # like the USB layer: codes and a few names, "drivemode" is none of them
                if name == "drivemode":
                    raise CameraError("unknown setting")
                return {"d009": v, "d006": "1", "shutterspeed": "1/250"}[name]
            cam._value = read
            self.assertEqual(cam._no_fast_picture(), want)


class Playback(unittest.TestCase):
    class Client:
        def __init__(self, **state):
            self.state, self.posts = state, []

        def get_json(self, path, *a, **k):
            return {"type": "wifi", "allow_write": True} if path == "/api/status" else self.state

        def post_json(self, path, body, **k):
            self.posts.append(body)
            return {"play": body["action"] == "enter"}

    def test_exit_works_in_playback(self):
        c = self.Client(play=True)
        mcp_server.tool_playback(c, {"action": "exit", "confirm": True}, None)
        self.assertEqual(c.posts, [{"action": "leave"}])

    def test_still_refused_when_busy_otherwise(self):
        for action, state in (("enter", {"play": True}), ("exit", {"play": True, "busy": True})):
            c = self.Client(**state)
            with self.assertRaises(mcp_server.ApiError):
                mcp_server.tool_playback(c, {"action": action, "confirm": True}, None)
            self.assertEqual(c.posts, [])


class Indi(unittest.TestCase):
    class Client:
        def __init__(self, lists):
            self.lists, self.posts = lists, []

        def get_json(self, path, *a, **k):
            if path == "/api/images":
                v = self.lists.pop(0) if len(self.lists) > 1 else self.lists[0]
                if v is None:
                    raise indi.ApiError("timeout")
                return [{"path": p} for p in v]
            return {"type": "wifi"} if path == "/api/status" else {}

        def post_json(self, path, body, timeout=None):
            self.posts.append(path)

        def get_bytes(self, path, query=None, timeout=None, max_bytes=None):
            return 200, query["path"].encode(), {}

    def test_unreadable_card_list_takes_no_picture(self):
        c = self.Client([None, ["/DCIM/OLD.JPG"]])
        with self.assertRaisesRegex(indi.ApiError, "no picture taken"):
            indi.AppCamera(client=c).shoot(1, threading.Event())
        self.assertEqual(c.posts, [])

    def test_new_picture_is_returned(self):
        c = self.Client([["/DCIM/OLD.JPG"], ["/DCIM/NEW.JPG", "/DCIM/OLD.JPG"]])
        self.assertEqual(indi.AppCamera(client=c).shoot(1, threading.Event()), b"/DCIM/NEW.JPG")

    def test_abort_before_the_release(self):
        c, abort = self.Client([[]]), threading.Event()
        abort.set()
        with self.assertRaisesRegex(indi.ApiError, "Aborted"):
            indi.AppCamera(client=c).shoot(1, abort)
        self.assertEqual(c.posts, [])

    def test_endless_message_closes_the_connection(self):
        srv = indi.IndiServer(None, port=0).start()
        self.addCleanup(srv.stop)
        with socket.create_connection(srv.address, timeout=5) as s:
            try:
                s.sendall(b"<newNumberVector>" + b"x" * (indi.MAX_MESSAGE + 100000))
                self.assertEqual(s.recv(10), b"")
            except (ConnectionResetError, BrokenPipeError):
                pass


class Files(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = os.path.realpath(t.name)

    def test_preview_ignores_a_linked_jpg(self):
        orf, secret = os.path.join(self.dir, "A.ORF"), os.path.join(self.dir, "secret")
        for p in (orf, secret):
            with open(p, "wb") as f:
                f.write(b"x")
        try:
            os.symlink(secret, os.path.join(self.dir, "A.JPG"))
        except OSError:
            self.skipTest("no symlinks here")
        self.assertEqual(server.preview_path(orf), orf)

    def test_cache_name_stays_in_the_cache_folder(self):
        cache = os.path.join(self.dir, "cache")
        with mock.patch.object(server, "PREVIEW_CACHE", cache):
            for path, kind in (("\\..\\..\\a", "thumb"), ("/DCIM/a", "r\\..\\..\\b"), ("/DCIM/a", "r/../../c")):
                server.cached_preview(kind, path, 5, lambda: b"\xff\xd8x")
            server.cached_preview("thumb", "/DCIM/100OLYMP/P1.JPG", 5, lambda: b"\xff\xd8x")
        names = os.listdir(cache)
        self.assertEqual(len(names), 4)
        self.assertFalse([n for n in names if "\\" in n or "/" in n])
        self.assertIn("DCIM_100OLYMP_P1.JPG_5_thumb.jpg", names)

    def test_damaged_exif_does_not_break_the_copy(self):
        p = os.path.join(self.dir, "B.JPG")
        data = b"\xff\xd8\xff\xe1\x00\x10Exif\0\0II*\0\xff\xff\0\0\xff\xda\0\2\xff\xd9"
        with open(p, "wb") as f:
            f.write(data)
        with self.assertRaises(struct.error):  # the reason for the wider except in geotag_saved
            geotag.tag_file(p, geotag.check_position(1, 1))
        with mock.patch.object(server.position, "fresh", return_value=geotag.check_position(1, 1)):
            server.geotag_saved(p)
        with open(p, "rb") as f:
            self.assertEqual(f.read(), data)

    def test_damaged_raw_is_a_value_error(self):
        class LibRawError(Exception):
            pass

        def imread(path):
            raise LibRawError(b"Input/output error")
        fake = types.SimpleNamespace(imread=imread, LibRawError=LibRawError, NotSupportedError=NotImplementedError)
        with mock.patch.dict("sys.modules", {"rawpy": fake}):
            with self.assertRaisesRegex(ValueError, "Input/output error"):
                with rawfile.open_raw("x.ORF"):
                    pass


class Numbers(unittest.TestCase):
    def body(self, text):
        h = server.Handler.__new__(server.Handler)
        h.headers, h.rfile = {"Content-Length": str(len(text))}, io.BytesIO(text.encode())
        return h._body()

    def test_only_finite_numbers(self):
        for bad in ("NaN", "Infinity", "-Infinity", "1e999"):
            with self.assertRaises(ValueError):
                self.body('{"seconds": %s}' % bad)
        self.assertEqual(self.body(json.dumps({"a": 1.5, "b": 2, "c": -3e2})), {"a": 1.5, "b": 2, "c": -300.0})

    def test_position(self):
        for bad in ({"alt": float("inf")}, {"accuracy": float("nan")}):
            with self.assertRaises(ValueError):
                geotag.check_position(1, 1, **bad)


class LiveViewBuffer(unittest.TestCase):
    def test_frame_without_an_end_is_dropped(self):
        lv = LiveView()  # no socket: _loop reads from the fake
        n = [0]

        class Sock:
            """Feeds packets without the end marker, then one good frame."""
            def recv(self, size):
                n[0] += 1
                def head(marker):
                    return bytes((0x80, marker)) + struct.pack(">H", n[0] & 0xFFFF) + b"\0" * 8
                if n[0] * 60000 <= MAX_FRAME + 120000:
                    return head(0) + (b"\xff\xd8" if n[0] == 1 else b"xx") + b"x" * 59998
                if n[0] * 60000 <= MAX_FRAME + 180000:
                    return head(0x80) + b"\xff\xd9"  # its end: without the limit this passes as a picture
                if lv.seq:
                    raise OSError
                return head(0x80) + b"\xff\xd8ok\xff\xd9"
        s = Sock()
        lv._sock, lv._run = s, True
        lv._loop(s)
        self.assertEqual((lv.seq, lv.frame), (1, b"\xff\xd8ok\xff\xd9"))


class Jobs(unittest.TestCase):
    def test_only_one_of_many_starts(self):
        started, refused, go = [], [], threading.Event()

        def slow():
            time.sleep(0.02)

        def start():
            try:
                server.run_job("x", 1, lambda seen: started.append(1))
            except CameraError:
                refused.append(1)
        with mock.patch.object(server, "ensure_idle", slow), mock.patch.object(server, "capture") as cap, \
                mock.patch.object(server, "card_snapshot", lambda: go.wait(5)):
            cap.return_value = mock.MagicMock()
            ts = [threading.Thread(target=start) for _ in range(5)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            go.set()
            end = time.monotonic() + 5
            while server.job["running"] and time.monotonic() < end:
                time.sleep(0.01)
        self.assertEqual((len(started), len(refused)), (1, 4))


if __name__ == "__main__":
    unittest.main()
