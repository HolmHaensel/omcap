"""Wi-Fi camera & live view tests: Mark II quirks, starttake, live view restart, and RTP extensions (no camera)."""
import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from omcap import camera, liveview, ptp, server, usb_camera
from omcap.camera import Camera, CameraError, parse_capacity


class PropsOnlyInRecMode(unittest.TestCase):
    """E-M1 Mark II over Wi-Fi: the property table only answers in REC mode."""

    def _cam(self, allow_write):
        return Camera(host="127.0.0.1", timeout=0.1, allow_write=allow_write)

    def test_read_only_says_how_to_get_the_settings(self):
        cam = self._cam(False)
        with mock.patch.object(cam, "get", side_effect=CameraError("get_camprop.cgi: 520", 520)):
            with self.assertRaises(CameraError) as ctx:
                cam.props()
        self.assertIn("shooting mode", str(ctx.exception))
        self.assertEqual(ctx.exception.code, 520)

    def test_never_switches_the_mode_by_itself(self):
        """Mark I also answers 520 in mode 'shutter' or while writing: a read must not change the mode."""
        for allow in (False, True):
            for stage in (0, 1):
                cam = self._cam(allow)
                cam.stage = stage
                with mock.patch.object(cam, "get", side_effect=CameraError("get_camprop.cgi: 520", 520)), \
                        mock.patch.object(cam, "set_mode") as set_mode:
                    with self.assertRaises(CameraError):
                        cam.props()
                set_mode.assert_not_called()

    def test_other_errors_are_not_retried(self):
        cam = self._cam(True)
        with mock.patch.object(cam, "get", side_effect=CameraError("get_camprop.cgi: 404", 404)), \
                mock.patch.object(cam, "set_mode") as set_mode:
            with self.assertRaises(CameraError):
                cam.props()
        set_mode.assert_not_called()


class CardCapacity(unittest.TestCase):
    def test_error_sentinel_is_not_a_capacity(self):
        self.assertIsNone(parse_capacity("<unusedcapacity>4294967295</unusedcapacity>"))
        self.assertIsNone(parse_capacity("18446744073709551615"))

    def test_real_values_still_work(self):
        self.assertEqual(parse_capacity("<unusedcapacity>7000</unusedcapacity>"), 7000)
        self.assertEqual(parse_capacity("0"), 0)  # a full card is an answer, not an error


class DetectNameProbe(unittest.TestCase):
    """The libusb fallback claims the camera; off Windows it must never run (macOS: kills ptpcamerad every poll)."""

    def test_probe_is_windows_only(self):
        no_cam = SimpleNamespace(count=lambda: 0)
        fake_gp = SimpleNamespace(Camera=SimpleNamespace(autodetect=lambda: no_cam))
        with mock.patch.object(usb_camera, "_gp", return_value=fake_gp), \
                mock.patch.object(ptp, "usb_model_name", return_value="E-M1MarkII") as probe:
            with mock.patch.object(usb_camera.os, "name", "posix"):
                self.assertIsNone(usb_camera.detect_name())
            probe.assert_not_called()
            with mock.patch.object(usb_camera.os, "name", "nt"):
                self.assertEqual(usb_camera.detect_name(), "E-M1MarkII")
            probe.assert_called_once()


class PtpHelpers(unittest.TestCase):
    def test_trim_jpeg_keeps_bare_and_trims_short_tail_only(self):
        bare = b"\xff\xd8" + b"x" * 100 + b"\xff\xd9"
        self.assertEqual(ptp.trim_jpeg(bare), bare)  # Mark I: unchanged
        self.assertEqual(ptp.trim_jpeg(bare + b"\0" * 130), bare)  # Mark II: appended block dropped
        cut = b"\xff\xd8" + b"x" * 50 + b"\xff\xd9" + b"y" * 5000  # cut-off frame with an early EOI
        self.assertEqual(ptp.trim_jpeg(cut), cut)

    def test_known_pids_have_mark_i_first_and_no_mass_storage(self):
        self.assertEqual(ptp.KNOWN_PIDS[0], 0x0130)
        self.assertNotIn(0x012E, ptp.KNOWN_PIDS)


class _StartTakeCam(camera.Camera):
    def __init__(self, reply):
        self.reply, self.calls, self.pressed, self.af_point = reply, [], [], None

    def prop(self, name):
        return {"takemode": "P", "shutspeedvalue": "250", "drivemode": "normal"}.get(name, "")

    def write(self, cgi, **q):
        self.calls.append((cgi, q))
        if q.get("com") == "starttake":
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply
        return b""

    def press(self, stage):
        self.pressed.append(stage)


STARTTAKE_OK = b'<?xml version="1.0"?><response><take>ok</take><affocus>ok</affocus></response>'


class StartTake(unittest.TestCase):
    """Wi-Fi Take picture: starttake with the tapped point first, shutter-button route as fallback (REQ-F34)."""

    def setUp(self):
        self.sleep, camera.time.sleep = camera.time.sleep, lambda s: None

    def tearDown(self):
        camera.time.sleep = self.sleep

    def test_point_used_and_no_shutter_mode(self):
        cam = _StartTakeCam(STARTTAKE_OK)
        cam.af_point = "0164x0387"
        cam.shoot()
        self.assertEqual(cam.calls[0], ("exec_takemotion", {"com": "starttake", "point": "0164x0387"}))
        self.assertEqual(cam.calls[1][1], {"com": "stoptake"})
        self.assertEqual(cam.pressed, [])

    def test_without_tap_camera_target(self):
        cam = _StartTakeCam(STARTTAKE_OK)
        cam.shoot()
        self.assertNotIn("point", cam.calls[0][1])

    def test_refused_falls_back(self):
        cam = _StartTakeCam(CameraError("HTTP Error 520", code=520))
        cam.shoot()
        self.assertEqual(cam.pressed, [1, 2, 0])


class StartTakeGuards(unittest.TestCase):
    def setUp(self):
        self.sleep, camera.time.sleep = camera.time.sleep, lambda s: None

    def tearDown(self):
        camera.time.sleep = self.sleep

    def make(self, reply, props):
        cam = _StartTakeCam(reply)
        cam.prop = lambda p: props.get(p, "")
        return cam

    def test_long_exposure_selftimer_movie_use_old_route(self):
        for props in ({"takemode": "M", "shutspeedvalue": "livebulb"}, {"takemode": "M", "shutspeedvalue": '2"'},
                      {"takemode": "M", "shutspeedvalue": "2"}, {"takemode": "P", "drivemode": "selftimer"},
                      {"takemode": "movie"}):
            cam = self.make(STARTTAKE_OK, props)
            cam.shoot()
            self.assertEqual(cam.pressed, [1, 2, 0], props)
            self.assertTrue(cam.mode_switched)

    def test_normal_shot_keeps_live_view(self):
        cam = self.make(STARTTAKE_OK, {"takemode": "P", "shutspeedvalue": "250", "drivemode": "normal"})
        cam.shoot()
        self.assertEqual(cam.pressed, [])
        self.assertFalse(cam.mode_switched)

    def test_timeout_raises_no_second_shot(self):
        cam = self.make(CameraError("timed out"), {"takemode": "P", "shutspeedvalue": "250"})
        with self.assertRaises(CameraError):
            cam.shoot()
        self.assertEqual(cam.pressed, [])
        self.assertEqual(cam.calls[-1][1], {"com": "stoptake"})

    def test_not_ok_falls_back(self):
        cam = self.make(b"<response><take>ng</take></response>", {"takemode": "P", "shutspeedvalue": "250"})
        cam.shoot()
        self.assertEqual(cam.pressed, [1, 2, 0])

    def test_size_change_clears_point(self):
        cam = camera.Camera.__new__(camera.Camera)
        cam.af_point, cam.lvqty, cam._touch = "0164x0387", "0800x0600", None
        cam.write = lambda *a, **k: b""
        cam.set_mode("rec", "1024x0768")
        self.assertIsNone(cam.af_point)


class _WatchLive:
    running = True
    age = 30.0
    seq = 100


class _WatchCam:
    stage = 0
    lvqty = "0800x0600"

    def __init__(self, answers=True, allow_write=True, restart_ok=True):
        self.answers, self.allow_write, self.restart_ok = answers, allow_write, restart_ok
        self.calls = []

    def get(self, cgi, timeout=None, **q):
        self.calls.append(cgi)
        if self.answers is not True:
            raise CameraError("get_connectmode: timed out", self.answers)
        return "<connectmode>private</connectmode>"

    def set_mode(self, mode, lvqty=None):
        self.calls.append(("set_mode", mode, lvqty))
        if not self.restart_ok:
            raise CameraError("switch_cammode: 520", 520)


class WifiLiveViewRestart(unittest.TestCase):
    """Wi-Fi: the live view restarts once the camera answers after a Wi-Fi drop (REQ-Q14)."""

    def setUp(self):
        self.old = server.cam, server.live, server.conn_type
        server.live, server.conn_type = _WatchLive(), "wifi"
        server.wifi_watch.update(lost=False, backoff=server.WIFI_BACKOFF_INIT, retry_at=0.0, seq=-1, fast_until=0.0)
        server.state.update(pressing=False, take=None, movie=None, play=None)
        server.job["running"] = False
        self.starts = []

        def fake_start():  # as LiveView.start: the age starts over, frames may or may not follow
            self.starts.append(1)
            server.live.age = 0.0
        self.p = mock.patch.object(server, "start_live", fake_start)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        server.cam, server.live, server.conn_type = self.old
        server.wifi_watch.update(lost=False, backoff=server.WIFI_BACKOFF_INIT, retry_at=0.0, seq=-1, fast_until=0.0)

    def check(self, c):
        server.cam = c
        server.wifi_check(c, server.wifi_watch["gen"])

    def test_restarts_when_camera_answers(self):
        c = _WatchCam()
        self.check(c)
        self.assertIn(("set_mode", "rec", "0800x0600"), c.calls)
        self.assertEqual(self.starts, [1])
        self.assertFalse(server.busy.locked())

    def test_frames_flowing_nothing_happens(self):
        server.live.age = 0.1
        c = _WatchCam()
        self.check(c)
        self.assertEqual(c.calls, [])

    def test_camera_gone_marks_lost_no_restart(self):
        c = _WatchCam(answers=None)
        self.check(c)
        self.assertTrue(server.wifi_watch["lost"])
        self.assertEqual(self.starts, [])

    def test_busy_520_counts_as_there_and_stays_passive(self):
        c = _WatchCam(answers=520)
        self.check(c)
        self.assertFalse(server.wifi_watch["lost"])
        self.assertEqual(self.starts, [])
        self.assertEqual(c.calls, ["get_connectmode"])

    def test_paused_on_purpose_is_left_alone(self):
        for key, value in (("play", "play"), ("movie", "on"), ("take", "bulb"), ("pressing", True)):
            server.state[key] = value
            c = _WatchCam()
            self.check(c)
            self.assertEqual(c.calls, [], key)
            server.state[key] = None if key != "pressing" else False

    def test_read_only_does_not_restart(self):
        c = _WatchCam(allow_write=False)
        self.check(c)
        self.assertEqual(self.starts, [])

    def test_failed_restart_backs_off(self):
        c = _WatchCam(restart_ok=False)
        with mock.patch.object(server.time, "sleep"):
            self.check(c)
        self.assertEqual(server.wifi_watch["backoff"], server.WIFI_BACKOFF_INIT * 2)
        self.assertLess(server.wifi_watch["retry_at"] - server.time.monotonic(), server.WIFI_BACKOFF_INIT + 0.5)
        before = len(c.calls)
        self.check(c)  # still inside the wait
        self.assertEqual(len(c.calls), before)

    def test_transient_520_in_set_mode_retries_at_once(self):
        c = _WatchCam()
        attempts = [0]

        def flaky_set_mode(mode, lvqty=None):
            attempts[0] += 1
            c.calls.append(("set_mode", mode, lvqty))
            if attempts[0] == 1:
                raise CameraError("switch_cammode: 520", 520)

        c.set_mode = flaky_set_mode
        with mock.patch.object(server.time, "sleep") as slp:
            self.check(c)
        slp.assert_called_once_with(0.5)
        self.assertEqual(attempts[0], 2)
        self.assertEqual(self.starts, [1])

    def test_transient_520_aborts_if_paused_during_sleep(self):
        c = _WatchCam(restart_ok=False)

        def open_play(_sec):
            server.state["play"] = "play"

        with mock.patch.object(server.time, "sleep", side_effect=open_play):
            self.check(c)
        self.assertEqual(c.calls.count(("set_mode", "rec", "0800x0600")), 1)
        self.assertEqual(self.starts, [])
        server.state["play"] = None

    def test_backoff_caps_at_max(self):
        server.wifi_watch["backoff"] = server.WIFI_BACKOFF_MAX
        c = _WatchCam(restart_ok=False)
        with mock.patch.object(server.time, "sleep"):
            self.check(c)
        self.assertEqual(server.wifi_watch["backoff"], server.WIFI_BACKOFF_MAX)

    def test_camera_returning_from_lost_resets_backoff(self):
        server.wifi_watch["lost"] = True
        server.wifi_watch["backoff"] = 16.0
        c = _WatchCam()
        self.check(c)
        self.assertEqual(self.starts, [1])
        self.assertEqual(server.wifi_watch["backoff"], server.WIFI_BACKOFF_INIT * 2)

    def test_restart_without_frames_backs_off_too(self):
        c = _WatchCam()
        self.check(c)
        self.check(c)  # age 0 right after the restart, but no new frame: the wait must not start over
        self.assertEqual(server.wifi_watch["backoff"], server.WIFI_BACKOFF_INIT * 2)
        server.live.age = 30.0
        self.check(c)  # still no frames, inside the wait: no second restart
        self.assertEqual(self.starts, [1])
        server.live.age, server.live.seq = 0.1, 101
        self.check(c)  # real new frames: the wait starts over
        self.assertEqual(server.wifi_watch["backoff"], server.WIFI_BACKOFF_INIT)
        self.assertEqual(server.wifi_watch["retry_at"], 0.0)

    def test_playback_during_the_probe_wins(self):
        c = _WatchCam()

        def slow_get(cgi, timeout=None, **q):
            server.state["play"] = "play"  # the user opened Playback while the probe waited
            return ""
        c.get = slow_get
        self.check(c)
        self.assertEqual(self.starts, [])
        self.assertFalse(server.busy.locked())
        server.state["play"] = None

    def test_other_connection_is_left_alone(self):
        c = _WatchCam()
        server.cam = object()
        server.wifi_check(c, server.wifi_watch["gen"])
        self.assertEqual(c.calls, [])

    def test_after_long_exposure_stop_restart_comes_after_one_second_of_silence(self):
        c = _WatchCam()
        server.live.age = 2.0  # below the normal 3 s, above the 1 s of the noise reduction window
        self.check(c)
        self.assertEqual(self.starts, [])
        server.wifi_watch["fast_until"] = server.time.monotonic() + 30
        self.check(c)
        self.assertEqual(self.starts, [1])

    def test_failed_restart_in_noise_reduction_window_retries_without_back_off(self):
        c = _WatchCam(restart_ok=False)
        server.live.age = 2.0
        server.wifi_watch["fast_until"] = server.time.monotonic() + 30
        with mock.patch.object(server.time, "sleep") as slp:
            self.check(c)
        slp.assert_not_called()
        self.assertEqual(c.calls.count(("set_mode", "rec", "0800x0600")), 1)
        self.assertEqual(server.wifi_watch["backoff"], server.WIFI_BACKOFF_INIT)  # not doubled
        self.assertLess(server.wifi_watch["retry_at"] - server.time.monotonic(), 1.5)

    def test_accepted_restart_in_noise_reduction_window_waits_for_the_first_frame(self):
        c = _WatchCam()
        server.live.age = 2.0
        server.wifi_watch["fast_until"] = server.time.monotonic() + 30
        self.check(c)
        self.assertEqual(self.starts, [1])
        self.assertGreater(server.wifi_watch["retry_at"] - server.time.monotonic(), server.WIFI_STALL - 0.5)


def _ext_entry(fid, *words):
    return struct.pack(">HH", fid, len(words)) + b"".join(struct.pack(">I", w) for w in words)


class LiveViewExtension(unittest.TestCase):
    """RTP header extension of the Wi-Fi live view (Olympus OPC protocol 1.0a), synthetic packets."""

    def test_parse_and_decode(self):
        ext = (_ext_entry(3, 0b100101) + _ext_entry(5, 1234) + _ext_entry(107, (3 << 16) | 0, 0xFFF6, 25)
               + _ext_entry(108, (100 << 16) | 50, (40 << 16) | 30) + _ext_entry(2, 1, 10, 20, 30, 40)
               + _ext_entry(999, 7))
        e = liveview.parse_extension(ext)
        self.assertEqual(sorted(e), [2, 3, 5, 107, 108, 999])
        card = liveview.decode_entry(3, e[3])
        self.assertTrue(card["mount_state"] == 1 and card["not_full"] and card["writing"])
        self.assertEqual(liveview.decode_entry(5, e[5]), 1234)
        lvl = liveview.decode_entry(107, e[107])
        self.assertEqual((lvl["roll"], lvl["pitch"], lvl["reliable_roll"], lvl["reliable_pitch"]),
                         (-10, 25, True, True))
        self.assertEqual(liveview.decode_entry(108, e[108]), {"x": 100, "y": 50, "w": 40, "h": 30})
        self.assertEqual(liveview.decode_entry(2, e[2])["result"], 1)
        self.assertIsNone(liveview.decode_entry(999, e[999]))  # unknown IDs stay raw

    def test_em1_layouts(self):
        # words recorded from a real E-M1 Mark I (FW 4.6) with a 14-140 mm lens
        d = liveview.decode_entry
        self.assertEqual(d(9, [220, 44, 45]), {"max": 22.0, "open": 4.4, "now": 4.5})
        self.assertEqual(d(10, [50, 4294967246, 0]), {"max": 5.0, "min": -5.0, "now": 0.0})
        self.assertEqual(d(12, [1600, 65536, 0]), {"now": 1600})
        self.assertEqual(d(18, [524302, 4259980, 0]), {"min_mm": 14, "max_mm": 140, "now_mm": 65})
        self.assertAlmostEqual(d(8, [3932161, 73536, 65596])["now"], 1 / 60)

    def test_live_values(self):
        lv = liveview.LiveView()
        self.assertIsNone(lv.live_values())  # not running
        lv._run, lv.last_frame = True, liveview.time.monotonic()
        lv.ext = {5: [1226], 7: [75], 12: [1600, 65536, 0], 8: [3932161, 73536, 65596], 9: [220, 44, 45],
                  18: [524302, 4259980, 0], 2: [1, 352, 340, 90, 90]}
        self.assertEqual(lv.live_values(), {"shots": 1226, "iso": 1600, "shutter": [1, 60], "aperture": 4.5,
                                            "focal": [14, 140, 65], "af": 1})
        lv.last_frame -= 10  # stale frames: no values
        self.assertIsNone(lv.live_values())

    def test_performance_reports_complete_rate_and_damage(self):
        lv = liveview.LiveView()
        with mock.patch.object(liveview.time, "monotonic", return_value=10):
            lv.frame_marks.extend([(5, True), (6, True), (7, False), (8, True), (9, True), (10, True)])
            self.assertEqual(lv.performance(), {
                "fps": 1.0, "drop_ratio": 0.167, "sample_seconds": 5,
            })

    def test_truncated_is_safe(self):
        self.assertEqual(liveview.parse_extension(_ext_entry(5, 1)[:6]), {5: []})


if __name__ == "__main__":
    unittest.main()
