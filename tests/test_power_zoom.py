"""Offline tests for REQ-F22 (Wi-Fi power zoom) and REQ-F08 (USB current focal length via PTP 0x1015)."""
import json
import os
import re
import shutil
import subprocess
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from omcap import camera, server, usb_camera

HAVE_JS = shutil.which("osascript")


class _FakeReply:
    def __init__(self, body=b""):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class CameraZoomTest(unittest.TestCase):
    def _cam(self, allow_write=True, commands=None):
        c = camera.Camera(allow_write=allow_write)
        c._commands = {"exec_takemisc"} if commands is None else set(commands)
        return c

    def test_continuous_moves_and_off_use_default_timeout(self):
        c = self._cam()
        seen = []
        c._open = lambda cgi, query=None, data=None, timeout=None: (
            seen.append((cgi, query, timeout)), _FakeReply()
        )[1]
        for move in ("widemove", "telemove", "off"):
            c.zoom(move)
        self.assertEqual(
            seen,
            [
                ("exec_takemisc.cgi", {"com": "ctrlzoom", "move": "widemove"}, None),
                ("exec_takemisc.cgi", {"com": "ctrlzoom", "move": "telemove"}, None),
                ("exec_takemisc.cgi", {"com": "ctrlzoom", "move": "off"}, None),
            ],
        )

    def test_tap_focus_frame_is_released_before_the_next_zoom(self):
        """Camera test 2026-11-29: after assignafframe/takeready the E-M1 refuses ctrlzoom until releaseafframe."""
        c = self._cam(commands={"exec_takemisc", "exec_takemotion"})
        seen = []
        c._open = lambda cgi, query=None, data=None, timeout=None: (
            seen.append(query.get("move") or query.get("com")), _FakeReply(b"<response/>")
        )[1]
        c.touch_frame = lambda: {"base_w": 640, "base_h": 480}
        c.af_focus(0.5, 0.5)
        del seen[:]
        c.zoom("off")  # a stop is never delayed
        c.zoom("telemove")
        c.zoom("widemove")
        self.assertEqual(seen, ["off", "releaseafframe", "telemove", "widemove"])
        self.assertIsNone(c.af_point)  # a shot after the zoom takes no old point

    def test_term_moves_use_extended_timeout(self):
        c = self._cam()
        seen = []
        c._open = lambda cgi, query=None, data=None, timeout=None: (
            seen.append((cgi, query, timeout)), _FakeReply()
        )[1]
        c.zoom("wideterm")
        c.zoom("teleterm")
        for _, _, timeout in seen:
            self.assertGreaterEqual(timeout, camera.ZOOM_TERM_TIMEOUT)

    def test_unknown_move_rejected(self):
        c = self._cam()
        with self.assertRaises(camera.CameraError):
            c.zoom("fast")

    def test_write_blocked_without_allow_write(self):
        c = self._cam(allow_write=False)
        with self.assertRaises(camera.WriteBlocked):
            c.zoom("telemove")

    def test_missing_command_rejected(self):
        c = self._cam(commands=set())
        with self.assertRaises(camera.CameraError):
            c.zoom("telemove")


class _FakeWifiCam:
    def __init__(self, allow_write=True):
        self.allow_write = allow_write
        self.stage = 0
        self.lvqty = "0800x0600"
        self.features = list(server.WIFI_FEATURES)
        self.moves = []
        self.timeouts = []
        self.on_zoom = None
        self._lock = threading.Lock()

    def supports(self, name):
        return name in ("exec_takemisc", "exec_pwoff", "switch_cammode")

    def zoom(self, move, timeout=None):
        self.timeouts.append((move, timeout))
        if not self.allow_write:
            raise camera.WriteBlocked("Writing not enabled (--allow-write)")
        if self.on_zoom:
            self.on_zoom(move)
        with self._lock:
            self.moves.append(move)

    def stop_liveview(self):
        pass

    def set_mode(self, mode, lvqty=None):
        pass

    def power_off(self):
        pass


class _FakeLive:
    def __init__(self, running=True, focal=None):
        self.running = running
        self.age = 0.05 if running else None
        self._focal = focal

    def live_values(self):
        return {"focal": self._focal} if self._focal else None

    def stop(self):
        self.running = False


class ServerPowerZoomTest(unittest.TestCase):
    def setUp(self):
        self._orig = (
            server.cam, server.live, server.conn_type,
            server.POWER_ZOOM_MAX_S, server.POWER_ZOOM_RETRY_S,
            dict(server.state), dict(server.job), dict(server.star_af_state),
            set(server.allowed_hosts),
        )
        server._stop_power_zoom()
        server.POWER_ZOOM_RETRY_S = 0.05
        server.state.update(play=None, indexing=False, take=None, movie=None, pressing=False)
        server.job.update(running=False)
        server.star_af_state.update(running=False)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        server.allowed_hosts = {"127.0.0.1:%d" % self.port, "localhost:%d" % self.port}
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        server._stop_power_zoom()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        (server.cam, server.live, server.conn_type,
         server.POWER_ZOOM_MAX_S, server.POWER_ZOOM_RETRY_S,
         st, jb, sf, hosts) = self._orig
        server.state.clear()
        server.state.update(st)
        server.job.clear()
        server.job.update(jb)
        server.star_af_state.clear()
        server.star_af_state.update(sf)
        server.allowed_hosts = hosts

    def _post(self, path, body):
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path),
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:%d" % self.port},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def _set_wifi(self, allow_write=True, live_on=True):
        c = _FakeWifiCam(allow_write=allow_write)
        lv = _FakeLive(running=live_on, focal=[14, 42, 14])
        server.cam, server.live, server.conn_type = c, lv, "wifi"
        return c, lv

    def test_moves_and_state(self):
        c, _ = self._set_wifi()
        code, body = self._post("/api/powerzoom", {"move": "telemove"})
        self.assertEqual(code, 200)
        self.assertEqual(body["moving"], "telemove")
        self.assertEqual(server.public_state()["power_zoom"], "telemove")
        code, body = self._post("/api/powerzoom", {"move": "off"})
        self.assertEqual(code, 200)
        self.assertIsNone(body["moving"])
        self.assertIsNone(server.public_state()["power_zoom"])
        code, body = self._post("/api/powerzoom", {"move": "teleterm"})
        self.assertEqual(code, 200)
        self.assertIsNone(body["moving"])
        self.assertEqual(c.moves, ["telemove", "off", "teleterm"])

    def test_rejected_over_usb(self):
        c, _ = self._set_wifi()
        server.conn_type = "usb"
        code, body = self._post("/api/powerzoom", {"move": "telemove"})
        self.assertEqual(code, 502)
        self.assertIn("Wi-Fi", body["error"])
        self.assertEqual(c.moves, [])

    def test_rejected_without_write_permission(self):
        self._set_wifi(allow_write=False)
        code, _ = self._post("/api/powerzoom", {"move": "telemove"})
        self.assertEqual(code, 403)

    def test_rejected_without_live_view_except_off(self):
        c, _ = self._set_wifi(live_on=False)
        code, body = self._post("/api/powerzoom", {"move": "telemove"})
        self.assertEqual(code, 502)
        self.assertIn("live view", body["error"].lower())
        # off is still allowed so a stop can never be blocked
        code, _ = self._post("/api/powerzoom", {"move": "off"})
        self.assertEqual(code, 200)
        self.assertEqual(c.moves, ["off"])

    def test_rejected_when_busy(self):
        c, _ = self._set_wifi()
        c.stage = 1
        code, _ = self._post("/api/powerzoom", {"move": "widemove"})
        self.assertEqual(code, 502)
        self.assertEqual(c.moves, [])

    def test_server_watchdog_stops_lost_release(self):
        server.POWER_ZOOM_MAX_S = 0.08
        c, _ = self._set_wifi()
        code, _ = self._post("/api/powerzoom", {"move": "telemove"})
        self.assertEqual(code, 200)
        deadline = time.monotonic() + 1.0
        while "off" not in c.moves and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(c.moves, ["telemove", "off"])
        self.assertIsNone(server.zoom_state["moving"])

    def test_manual_off_cancels_watchdog(self):
        server.POWER_ZOOM_MAX_S = 0.12
        c, _ = self._set_wifi()
        self._post("/api/powerzoom", {"move": "widemove"})
        self._post("/api/powerzoom", {"move": "off"})
        time.sleep(0.2)
        self.assertEqual(c.moves, ["widemove", "off"])

    def test_off_arriving_during_start_still_stops_lens(self):
        c, _ = self._set_wifi()
        entered = threading.Event()
        release = threading.Event()

        def hook(move):
            if move == "telemove":
                entered.set()
                release.wait(timeout=2.0)

        c.on_zoom = hook
        t = threading.Thread(target=self._post, args=("/api/powerzoom", {"move": "telemove"}))
        t.start()
        self.assertTrue(entered.wait(timeout=1.0))
        code, _ = self._post("/api/powerzoom", {"move": "off"})
        self.assertEqual(code, 200)
        release.set()
        t.join(timeout=2.0)
        self.assertEqual(c.moves[-1], "off")
        self.assertIsNone(server.zoom_state["moving"])
        self.assertIsNone(server.zoom_state["timer"])

    def test_cleanup_sends_off_on_liveview_stop_and_disconnect(self):
        c, _ = self._set_wifi()
        self._post("/api/powerzoom", {"move": "telemove"})
        code, _ = self._post("/api/liveview", {"action": "stop"})
        self.assertEqual(code, 200)
        self.assertEqual(c.moves, ["telemove", "off"])

        c2, _ = self._set_wifi()
        self._post("/api/powerzoom", {"move": "widemove"})
        server.disconnect()
        self.assertEqual(c2.moves, ["widemove", "off"])

    def test_cleanup_sends_off_on_playback_and_poweroff(self):
        c, _ = self._set_wifi()
        self._post("/api/powerzoom", {"move": "telemove"})
        server.playback(True)
        self.assertEqual(c.moves, ["telemove", "off"])

        server.state["play"] = None
        c2, _ = self._set_wifi()
        self._post("/api/powerzoom", {"move": "widemove"})
        server.power_off()
        self.assertEqual(c2.moves, ["widemove", "off"])

    def test_failed_off_keeps_state_and_retries_via_watchdog(self):
        c, _ = self._set_wifi()
        self._post("/api/powerzoom", {"move": "telemove"})
        fail_once = {"n": 1}

        def hook(move):
            if move == "off" and fail_once["n"] > 0:
                fail_once["n"] -= 1
                raise camera.CameraError("timeout")

        c.on_zoom = hook
        code, body = self._post("/api/powerzoom", {"move": "off"})
        self.assertEqual(code, 502)
        self.assertIn("timeout", body["error"])
        # State stays active until retry succeeds
        self.assertEqual(server.zoom_state["moving"], "telemove")
        deadline = time.monotonic() + 1.0
        while server.zoom_state["moving"] is not None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNone(server.zoom_state["moving"])
        self.assertEqual(c.moves, ["telemove", "off"])

    def test_watchdog_retries_after_failed_off(self):
        server.POWER_ZOOM_MAX_S = 0.05
        c, _ = self._set_wifi()
        fails = {"n": 2}

        def hook(move):
            if move == "off" and fails["n"] > 0:
                fails["n"] -= 1
                raise camera.CameraError("transient")

        c.on_zoom = hook
        self._post("/api/powerzoom", {"move": "widemove"})
        deadline = time.monotonic() + 1.5
        while "off" not in c.moves and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(fails["n"], 0)
        self.assertEqual(c.moves, ["widemove", "off"])
        self.assertIsNone(server.zoom_state["moving"])

    def test_failed_direction_change_sends_off_and_retries_if_off_fails(self):
        c, _ = self._set_wifi()
        self._post("/api/powerzoom", {"move": "telemove"})
        off_fails = {"n": 1}

        def hook(move):
            if move == "widemove":
                raise camera.CameraError("start failed")
            if move == "off" and off_fails["n"] > 0:
                off_fails["n"] -= 1
                raise camera.CameraError("off failed")

        c.on_zoom = hook
        code, _ = self._post("/api/powerzoom", {"move": "widemove"})
        self.assertEqual(code, 502)
        # First off failed, so previous direction stays tracked and watchdog retries off
        self.assertEqual(server.zoom_state["moving"], "telemove")
        deadline = time.monotonic() + 1.0
        while server.zoom_state["moving"] is not None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNone(server.zoom_state["moving"])
        self.assertEqual(c.moves, ["telemove", "off"])

    def test_failed_fresh_start_sends_defensive_off(self):
        c, _ = self._set_wifi()

        def hook(move):
            if move == "telemove":
                raise camera.CameraError("timeout")

        c.on_zoom = hook
        code, _ = self._post("/api/powerzoom", {"move": "telemove"})
        self.assertEqual(code, 502)
        self.assertEqual(c.moves, ["off"])
        self.assertIsNone(server.zoom_state["moving"])

    def test_concurrent_end_moves_only_allow_one(self):
        """Idle check and claiming the move happen under one lock: a slow check lets no second move in."""
        c, _ = self._set_wifi()
        c.on_zoom = lambda move: time.sleep(0.2)
        real = server.ensure_idle

        def slow_check(**kw):
            real(**kw)
            time.sleep(0.15)  # without the lock both requests would pass the check here

        results = []
        with mock.patch.object(server, "ensure_idle", slow_check):
            threads = [threading.Thread(target=lambda m=m: results.append(self._post("/api/powerzoom", {"move": m})))
                       for m in ("teleterm", "wideterm")]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=3.0)
        self.assertEqual(sorted(code for code, _ in results), [200, 502])
        self.assertEqual(len(c.moves), 1)

    def test_watchdog_giving_up_is_reported_to_the_page(self):
        server.POWER_ZOOM_MAX_S = 0.05
        c, _ = self._set_wifi()
        before = server.zoom_state["gave_up"]

        def hook(move):
            if move == "off":
                raise camera.CameraError("gone")

        c.on_zoom = hook
        self._post("/api/powerzoom", {"move": "telemove"})
        deadline = time.monotonic() + 2.0
        while server.zoom_state["gave_up"] == before and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(server.zoom_state["gave_up"], before + 1)
        self.assertIsNone(server.zoom_state["moving"])
        c.on_zoom = None

    def test_cleanup_with_failing_off_keeps_busy_and_uses_short_timeout(self):
        server.POWER_ZOOM_RETRY_S = 5.0
        c, _ = self._set_wifi()
        self._post("/api/powerzoom", {"move": "telemove"})

        def hook(move):
            if move == "off":
                raise camera.CameraError("gone")

        c.on_zoom = hook
        server._stop_power_zoom()
        self.assertEqual(server.zoom_state["moving"], "telemove")
        self.assertEqual(c.timeouts[-2:], [("off", server.POWER_ZOOM_STOP_TIMEOUT)] * 2)
        with self.assertRaises(camera.CameraError):
            server.playback(True)
        with self.assertRaises(camera.CameraError):
            server.power_off()
        c.on_zoom = None

    def test_cleanup_leaves_end_move_busy(self):
        c, _ = self._set_wifi()
        entered, release = threading.Event(), threading.Event()

        def hook(move):
            if move == "teleterm":
                entered.set()
                release.wait(timeout=2.0)

        c.on_zoom = hook
        t = threading.Thread(target=self._post, args=("/api/powerzoom", {"move": "teleterm"}))
        t.start()
        self.assertTrue(entered.wait(timeout=1.0))
        with self.assertRaises(camera.CameraError):
            server.power_off()
        release.set()
        t.join(timeout=2.0)
        self.assertIsNone(server.zoom_state["moving"])

    def test_disconnect_while_start_in_flight_stops_and_leaves_no_state(self):
        c, _ = self._set_wifi()
        entered, release = threading.Event(), threading.Event()

        def hook(move):
            if move == "telemove":
                entered.set()
                release.wait(timeout=2.0)
            elif move == "off" and release.is_set():
                raise camera.CameraError("gone")  # the late stop fails: nothing may stick to the next camera

        c.on_zoom = hook
        t = threading.Thread(target=self._post, args=("/api/powerzoom", {"move": "telemove"}))
        t.start()
        self.assertTrue(entered.wait(timeout=1.0))
        server.disconnect()
        release.set()
        t.join(timeout=2.0)
        self.assertIn("off", c.moves)  # the disconnect stopped the lens
        self.assertIsNone(server.zoom_state["moving"])
        self.assertIsNone(server.zoom_state["timer"])


class _FakeWidget:
    def __init__(self, value, rng=None, choices=None):
        self._val = value
        self._rng = rng
        self._choices = choices

    def get_value(self):
        return self._val

    def get_range(self):
        if self._rng is None:
            raise ValueError("not a range")
        return self._rng

    def get_choices(self):
        if self._choices is None:
            raise ValueError("not a menu")
        return self._choices


class _FakeGphotoErr(Exception):
    pass


class _FakeGpMod:
    GPhoto2Error = _FakeGphotoErr


class _FakePtpBackend:
    def __init__(self, desc_val=14, rng=(14, 42, 1), choices=None, live_val=42):
        self.desc_val = desc_val
        self.rng = rng
        self.choices = choices
        self.live_val = live_val
        self.prop_calls = 0
        self.fail = False

    def get_single_config(self, name):
        if name != "d04a":
            raise _FakeGphotoErr("unknown " + name)
        return _FakeWidget(self.desc_val, rng=self.rng, choices=self.choices)

    def get_prop_value(self, code):
        self.prop_calls += 1
        if self.fail:
            raise _FakeGphotoErr("busy")
        if code != 0xD04A:
            raise _FakeGphotoErr("unknown %x" % code)
        return self.live_val


class _FakeLegacyBackend:
    """gphoto2 backend without get_prop_value (only 0x1014 descriptor)."""
    def __init__(self, desc_val=14, rng=(14, 42, 1)):
        self.desc_val = desc_val
        self.rng = rng

    def get_single_config(self, name):
        return _FakeWidget(self.desc_val, rng=self.rng)


def _make_usb_cam(backend):
    c = object.__new__(usb_camera.UsbCamera)
    c.gp = _FakeGpMod
    c._c = backend
    c._lock = threading.Lock()
    c._hold, c._hold_lock = 0, threading.Lock()
    c.shooting = False
    c.gone = False
    c.stage = 0
    c.lvqty = "1024x768"
    c._reset_focal_cache()
    return c


class UsbFocalLengthTest(unittest.TestCase):
    def test_lens_focal_uses_0x1015_over_stale_descriptor(self):
        be = _FakePtpBackend(desc_val=14, rng=(14, 42, 1), live_val=42)
        c = _make_usb_cam(be)
        self.assertEqual(c.lens_focal(), (14, 42, 42))
        self.assertEqual(be.prop_calls, 1)

    def test_lens_focal_falls_back_to_choices_and_legacy_descriptor(self):
        be = _FakePtpBackend(desc_val=14, rng=None, choices=["14", "25", "42"], live_val=25)
        c = _make_usb_cam(be)
        self.assertEqual(c.lens_focal(), (14, 42, 25))

        legacy = _make_usb_cam(_FakeLegacyBackend(desc_val=14, rng=(14, 42, 1)))
        self.assertEqual(legacy.lens_focal(), (14, 42, 14))
        self.assertIsNone(legacy.live_focal())  # gphoto2 has no 0x1015 live read

    def test_live_focal_works_right_after_process_start(self):
        be = _FakePtpBackend(desc_val=14, rng=(14, 42, 1), live_val=35)
        c = _make_usb_cam(be)
        with mock.patch("omcap.usb_camera.time.monotonic", return_value=0.05):
            self.assertEqual(c.live_focal(), [14, 42, 35])

    def test_live_focal_follows_changes_and_throttles(self):
        be = _FakePtpBackend(desc_val=14, rng=(14, 42, 1), live_val=14)
        c = _make_usb_cam(be)
        self.assertEqual(c.live_focal(), [14, 42, 14])
        self.assertEqual(be.prop_calls, 1)

        # Within FOCAL_POLL_S: cached, no extra USB call
        be.live_val = 42
        self.assertEqual(c.live_focal(), [14, 42, 14])
        self.assertEqual(be.prop_calls, 1)

        # After FOCAL_POLL_S: reads 0x1015 and updates
        c._focal_at -= c.FOCAL_POLL_S + 0.1
        self.assertEqual(c.live_focal(), [14, 42, 42])
        self.assertEqual(be.prop_calls, 2)

    def test_live_focal_skips_when_busy_and_stops_after_3_errors(self):
        be = _FakePtpBackend(desc_val=14, rng=(14, 42, 1), live_val=20)
        c = _make_usb_cam(be)
        self.assertEqual(c.live_focal(), [14, 42, 20])

        c._focal_at -= c.FOCAL_POLL_S + 0.1
        c.shooting = True
        self.assertEqual(c.live_focal(), [14, 42, 20])
        self.assertEqual(be.prop_calls, 1)
        c.shooting = False

        c._focal_at -= c.FOCAL_POLL_S + 0.1
        c.stage = 1
        self.assertEqual(c.live_focal(), [14, 42, 20])
        self.assertEqual(be.prop_calls, 1)
        c.stage = 0

        # 3 consecutive failures stop polling even once the range is known
        be.fail = True
        for _ in range(4):
            c._focal_at -= c.FOCAL_POLL_S + 0.1
            self.assertEqual(c.live_focal(), [14, 42, 20])
        self.assertEqual(be.prop_calls, 4)
        self.assertTrue(c._focal_unsupported)

        # Missing/unsupported d04a from the start also stops polling after 3 failures
        class _FailDescBackend(_FakePtpBackend):
            def get_single_config(self, name):
                self.prop_calls += 1
                raise _FakeGphotoErr("unsupported")

        be2 = _FailDescBackend()
        c2 = _make_usb_cam(be2)
        for _ in range(4):
            c2._focal_at -= c2.FOCAL_POLL_S + 0.1
            self.assertIsNone(c2.live_focal())
        self.assertEqual(be2.prop_calls, 3)
        self.assertTrue(c2._focal_unsupported)

    def test_usb_lens_and_public_state_use_live_focal(self):
        orig = (server.cam, server.live, server.conn_type)
        try:
            be = _FakePtpBackend(desc_val=14, rng=(14, 42, 1), live_val=42)
            c = _make_usb_cam(be)
            c.last_jpg = "/store/DCIM/100OLYMP/P1010001.JPG"

            class _BareLive:
                running = False
                age = None

            server.cam, server.live, server.conn_type = c, _BareLive(), "usb"
            with mock.patch.object(server, "lens", return_value={
                "model": "OLYMPUS M.14-42mm F3.5-5.6 EZ", "focal_min": 14, "focal_max": 42, "focal": 14,
            }):
                info = server.usb_lens()
            self.assertEqual(info["model"], "OLYMPUS M.14-42mm F3.5-5.6 EZ")
            self.assertEqual(info["focal"], 42)
            st = server.public_state()
            self.assertEqual(st["lvinfo"], {"focal": [14, 42, 42]})
        finally:
            server.cam, server.live, server.conn_type = orig


class PowerZoomWebUiTest(unittest.TestCase):
    def test_controls_safety_hooks_and_i18n(self):
        path = os.path.join(os.path.dirname(server.__file__), "web", "index.html")
        with open(path, encoding="utf-8") as f:
            html = f.read()
        for token in (
            'data-feat="power_zoom"',
            'id="powerZoom"',
            'id="pzWideTerm"',
            'id="pzWide"',
            'id="pzTele"',
            'id="pzTeleTerm"',
            'id="pzFocal"',
            "/api/powerzoom",
            "onpointercancel",
            "onlostpointercapture",
            "visibilitychange",
            "pagehide",
            "keepalive:true",
        ):
            self.assertIn(token, html)
        for key in ("lv.pzGroup", "lv.pzTitle", "lv.pzWide", "lv.pzTele", "lv.pzWideTerm", "lv.pzTeleTerm", "msg.pzRefused"):
            self.assertRegex(html, r'"%s"\s*:' % re.escape(key))

    @unittest.skipUnless(HAVE_JS, "JavaScriptCore (osascript) not available")
    def test_refusal_hides_only_after_repeat_and_resets(self):
        path = os.path.join(os.path.dirname(server.__file__), "web", "index.html")
        with open(path, encoding="utf-8") as f:
            html = f.read()
        start = html.index("let pzActive=null")
        end = html.index("for(const [id,move] of [['#pzWide'")
        snippet = html[start:end].replace("$(", "Q(")
        code = """
        var els={}, msgs=[], features=new Set(['power_zoom']), canWrite=true, zBlock=false;
        var st={live:true, lvinfo:{focal:[14,42,14]}};
        var mk=function(){return {hidden:true,disabled:false,textContent:'',classList:{add:function(){},remove:function(){}}}};
        var Q=function(s){return els[s]||(els[s]=mk())};
        var tr=function(k){return k};
        var msg=function(t,err){msgs.push([t,!!err])};
        var api=function(){return Promise.resolve({})};
        var document={hidden:false};
        var fetch=function(){return Promise.resolve({ok:true})};
        %s
        updatePowerZoomUi();
        var s0 = !Q('#powerZoom').hidden;
        // First 520: warns but keeps control visible
        pzHandleErr(new Error('exec_takemisc: HTTP Error 520'), 'telemove');
        var s1 = !Q('#powerZoom').hidden;
        // Second 520 of same move: hides control
        pzHandleErr(new Error('exec_takemisc: HTTP Error 520'), 'telemove');
        var s2 = !Q('#powerZoom').hidden;
        // Live view restart resets refusal
        st.live = false; updatePowerZoomUi();
        st.live = true; updatePowerZoomUi();
        var s3 = !Q('#powerZoom').hidden;
        // Repeated 520 again hides, then focal range change resets
        pzHandleErr(new Error('exec_takemisc: HTTP Error 520'), 'widemove');
        pzHandleErr(new Error('exec_takemisc: HTTP Error 520'), 'widemove');
        var s4 = !Q('#powerZoom').hidden;
        st.lvinfo.focal = [12, 40, 12]; updatePowerZoomUi();
        var s5 = !Q('#powerZoom').hidden;
        JSON.stringify({s0:s0, s1:s1, s2:s2, s3:s3, s4:s4, s5:s5, msgs:msgs});
        """ % snippet
        out = subprocess.run(["osascript", "-l", "JavaScript", "-e", code], capture_output=True, text=True, timeout=15)
        self.assertEqual(out.returncode, 0, out.stderr)
        res = json.loads(out.stdout.strip())
        self.assertEqual((res["s0"], res["s1"], res["s2"], res["s3"], res["s4"], res["s5"]),
                         (True, True, False, True, False, True))
        self.assertEqual(res["msgs"][0], ["msg.pzRefused", True])


if __name__ == "__main__":
    unittest.main()
