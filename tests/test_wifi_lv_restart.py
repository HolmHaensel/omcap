"""Wi-Fi: the live view stops when the Wi-Fi drops and comes back; the app restarts it once the camera answers
(REQ-Q14, seen 2026-11-15: camera reachable again, last frame 82 s old, nothing happened)."""
import unittest
from unittest import mock

from omcap import server
from omcap.camera import CameraError


class FakeLive:
    running = True
    age = 30.0
    seq = 100


class FakeCam:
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


class Watch(unittest.TestCase):
    def setUp(self):
        self.old = server.cam, server.live, server.conn_type
        server.live, server.conn_type = FakeLive(), "wifi"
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
        c = FakeCam()
        self.check(c)
        self.assertIn(("set_mode", "rec", "0800x0600"), c.calls)
        self.assertEqual(self.starts, [1])
        self.assertFalse(server.busy.locked())

    def test_frames_flowing_nothing_happens(self):
        server.live.age = 0.1
        c = FakeCam()
        self.check(c)
        self.assertEqual(c.calls, [])

    def test_camera_gone_marks_lost_no_restart(self):
        c = FakeCam(answers=None)
        self.check(c)
        self.assertTrue(server.wifi_watch["lost"])
        self.assertEqual(self.starts, [])

    def test_busy_520_counts_as_there_and_stays_passive(self):
        c = FakeCam(answers=520)
        self.check(c)
        self.assertFalse(server.wifi_watch["lost"])
        self.assertEqual(self.starts, [])
        self.assertEqual(c.calls, ["get_connectmode"])

    def test_paused_on_purpose_is_left_alone(self):
        for key, value in (("play", "play"), ("movie", "on"), ("take", "bulb"), ("pressing", True)):
            server.state[key] = value
            c = FakeCam()
            self.check(c)
            self.assertEqual(c.calls, [], key)
            server.state[key] = None if key != "pressing" else False

    def test_read_only_does_not_restart(self):
        c = FakeCam(allow_write=False)
        self.check(c)
        self.assertEqual(self.starts, [])

    def test_failed_restart_backs_off(self):
        c = FakeCam(restart_ok=False)
        with mock.patch.object(server.time, "sleep"):
            self.check(c)
        self.assertEqual(server.wifi_watch["backoff"], server.WIFI_BACKOFF_INIT * 2)
        self.assertLess(server.wifi_watch["retry_at"] - server.time.monotonic(), server.WIFI_BACKOFF_INIT + 0.5)
        before = len(c.calls)
        self.check(c)  # still inside the wait
        self.assertEqual(len(c.calls), before)

    def test_transient_520_in_set_mode_retries_at_once(self):
        c = FakeCam()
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
        c = FakeCam(restart_ok=False)

        def open_play(_sec):
            server.state["play"] = "play"

        with mock.patch.object(server.time, "sleep", side_effect=open_play):
            self.check(c)
        self.assertEqual(c.calls.count(("set_mode", "rec", "0800x0600")), 1)
        self.assertEqual(self.starts, [])
        server.state["play"] = None

    def test_backoff_caps_at_max(self):
        server.wifi_watch["backoff"] = server.WIFI_BACKOFF_MAX
        c = FakeCam(restart_ok=False)
        with mock.patch.object(server.time, "sleep"):
            self.check(c)
        self.assertEqual(server.wifi_watch["backoff"], server.WIFI_BACKOFF_MAX)

    def test_camera_returning_from_lost_resets_backoff(self):
        server.wifi_watch["lost"] = True
        server.wifi_watch["backoff"] = 16.0
        c = FakeCam()
        self.check(c)
        self.assertEqual(self.starts, [1])
        self.assertEqual(server.wifi_watch["backoff"], server.WIFI_BACKOFF_INIT * 2)

    def test_restart_without_frames_backs_off_too(self):
        c = FakeCam()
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
        c = FakeCam()

        def slow_get(cgi, timeout=None, **q):
            server.state["play"] = "play"  # the user opened Playback while the probe waited
            return ""
        c.get = slow_get
        self.check(c)
        self.assertEqual(self.starts, [])
        self.assertFalse(server.busy.locked())
        server.state["play"] = None

    def test_other_connection_is_left_alone(self):
        c = FakeCam()
        server.cam = object()
        server.wifi_check(c, server.wifi_watch["gen"])
        self.assertEqual(c.calls, [])


    def test_after_long_exposure_stop_restart_comes_after_one_second_of_silence(self):
        c = FakeCam()
        server.live.age = 2.0  # below the normal 3 s, above the 1 s of the noise reduction window
        self.check(c)
        self.assertEqual(self.starts, [])
        server.wifi_watch["fast_until"] = server.time.monotonic() + 30
        self.check(c)
        self.assertEqual(self.starts, [1])

    def test_failed_restart_in_noise_reduction_window_retries_without_back_off(self):
        c = FakeCam(restart_ok=False)
        server.live.age = 2.0
        server.wifi_watch["fast_until"] = server.time.monotonic() + 30
        with mock.patch.object(server.time, "sleep") as slp:
            self.check(c)
        slp.assert_not_called()
        self.assertEqual(c.calls.count(("set_mode", "rec", "0800x0600")), 1)
        self.assertEqual(server.wifi_watch["backoff"], server.WIFI_BACKOFF_INIT)  # not doubled
        self.assertLess(server.wifi_watch["retry_at"] - server.time.monotonic(), 1.5)


    def test_accepted_restart_in_noise_reduction_window_waits_for_the_first_frame(self):
        c = FakeCam()
        server.live.age = 2.0
        server.wifi_watch["fast_until"] = server.time.monotonic() + 30
        self.check(c)
        self.assertEqual(self.starts, [1])
        self.assertGreater(server.wifi_watch["retry_at"] - server.time.monotonic(), server.WIFI_STALL - 0.5)


if __name__ == "__main__":
    unittest.main()
