"""Offline unit tests for the E-M1 Capture MCP server (REQ-F35). No camera, no sockets."""
import ast
import base64
import io
import json
import os
import unittest
from unittest import mock

from omcap import __version__, mcp_server

try:
    import numpy  # noqa: F401
    import PIL  # noqa: F401
    HAVE_PIL = True
except ImportError:  # CI installs numpy and imageio only
    HAVE_PIL = False

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\xff\xd9"


class FakeClient:
    """In-memory stand-in for mcp_server.HttpClient recording every GET and POST request."""

    def __init__(self, json_map=None, bytes_map=None, allow_write=False, allow_shutter=False, allow_erase=False):
        self.json_map = dict(json_map or {})
        self.bytes_map = dict(bytes_map or {})
        self.allow_write = allow_write
        self.allow_shutter = allow_shutter and allow_write
        self.allow_erase = allow_erase and allow_write
        self.calls = []
        self.posts = []
        self.post_hook = None

    def _lookup(self, table, path, query):
        key = (path, tuple(sorted((query or {}).items())))
        self.calls.append(key)
        if key in table:
            val = table[key]
        elif (path, ()) in table and not query:
            val = table[(path, ())]
        elif path in table:
            val = table[path]
        else:
            raise mcp_server.ApiError("Not found: %s" % path, status=404)
        if isinstance(val, Exception):
            raise val
        return val

    def get_json(self, path, query=None, timeout=None):
        return self._lookup(self.json_map, path, query)

    def get_bytes(self, path, query=None, timeout=None, max_bytes=None):
        status, data, headers = self._lookup(self.bytes_map, path, query)
        if max_bytes is not None and len(data) > max_bytes:
            raise mcp_server.ApiError("Image exceeds limit", status=status)
        return status, data, headers

    def post_json(self, path, payload, timeout=None):
        if not self.allow_write:
            raise mcp_server.ApiError("Read-only", status=403)
        allowed = (
            path in mcp_server.WRITE_ENDPOINTS
            or (self.allow_shutter and path in mcp_server.SHUTTER_ENDPOINTS)
            or (self.allow_erase and path in mcp_server.ERASE_ENDPOINTS)
        )
        if not allowed:
            raise mcp_server.ApiError("Not allowed", status=403)
        self.posts.append((path, dict(payload)))
        if self.post_hook:
            return self.post_hook(path, payload)
        return {"ok": True}


class UrlAndSafety(unittest.TestCase):
    def test_accepts_loopback_http_urls(self):
        self.assertEqual(mcp_server.validate_url("http://127.0.0.1:8765"), "http://127.0.0.1:8765")
        self.assertEqual(mcp_server.validate_url("http://127.0.0.1:8765/"), "http://127.0.0.1:8765")
        self.assertEqual(mcp_server.validate_url("http://localhost:8770"), "http://localhost:8770")

    def test_rejects_non_loopback_or_bad_urls(self):
        for bad in (
            "",
            "https://127.0.0.1:8765",
            "http://192.168.0.10:80",
            "http://example.com:8765",
            "http://127.0.0.1",
            "http://user:pass@127.0.0.1:8765",
            "http://127.0.0.1:8765/api/status",
            "http://127.0.0.1:8765?x=1",
            "file:///etc/passwd",
        ):
            with self.subTest(url=bad):
                with self.assertRaises(ValueError):
                    mcp_server.validate_url(bad)

    def test_module_never_imports_camera_or_usb_directly(self):
        # REQ-F35 hard architectural gate: HTTP API only, never direct camera/PTP access
        src = os.path.abspath(mcp_server.__file__)
        with open(src, encoding="utf-8") as f:
            tree = ast.parse(f.read(), src)
        forbidden = {"camera", "usb_camera", "ptp", "ptp_gphoto", "liveview", "gphoto2"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertFalse(any(b in alias.name.split(".") for b in forbidden), alias.name)
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").split(".")
                names = [a.name for a in node.names]
                self.assertFalse(any(b in mod or b in names for b in forbidden), (node.module, names))

    def test_http_client_uses_get_only_and_bypasses_proxies(self):
        client = mcp_server.HttpClient("http://127.0.0.1:8765")
        resp = mock.MagicMock()
        resp.status = 200
        resp.headers = {"Content-Type": "application/json"}
        resp.read.return_value = b'{"ok": true}'
        resp.__enter__.return_value = resp
        with mock.patch.object(client._opener, "open", return_value=resp) as m:
            self.assertEqual(client.get_json("/api/app"), {"ok": True})
            req = m.call_args[0][0]
            self.assertEqual(req.get_method(), "GET")
            self.assertEqual(req.full_url, "http://127.0.0.1:8765/api/app")

    def test_http_client_enforces_max_bytes_from_content_length_and_body(self):
        client = mcp_server.HttpClient("http://127.0.0.1:8765")
        resp = mock.MagicMock()
        resp.status = 200
        resp.headers = {"Content-Length": str(20 << 20)}
        resp.__enter__.return_value = resp
        with mock.patch.object(client._opener, "open", return_value=resp):
            with self.assertRaises(mcp_server.ApiError):
                client.get_bytes("/api/full", max_bytes=1024)

        resp.headers = {}
        resp.read.return_value = b"x" * 1025
        with mock.patch.object(client._opener, "open", return_value=resp):
            with self.assertRaises(mcp_server.ApiError):
                client.get_bytes("/api/full", max_bytes=1024)


class Protocol(unittest.TestCase):
    def setUp(self):
        self.srv = mcp_server.McpServer(FakeClient())

    def test_initialize_and_ping_and_notification(self):
        r = self.srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                     "params": {"protocolVersion": "2024-11-05"}})
        self.assertEqual(r["id"], 1)
        self.assertEqual(r["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(r["result"]["serverInfo"], {"name": "em1-capture", "version": __version__})
        self.assertIn("read-only", r["result"]["instructions"].lower())

        # Unsupported protocol version falls back to server default
        r2 = self.srv.handle_message({"jsonrpc": "2.0", "id": 2, "method": "initialize",
                                      "params": {"protocolVersion": "1999-01-01"}})
        self.assertEqual(r2["result"]["protocolVersion"], mcp_server.PROTOCOL_VERSION)

        self.assertEqual(self.srv.handle_message({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"], {})
        # Notifications (no id) get no reply
        self.assertIsNone(self.srv.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_tools_list_all_read_only(self):
        r = self.srv.handle_message({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
        tools = r["result"]["tools"]
        names = [t["name"] for t in tools]
        self.assertEqual(names, ["camera_status", "camera_settings", "live_view_frame",
                                 "list_card_images", "last_picture"])
        for t in tools:
            self.assertTrue(t["annotations"]["readOnlyHint"])
            self.assertFalse(t["annotations"]["destructiveHint"])
            self.assertFalse(t["inputSchema"]["additionalProperties"])

    def test_rpc_error_codes(self):
        self.assertEqual(self.srv.handle_message("bad")["error"]["code"], -32600)
        self.assertEqual(self.srv.handle_message({"jsonrpc": "2.0", "id": 1})["error"]["code"], -32600)
        self.assertEqual(self.srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "nope"})["error"]["code"], -32601)
        self.assertEqual(
            self.srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": "shoot", "arguments": {}}})["error"]["code"],
            -32602,
        )
        # Unknown arguments rejected per additionalProperties: False
        self.assertEqual(
            self.srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": "live_view_frame", "arguments": {"write": True}}})["error"]["code"],
            -32602,
        )

    def test_stdio_serve_loop_handles_parse_error_and_valid_lines(self):
        inp = io.StringIO(
            "\n"
            "{not json\n"
            '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            '{"jsonrpc":"2.0","id":7,"method":"ping"}\n'
        )
        out = io.StringIO()
        mcp_server.serve(self.srv, stdin=inp, stdout=out)
        lines = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["error"]["code"], -32700)
        self.assertEqual(lines[1], {"jsonrpc": "2.0", "id": 7, "result": {}})


def _call(client, name, arguments=None, allow_write=False, allow_shutter=False, allow_erase=False, lenses=None):
    srv = mcp_server.McpServer(
        client,
        allow_write=allow_write,
        allow_shutter=allow_shutter,
        allow_erase=allow_erase,
        lenses=lenses,
    )
    resp = srv.handle_message({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    })
    return resp["result"]


def _json_payload(res):
    texts = [c["text"] for c in res["content"] if c["type"] == "text"]
    return json.loads(texts[-1])


class CameraStatusTool(unittest.TestCase):
    def test_not_connected_returns_available_connections(self):
        client = FakeClient(json_map={
            "/api/app": {"app": "em1-capture", "version": __version__, "allow_write": False},
            "/api/status": mcp_server.ApiError("Not connected", status=409),
            "/api/connections": {"connected": None, "usb": True, "wifi": False, "names": {"usb": "E-M1", "wifi": None}},
        })
        res = _call(client, "camera_status")
        self.assertFalse(res["isError"])
        data = _json_payload(res)
        self.assertFalse(data["connected"])
        self.assertTrue(data["connections"]["usb"])

    def test_usb_connected_includes_lens_and_level(self):
        client = FakeClient(json_map={
            "/api/app": {"app": "em1-capture", "version": __version__, "allow_write": True},
            "/api/status": {"type": "usb", "model": "E-M1", "allow_write": True,
                            "usb_backend": "ptp", "features": ["liveview", "level"]},
            "/api/state": {"live": True, "lvqty": "1024x0768", "lv_age": 0.04, "stage": 0, "busy": False,
                           "gone": False, "play": False, "card": True, "loupe": True, "loupe_ratio": 5, "fast_n": 1},
            "/api/device": {"card": 4000000000, "battery": 100},
            "/api/afarea": {"mode": 33025, "field": 41, "modes": True},
            "/api/lens": {"lens": {"name": "M.12-40mm F2.8", "focal": 25}},
            "/api/level": {"a": -0.2, "b": 0.4},
        })
        res = _call(client, "camera_status")
        self.assertFalse(res["isError"])
        data = _json_payload(res)
        self.assertTrue(data["connected"])
        self.assertEqual(data["connection"]["type"], "usb")
        self.assertEqual(data["lens"]["name"], "M.12-40mm F2.8")
        self.assertEqual(data["level"], {"a": -0.2, "b": 0.4})
        self.assertTrue(data["live_view"]["loupe"])
        self.assertEqual(data["live_view"]["loupe_ratio"], 5)

    def test_wifi_connected_reads_lens_from_cached_jpg_and_skips_level(self):
        client = FakeClient(json_map={
            "/api/app": {"app": "em1-capture", "version": __version__, "allow_write": False},
            "/api/status": {"type": "wifi", "model": "E-M1", "allow_write": False,
                            "usb_backend": None, "features": ["liveview"]},
            "/api/state": {"live": True, "lvqty": "0800x0600", "lv_age": 0.08, "stage": 0, "busy": False,
                           "gone": False, "play": False, "card": None, "lvinfo": {"iso": 400, "focal": [12, 40, 25]}},
            "/api/device": {"card": 123456, "battery": None},
            "/api/afarea": {"mode": 33025, "field": 41, "modes": False},
            ("/api/images", (("cached", "1"),)): [
                {"path": "/DCIM/100OLYMP/PB220002.ORF"},
                {"path": "/DCIM/100OLYMP/PB220001.JPG"},
            ],
            ("/api/lens", (("path", "/DCIM/100OLYMP/PB220001.JPG"),)): {"lens": {"name": "M.12-40mm F2.8"}},
        })
        res = _call(client, "camera_status")
        data = _json_payload(res)
        self.assertEqual(data["lens"]["name"], "M.12-40mm F2.8")
        self.assertNotIn("level", data)
        self.assertFalse(any(p == "/api/level" for p, _ in client.calls))

    def test_usb_gone_skips_optional_camera_queries(self):
        client = FakeClient(json_map={
            "/api/app": {"app": "em1-capture", "version": __version__, "allow_write": True},
            "/api/status": {"type": "usb", "model": "E-M1", "allow_write": True, "features": ["liveview", "level"]},
            "/api/state": {"live": False, "gone": True, "stage": 0, "busy": False},
        })
        res = _call(client, "camera_status")
        data = _json_payload(res)
        self.assertTrue(data["camera_state"]["gone"])
        self.assertEqual([p for p, _ in client.calls], ["/api/app", "/api/status", "/api/state"])

    def test_server_offline_returns_tool_error(self):
        client = FakeClient(json_map={"/api/app": mcp_server.ApiError("E-M1 Capture is not running")})
        res = _call(client, "camera_status")
        self.assertTrue(res["isError"])
        self.assertIn("not running", res["content"][0]["text"])


class CameraSettingsTool(unittest.TestCase):
    PROPS = {
        "takemode": {"value": "A", "writable": False, "enum": []},
        "focusmode": {"value": "32769", "writable": True, "enum": ["2", "32769"],
                      "names": {"2": "MF", "32769": "S-AF+MF"}},
        "shutspeedvalue": {"value": "1/250", "writable": True, "enum": ["1/4000", "1/250", "1"]},
    }

    def test_overview_omits_enums_and_adds_usb_labels(self):
        res = _call(FakeClient(json_map={"/api/props": self.PROPS}), "camera_settings")
        self.assertFalse(res["isError"])
        data = _json_payload(res)
        self.assertEqual(data["focusmode"], {"value": "32769", "writable": True, "label": "S-AF+MF"})
        self.assertNotIn("enum", data["shutspeedvalue"])

    def test_single_prop_includes_enum_and_names(self):
        res = _call(FakeClient(json_map={"/api/props": self.PROPS}), "camera_settings", {"prop": "focusmode"})
        self.assertFalse(res["isError"])
        data = _json_payload(res)
        self.assertEqual(data["focusmode"]["enum"], ["2", "32769"])
        self.assertEqual(data["focusmode"]["names"]["32769"], "S-AF+MF")

    def test_unknown_prop_returns_error_with_available_names(self):
        res = _call(FakeClient(json_map={"/api/props": self.PROPS}), "camera_settings", {"prop": "bogus"})
        self.assertTrue(res["isError"])
        self.assertIn("focusmode", res["content"][0]["text"])


class ShutterLive(unittest.TestCase):
    """In P/A shutspeedvalue is stale (Wi-Fi 2026-11-24); the time in use is lvinfo.shutter, as on the page."""

    def _settings(self, mode, shutter, args=None, movie_exp=None):
        props = dict(CameraSettingsTool.PROPS, takemode={"value": mode, "writable": True, "enum": []})
        if movie_exp:
            props["exposemovie"] = {"value": movie_exp, "writable": True, "enum": []}
        state = {"live": True, "lv_age": 0.2, "lvinfo": {"shutter": shutter}} if shutter else {"lvinfo": None}
        res = _call(FakeClient(json_map={"/api/props": props, "/api/state": state}), "camera_settings", args or {})
        self.assertFalse(res["isError"])
        return _json_payload(res)["shutspeedvalue"]

    def test_p_and_a_add_the_time_in_use(self):
        self.assertEqual(self._settings("P", [1, 15])["shutter_live"], "1/15")
        self.assertEqual(self._settings("A", [10, 16])["shutter_live"], '0.6"')
        self.assertEqual(self._settings("A", [2, 1], {"prop": "shutspeedvalue"})["shutter_live"], '2"')

    def test_s_m_and_movie_s_keep_the_set_value(self):
        for mode in ("S", "M"):
            self.assertNotIn("shutter_live", self._settings(mode, [1, 15]))
        self.assertNotIn("shutter_live", self._settings("movie", [1, 50], movie_exp="S"))
        self.assertEqual(self._settings("movie", [1, 50], movie_exp="P")["shutter_live"], "1/50")

    def test_usb_or_no_live_view_warns_without_a_time(self):
        out = self._settings("P", None)
        self.assertIsNone(out["shutter_live"])
        self.assertIn("last S/M value", out["note"])
        res = _call(FakeClient(json_map={"/api/props": CameraSettingsTool.PROPS}), "camera_settings")  # mode A
        self.assertIsNone(_json_payload(res)["shutspeedvalue"]["shutter_live"])

    def test_stale_live_view_is_not_used(self):
        props = dict(CameraSettingsTool.PROPS, takemode={"value": "P", "writable": True, "enum": []})
        for state in ({"live": True, "lv_age": 9, "lvinfo": {"shutter": [1, 15]}},
                      {"live": False, "lv_age": 0, "lvinfo": {"shutter": [1, 15]}}):
            res = _call(FakeClient(json_map={"/api/props": props, "/api/state": state}), "camera_settings")
            self.assertIsNone(_json_payload(res)["shutspeedvalue"]["shutter_live"])


class ApertureLive(unittest.TestCase):
    """Outside A/M focalvalue is stale; the aperture in use is lvinfo.aperture (Wi-Fi live view), as on the page."""

    def _settings(self, mode, aperture, args=None, movie_exp=None):
        props = dict(
            CameraSettingsTool.PROPS,
            takemode={"value": mode, "writable": True, "enum": []},
            focalvalue={"value": "2.8", "writable": mode in ("A", "M"), "enum": ["2.8", "4.0", "5.6"]},
        )
        if movie_exp:
            props["exposemovie"] = {"value": movie_exp, "writable": True, "enum": []}
        state = {"live": True, "lv_age": 0.2, "lvinfo": {"aperture": aperture}} if aperture is not None else {"lvinfo": None}
        res = _call(FakeClient(json_map={"/api/props": props, "/api/state": state}), "camera_settings", args or {})
        self.assertFalse(res["isError"])
        return _json_payload(res)["focalvalue"]

    def test_p_and_s_add_the_aperture_in_use(self):
        self.assertEqual(self._settings("P", 5.6)["aperture_live"], "f/5.6")
        self.assertEqual(self._settings("S", 2.8)["aperture_live"], "f/2.8")
        self.assertEqual(self._settings("S", 4.0, {"prop": "focalvalue"})["aperture_live"], "f/4.0")

    def test_a_m_and_movie_a_keep_the_set_value(self):
        for mode in ("A", "M"):
            self.assertNotIn("aperture_live", self._settings(mode, 5.6))
        self.assertNotIn("aperture_live", self._settings("movie", 5.6, movie_exp="A"))
        self.assertEqual(self._settings("movie", 5.6, movie_exp="P")["aperture_live"], "f/5.6")

    def test_usb_or_no_live_view_warns_without_an_aperture(self):
        out = self._settings("P", None)
        self.assertIsNone(out["aperture_live"])
        self.assertIn("last A/M value", out["note"])
        self.assertIsNone(self._settings("P", 0.0)["aperture_live"])

    def test_stale_live_view_is_not_used(self):
        props = dict(
            CameraSettingsTool.PROPS,
            takemode={"value": "P", "writable": True, "enum": []},
            focalvalue={"value": "2.8", "writable": False, "enum": ["2.8", "5.6"]},
        )
        for state in ({"live": True, "lv_age": 9, "lvinfo": {"aperture": 5.6}},
                      {"live": False, "lv_age": 0, "lvinfo": {"aperture": 5.6}}):
            res = _call(FakeClient(json_map={"/api/props": props, "/api/state": state}), "camera_settings")
            self.assertIsNone(_json_payload(res)["focalvalue"]["aperture_live"])


class UsbBusyHintAndLongStop(unittest.TestCase):
    def test_usb_device_busy_adds_livecomp_recovery_hint(self):
        class BusyClient(FakeClient):
            def post_json(self, path, body=None, timeout=10.0):
                if path == "/api/set":
                    raise mcp_server.ApiError("PTP 0x2019 (Device Busy)", status=500)
                return super().post_json(path, body, timeout)

        props = dict(WriteSafetyAndConfigure.USB_PROPS,
                     takemode={"value": "M", "writable": False, "enum": ["M"]},
                     shutspeedvalue={"value": "livecomp", "writable": True, "enum": ["livecomp", "1/250"]})
        client = BusyClient(json_map={
            "/api/status": {"type": "usb", "allow_write": True},
            "/api/props": props,
        })
        res = _call(client, "camera_configure", {"settings": {"shutspeedvalue": "1/250"}, "apply": True},
                    allow_write=True)
        data = _json_payload(res)
        self.assertFalse(data["applied"])
        self.assertIn("LIVECOMP", data["hint"])
        self.assertIn("disconnect", data["hint"])
        self.assertNotIn("camera_shoot", data["hint"])  # --allow-shutter is off

        res_sh = _call(client, "camera_configure", {"settings": {"shutspeedvalue": "1/250"}, "apply": True},
                       allow_write=True, allow_shutter=True)
        self.assertIn("camera_shoot", _json_payload(res_sh)["hint"])

    def test_long_exposure_stop_reports_new_files(self):
        class TakeClient(FakeClient):
            def post_json(self, path, body=None, timeout=10.0):
                if path == "/api/take":
                    return {"new_files": ["/store_00010001/DCIM/100OLYMP/PC060068.JPG"]}
                return super().post_json(path, body, timeout)

        res = _call(TakeClient(), "camera_shoot", {"action": "long_exposure", "step": "stop"},
                    allow_write=True, allow_shutter=True)
        data = _json_payload(res)
        self.assertEqual(data["long_exposure"], "stopped")
        self.assertEqual(data["new_files"], ["/store_00010001/DCIM/100OLYMP/PC060068.JPG"])

        # Wi-Fi /api/take stop returns no new_files key: omit it rather than reporting a misleading empty list
        class WifiTakeClient(FakeClient):
            def post_json(self, path, body=None, timeout=10.0):
                return {"ok": True}

        res_wifi = _call(WifiTakeClient(), "camera_shoot", {"action": "long_exposure", "step": "stop"},
                         allow_write=True, allow_shutter=True)
        self.assertNotIn("new_files", _json_payload(res_wifi))


class LiveViewFrameTool(unittest.TestCase):
    def test_returns_jpeg_and_metadata_when_running(self):
        client = FakeClient(
            json_map={"/api/state": {"live": True, "lvqty": "1024x0768", "lvinfo": {"iso": 200}}},
            bytes_map={("/live.jpg", (("seq", "0"),)): (200, JPEG, {"x-seq": "42", "x-loupe": "1"})},
        )
        res = _call(client, "live_view_frame")
        self.assertFalse(res["isError"])
        self.assertEqual(res["content"][0]["type"], "image")
        self.assertEqual(base64.b64decode(res["content"][0]["data"]), JPEG)
        meta = _json_payload(res)
        self.assertEqual(meta["seq"], 42)
        self.assertTrue(meta["loupe"])
        self.assertEqual(meta["bytes"], len(JPEG))

    def test_live_view_off_fails_without_starting_live_view(self):
        client = FakeClient(json_map={"/api/state": {"live": False}})
        res = _call(client, "live_view_frame")
        self.assertTrue(res["isError"])
        self.assertIn("not running", res["content"][0]["text"])
        self.assertEqual(client.calls, [("/api/state", ())])

    def test_204_timeout_returns_error(self):
        client = FakeClient(
            json_map={"/api/state": {"live": True}},
            bytes_map={("/live.jpg", (("seq", "0"),)): (204, b"", {})},
        )
        res = _call(client, "live_view_frame")
        self.assertTrue(res["isError"])


class ListCardImagesTool(unittest.TestCase):
    def test_uses_cache_by_default_and_respects_limit(self):
        imgs = [{"path": "/DCIM/100OLYMP/P%02d.JPG" % i, "name": "P%02d.JPG" % i, "size": 1000} for i in range(5)]
        client = FakeClient(json_map={("/api/images", (("cached", "1"),)): imgs})
        res = _call(client, "list_card_images", {"limit": 2})
        data = _json_payload(res)
        self.assertTrue(data["cached"])
        self.assertEqual(data["total"], 5)
        self.assertEqual(data["shown"], 2)

    def test_falls_back_to_live_list_when_cache_empty(self):
        imgs = [{"path": "/DCIM/100OLYMP/P01.JPG", "name": "P01.JPG", "size": 1000}]
        client = FakeClient(json_map={
            ("/api/images", (("cached", "1"),)): [],
            ("/api/images", (("dir", "/DCIM"),)): imgs,
        })
        res = _call(client, "list_card_images")
        data = _json_payload(res)
        self.assertFalse(data["cached"])
        self.assertEqual(data["total"], 1)

    def test_rejects_bad_limit_and_dir(self):
        client = FakeClient()
        self.assertTrue(_call(client, "list_card_images", {"limit": True})["isError"])
        self.assertTrue(_call(client, "list_card_images", {"dir": "DCIM"})["isError"])


class LastPictureTool(unittest.TestCase):
    def test_usb_fast_shot_with_card_exif(self):
        client = FakeClient(
            json_map={
                "/api/lastshot": {"path": "/DCIM/100OLYMP/PB220001.JPG", "fast": 3},
                ("/api/exif", (("path", "/DCIM/100OLYMP/PB220001.JPG"),)): {"exif": {"iso": 200, "fnumber": 2.8}},
            },
            bytes_map={"/api/lastfast": (200, JPEG, {})},
        )
        res = _call(client, "last_picture")
        self.assertFalse(res["isError"])
        self.assertEqual(res["content"][0]["type"], "image")
        meta = _json_payload(res)
        self.assertEqual(meta["source"], "lastfast")
        self.assertEqual(meta["exif"], {"iso": 200, "fnumber": 2.8})

    def test_usb_no_card_direct_store_uses_captures_fallback(self):
        client = FakeClient(
            json_map={
                "/api/lastshot": {"path": None, "fast": None},
                "/api/state": {"card": False, "latest": "E-M1_20261122-220000.JPG"},
            },
            bytes_map={"/captures/E-M1_20261122-220000.JPG": (200, JPEG, {})},
        )
        res = _call(client, "last_picture")
        self.assertFalse(res["isError"])
        meta = _json_payload(res)
        self.assertEqual(meta["source"], "captures")
        self.assertEqual(meta["local"], "E-M1_20261122-220000.JPG")
        self.assertIsNone(meta["local_file"])  # save folder unknown

    def test_local_file_points_to_the_saved_copy(self):
        import tempfile
        folder = tempfile.mkdtemp()
        with open(os.path.join(folder, "20261218_210000_PC180001.JPG"), "wb") as f:
            f.write(JPEG)
        client = FakeClient(
            json_map={
                "/api/lastshot": {"path": "/DCIM/100OLYMP/PC180001.JPG", "fast": None},
                "/api/state": {"latest": "20261218_210000_PC180001.JPG"},
                "/api/savecfg": {"effective_dir": folder},
            },
            bytes_map={("/api/thumb", (("path", "/DCIM/100OLYMP/PC180001.JPG"),)): (200, JPEG, {})},
        )
        meta = _json_payload(_call(client, "last_picture"))
        self.assertEqual(meta["local_file"], os.path.join(folder, "20261218_210000_PC180001.JPG"))

    def test_wifi_falls_back_to_newest_jpg_thumb_and_exif(self):
        client = FakeClient(
            json_map={
                "/api/lastshot": {"path": None, "fast": None},
                "/api/state": {"card": None, "latest": None},
                ("/api/images", (("cached", "1"),)): [
                    {"path": "/DCIM/100OLYMP/PB220002.ORF"},
                    {"path": "/DCIM/100OLYMP/PB220002.JPG"},
                ],
                ("/api/exif", (("path", "/DCIM/100OLYMP/PB220002.JPG"),)): {"exif": {"shutter": "1/125"}},
            },
            bytes_map={("/api/thumb", (("path", "/DCIM/100OLYMP/PB220002.JPG"),)): (200, JPEG, {})},
        )
        res = _call(client, "last_picture")
        self.assertFalse(res["isError"])
        meta = _json_payload(res)
        self.assertEqual(meta["path"], "/DCIM/100OLYMP/PB220002.JPG")
        self.assertEqual(meta["source"], "thumb")
        self.assertEqual(meta["exif"]["shutter"], "1/125")

    def test_explicit_orf_notes_no_exif_and_blocks_full(self):
        client = FakeClient(
            bytes_map={("/api/thumb", (("path", "/DCIM/100OLYMP/PB220002.ORF"),)): (200, JPEG, {})},
        )
        res = _call(client, "last_picture", {"path": "/DCIM/100OLYMP/PB220002.ORF", "preview": "thumb"})
        self.assertFalse(res["isError"])
        meta = _json_payload(res)
        self.assertIsNone(meta["exif"])
        self.assertIn("JPG", meta["exif_note"])

        res_full = _call(client, "last_picture", {"path": "/DCIM/100OLYMP/PB220002.ORF", "preview": "full"})
        self.assertTrue(res_full["isError"])

    def test_preview_none_returns_metadata_only(self):
        client = FakeClient(json_map={
            ("/api/exif", (("path", "/DCIM/100OLYMP/PB220001.JPG"),)): {"exif": {"iso": 400}},
        })
        res = _call(client, "last_picture", {"path": "/DCIM/100OLYMP/PB220001.JPG", "preview": "none"})
        self.assertFalse(res["isError"])
        self.assertEqual(len(res["content"]), 1)
        self.assertEqual(res["content"][0]["type"], "text")
        self.assertIsNone(_json_payload(res)["source"])

    def test_empty_card_returns_error(self):
        client = FakeClient(json_map={
            "/api/lastshot": {"path": None, "fast": None},
            "/api/state": {"card": True, "latest": None},
            ("/api/images", (("cached", "1"),)): [],
            "/api/images": [],
        })
        res = _call(client, "last_picture")
        self.assertTrue(res["isError"])

    def test_not_connected_is_reported_not_masked_as_empty(self):
        client = FakeClient(json_map={"/api/lastshot": mcp_server.ApiError("Not connected", status=409)})
        res = _call(client, "last_picture")
        self.assertTrue(res["isError"])
        self.assertIn("Not connected", res["content"][0]["text"])


class WriteSafetyAndConfigure(unittest.TestCase):
    USB_PROPS = {
        "takemode": {"value": "A", "writable": False, "enum": []},
        "focalvalue": {"value": "4.0", "writable": True, "enum": ["2.8", "4.0", "5.6"]},
        "isospeedvalue": {"value": "Auto", "writable": True, "enum": ["Auto", "200", "800", "1600"]},
        "focusmode": {"value": "2", "writable": True, "enum": ["1", "2", "32769"],
                      "names": {"1": "MF", "2": "S-AF", "32769": "S-AF+MF"}},
        "stabilizer": {"value": "4", "writable": True, "enum": ["0", "1", "4"],
                       "names": {"0": "Off", "1": "S-IS 1", "4": "S-IS Auto"}},
    }

    def test_http_client_blocks_post_without_allow_write_and_blocks_dangerous_endpoints(self):
        ro = mcp_server.HttpClient("http://127.0.0.1:8765", allow_write=False)
        with self.assertRaises(mcp_server.ApiError) as cm:
            ro.post_json("/api/set", {"prop": "isospeedvalue", "value": "800"})
        self.assertEqual(cm.exception.status, 403)

        rw = mcp_server.HttpClient("http://127.0.0.1:8765", allow_write=True)
        for forbidden in ("/api/shoot", "/api/shutter", "/api/take", "/api/interval", "/api/bracket",
                          "/api/movie", "/api/job/stop", "/api/erase", "/api/shareorder/clear",
                          "/api/quit", "/api/pickfolder"):
            with self.subTest(tier="write_only", endpoint=forbidden):
                with self.assertRaises(mcp_server.ApiError) as cm:
                    rw.post_json(forbidden, {})
                self.assertEqual(cm.exception.status, 403)

        # Even with all opt-in flags enabled, /api/quit and /api/pickfolder are permanently blocked
        full = mcp_server.HttpClient("http://127.0.0.1:8765", allow_write=True, allow_shutter=True, allow_erase=True)
        for never in ("/api/quit", "/api/pickfolder", "/api/unknown"):
            with self.subTest(tier="all", endpoint=never):
                with self.assertRaises(mcp_server.ApiError) as cm:
                    full.post_json(never, {})
                self.assertEqual(cm.exception.status, 403)

    def test_read_only_server_hides_and_rejects_camera_configure(self):
        srv = mcp_server.McpServer(FakeClient(), allow_write=False)
        names = [t["name"] for t in srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]]
        self.assertNotIn("camera_configure", names)
        resp = srv.handle_message({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "camera_configure", "arguments": {"settings": {"isospeedvalue": "800"}}},
        })
        self.assertEqual(resp["error"]["code"], -32602)

    def test_dry_run_resolves_usb_labels_and_reports_manual_mode_dial(self):
        client = FakeClient(json_map={
            "/api/status": {"type": "usb", "allow_write": True},
            "/api/props": self.USB_PROPS,
        }, allow_write=True)
        res = _call(client, "camera_configure", {
            "settings": {"takemode": "M", "focalvalue": "f/2.8", "isospeedvalue": "ISO 1600",
                         "focusmode": "MF", "stabilizer": "Off"},
        }, allow_write=True)
        self.assertFalse(res["isError"])
        data = _json_payload(res)
        self.assertTrue(data["dry_run"])
        self.assertFalse(data["applied"])
        self.assertEqual(client.posts, [])
        changed = {c["prop"]: c["target"] for c in data["changes"]}
        self.assertEqual(changed, {"focalvalue": "2.8", "isospeedvalue": "1600", "focusmode": "1", "stabilizer": "0"})
        self.assertTrue(any("mode dial" in s for s in data["manual_steps"]))

    def test_apply_sends_posts_and_refuses_when_server_read_only_or_invalid(self):
        client = FakeClient(json_map={
            "/api/status": {"type": "usb", "allow_write": True},
            "/api/props": self.USB_PROPS,
        }, allow_write=True)
        res = _call(client, "camera_configure", {
            "settings": {"focusmode": "MF", "stabilizer": "Off"},
            "apply": True,
        }, allow_write=True)
        self.assertFalse(res["isError"])
        data = _json_payload(res)
        self.assertTrue(data["applied"])
        self.assertEqual(client.posts, [
            ("/api/set", {"prop": "focusmode", "value": "1"}),
            ("/api/set", {"prop": "stabilizer", "value": "0"}),
        ])

        # Server read-only refuses apply
        ro_srv = FakeClient(json_map={
            "/api/status": {"type": "usb", "allow_write": False},
            "/api/props": self.USB_PROPS,
        }, allow_write=True)
        res2 = _call(ro_srv, "camera_configure", {"settings": {"focusmode": "MF"}, "apply": True}, allow_write=True)
        self.assertTrue(res2["isError"])
        self.assertEqual(ro_srv.posts, [])

        # Invalid value refuses entire apply
        bad = FakeClient(json_map={
            "/api/status": {"type": "usb", "allow_write": True},
            "/api/props": self.USB_PROPS,
        }, allow_write=True)
        res3 = _call(bad, "camera_configure", {"settings": {"focusmode": "MF", "focalvalue": "0.95"}, "apply": True},
                     allow_write=True)
        self.assertTrue(res3["isError"])
        self.assertEqual(bad.posts, [])

    def test_wifi_apply_switches_takemode_first_then_rereads_props(self):
        props_a = {
            "takemode": {"value": "A", "writable": True, "enum": ["P", "A", "S", "M"]},
            "shutspeedvalue": {"value": "1/250", "writable": False, "enum": []},
        }
        props_m = {
            "takemode": {"value": "M", "writable": True, "enum": ["P", "A", "S", "M"]},
            "shutspeedvalue": {"value": "1/250", "writable": True, "enum": ["1/250", "15", "livecomp"]},
        }
        client = FakeClient(json_map={
            "/api/status": {"type": "wifi", "allow_write": True},
            "/api/props": props_a,
        }, allow_write=True)
        def on_post(path, payload):
            if payload.get("prop") == "takemode" and payload.get("value") == "M":
                client.json_map["/api/props"] = props_m
            return {"ok": True}
        client.post_hook = on_post

        res = _call(client, "camera_configure", {"settings": {"takemode": "M", "shutspeedvalue": "15"}, "apply": True},
                    allow_write=True)
        self.assertFalse(res["isError"])
        self.assertEqual(client.posts, [
            ("/api/set", {"prop": "takemode", "value": "M"}),
            ("/api/set", {"prop": "shutspeedvalue", "value": "15"}),
        ])


class ModeRulesAndRobustness(unittest.TestCase):
    """Review fixes 2026-11-23: mode rules as on the page, strict apply, no crash of the stdio session."""

    def plan(self, conn, props, settings):
        client = FakeClient(json_map={"/api/status": {"type": conn, "allow_write": True}, "/api/props": props},
                            allow_write=True)
        return client, _json_payload(_call(client, "camera_configure", {"settings": settings}, allow_write=True))

    WIFI_A = {
        "takemode": {"value": "A", "writable": True, "enum": ["iAuto", "P", "A", "S", "M", "ART", "movie"]},
        "shutspeedvalue": {"value": "1/250", "writable": False, "enum": []},
        "focalvalue": {"value": "4.0", "writable": True, "enum": ["2.8", "4.0"]},
        "artfilter": {"value": "popart", "writable": True, "enum": ["popart", "pastel"]},
        "drivemode": {"value": "normal", "writable": True, "enum": ["normal", "continuous-H"]},
    }

    def test_string_false_does_not_apply(self):
        client = FakeClient(json_map={"/api/status": {"type": "usb", "allow_write": True},
                                      "/api/props": WriteSafetyAndConfigure.USB_PROPS}, allow_write=True)
        data = _json_payload(_call(client, "camera_configure", {"settings": {"focusmode": "MF"}, "apply": "false"},
                                   allow_write=True))
        self.assertTrue(data["dry_run"])
        self.assertEqual(client.posts, [])

    def test_setting_outside_its_modes_is_invalid(self):
        _, data = self.plan("wifi", self.WIFI_A, {"artfilter": "pastel", "shutspeedvalue": "1/500"})
        self.assertEqual(sorted(i["prop"] for i in data["invalid"]), ["artfilter", "shutspeedvalue"])
        self.assertIn("mode A", data["invalid"][0]["reason"])

    def test_shutter_after_mode_change_is_pending_not_manual(self):
        _, data = self.plan("wifi", self.WIFI_A, {"takemode": "Manual", "shutspeedvalue": "15", "focalvalue": "2.8"})
        self.assertEqual([c["prop"] for c in data["changes"]], ["takemode", "focalvalue"])
        self.assertEqual(data["changes"][0]["target"], "M")
        self.assertEqual([p["prop"] for p in data["pending"]], ["shutspeedvalue"])
        self.assertEqual(data["manual_steps"], [])

    def test_long_exposure_only_in_m(self):
        props = dict(self.WIFI_A, takemode={"value": "S", "writable": True, "enum": ["S", "M"]},
                     shutspeedvalue={"value": "1/250", "writable": True, "enum": ["1/250", "livecomp"]})
        _, data = self.plan("wifi", props, {"shutspeedvalue": "livecomp"})
        self.assertEqual(data["invalid"][0]["prop"], "shutspeedvalue")

    def test_drive_mode_not_with_focus_stacking(self):
        props = dict(WriteSafetyAndConfigure.USB_PROPS, drivemode={"value": "0", "writable": True, "enum": ["0", "1"]},
                     focusstacking={"value": "1", "writable": True, "enum": ["1", "2"]})
        _, data = self.plan("usb", props, {"drivemode": "1"})
        self.assertIn("Focus stacking", data["invalid"][0]["reason"])

    def test_wb_in_usb_movie_without_movie_exposure(self):  # cross-review 2026-11-23: USB has no exposemovie
        props = {"takemode": {"value": "movie", "writable": False, "enum": []},
                 "wbvalue": {"value": "0", "writable": True, "enum": ["0", "18"]}}
        _, data = self.plan("usb", props, {"wbvalue": "18"})
        self.assertEqual((data["invalid"], [c["prop"] for c in data["changes"]]), ([], ["wbvalue"]))

    def test_movie_exposure_by_name(self):
        props = {"takemode": {"value": "movie", "writable": True, "enum": ["movie", "A"]},
                 "exposemovie": {"value": "P", "writable": True, "enum": ["P", "A", "S", "M"]},
                 "shutspeedvalue": {"value": "1/60", "writable": True, "enum": ["1/60", "1/125"]}}
        _, data = self.plan("wifi", props, {"exposemovie": "M", "shutspeedvalue": "1/125"})
        self.assertEqual(data["invalid"], [])
        _, manual = self.plan("wifi", props, {"exposemovie": "Manual", "shutspeedvalue": "1/125"})
        self.assertNotIn("shutspeedvalue", [i["prop"] for i in manual["invalid"]])

    def test_stacking_on_in_capitals_and_off_first(self):
        props = dict(WriteSafetyAndConfigure.USB_PROPS, drivemode={"value": "0", "writable": True, "enum": ["0", "1"]},
                     focusstacking={"value": "2", "writable": True, "enum": ["1", "2"]})
        _, data = self.plan("usb", props, {"drivemode": "1", "focusstacking": " ON "})
        drive = [i for i in data["invalid"] if i["prop"] == "drivemode"]
        self.assertIn("Focus stacking", drive[0]["reason"])
        props["focusstacking"]["value"] = "1"
        _, off = self.plan("usb", props, {"drivemode": "1", "focusstacking": "2"})
        self.assertEqual([c["prop"] for c in off["changes"]], ["focusstacking", "drivemode"])

    def test_pro_m_recipe_only_with_write(self):  # "set it up right for now" by voice: no prompt picked
        def init(allow_write):
            srv = mcp_server.McpServer(FakeClient(), allow_write=allow_write)
            return srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                       "params": {"protocolVersion": "2024-11-05"}})["result"]["instructions"]
        rw = init(True)
        self.assertIn("any wish in words", rw)
        self.assertIn("apply=false", rw)
        self.assertIn("ISO fixed", rw)
        self.assertIn("aurora", rw)
        self.assertIn("better another lens", rw)  # coach verdict on the attached lens
        self.assertIn("Desert Pastel", rw)  # a look: settings plus body steps (Contrast, Saturation)
        self.assertIn("body_only", rw)
        self.assertNotIn("any wish in words", init(False))

    def test_wifi_wb_by_kelvin(self):  # Wi-Fi sends WB codes only: "6000K" for a look must still resolve
        props = dict(self.WIFI_A, wbvalue={"value": "0", "writable": True, "enum": ["0", "18", "17", "20"]},
                     colortone={"value": "natural", "writable": True, "enum": ["natural", "vivid"]})
        _, data = self.plan("wifi", props, {"wbvalue": "6000K", "colortone": "Vivid"})
        self.assertEqual(data["invalid"], [])
        self.assertEqual({c["prop"]: c["target"] for c in data["changes"]}, {"wbvalue": "17", "colortone": "vivid"})

    def test_choices_map_for_a_wish(self):
        props = dict(self.WIFI_A, wbvalue={"value": "0", "writable": True, "enum": ["0", "17"]})
        client = FakeClient(json_map={"/api/props": props})
        data = _json_payload(_call(client, "camera_settings", {"choices": True}))
        sel = data["selectable"]
        self.assertEqual(data["shooting_mode"], "A")
        self.assertIn("focalvalue", sel)
        self.assertNotIn("shutspeedvalue", sel)  # read-only in A
        self.assertNotIn("artfilter", sel)  # not in mode A
        self.assertEqual(sel["wbvalue"]["names"]["17"], "6000K")
        self.assertEqual(sel["wbvalue"]["setting"], "WB")
        self.assertTrue(any("Contrast" in b for b in data["body_only"]))

    def test_usb_art_dial_step_says_it_reads_as_p(self):
        _, data = self.plan("usb", WriteSafetyAndConfigure.USB_PROPS, {"takemode": "art"})
        self.assertIn("reads iAUTO, ART", data["manual_steps"][0])
        _, same = self.plan("usb", WriteSafetyAndConfigure.USB_PROPS, {"takemode": "aperture"})
        self.assertEqual(same["manual_steps"], [])  # label "aperture" = A: no needless dial turn

    def test_apply_after_mode_change_has_no_duplicates(self):
        mcp_server.MODE_SETTLE = 0  # no 0.8 s wait in the test
        props_m = dict(self.WIFI_A, takemode={"value": "M", "writable": True, "enum": ["A", "M"]},
                       shutspeedvalue={"value": "1/250", "writable": True, "enum": ["1/250", "15"]})
        client = FakeClient(json_map={"/api/status": {"type": "wifi", "allow_write": True}, "/api/props": self.WIFI_A},
                            allow_write=True)
        client.post_hook = lambda path, payload: client.json_map.update({"/api/props": props_m}) or {"ok": True}
        data = _json_payload(_call(client, "camera_configure",
                                   {"settings": {"takemode": "M", "shutspeedvalue": "15", "focalvalue": "4.0"},
                                    "apply": True}, allow_write=True))
        self.assertTrue(data["applied"])
        self.assertEqual([u["prop"] for u in data["unchanged"]], ["focalvalue"])
        self.assertEqual(data["pending"], [])
        self.assertEqual([c["prop"] for c in data["applied_changes"]], ["takemode", "shutspeedvalue"])

    def test_aperture_written_without_decimal(self):
        entry = {"enum": ["5.6", "8.0", "11.0"], "writable": True}
        self.assertEqual(mcp_server._resolve_setting_value(entry, "f/8"), "8.0")
        self.assertEqual(mcp_server._resolve_setting_value(entry, "11"), "11.0")
        self.assertIsNone(mcp_server._resolve_setting_value(entry, "f/9"))

    def test_card_date_readable(self):  # values seen on the E-M1 2026-11-23 (EXIF 10:50:13)
        self.assertEqual(mcp_server._dos_datetime(23927, 22086), "2026-11-23 10:50:12")
        self.assertIsNone(mcp_server._dos_datetime(None, 0))

    def test_bad_prompt_argument_and_internal_error_keep_the_session(self):
        srv = mcp_server.McpServer(FakeClient(), allow_write=False)
        ok = srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "prompts/get",
                                 "params": {"name": "setup_for_scene", "arguments": {"scene": 5}}})
        self.assertIn("result", ok)
        with mock.patch.object(srv, "_dispatch", side_effect=AttributeError("boom")), \
                mock.patch("sys.stderr"):
            err = srv.handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        self.assertEqual(err["error"]["code"], -32603)
        self.assertEqual(srv.handle_message({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"], {})


class PromptsStatsAndLenses(unittest.TestCase):
    def test_prompts_list_and_get_reflect_write_mode(self):
        ro = mcp_server.McpServer(FakeClient(), allow_write=False)
        init = ro.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertIn("prompts", init["result"]["capabilities"])
        plist = ro.handle_message({"jsonrpc": "2.0", "id": 2, "method": "prompts/list"})["result"]["prompts"]
        self.assertEqual([p["name"] for p in plist], ["setup_for_scene", "check_composition", "aurora_session", "night_series", "critique_last_shot"])

        p_ro = ro.handle_message({"jsonrpc": "2.0", "id": 3, "method": "prompts/get",
                                  "params": {"name": "setup_for_scene", "arguments": {"scene": "stars"}}})["result"]
        self.assertIn("read-only", p_ro["messages"][0]["content"]["text"].lower())

        rw = mcp_server.McpServer(FakeClient(), allow_write=True)
        p_rw = rw.handle_message({"jsonrpc": "2.0", "id": 4, "method": "prompts/get",
                                  "params": {"name": "setup_for_scene", "arguments": {"scene": "sunset"}}})["result"]
        self.assertIn("camera_configure", p_rw["messages"][0]["content"]["text"])

        missing = ro.handle_message({"jsonrpc": "2.0", "id": 5, "method": "prompts/get",
                                     "params": {"name": "setup_for_scene", "arguments": {}}})
        self.assertEqual(missing["error"]["code"], -32602)

    @unittest.skipUnless(HAVE_PIL, "needs numpy and Pillow")
    def test_image_stats_measures_clipping_and_median(self):
        import numpy as np
        from PIL import Image
        arr = np.full((64, 64), 100, dtype=np.uint8)
        arr[:8, :] = 255   # 12.5% bright highlights
        arr[-8:, :] = 0    # 12.5% crushed shadows
        buf = io.BytesIO()
        Image.fromarray(arr).save(buf, format="JPEG", quality=95)
        st = mcp_server.image_stats(buf.getvalue())
        self.assertIsNotNone(st)
        self.assertGreater(st["clipped_highlights_pct"], 8.0)
        self.assertGreater(st["crushed_shadows_pct"], 8.0)
        self.assertAlmostEqual(st["median_luma"], 100.0, delta=5.0)

    def test_my_lenses_included_in_camera_status(self):
        client = FakeClient(json_map={
            "/api/app": {"app": "em1-capture", "version": __version__, "allow_write": False},
            "/api/status": mcp_server.ApiError("Not connected", status=409),
            "/api/connections": {"connected": None, "usb": False, "wifi": False},
        })
        res = _call(client, "camera_status", lenses=["M.12-40mm F2.8", "M.45mm F1.8"])
        data = _json_payload(res)
        self.assertEqual(data["my_lenses"], ["M.12-40mm F2.8", "M.45mm F1.8"])


class SafetyTiersAndFlags(unittest.TestCase):
    """Safety tiers: read-only -> --allow-write -> --allow-shutter / --allow-erase."""

    def _tool_names(self, **flags):
        srv = mcp_server.McpServer(FakeClient(), **flags)
        return [t["name"] for t in srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]]

    def test_tool_lists_per_tier_and_write_prerequisite(self):
        ro = ["camera_status", "camera_settings", "live_view_frame", "list_card_images", "last_picture"]
        rw = ro + ["camera_configure", "camera_focus", "live_view", "playback", "astro_session", "app_control"]
        self.assertEqual(self._tool_names(), ro)
        # Shutter / erase without allow_write must NOT unlock write, shutter, or erase tools
        self.assertEqual(self._tool_names(allow_shutter=True, allow_erase=True), ro)
        self.assertEqual(self._tool_names(allow_write=True), rw)
        self.assertEqual(self._tool_names(allow_write=True, allow_shutter=True), rw + ["camera_shoot"])
        self.assertEqual(self._tool_names(allow_write=True, allow_erase=True), rw + ["card_erase"])
        self.assertEqual(self._tool_names(allow_write=True, allow_shutter=True, allow_erase=True),
                         rw + ["camera_shoot", "card_erase"])

    def test_cli_rejects_shutter_or_erase_without_write(self):
        for argv in (["--allow-shutter"], ["--allow-erase"]):
            with self.subTest(argv=argv), mock.patch("sys.stderr", new=io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    mcp_server.main(argv)
                self.assertEqual(cm.exception.code, 2)

    def test_initialize_instructions_match_tiers(self):
        srv = mcp_server.McpServer(FakeClient(), allow_write=True, allow_shutter=True, allow_erase=True)
        instr = srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
        self.assertIn("camera_shoot", instr)
        self.assertIn("card_erase", instr)


class FocusAndLiveViewTools(unittest.TestCase):
    AREA = {"x0": 59, "x1": 1221, "y0": 103, "y1": 857, "w": 1280, "h": 960}

    def test_af_field_corners_and_centre(self):
        info = {"area": self.AREA}
        self.assertEqual(mcp_server._af_field(info, 0.5, 0.5), 41)
        self.assertEqual(mcp_server._af_field(info, 0.0, 0.0), 1)
        self.assertEqual(mcp_server._af_field(info, 1.0, 1.0), 81)
        self.assertEqual(mcp_server._af_field(info, 1.0, 0.0), 9)
        self.assertEqual(mcp_server._af_field(info, 0.0, 1.0), 73)

    def test_usb_focus_uses_focus_ok_and_blocks_point_in_all_targets(self):
        # All Targets + x/y -> clear error
        c_all = FakeClient(json_map={
            "/api/status": {"type": "usb", "allow_write": True},
            "/api/afarea": {"mode": 33024, "field": 41, "area": self.AREA},
        }, allow_write=True)
        res = _call(c_all, "camera_focus", {"x": 0.5, "y": 0.5}, allow_write=True)
        self.assertTrue(res["isError"])
        self.assertEqual(c_all.posts, [])

        # Single Target + x/y -> focus_ok=True wins even if last_af is None
        c_ok = FakeClient(json_map={
            "/api/status": {"type": "usb", "allow_write": True},
            "/api/afarea": {"mode": 33025, "field": 41, "area": self.AREA},
        }, allow_write=True)
        c_ok.post_hook = lambda p, b: {"mode": 33025, "field": b["field"], "last_af": None, "focus_ok": True}
        data = _json_payload(_call(c_ok, "camera_focus", {"x": 0.5, "y": 0.5, "confirm": True}, allow_write=True))
        self.assertTrue(data["in_focus"])
        self.assertEqual(data["field"], 41)
        self.assertEqual(data["af_area"], "Single Target")
        self.assertEqual(c_ok.posts, [("/api/afarea", {"field": 41})])

    def test_focus_changes_are_dry_run_until_confirm(self):
        client = FakeClient(json_map={
            "/api/status": {"type": "usb", "allow_write": True, "features": ["loupe"]},
            "/api/state": {"live": True, "loupe": True},
            "/api/props": {"takemode": {"value": "M"}, "focusmode": {"value": "32769"}},
            "/api/afarea": {"mode": 33025, "field": 41, "area": self.AREA},
        }, allow_write=True)
        for args in ({}, {"x": 0.5, "y": 0.5}, {"af_area": "group"}, {"mf": "near"}, {"star_af": "start"},
                     {"loupe": "on"}, {"loupe": "move", "direction": "up"}, {"mf": "far", "confirm": "yes"}):
            with self.subTest(args=args):
                data = _json_payload(_call(client, "camera_focus", args, allow_write=True))
                self.assertTrue(data["dry_run"])
                self.assertIn("confirm=true", data["next_step"])
        self.assertEqual(client.posts, [])
        data = _json_payload(_call(client, "camera_focus", {"star_af": "start", "zoom": False}, allow_write=True))
        self.assertIn("zoom=false", data["next_step"])  # JSON values, not Python reprs
        # Star AF stop and loupe off run at once
        for args in ({"star_af": "stop"}, {"loupe": "off"}):
            _call(client, "camera_focus", args, allow_write=True)
        self.assertEqual([p for p, _ in client.posts], ["/api/staraf", "/api/loupe"])

    def test_camera_state_changes_are_dry_run_until_confirm(self):
        client = FakeClient(json_map={
            "/api/status": {"type": "usb", "allow_write": True, "features": ["lvsize"]},
            "/api/state": {"live": False},
        }, allow_write=True)
        for tool, args in (("live_view", {"action": "start"}), ("playback", {"action": "enter"}),
                           ("playback", {"action": "exit"}), ("app_control", {"action": "connect", "connection": "wifi"}),
                           ("app_control", {"action": "refresh"})):
            with self.subTest(tool=tool, args=args):
                data = _json_payload(_call(client, tool, args, allow_write=True))
                self.assertTrue(data["dry_run"])
                self.assertIn("confirm=true", data["next_step"])
        self.assertEqual(client.posts, [])
        _call(client, "live_view", {"action": "stop"}, allow_write=True)
        self.assertEqual(client.posts, [("/api/liveview", {"action": "stop"})])

    def test_movie_mode_and_focus_stacking_gates(self):
        client = FakeClient(json_map={
            "/api/status": {"type": "usb", "allow_write": True, "features": ["loupe"]},
            "/api/state": {"live": True, "loupe": True},
            "/api/props": {"takemode": {"value": "movie"}, "focusmode": {"value": "32769"},
                           "shutspeedvalue": {"value": "60"}},
        }, allow_write=True)
        for tool, args in (("camera_focus", {"mf": "near"}), ("camera_focus", {"loupe": "on"}),
                           ("camera_focus", {"loupe": "move", "direction": "up"}),
                           ("camera_shoot", {"action": "shot"}), ("camera_shoot", {"action": "half_press"})):
            with self.subTest(tool=tool, args=args):
                self.assertTrue(_call(client, tool, args, allow_write=True, allow_shutter=True)["isError"])
        client.json_map["/api/props"] = {"takemode": {"value": "M"}, "shutspeedvalue": {"value": "livebulb"},
                                         "focusstacking": {"value": "1"}}
        res = _call(client, "camera_shoot", {"action": "long_exposure", "step": "start"},
                    allow_write=True, allow_shutter=True)
        self.assertTrue(res["isError"])
        self.assertIn("Focus Stacking", res["content"][0]["text"])
        self.assertEqual(client.posts, [])

    def test_wifi_movie_needs_movie_mode(self):
        client = FakeClient(json_map={
            "/api/status": {"type": "wifi", "allow_write": True},
            "/api/props": {"takemode": {"value": "P"}, "shutspeedvalue": {"value": "250"}},
            "/api/state": {"busy": False},
        }, allow_write=True)
        res = _call(client, "camera_shoot", {"action": "movie", "step": "start"}, allow_write=True, allow_shutter=True)
        self.assertTrue(res["isError"])
        client.json_map["/api/props"]["takemode"] = {"value": "movie"}
        data = _json_payload(_call(client, "camera_shoot", {"action": "movie", "step": "start"},
                                   allow_write=True, allow_shutter=True))
        self.assertTrue(data["dry_run"])
        self.assertEqual(client.posts, [])

    def test_wifi_focus_uses_last_af_and_rejects_usb_only_controls(self):
        client = FakeClient(json_map={
            "/api/status": {"type": "wifi", "allow_write": True},
            "/api/afarea": {"mode": 33025, "field": 41, "area": self.AREA},
        }, allow_write=True)
        client.post_hook = lambda p, b: {"mode": 33025, "field": 41, "last_af": {"x": 640, "y": 480}}
        data = _json_payload(_call(client, "camera_focus", {"confirm": True}, allow_write=True))
        self.assertTrue(data["in_focus"])
        self.assertEqual(client.posts, [("/api/afarea", {"field": 41})])

        for args in ({"mf": "near"}, {"af_area": "single"}, {"star_af": "start"}, {"loupe": "on"}):
            with self.subTest(args=args):
                res = _call(client, "camera_focus", args, allow_write=True)
                self.assertTrue(res["isError"])

    def test_usb_af_area_mf_star_af_loupe_and_live_view(self):
        client = FakeClient(json_map={
            "/api/status": {"type": "usb", "allow_write": True, "features": ["lvsize", "loupe"]},
            "/api/state": {"live": True, "loupe": True},
            "/api/props": {"takemode": {"value": "M"}, "focusmode": {"value": "32769"}},
            "/api/afarea": {"mode": 33025, "field": 41, "area": self.AREA},
            "/api/staraf": {"running": True, "phase": "coarse", "hfr": 2.4},
        }, allow_write=True)

        # AF area mode + point
        _call(client, "camera_focus", {"af_area": "small", "x": 0.5, "y": 0.5, "confirm": True}, allow_write=True)
        # MF step
        _call(client, "camera_focus", {"mf": "far", "step": 2, "confirm": True}, allow_write=True)
        # Star AF start / status / stop
        _call(client, "camera_focus", {"star_af": "start", "x": 0.4, "y": 0.6, "priority": "accuracy", "confirm": True}, allow_write=True)
        st = _json_payload(_call(client, "camera_focus", {"star_af": "status"}, allow_write=True))
        self.assertTrue(st["star_af"]["running"])
        _call(client, "camera_focus", {"star_af": "stop"}, allow_write=True)
        # Loupe on / move / off
        _call(client, "camera_focus", {"loupe": "on", "ratio": 10, "x": 0.5, "y": 0.5, "confirm": True}, allow_write=True)
        _call(client, "camera_focus", {"loupe": "move", "direction": "right", "confirm": True}, allow_write=True)
        _call(client, "camera_focus", {"loupe": "off"}, allow_write=True)
        # Live view start with size & stop
        _call(client, "live_view", {"action": "start", "size": "1024x0768", "confirm": True}, allow_write=True)
        _call(client, "live_view", {"action": "stop"}, allow_write=True)

        self.assertEqual(client.posts, [
            ("/api/afarea", {"mode": 33027, "field": 41}),
            ("/api/mfdrive", {"direction": "far", "step": 2}),
            ("/api/staraf", {"action": "start", "zoom": True, "boost": True, "priority": "accuracy", "x": 0.4, "y": 0.6}),
            ("/api/staraf", {"action": "stop"}),
            ("/api/loupe", {"on": True, "ratio": 10, "x": 0.5, "y": 0.5}),
            ("/api/loupe", {"move": "right"}),
            ("/api/loupe", {"on": False}),
            ("/api/liveview", {"action": "start", "lvqty": "1024x0768"}),
            ("/api/liveview", {"action": "stop"}),
        ])

        # Star AF refused in Movie mode
        client.json_map["/api/props"] = {"takemode": {"value": "movie"}, "focusmode": {"value": "32769"}}
        self.assertTrue(_call(client, "camera_focus", {"star_af": "start"}, allow_write=True)["isError"])
        # MF refused in S-AF; AF refused in MF
        client.json_map["/api/props"] = {"takemode": {"value": "M"}, "focusmode": {"value": "2"}}
        self.assertTrue(_call(client, "camera_focus", {"mf": "near"}, allow_write=True)["isError"])
        client.json_map["/api/props"] = {"takemode": {"value": "M"}, "focusmode": {"value": "1"}}
        self.assertTrue(_call(client, "camera_focus", {"x": 0.5, "y": 0.5}, allow_write=True)["isError"])
        # USB focus_ok=False/None never falls back to stale last_af
        client.json_map["/api/props"] = {"takemode": {"value": "M"}, "focusmode": {"value": "2"}}
        client.post_hook = lambda p, b: {"mode": 33025, "field": 41, "last_af": {"x": 640, "y": 480}, "focus_ok": False}
        self.assertFalse(_json_payload(_call(client, "camera_focus", {"x": 0.5, "y": 0.5, "confirm": True}, allow_write=True))["in_focus"])
        # Busy (indexing / star_af.running) blocks focus; play blocks live_view start; missing lvsize blocks size
        client.json_map["/api/state"] = {"live": True, "indexing": True}
        self.assertTrue(_call(client, "camera_focus", {"x": 0.5, "y": 0.5}, allow_write=True)["isError"])
        client.json_map["/api/state"] = {"live": False, "play": True}
        self.assertTrue(_call(client, "live_view", {"action": "start"}, allow_write=True)["isError"])
        client.json_map["/api/state"] = {"live": False}
        client.json_map["/api/status"] = {"type": "usb", "allow_write": True, "features": []}
        self.assertTrue(_call(client, "live_view", {"action": "start", "size": "1280x0960"}, allow_write=True)["isError"])


class PlaybackAndAppControlTools(unittest.TestCase):
    def test_playback_actions_and_read_sources(self):
        client = FakeClient(json_map={
            "/api/local": [{"name": "PB220001.JPG", "size": 1234, "mtime": 100.0}],
            "/api/shareorder": ["/DCIM/100OLYMP/PB220001.JPG"],
            "/api/movlength": {"seconds": 12.5},
        }, allow_write=True)

        loc = _json_payload(_call(client, "list_card_images", {"source": "local"}))
        self.assertEqual(loc["source"], "local")
        self.assertEqual(loc["total"], 1)

        so = _json_payload(_call(client, "list_card_images", {"source": "share_order"}))
        self.assertEqual(so["images"], ["/DCIM/100OLYMP/PB220001.JPG"])
        client.json_map["/api/state"] = {"play": False}
        self.assertTrue(_call(client, "list_card_images", {"source": "share_order"})["isError"])
        client.json_map.pop("/api/state")

        mov = _json_payload(_call(client, "last_picture", {"path": "/DCIM/100OLYMP/P1010001.MOV", "preview": "none"}))
        self.assertEqual(mov["movie_seconds"], 12.5)

        _call(client, "playback", {"action": "enter", "confirm": True}, allow_write=True)
        _call(client, "playback", {"action": "exit", "confirm": True}, allow_write=True)
        _call(client, "playback", {"action": "download", "path": "/DCIM/100OLYMP/PB220001.JPG"}, allow_write=True)
        _call(client, "playback", {"action": "hsl", "name": "PB220001.JPG", "profile": "Claudra 800"}, allow_write=True)
        _call(client, "playback", {"action": "hsl_auto", "enabled": True, "preset": "CineStill 800T"}, allow_write=True)
        _call(client, "playback", {"action": "open_workspace", "name": "PB220001.JPG"}, allow_write=True)
        self.assertEqual(client.posts, [
            ("/api/playback", {"action": "enter"}),
            ("/api/playback", {"action": "leave"}),
            ("/api/download", {"path": "/DCIM/100OLYMP/PB220001.JPG"}),
            ("/api/hsl", {"name": "PB220001.JPG", "profile": "Claudra 800", "tiff": False}),
            ("/api/hslauto", {"enabled": True, "preset": "CineStill 800T"}),
            ("/api/open", {"name": "PB220001.JPG"}),
        ])
        client.posts.clear()
        _call(client, "playback", {"action": "hsl_auto", "enabled": True, "preset": "Teal & orange", "intensity": 0.7, "auto_bright": True}, allow_write=True)
        self.assertEqual(client.posts, [
            ("/api/hslauto", {"enabled": True, "preset": "Teal & orange", "intensity": 0.7, "auto_bright": True}),
        ])
        self.assertTrue(_call(client, "playback", {"action": "hsl_auto", "enabled": True, "intensity": 1.5}, allow_write=True)["isError"])
        self.assertTrue(_call(client, "playback", {"action": "hsl_auto", "enabled": True, "auto_bright": "yes"}, allow_write=True)["isError"])
        # Path traversal in capture name is rejected
        self.assertTrue(_call(client, "playback", {"action": "open_workspace", "name": "../secret.jpg"}, allow_write=True)["isError"])

    def test_app_control_confirm_gates_and_save_config(self):
        client = FakeClient(json_map={
            "/api/status": {"type": "wifi", "model": "E-M1", "allow_write": True},
            "/api/savecfg": {"dir": "", "scheme": "original", "prefix": ""},
        }, allow_write=True)

        # disconnect & poweroff dry-run by default (string "true" also rejected)
        d1 = _json_payload(_call(client, "app_control", {"action": "disconnect", "confirm": "true"}, allow_write=True))
        self.assertTrue(d1["dry_run"])
        d2 = _json_payload(_call(client, "app_control", {"action": "poweroff"}, allow_write=True))
        self.assertTrue(d2["dry_run"])
        self.assertEqual(client.posts, [])

        # save_config with explicit None keeps existing dir
        client.json_map["/api/savecfg"] = {"dir": "/tmp/photos", "scheme": "original", "prefix": ""}
        _call(client, "app_control", {"action": "save_config", "dir": None, "scheme": "datetime"}, allow_write=True)
        self.assertEqual(client.posts[-1], ("/api/savecfg", {"dir": "/tmp/photos", "scheme": "datetime", "prefix": ""}))
        client.posts.clear()
        client.json_map["/api/savecfg"] = {"dir": "", "scheme": "original", "prefix": ""}

        # refresh refused on Wi-Fi
        self.assertTrue(_call(client, "app_control", {"action": "refresh"}, allow_write=True)["isError"])

        # Confirmed actions + connect + transfer + save_config partial merge
        _call(client, "app_control", {"action": "connect", "connection": "usb", "confirm": True}, allow_write=True)
        _call(client, "app_control", {"action": "transfer", "target": "both"}, allow_write=True)
        _call(client, "app_control", {"action": "save_config", "scheme": "prefix", "prefix": "astro_"}, allow_write=True)
        _call(client, "app_control", {"action": "disconnect", "confirm": True}, allow_write=True)
        _call(client, "app_control", {"action": "poweroff", "confirm": True}, allow_write=True)
        self.assertEqual(client.posts, [
            ("/api/connect", {"type": "usb"}),
            ("/api/transfer", {"target": "both"}),
            ("/api/savecfg", {"dir": "", "scheme": "prefix", "prefix": "astro_"}),
            ("/api/disconnect", {}),
            ("/api/poweroff", {}),
        ])


class ShutterAndEraseTools(unittest.TestCase):
    PROPS_A = {
        "takemode": {"value": "A"},
        "shutspeedvalue": {"value": "1/250"},
        "focalvalue": {"value": "4.0"},
        "isospeedvalue": {"value": "200"},
        "drivemode": {"value": "normal"},
        "expcomp": {"value": "0.0", "writable": True,
                    "enum": ["-1.0", "-0.7", "-0.3", "0.0", "+0.3", "+0.7", "+1.0"]},
    }

    def _client(self, conn="usb", props=None, state=None, allow_write_srv=True):
        return FakeClient(json_map={
            "/api/status": {"type": conn, "allow_write": allow_write_srv},
            "/api/props": props or self.PROPS_A,
            "/api/state": state or {"busy": False, "stage": 0, "job": {"running": False}, "card": True},
            "/api/lastshot": {"path": "/DCIM/100OLYMP/PB220001.JPG"},
            "/api/images": [{"path": "/DCIM/100OLYMP/PB220001.JPG"}],
            "/api/shareorder": ["/DCIM/100OLYMP/PB220001.JPG"],
        }, allow_write=True, allow_shutter=True, allow_erase=True)

    def test_single_shot_dry_run_strict_confirm_and_new_files_diff(self):
        client = self._client(conn="usb")
        dry = _json_payload(_call(client, "camera_shoot", {"confirm": "true"}, allow_write=True, allow_shutter=True))
        self.assertTrue(dry["dry_run"])
        self.assertEqual(client.posts, [])

        def on_post(path, payload):
            if path == "/api/shoot":
                client.json_map["/api/lastshot"] = {"path": "/DCIM/100OLYMP/PB220002.JPG"}
            return {"ok": True, "saved": []}
        client.post_hook = on_post
        with mock.patch("omcap.mcp_server.time.sleep") as slp:
            taken = _json_payload(_call(client, "camera_shoot", {"self_timer": 2, "confirm": True},
                                        allow_write=True, allow_shutter=True))
        slp.assert_called_once_with(2)
        self.assertTrue(taken["taken"])
        self.assertEqual(taken["new_files"], ["/DCIM/100OLYMP/PB220002.JPG"])

        # Wi-Fi pre-shot card-list failure does not dump existing card into new_files
        wifi = self._client(conn="wifi")
        wifi.json_map["/api/images"] = mcp_server.ApiError("timeout", status=502)
        wres = _json_payload(_call(wifi, "camera_shoot", {"confirm": True}, allow_write=True, allow_shutter=True))
        self.assertEqual(wres["new_files"], [])
        self.assertIn("note", wres)

        # Wi-Fi post-shot retries when the card updates after a short delay
        wifi2 = self._client(conn="wifi")
        seq_lists = [
            [{"path": "/DCIM/100OLYMP/PB220001.JPG"}],  # before
            [{"path": "/DCIM/100OLYMP/PB220001.JPG"}],  # attempt 0 (card still writing)
            [{"path": "/DCIM/100OLYMP/PB220002.JPG"}, {"path": "/DCIM/100OLYMP/PB220001.JPG"}],  # attempt 1
        ]
        orig_get = wifi2.get_json
        def fake_get(path, query=None, timeout=None):
            if path == "/api/images" and query == {"newest": "1"}:
                return seq_lists.pop(0)
            return orig_get(path, query=query, timeout=timeout)
        wifi2.get_json = fake_get
        with mock.patch("omcap.mcp_server.time.sleep") as slp_w:
            wres2 = _json_payload(_call(wifi2, "camera_shoot", {"confirm": True}, allow_write=True, allow_shutter=True))
        self.assertEqual(wres2["new_files"], ["/DCIM/100OLYMP/PB220002.JPG"])
        slp_w.assert_called_once_with(1.5)

        # Read-only server refuses before sleeping or starting a job
        ro_srv = self._client(conn="usb", allow_write_srv=False)
        with mock.patch("omcap.mcp_server.time.sleep") as slp2:
            self.assertTrue(_call(ro_srv, "camera_shoot", {"self_timer": 5, "confirm": True},
                                  allow_write=True, allow_shutter=True)["isError"])
            self.assertTrue(_call(ro_srv, "camera_shoot", {"action": "interval", "count": 3, "seconds": 5, "confirm": True},
                                  allow_write=True, allow_shutter=True)["isError"])
        slp2.assert_not_called()
        self.assertEqual(ro_srv.posts, [])

    def test_stop_job_also_ends_running_long_exposure(self):
        client = self._client(state={"busy": False, "take": 12.5})
        out = _json_payload(_call(client, "camera_shoot", {"action": "stop_job"}, allow_write=True, allow_shutter=True))
        self.assertEqual(out["stopped"], "job")
        self.assertEqual(out["long_exposure"], "stopped")
        self.assertEqual(client.posts, [("/api/job/stop", {}), ("/api/take", {"action": "stop"})])
        idle = self._client(state={"busy": False, "take": None})
        out = _json_payload(_call(idle, "camera_shoot", {"action": "stop_job"}, allow_write=True, allow_shutter=True))
        self.assertNotIn("long_exposure", out)
        self.assertEqual(idle.posts, [("/api/job/stop", {})])

    def test_long_exposure_interval_bracket_movie_and_stop(self):
        # Bracket dry-run & confirm in A mode
        client = self._client()
        bdry = _json_payload(_call(client, "camera_shoot", {"action": "bracket", "frames": 3, "ev_step": 2},
                                   allow_write=True, allow_shutter=True))
        self.assertTrue(bdry["dry_run"])
        self.assertEqual(bdry["will_run_bracket"]["ev_sequence"], ["-0.7", "0.0", "+0.7"])
        self.assertEqual(client.posts, [])
        _call(client, "camera_shoot", {"action": "bracket", "frames": 3, "ev_step": 2, "confirm": True},
              allow_write=True, allow_shutter=True)

        # Interval dry-run & confirm
        idry = _json_payload(_call(client, "camera_shoot", {"action": "interval", "count": 10, "seconds": 5},
                                   allow_write=True, allow_shutter=True))
        self.assertEqual(idry["will_run_interval"]["estimated_total_s"], 45.0)
        _call(client, "camera_shoot", {"action": "interval", "count": 10, "seconds": 5, "confirm": True},
              allow_write=True, allow_shutter=True)

        # Stop job & half_press release run immediately without confirm
        _call(client, "camera_shoot", {"action": "stop_job"}, allow_write=True, allow_shutter=True)
        _call(client, "camera_shoot", {"action": "half_press", "step": "press", "confirm": True},
              allow_write=True, allow_shutter=True)
        _call(client, "camera_shoot", {"action": "half_press", "step": "release"},
              allow_write=True, allow_shutter=True)

        # Movie start (confirm) & stop (immediate when recording)
        _call(client, "camera_shoot", {"action": "movie", "step": "start", "confirm": True},
              allow_write=True, allow_shutter=True)
        client.json_map["/api/state"] = {"busy": False, "movie": 3.2}
        _call(client, "camera_shoot", {"action": "movie", "step": "stop"},
              allow_write=True, allow_shutter=True)

        self.assertEqual(client.posts, [
            ("/api/bracket", {"frames": 3, "step": 2}),
            ("/api/interval", {"count": 10, "seconds": 5.0}),
            ("/api/job/stop", {}),
            ("/api/shutter", {"stage": 1}),
            ("/api/shutter", {"stage": 0}),
            ("/api/movie", {"action": "start"}),
            ("/api/movie", {"action": "stop"}),
        ])

        # Mode / card / stacking / Wi-Fi prepare guards
        wifi_lc = self._client(conn="wifi", props={"takemode": {"value": "M"}, "shutspeedvalue": {"value": "livecomp"}})
        self.assertTrue(_call(wifi_lc, "camera_shoot", {"action": "long_exposure", "step": "prepare", "confirm": True},
                              allow_write=True, allow_shutter=True)["isError"])
        usb_stack = self._client(conn="usb", props=dict(self.PROPS_A, focusstacking={"value": "1"}))
        self.assertTrue(_call(usb_stack, "camera_shoot", {"action": "bracket", "frames": 3, "ev_step": 1},
                              allow_write=True, allow_shutter=True)["isError"])
        self.assertTrue(_call(usb_stack, "camera_shoot", {"action": "movie", "step": "start"},
                              allow_write=True, allow_shutter=True)["isError"])
        usb_nocard = self._client(conn="usb", state={"busy": False, "card": False})
        self.assertTrue(_call(usb_nocard, "camera_shoot", {"action": "movie", "step": "start"},
                              allow_write=True, allow_shutter=True)["isError"])
        usb_iauto = self._client(conn="usb", props=dict(self.PROPS_A, takemode={"value": "iAuto"}))
        self.assertTrue(_call(usb_iauto, "camera_shoot", {"action": "interval", "count": 5, "seconds": 5},
                              allow_write=True, allow_shutter=True)["isError"])
        usb_mv = self._client(conn="usb", props=dict(self.PROPS_A, takemode={"value": "movie"}))
        self.assertTrue(_call(usb_mv, "camera_shoot", {"action": "shot", "self_timer": 2},
                              allow_write=True, allow_shutter=True)["isError"])

        # Long exposure gated to M + LONG_SHUTTER
        self.assertTrue(_call(client, "camera_shoot", {"action": "long_exposure", "step": "start", "confirm": True},
                              allow_write=True, allow_shutter=True)["isError"])
        c_lc = self._client(props={"takemode": {"value": "M"}, "shutspeedvalue": {"value": "livecomp"}})
        self.assertTrue(_call(c_lc, "camera_shoot", {"action": "shot"}, allow_write=True, allow_shutter=True)["isError"])
        _call(c_lc, "camera_shoot", {"action": "long_exposure", "step": "prepare", "confirm": True},
              allow_write=True, allow_shutter=True)
        _call(c_lc, "camera_shoot", {"action": "long_exposure", "step": "start", "confirm": True},
              allow_write=True, allow_shutter=True)
        _call(c_lc, "camera_shoot", {"action": "long_exposure", "step": "stop"},
              allow_write=True, allow_shutter=True)
        self.assertEqual(c_lc.posts, [
            ("/api/take", {"action": "prepare"}),
            ("/api/take", {"action": "start"}),
            ("/api/take", {"action": "stop"}),
        ])

    def test_card_erase_and_share_order_clear(self):
        usb = self._client(conn="usb")
        paths = ["/DCIM/100OLYMP/PB220001.JPG", "/DCIM/100OLYMP/PB220001.ORF"]
        dry = _json_payload(_call(usb, "card_erase", {"paths": paths}, allow_write=True, allow_erase=True))
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["paths"], paths)
        self.assertEqual(usb.posts, [])
        usb.post_hook = lambda p, b: {"erased": paths, "failed": []}
        done = _json_payload(_call(usb, "card_erase", {"paths": paths, "confirm": True}, allow_write=True, allow_erase=True))
        self.assertEqual(done["erased"], paths)
        self.assertTrue(_call(usb, "card_erase", {"action": "clear_share_order"}, allow_write=True, allow_erase=True)["isError"])

        wifi = self._client(conn="wifi")
        self.assertTrue(_call(wifi, "card_erase", {"paths": paths}, allow_write=True, allow_erase=True)["isError"])
        so_dry = _json_payload(_call(wifi, "card_erase", {"action": "clear_share_order"}, allow_write=True, allow_erase=True))
        self.assertEqual(so_dry["marked_count"], 1)
        _call(wifi, "card_erase", {"action": "clear_share_order", "confirm": True}, allow_write=True, allow_erase=True)
        self.assertEqual(wifi.posts, [("/api/shareorder/clear", {})])


if __name__ == "__main__":
    unittest.main()
