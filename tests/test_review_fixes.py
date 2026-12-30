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
import xml.etree.ElementTree as ET
from unittest import mock

from omcap import exif, geotag, indi, mcp_server, rawfile, server, usb_camera
from omcap.camera import CameraError, WriteBlocked
from omcap.liveview import MAX_FRAME, LiveView


RAW = {k: int(v) for k, v in usb_camera.LONG_EXPOSURE.items()}
LABEL = {"livetime": "Time", "livecomp": "Composite", "livebulb": "Bulb"}


class Body:
    """The camera: LIVE TIME and LIVECOMP toggle with a full press, BULB runs while it is held, else a picture."""

    def __init__(self, speed, exposing=False):
        self.speed, self.exposing, self.pictures, self.held = speed, exposing, 0, False
        self.state, self.lost, self.presses = None, [], 0  # lost: presses whose answer is lost ("before": not even sent)

    def opcode(self, step):
        self.presses += 1
        lost = self.lost.pop(0) if self.lost else None
        if lost != "before":
            if step == usb_camera.OP_FULL:
                self.held = True
                if self.speed in ("livetime", "livecomp"):
                    self.exposing = not self.exposing
                elif self.speed == "livebulb":
                    self.exposing = True
                else:
                    self.pictures += 1
            else:
                self.held = False
                if self.speed == "livebulb":
                    self.exposing = False
        if lost:
            raise CameraError("USB")

    def read(self, code):
        if code == 0xD01C:
            return RAW.get(self.speed, (1 << 16) | 250)
        if self.state == "unreadable":
            raise CameraError("USB")
        return self.state if self.state is not None else (4 if self.exposing else 7)


def usb(body=None, write=True, ptp=True):
    """UsbCamera on a Body, with the own PTP layer or like libgphoto2 (no live reads)."""
    body = body or Body("1/250")
    cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
    cam.body, cam.allow_write, cam.shooting, cam._take_t0, cam.stage = body, write, False, None, 0
    cam._direct_wait, cam._new_files, cam.last_press, cam.gone = False, [], 0.0, False
    cam._lock, cam._stop_lock, cam.gp = threading.Lock(), threading.Lock(), mock.Mock(GPhoto2Error=OSError)
    cam._c = types.SimpleNamespace(get_prop_value=body.read) if ptp else object()
    cam._call = lambda f, *a: f(*a)
    cam._hold_add = lambda n: None
    cam._events = lambda *a: False
    cam._pre_release = lambda *a: None
    cam._reset_ring_cache = lambda: None
    cam._value = lambda name: LABEL.get(body.speed, body.speed)
    cam._opcode = lambda code, step: body.opcode(step)
    return cam


class Quick(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(usb_camera, "STATE_WAIT", 0.1)
        p.start()
        self.addCleanup(p.stop)

    def refused(self, cam, text="No long exposure"):
        before = cam.body.presses, cam.body.exposing
        self.assertRaisesRegex(CameraError, text, cam.take_stop)
        self.assertEqual((cam.body.presses, cam.body.exposing), before)


class LongExposureStop(Quick):
    """USB: Stop must end a running exposure and never take a picture or start one."""

    def test_start_and_stop(self):
        for ptp in (True, False):
            for speed in RAW:
                cam = usb(Body(speed), ptp=ptp)
                cam.take_start()
                self.assertTrue(cam.body.exposing)
                cam.take_stop()
                self.assertEqual((cam.body.exposing, cam.body.held, cam.body.pictures), (False, False, 0))
                self.assertEqual((cam.shooting, cam._take_t0), (False, None))

    def test_nothing_running(self):
        for speed in ("1/250", "livetime", "livecomp"):
            self.refused(usb(Body(speed)))
            self.refused(usb(Body(speed), ptp=False), "on the camera")

    def test_state_unclear(self):
        for state in (1, 2, 5, "unreadable"):  # 2: AF button half pressed
            cam = usb(Body("livetime"))
            cam.body.state = state
            self.refused(cam, "on the camera")

    def test_exposure_from_before_an_app_restart(self):
        for speed in RAW:
            cam = usb(Body(speed, exposing=True))
            cam.take_stop()
            self.assertFalse(cam.body.exposing)
        self.refused(usb(Body("livetime", exposing=True), ptp=False), "on the camera")

    def test_value_changed_on_the_camera_is_seen(self):
        cam = usb(Body("livetime", exposing=True))
        cam._value = lambda name: "1/250"  # polled before the change
        cam.take_stop()
        self.assertFalse(cam.body.exposing)

    def test_normal_long_picture(self):
        self.refused(usb(Body("60", exposing=True)))

    def test_own_exposure_already_ended(self):
        cam = usb(Body("livetime"))
        cam.take_start()
        cam.body.exposing = False  # ended on the camera or by its time limit
        for state in (5, 6, 7, 8):
            cam._take_t0, cam.shooting, cam.body.state = 1.0, True, state
            asked = []
            cam._events = lambda *a: asked.append(a)
            cam.take_stop()  # collects the files, does not press
            self.assertEqual((cam.body.presses, cam.body.exposing, bool(asked)), (2, False, True))
            self.assertEqual((cam.shooting, cam._take_t0), (False, None))
        self.refused(cam, "on the camera")

    def test_own_exposure_still_focusing(self):
        cam = usb(Body("livetime"))
        cam.take_start()
        cam.body.state = 1
        self.assertRaisesRegex(CameraError, "try again", cam.take_stop)
        cam.body.state = None
        cam.take_stop()
        self.assertFalse(cam.body.exposing)

    def test_own_exposure_with_unreadable_state(self):
        cam = usb(Body("livetime"))
        cam.take_start()
        cam.body.state = "unreadable"
        cam.take_stop()
        self.assertFalse(cam.body.exposing)

    def test_stop_right_after_the_start_waits_for_the_camera(self):
        cam = usb(Body("livetime"))
        cam.take_start()
        answers = [7, 1, 1, 4]
        cam._c.get_prop_value = lambda code: answers.pop(0)
        with mock.patch.object(usb_camera, "STATE_WAIT", 5):
            cam.take_stop()
        self.assertEqual((answers, cam.body.exposing), ([], False))

    def test_stop_while_the_start_prepares(self):
        cam = usb(Body("livetime"))
        cam._pre_release = lambda: self.refused(cam)
        cam.take_start()
        self.assertTrue(cam.body.exposing)

    def test_movie_or_picture_running(self):
        for speed in ("1/250", "livebulb"):
            cam = usb(Body(speed, exposing=True))
            cam.shooting = True  # as set by movie_start and _shoot
            self.refused(cam)
            self.assertTrue(cam.shooting)
            for start in (cam.take_start, cam.movie_start):
                self.assertRaisesRegex(CameraError, "busy", start)

    def test_held_button_is_left_alone(self):
        for stage in (1, 2):
            cam = usb(Body("livebulb", exposing=True))
            cam.stage = stage
            self.refused(cam)
            self.assertEqual(cam.stage, stage)

    def test_second_stop_during_the_wait(self):
        for speed in RAW:
            cam = usb(Body(speed))
            cam.take_start()

            def wait(*a):
                self.refused(cam)
                self.assertTrue(cam.shooting)  # the first Stop still waits
            cam._events = wait
            cam.take_stop()
            self.assertFalse(cam.body.exposing)

    def test_failed_stop(self):
        """The press got lost on the way, or only its answer: the next Stop ends the exposure or does nothing."""
        for ptp in (True, False):
            for lost in ("before", "after"):
                cam = usb(Body("livetime"), ptp=ptp)
                cam.take_start()
                cam.body.lost = [lost]
                self.assertRaisesRegex(CameraError, "USB", cam.take_stop)
                self.assertEqual((cam.shooting, cam.body.held), (False, False))
                if ptp:
                    time.sleep(0.06)  # state 7 counts only a while after the start
                    cam.take_stop()
                else:
                    self.refused(cam, "on the camera")
                self.assertEqual(cam.body.exposing, lost == "before" and not ptp)

    def test_failed_bulb_stop_can_always_be_repeated(self):
        for ptp in (True, False):
            cam = usb(Body("livebulb"), ptp=ptp)
            cam.take_start()
            cam.body.lost = ["before", "before"]
            self.assertRaisesRegex(CameraError, "USB", cam.take_stop)
            cam.take_stop()
            self.assertFalse(cam.body.exposing)

    def test_letting_go_is_repeated(self):
        cam = usb(Body("livetime"))
        cam.take_start()
        cam.body.lost = [None, "before"]
        cam.take_stop()
        self.assertEqual((cam.body.exposing, cam.body.held), (False, False))


class ReadOnly(unittest.TestCase):
    def test_leftover_picture_is_not_fetched(self):
        for action in (lambda c: c.press(2), lambda c: c.take_start(), lambda c: c._pre_release()):
            cam = usb(write=False)
            del cam._pre_release  # the real one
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

    def test_failed_stop_is_tried_again(self):
        c, n = self.Client([["/DCIM/OLD.JPG"], ["/DCIM/NEW.JPG", "/DCIM/OLD.JPG"]]), []
        get = c.get_json
        c.get_json = lambda path, *a, **k: ({"takemode": {"value": "M"}, "shutspeedvalue": {"value": "livetime"}}
                                            if path == "/api/props" else {"take": 1.0} if path == "/api/state" else get(path))

        def post(path, body, timeout=None):
            n.append(body.get("action"))
            if n == ["start", "stop"]:
                raise indi.ApiError("USB")
        c.post_json = post
        with mock.patch.object(indi.time, "sleep"):
            self.assertEqual(indi.AppCamera(client=c).shoot(0, threading.Event()), b"/DCIM/NEW.JPG")
        self.assertEqual(n, ["start", "stop", "stop"])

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

    def test_iso_needs_a_connection_and_a_value(self):
        for connected, value in ((False, "On"), (True, "Off"), (True, "On")):
            cl = indi.Client.__new__(indi.Client)
            cl.connected, cl.send, iso = connected, lambda text: None, []
            cl.server = mock.Mock()
            cl.server.camera.iso.return_value = (["200"], "200")
            cl.server.camera.set_iso = iso.append
            cl.handle(ET.fromstring('<newSwitchVector device="%s" name="CCD_ISO"><oneSwitch name="200">%s</oneSwitch>'
                                    '</newSwitchVector>' % (indi.DEVICE, value)))
            self.assertEqual(iso, ["200"] if connected and value == "On" else [])

    def test_endless_message_closes_the_connection(self):
        srv = indi.IndiServer(None, port=0).start()
        self.addCleanup(srv.stop)
        with socket.create_connection(srv.address, timeout=5) as s:
            try:
                s.sendall(b"<newNumberVector>" + b"x" * (indi.MAX_MESSAGE + 100000))
                self.assertEqual(s.recv(10), b"")
            except (ConnectionResetError, BrokenPipeError):
                pass


class TakeRoute(Quick):
    """/api/take and disconnect() with the real USB stop."""

    def setUp(self):
        super().setUp()
        self.use(usb(Body("livetime")))
        for p in (mock.patch.multiple(server, conn_type="usb", live=mock.Mock(running=False),
                                      invalidate_device=lambda: None, _focus_free_quiet=lambda: None),
                  mock.patch.dict(server.state, take=None, movie=None, play=None, indexing=False, take_stopping=False, take_saving=False),
                  mock.patch.dict(server.job, running=False)):
            p.start()
            self.addCleanup(p.stop)

    def use(self, cam):
        self.cam, self.body, self.closed = cam, cam.body, []
        cam.refresh_card = lambda: None
        cam.take_new_files = cam.take_direct_files = lambda: []
        cam.close = lambda: self.closed.append(self.body.exposing)
        p = mock.patch.object(server, "cam", cam)
        p.start()
        self.addCleanup(p.stop)

    def take(self, action):
        return server.Handler.__new__(server.Handler)._action("/api/take", {"action": action})

    def test_disconnect_waits_for_a_running_stop(self):
        self.take("start")
        done, ts = [], []

        def wait(*a):  # the camera still works on the picture
            if not ts:
                ts.append(threading.Thread(target=server.disconnect))
                ts[0].start()
                time.sleep(0.2)
                self.assertEqual(self.closed, [])
        self.cam._events = wait
        self.cam.take_direct_files = lambda: done.append(1) or ["/x.JPG"]
        self.assertEqual(self.take("stop"), {"saved": ["/x.JPG"]})
        ts[0].join(5)
        self.assertEqual((self.closed, done, self.body.presses), ([False], [1], 4))

    def test_failed_stop_keeps_the_exposure_known(self):
        self.take("start")
        self.body.lost = ["before"]
        self.assertRaisesRegex(CameraError, "USB", self.take, "stop")
        self.assertTrue(server.state["take"])
        self.assertRaisesRegex(CameraError, "busy", self.take, "start")
        server.disconnect()
        self.assertEqual(self.closed, [False])  # ended before the session closed

    def test_disconnect_after_a_lost_answer_starts_nothing(self):
        for ptp in (True, False):
            self.use(usb(Body("livetime"), ptp=ptp))
            with mock.patch.object(server, "conn_type", "usb"), mock.patch.object(server, "live", mock.Mock(running=False)):
                self.take("start")
                self.body.lost = ["after"]
                self.assertRaisesRegex(CameraError, "USB", self.take, "stop")
                server.disconnect()
            self.assertEqual(self.closed, [False])

    def test_exposure_that_ended_is_forgotten(self):
        self.take("start")
        self.body.exposing = False
        self.take("stop")
        self.assertEqual((self.body.presses, server.state["take"]), (2, None))

    def test_new_exposure_while_the_files_are_saved_can_be_stopped(self):
        self.take("start")

        def saving():
            self.cam.refresh_card = lambda: None
            self.take("start")
            self.assertTrue(self.body.exposing)
            self.take("stop")
            self.assertFalse(self.body.exposing)
        self.cam.refresh_card = saving
        self.take("stop")

    def test_refused_between_the_frames_of_a_series_and_in_a_movie(self):
        self.body.speed = "livebulb"
        for box, key in ((server.job, "running"), (server.state, "movie")):
            with mock.patch.dict(box, {key: True}):
                self.assertRaisesRegex(CameraError, "No long exposure", self.take, "stop")
        self.assertEqual(self.body.presses, 0)

    def test_two_starts_at_once_press_once(self):
        real, refused = self.cam.take_start, []

        def slow(*a):
            time.sleep(0.05)
            real()

        def start():
            try:
                self.take("start")
            except CameraError:
                refused.append(1)
        self.cam.take_start = slow
        ts = [threading.Thread(target=start) for _ in range(3)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual((self.body.presses, self.body.exposing, len(refused)), (2, True, 2))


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

    def test_damaged_sidecar_and_empty_exif_entry(self):
        orf = os.path.join(self.dir, "C.ORF")
        with open(orf[:-4] + ".xmp", "w") as f:
            f.write('exif:GPSLatitude="x" exif:GPSLongitude="y"')
        self.assertIsNone(geotag.read_position(orf))
        tiff = exif._Tiff(b"", 0, b"II")
        for typ in (2, 3, 4, 5, 10, 13):
            self.assertIsNone(tiff.value((typ, 0, b"")))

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
