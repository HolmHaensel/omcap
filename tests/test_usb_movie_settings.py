"""Offline tests for USB movie settings (REQ-F11): d08b, d08c, d08e, d0bc-d0bf, d0c5."""
import os
import threading
import unittest

from unittest import mock

from omcap import mcp_server, usb_camera
from omcap.camera import CameraError, WriteBlocked

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "omcap", "web", "index.html")


class _FakeWidget:
    def __init__(self, value, choices, readonly=False):
        self._value = str(value)
        self._choices = [str(c) for c in choices]
        self._readonly = readonly

    def get_value(self):
        return self._value

    def set_value(self, v):
        self._value = str(v)

    def get_choices(self):
        return list(self._choices)

    def get_readonly(self):
        return self._readonly


class _FakeError(Exception):
    pass


class _FakeGP:
    GPhoto2Error = _FakeError


class _FakeCam:
    def __init__(self, widgets):
        self.widgets = {k: _FakeWidget(*v) for k, v in widgets.items()}
        self.writes = []

    def get_single_config(self, name):
        if name not in self.widgets:
            raise _FakeError("missing: " + name)
        return self.widgets[name]

    def set_single_config(self, name, widget):
        self.writes.append((name, widget.get_value()))
        self.widgets[name]._value = widget.get_value()


def _make_usb_cam(extra_widgets=None, allow_write=True):
    base = {
        "d006": ("8", ["1", "2", "3", "4", "8"], True),
        "shutterspeed": ("1/60", ["1/60", "1/125"], False),
        "aperture": ("2.8", ["2.8", "4.0"], False),
        "exposurecompensation": ("0.0", ["-0.3", "0.0", "+0.3"], False),
        "iso": ("Auto", ["Auto", "200", "400"], False),
        "whitebalance": ("0", ["0", "18"], False),
        "d009": ("1", ["1"], False),
        "d010": ("2", ["2"], False),
        "d003": ("2", ["2", "1"], False),
        "d004": ("32769", ["32769"], False),
        "d005": ("2", ["2"], False),
        "d00d": ("258", ["258"], False),
        "d01b": ("1", ["1"], False),
        "d01d": ("1", ["0", "1"], False),
        "d01a": ("0", ["0"], False),
    }
    if extra_widgets:
        base.update(extra_widgets)
    cam = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
    cam.allow_write = allow_write
    cam.gp = _FakeGP
    cam._c = _FakeCam(base)
    cam._lock = threading.Lock()
    cam.live = None
    cam.gone = False
    cam.shooting = False
    cam.last_press = 0.0
    cam._cc_ok = False
    cam._pc_ok = False
    cam._lens_limits = None
    return cam


MOVIE_WIDGETS = {
    "d08c": ("2", ["1", "2", "3", "4"], False),
    "d08b": ("17", ["17", "18", "19", "20"], False),
    "d0bc": ("3", ["1", "2", "3"], False),
    "d0bd": ("2", ["1", "2", "3"], False),
    "d0be": ("1", ["1", "2", "3"], False),
    "d0bf": ("3", ["1", "2", "3"], False),
    "d08e": ("3", ["1", "3", "4"], False),
    "d0c5": ("32770", ["2", "32770", "1", "32769"], False),
}


class UsbMoviePropsTests(unittest.TestCase):
    def test_props_reads_all_movie_settings_and_translates_exposemovie(self):
        cam = _make_usb_cam(MOVIE_WIDGETS)
        p = cam.props()

        self.assertEqual(p["takemode"]["value"], "movie")
        self.assertEqual(p["exposemovie"]["value"], "A")
        self.assertEqual(p["exposemovie"]["enum"], ["P", "A", "S", "M"])
        self.assertEqual(p["exposemovie"]["names"]["M"], "M Manual")

        self.assertEqual(p["moviequality"]["value"], "17")
        self.assertEqual(p["moviequality"]["names"]["17"], "FHD F")
        self.assertEqual(p["moviequality"]["names"]["20"], "HD N")

        # d08b == 17 -> slot d0bc (value 3 = 30p)
        self.assertEqual(p["movieframerate"]["value"], "3")
        self.assertEqual(p["movieframerate"]["names"], {"1": "24p", "2": "25p", "3": "30p"})

        self.assertEqual(p["moviestabilizer"]["value"], "3")
        self.assertEqual(p["moviestabilizer"]["names"], {"1": "M-IS Off", "3": "M-IS1", "4": "M-IS2"})

        self.assertEqual(p["moviefocusmode"]["value"], "32770")
        self.assertEqual(p["moviefocusmode"]["names"]["32770"], "C-AF")
        self.assertEqual(p["moviefocusmode"]["names"]["1"], "MF")

    def test_movieframerate_follows_active_quality_slot_and_omits_mjpeg(self):
        w = dict(MOVIE_WIDGETS)
        w["d08b"] = ("19", ["17", "18", "19", "20"], False)  # HD F -> slot d0be (value 1 = 24p)
        cam = _make_usb_cam(w)
        self.assertEqual(cam.props()["movieframerate"]["value"], "1")

        # M-JPEG HD (21) has no FrameRateSet slot
        w["d08b"] = ("21", ["17", "18", "19", "20", "21"], False)
        cam2 = _make_usb_cam(w)
        p2 = cam2.props()
        self.assertEqual(p2["moviequality"]["value"], "21")
        self.assertNotIn("21", p2["moviequality"]["enum"])  # shown as the value, never offered (unverified)
        self.assertNotIn("movieframerate", p2)

    def test_missing_movie_props_are_optional(self):
        cam = _make_usb_cam()  # no movie widgets
        p = cam.props()
        for k in ("exposemovie", "moviequality", "movieframerate", "moviestabilizer", "moviefocusmode"):
            self.assertNotIn(k, p)


class UsbMovieSetPropTests(unittest.TestCase):
    def test_set_exposemovie_translates_and_validates(self):
        cam = _make_usb_cam(MOVIE_WIDGETS, allow_write=True)
        cam.set_prop("exposemovie", "M")
        cam.set_prop("exposemovie", "p")
        cam.set_prop("exposemovie", "3")
        self.assertEqual(cam._c.writes, [("d08c", "4"), ("d08c", "1"), ("d08c", "3")])
        with self.assertRaises(CameraError):
            cam.set_prop("exposemovie", "X")

    def test_set_movieframerate_writes_active_slot_and_blocks_mjpeg(self):
        cam = _make_usb_cam(MOVIE_WIDGETS, allow_write=True)
        cam.set_prop("movieframerate", "1")
        cam.set_prop("moviequality", "19")
        cam.set_prop("movieframerate", "2")
        self.assertEqual(cam._c.writes, [("d0bc", "1"), ("d08b", "19"), ("d0be", "2")])

        cam._c.widgets["d08b"].set_value("21")
        with self.assertRaises(CameraError):
            cam.set_prop("movieframerate", "1")

        # Reject dropped/unverified frame-rate codes even on direct set_prop calls
        cam._c.widgets["d08b"].set_value("17")
        for bad in ("4", "5", "99"):
            with self.assertRaises(CameraError):
                cam.set_prop("movieframerate", bad)

    def test_movie_props_and_framerate_write_use_live_0x1015_value(self):
        cam = _make_usb_cam(MOVIE_WIDGETS, allow_write=True)
        # Descriptor 0x1014 still holds d08b=17 (d0bc), but live 0x1015 reports d08b=19 (d0be) and d0be=2 (25p)
        live = {0xD006: 8, 0xD08B: 19, 0xD08C: 4, 0xD08E: 4, 0xD0C5: 1, 0xD0BE: 2}
        cam._c.get_prop_value = lambda code: live[code]
        p = cam.props()
        self.assertEqual(p["moviequality"]["value"], "19")
        self.assertEqual(p["exposemovie"]["value"], "M")
        self.assertEqual(p["moviestabilizer"]["value"], "4")
        self.assertEqual(p["moviefocusmode"]["value"], "1")
        self.assertEqual(p["movieframerate"]["value"], "2")

        cam.set_prop("movieframerate", "1")
        self.assertEqual(cam._c.writes, [("d0be", "1")])

    def test_set_moviestabilizer_and_moviefocusmode_and_readonly_guard(self):
        cam = _make_usb_cam(MOVIE_WIDGETS, allow_write=True)
        cam.set_prop("moviestabilizer", "1")
        cam.set_prop("moviefocusmode", "1")
        self.assertEqual(cam._c.writes, [("d08e", "1"), ("d0c5", "1")])

        ro = _make_usb_cam(MOVIE_WIDGETS, allow_write=False)
        for prop, val in (("exposemovie", "M"), ("moviequality", "18"), ("movieframerate", "1"),
                          ("moviestabilizer", "1"), ("moviefocusmode", "1")):
            with self.assertRaises(WriteBlocked):
                ro.set_prop(prop, val)


    def test_set_movie_props_blocked_while_recording_or_outside_movie_mode(self):
        cam = _make_usb_cam(MOVIE_WIDGETS, allow_write=True)
        cam.shooting = True
        for prop, val in (("movieframerate", "1"), ("exposemovie", "M"), ("moviequality", "18")):
            with self.assertRaises(CameraError):
                cam.set_prop(prop, val)
        self.assertEqual(cam._c.writes, [])

        cam.shooting = False
        cam._c.widgets["d006"].set_value("2")  # P mode, not Movie
        for prop, val in (("movieframerate", "1"), ("exposemovie", "M"), ("moviestabilizer", "1")):
            with self.assertRaises(CameraError):
                cam.set_prop(prop, val)
        self.assertEqual(cam._c.writes, [])

    def test_framerate_refused_when_active_slot_does_not_offer_it_and_unknown_record_mode(self):
        widgets = dict(MOVIE_WIDGETS, d0bc=("3", ["3"], False))  # FHD F slot offers 30p only
        cam = _make_usb_cam(widgets, allow_write=True)
        with self.assertRaisesRegex(CameraError, "not offered"):
            cam.set_prop("movieframerate", "1")
        self.assertEqual(cam._c.writes, [])
        with self.assertRaisesRegex(CameraError, "Unknown movie record mode"):
            cam.set_prop("moviequality", "21")  # unverified M-JPEG HD
        self.assertEqual(cam._c.writes, [])

    def test_moviequality_does_not_offer_unverified_mjpeg(self):
        cam = _make_usb_cam(dict(MOVIE_WIDGETS, d08b=("17", ["17", "18", "19", "20", "21"], False)))
        self.assertEqual(cam.props()["moviequality"]["enum"], ["17", "18", "19", "20"])


class McpAndUiMovieTests(unittest.TestCase):
    def _usb_movie_props(self):
        return {
            "takemode": {"value": "movie", "writable": False, "enum": []},
            "exposemovie": {"value": "P", "writable": True, "enum": ["P", "A", "S", "M"],
                            "names": {"P": "P Program Auto", "M": "M Manual"}},
            "moviequality": {"value": "17", "writable": True, "enum": ["17", "18", "19", "20"],
                             "names": {"17": "FHD F", "18": "FHD N", "19": "HD F", "20": "HD N"}},
            "movieframerate": {"value": "3", "writable": True, "enum": ["1", "2", "3"],
                               "names": {"1": "24p", "2": "25p", "3": "30p"}},
            "moviestabilizer": {"value": "3", "writable": True, "enum": ["1", "3", "4"],
                                "names": {"1": "M-IS Off", "3": "M-IS1", "4": "M-IS2"}},
            "moviefocusmode": {"value": "32770", "writable": True, "enum": ["2", "32770", "1", "32769"],
                               "names": {"2": "S-AF", "32770": "C-AF", "1": "MF", "32769": "S-AF+MF"}},
            "shutspeedvalue": {"value": "1/60", "writable": True, "enum": ["1/60", "1/125"], "names": {}},
        }

    def test_mcp_plans_usb_movie_settings_when_quality_unchanged(self):
        status = {"type": "usb", "connected": True}
        changes, unchanged, manual, invalid, pending = mcp_server._plan_settings(
            status, self._usb_movie_props(),
            {"movieframerate": "24p", "moviequality": "FHD F", "moviestabilizer": "M-IS Off",
             "moviefocusmode": "MF", "exposemovie": "M", "shutspeedvalue": "1/125"},
        )
        self.assertEqual(invalid, [])
        self.assertEqual(manual, [])
        self.assertEqual([u["prop"] for u in unchanged], ["moviequality"])
        by_prop = {c["prop"]: c["target"] for c in changes}
        self.assertEqual(by_prop["exposemovie"], "M")
        self.assertEqual(by_prop["movieframerate"], "1")
        self.assertEqual(by_prop["moviestabilizer"], "1")
        self.assertEqual(by_prop["moviefocusmode"], "1")
        # shutspeedvalue is not selectable in current Movie P -> deferred to pending until exposemovie=M is applied
        self.assertEqual([p["prop"] for p in pending], ["shutspeedvalue"])

    def test_mcp_rejects_combined_moviequality_and_movieframerate_change(self):
        status = {"type": "usb", "connected": True}
        changes, _, manual, invalid, _ = mcp_server._plan_settings(
            status, self._usb_movie_props(),
            {"movieframerate": "24p", "moviequality": "HD F"},
        )
        self.assertEqual(manual, [])
        self.assertEqual([c["prop"] for c in changes], ["moviequality"])
        self.assertEqual(len(invalid), 1)
        self.assertEqual(invalid[0]["prop"], "movieframerate")
        self.assertIn("moviequality", invalid[0]["reason"])

        # Also when leaving M-JPEG HD (where movieframerate is absent from current props)
        mjpeg_props = self._usb_movie_props()
        mjpeg_props["moviequality"] = {"value": "21", "writable": True, "enum": ["17", "18", "19", "20", "21"],
                                       "names": {"17": "FHD F", "21": "M-JPEG HD"}}
        mjpeg_props.pop("movieframerate")
        changes2, _, _, invalid2, _ = mcp_server._plan_settings(
            status, mjpeg_props, {"moviequality": "FHD F", "movieframerate": "24p"},
        )
        self.assertEqual([c["prop"] for c in changes2], ["moviequality"])
        self.assertEqual(len(invalid2), 1)
        self.assertEqual(invalid2[0]["prop"], "movieframerate")
        self.assertIn("moviequality", invalid2[0]["reason"])

    def test_mcp_rejects_usb_movie_settings_in_photo_mode_and_over_wifi(self):
        p_props = self._usb_movie_props()
        p_props["takemode"]["value"] = "P"
        _, _, _, invalid, _ = mcp_server._plan_settings(
            {"type": "usb", "connected": True}, p_props, {"moviestabilizer": "1"},
        )
        self.assertEqual(len(invalid), 1)

        wifi_props = {k: v for k, v in self._usb_movie_props().items() if k not in mcp_server.USB_ONLY}
        _, _, manual_wifi, invalid_wifi, _ = mcp_server._plan_settings(
            {"type": "wifi", "connected": True}, wifi_props, {"moviestabilizer": "1"},
        )
        self.assertEqual(invalid_wifi, [])
        self.assertEqual(len(manual_wifi), 1)
        self.assertIn("Wi-Fi", manual_wifi[0])

    def test_web_ui_has_usb_movie_setting_keys_and_rules(self):
        with open(HTML_PATH, encoding="utf-8") as f:
            html = f.read()
        for token in (
            '"prop.moviequality"', '"prop.movieframerate"',
            '"prop.moviestabilizer"', '"prop.moviefocusmode"',
        ):
            self.assertIn(token, html)


class McpConfigureExposemovieTests(unittest.TestCase):
    """camera_configure apply=true: exposemovie first, then the newly writable props from a fresh read."""

    def _run(self, conn):
        from tests.test_mcp_server import FakeClient
        before = {
            "takemode": {"value": "movie", "writable": False, "enum": []},
            "exposemovie": {"value": "P", "writable": True, "enum": ["P", "M"], "names": {"P": "P Program Auto", "M": "M Manual"}},
            "shutspeedvalue": {"value": "1/60", "writable": False, "enum": [], "names": {}},
        }
        after = dict(before, exposemovie=dict(before["exposemovie"], value="M"),
                     shutspeedvalue={"value": "1/60", "writable": True, "enum": ["1/60", "1/125"], "names": {}})
        client = FakeClient(json_map={
            "/api/status": {"type": conn, "connected": True, "allow_write": True},
            "/api/props": before}, allow_write=True)

        def hook(path, payload):
            if payload.get("prop") == "exposemovie":
                client.json_map["/api/props"] = after
            return {"ok": True}
        client.post_hook = hook
        with mock.patch.object(mcp_server, "MODE_SETTLE", 0):
            mcp_server.tool_camera_configure(
                client, {"settings": {"exposemovie": "M", "shutspeedvalue": "1/125"}, "apply": True}, {})
        return client.posts

    def test_usb_applies_exposemovie_then_the_unlocked_shutter_speed(self):
        posts = self._run("usb")
        self.assertEqual([(p["prop"], p["value"]) for _, p in posts],
                         [("exposemovie", "M"), ("shutspeedvalue", "1/125")])

    def test_wifi_applies_exposemovie_then_the_unlocked_shutter_speed(self):
        posts = self._run("wifi")
        self.assertEqual([(p["prop"], p["value"]) for _, p in posts],
                         [("exposemovie", "M"), ("shutspeedvalue", "1/125")])


class McpFocusInMovieTests(unittest.TestCase):
    def test_af_target_follows_the_movie_af_mode_in_movie(self):
        from tests.test_mcp_server import FakeClient
        client = FakeClient(json_map={
            "/api/status": {"type": "usb", "connected": True, "allow_write": True},
            "/api/state": {},
            "/api/props": {"takemode": {"value": "movie"}, "focusmode": {"value": "2"},
                           "moviefocusmode": {"value": "1"}}}, allow_write=True)
        with self.assertRaisesRegex(mcp_server.ApiError, "MF mode"):
            mcp_server.tool_camera_focus(client, {"x": 0.5, "y": 0.5, "confirm": True}, {})
        client.json_map["/api/props"]["moviefocusmode"]["value"] = "2"
        client.json_map["/api/props"]["focusmode"]["value"] = "1"  # still AF mode MF does not apply in Movie
        try:
            mcp_server.tool_camera_focus(client, {"x": 0.5, "y": 0.5, "confirm": True}, {})
        except mcp_server.ApiError as e:
            self.assertNotIn("MF mode", str(e))

if __name__ == "__main__":
    unittest.main()
