"""Core HTTP server lifecycle, concurrency, live-frame, feature parity, props_rev, and MCP activity (no camera)."""
import json
import shutil
import socket
import subprocess
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from omcap import liveview, mcp_server, server, usb_camera
from tests.helpers import ServerTestCase, free_port, read_html, test_server


# feature: (USB, Wi-Fi). A new flag must be added here, with the reason why one connection lacks it.
PARITY = {
    "liveview": (True, True), "af_area": (True, True), "stages": (True, True), "scp": (True, True),
    "time_lapse": (True, True), "ae_bkt": (True, True), "movie": (True, True), "long": (True, True),
    "playback": (True, True), "transfer": (True, True), "star_af": (True, True),
    "af_modes": (True, False),     # AF target mode d00c (All/Single/Small/Group) over PTP; no Wi-Fi command
    "mf_drive": (True, False),     # PTP 0x9487, no Wi-Fi command
    "erase": (True, False),        # card erase over PTP only
    "loupe": (True, False),        # camera Zoom AF over PTP; Wi-Fi zooms on the screen (REQ-F55)
    "lvsize": (False, True),       # USB adds it per camera when libgphoto2 can set the size (test_usb_camera)
    "share_order": (False, True),  # Wi-Fi share order CGI
    "poweroff": (False, True),     # Wi-Fi turn-off CGI
    "focus_tone": (False, True),   # tone after Wi-Fi tap AF
    "power_zoom": (False, True),   # Wi-Fi exec_takemisc ctrlzoom; E-M1 I has no USB 0x948D OpticalZoomDrive (REQ-F22)
    "rotate": (False, True),       # portrait live view (REQ-F32); USB adds it for the own PTP layer (reads d057)
}


class FeatureParity(unittest.TestCase):
    """USB/Wi-Fi parity of the feature flags in one table (the page shows a control only where its flag is set)."""

    def test_table_matches_both_connections(self):
        self.assertEqual(set(usb_camera.FEATURES), {f for f, (u, _) in PARITY.items() if u})
        self.assertEqual(set(server.WIFI_FEATURES), {f for f, (_, w) in PARITY.items() if w})


class ConnectOnce(ServerTestCase):
    """POST /api/connect twice at once: one connection, the second waits for it."""

    def test_two_requests_one_connection(self):
        calls, answers = [], []

        def fake_connect(kind):
            calls.append(kind)
            time.sleep(0.3)  # connecting takes a while
            server.cam, server.conn_type = object(), kind

        def post():
            req = urllib.request.Request(self.url("/api/connect"), json.dumps({"type": "usb"}).encode(),
                                         {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as r:
                answers.append(json.loads(r.read()))

        old = server.cam, server.conn_type
        try:
            with mock.patch.object(server, "connect", side_effect=fake_connect):
                threads = [threading.Thread(target=post) for _ in range(2)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(5)
            self.assertEqual(calls, ["usb"])
            self.assertEqual([a.get("type") for a in answers], ["usb", "usb"])
        finally:
            server.cam, server.conn_type = old


class StayOff(ServerTestCase):
    """After Disconnect no open page connects by itself until somebody connects again."""

    def post(self, path, body):
        req = urllib.request.Request(self.url(path), json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.load(r)

    def test_set_by_disconnect_and_cleared_by_connect(self):
        with mock.patch.dict(server.stay_off, on=False), mock.patch.object(server, "connect") as connect, \
                mock.patch.object(server, "disconnect"), mock.patch.object(server, "conn_type", None), \
                mock.patch.object(server, "wifi_name", return_value="E-M1"), \
                mock.patch.object(server.usb_camera, "detect_name", return_value=None):
            self.assertFalse(server.connections()["stay_off"])
            self.post("/api/disconnect", {})
            self.assertTrue(server.connections()["stay_off"])
            connect.side_effect = server.CameraError("no answer")
            with self.assertRaises(urllib.error.HTTPError):
                self.post("/api/connect", {"type": "wifi"})
            self.assertTrue(server.connections()["stay_off"])  # a failed connect changes nothing
            connect.side_effect = None
            self.post("/api/connect", {"type": "wifi"})
            self.assertFalse(server.connections()["stay_off"])


class _VanishingCam:
    """Camera whose connection is dropped by a parallel disconnect during the first call."""
    features = []
    allow_write = False

    def props(self):
        server.cam = None
        return server.cam.props()  # what a handler reading the global again would hit


class DisconnectRace(ServerTestCase):
    """A disconnect in parallel to a request gives 409 (not 500); ext_info while the UDP loop counts."""

    def test_get_409(self):
        with mock.patch.object(server, "cam", _VanishingCam()):
            with self.assertRaises(urllib.error.HTTPError) as c:
                urllib.request.urlopen(self.url("/api/props"), timeout=5)
        self.assertEqual(c.exception.code, 409)

    def test_post_409(self):
        class Gone:
            def __getattr__(self, name):
                server.cam = None
                raise AttributeError(name)
        req = urllib.request.Request(self.url("/api/poweroff"), data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        with mock.patch.object(server, "cam", Gone()), mock.patch.object(server, "conn_type", "wifi"):
            with self.assertRaises(urllib.error.HTTPError) as c:
                urllib.request.urlopen(req, timeout=5)
        self.assertEqual(c.exception.code, 409)

    def test_ext_info_while_counting(self):
        lv = liveview.LiveView(0)
        stop = threading.Event()

        def count():
            n = 0
            while not stop.is_set():
                n += 1
                with lv.cond:
                    for fid in range(n % 50, n % 50 + 20):
                        lv.ext_seen[fid] = lv.ext_seen.get(fid, 0) + 1
        t = threading.Thread(target=count)
        t.start()
        try:
            for _ in range(300):
                lv.ext_info()  # raised "dictionary changed size during iteration" without the copy under the lock
        finally:
            stop.set()
            t.join()


class QuitTest(unittest.TestCase):
    """POST /api/quit: disconnects, answers, then stops the server."""

    def _quit(self, disconnect_error=None):
        with test_server() as (httpd, host, _port, thread):
            old = server.http_server
            server.http_server = httpd
            try:
                with mock.patch.object(server, "disconnect", side_effect=disconnect_error) as disc:
                    req = urllib.request.Request("http://%s/api/quit" % host, b"{}",
                                                 {"Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=5) as r:
                        self.assertTrue(json.loads(r.read())["ok"])
                    thread.join(5)
                    self.assertFalse(thread.is_alive())
                    disc.assert_called_once_with()
            finally:
                server.http_server = old

    def test_quit_disconnects_and_shuts_down(self):
        self._quit()

    def test_quit_stops_even_if_disconnect_fails(self):
        self._quit(server.CameraError("USB: gone"))

    def test_gone_client_is_no_error(self):
        # a cancelled live frame request or a reload closes the socket before the answer (REQ-Q13)
        for err in (BrokenPipeError, ConnectionResetError):
            h = server.Handler.__new__(server.Handler)
            with mock.patch.object(server.BaseHTTPRequestHandler, "handle_one_request", side_effect=err):
                h.handle_one_request()
            self.assertTrue(h.close_connection)

    def test_foreign_origin_is_refused(self):
        h = server.Handler.__new__(server.Handler)
        h.headers = {"Host": "127.0.0.1:1", "Origin": "http://evil.example"}
        self.assertFalse(h._trusted())


class StartTest(unittest.TestCase):
    """Start behaviour: already-running detection and the /api/app probe."""

    def test_no_app_on_free_port(self):
        self.assertIsNone(server.running_app(free_port(), timeout=0.5))

    def test_detects_running_app_and_does_not_start_twice(self):
        with test_server() as (_httpd, _host, port, _thread):
            info = server.running_app(port)
            self.assertEqual(info["app"], server.APP_ID)
            with mock.patch("webbrowser.open") as wb:
                self.assertEqual(server.main(["--port", str(port), "--no-browser"]), 0)
                wb.assert_not_called()
            with mock.patch("webbrowser.open") as wb:
                self.assertEqual(server.main(["--port", str(port)]), 0)
                wb.assert_called_once_with("http://127.0.0.1:%d/" % port)

    def test_foreign_program_on_port(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            port = s.getsockname()[1]
            with mock.patch.object(server, "running_app", return_value=None):
                self.assertEqual(server.main(["--port", str(port), "--no-browser"]), 1)


class _FakeLive:
    def __init__(self, seq, frame):
        self.seq, self.frame = seq, frame

    def wait_frame(self, last_seq, timeout=3.0):
        return self.seq, self.frame, (0, 0)


class LiveFrame(ServerTestCase):
    """GET /live.jpg: next live frame after a sequence number, 204 if none."""

    def get(self, seq):
        with urllib.request.urlopen(self.url("/live.jpg?seq=%d" % seq), timeout=5) as r:
            return r.status, r.headers.get("X-Seq"), r.read()

    def test_new_frame(self):
        with mock.patch.object(server, "live", _FakeLive(7, b"\xff\xd8jpg\xff\xd9")), \
                mock.patch.object(server, "cam", object()):
            self.assertEqual(self.get(6), (200, "7", b"\xff\xd8jpg\xff\xd9"))

    def test_no_new_frame(self):
        with mock.patch.object(server, "live", _FakeLive(7, b"\xff\xd8jpg\xff\xd9")), \
                mock.patch.object(server, "cam", object()):
            self.assertEqual(self.get(7)[0], 204)


class PropsRev(unittest.TestCase):
    """Settings changed by another client (MCP) reach the page via props_rev in /api/state."""

    def test_state_carries_props_rev(self):
        class Stub:
            stage, lvqty = 0, "0320x0240"

            def __getattr__(self, n):
                return None

        class Live:
            running, age = False, 0
        old = (server.cam, server.live, server.conn_type, server.state["props_rev"])
        server.cam, server.live, server.conn_type = Stub(), Live(), "wifi"
        try:
            server.state["props_rev"] = 7
            self.assertEqual(server.public_state()["props_rev"], 7)
        finally:
            server.cam, server.live, server.conn_type, server.state["props_rev"] = old

    def test_page_looks_at_props_rev(self):
        self.assertIn("propsRevSeen(st.props_rev)", read_html())

    @unittest.skipUnless(shutil.which("osascript"), "needs the JavaScript engine of macOS (osascript)")
    def test_page_reloads_settings_on_change(self):
        html = read_html()
        fn = html[html.index("function propsRevSeen("):]
        fn = fn[:fn.index("\n}\n") + 3]
        code = """var propsRev,st={stage:0},ringDrag=false,document={activeElement:null},lastProps=null,loads=0,out=[];
        function setTimeout(f){f()} function props(){loads++;return {then:function(f){f()}}}
        function flashChanged(){} function loadAf(){}
        %s
        function look(rev){var n=loads;propsRevSeen(rev);out.push(loads-n)}
        look(1); look(1); look(2);                    // first look, unchanged, changed while idle
        st.job={running:true}; look(3); st.job=null;  // busy: waits
        st.play=true; look(3); st.play=false;         // Playback: waits
        ringDrag=true; look(3); ringDrag=false;       // ring drag: waits
        document.activeElement={matches:function(){return true}}; look(3); document.activeElement=null;  // list open
        look(3);                                      // idle again: reloads once
        JSON.stringify(out)""" % fn
        r = subprocess.run(["osascript", "-l", "JavaScript", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.strip()), [0, 0, 1, 0, 0, 0, 0, 1])

    def test_remote_changes_flash(self):
        html = read_html()
        self.assertIn("props().then(()=>flashChanged(old))", html)
        self.assertIn("#props label.remote", html)

    def test_set_prop_counts_up(self):
        h = server.Handler.__new__(server.Handler)
        old = (server.cam, server.conn_type, server.state["props_rev"])
        server.cam, server.conn_type, server.state["props_rev"] = mock.MagicMock(), "wifi", 0
        try:
            with mock.patch.object(server, "ensure_idle"), mock.patch.object(server, "set_af_area"), \
                    mock.patch.object(server, "af_area", return_value={}):
                h._action("/api/set", {"prop": "isospeedvalue", "value": "200"})
                self.assertEqual(server.state["props_rev"], 1)
                h._action("/api/afarea", {"mode": "single"})  # AF mode / MF also shows in the settings
                self.assertEqual(server.state["props_rev"], 2)
        finally:
            server.cam, server.conn_type, server.state["props_rev"] = old


class McpActivity(unittest.TestCase):
    """The user follows on the page what the MCP server does: its POSTs are marked and listed in /api/state."""

    def setUp(self):
        saved = (server.state["mcp_n"], list(server.state["mcp_log"]))
        self.addCleanup(lambda: server.state.update(mcp_n=saved[0], mcp_log=saved[1]))
        server.state.update(mcp_n=0, mcp_log=[])

    def test_note_keeps_last_ten_with_small_scalar_body(self):
        for i in range(12):
            server.note_mcp("/api/set?x=1", {"prop": "isospeedvalue", "value": str(i), "blob": "x" * 99, "d": {}})
        log = server.state["mcp_log"]
        self.assertEqual(server.state["mcp_n"], 12)
        self.assertEqual([e["n"] for e in log], list(range(3, 13)))
        self.assertEqual(log[-1]["path"], "/api/set")
        self.assertEqual(log[-1]["body"], {"prop": "isospeedvalue", "value": "11"})

    def test_error_is_kept_short(self):
        server.note_mcp("/api/afarea", {"field": 37}, "x" * 300)
        self.assertEqual(len(server.state["mcp_log"][0]["error"]), 120)

    def test_note_wakes_waiting_pages(self):
        got = []

        def wait():
            with server.mcp_lock:
                got.append(server.mcp_lock.wait_for(lambda: server.state["mcp_n"] != 0, timeout=2))
        t = threading.Thread(target=wait)
        t.start()
        time.sleep(0.1)
        t0 = time.monotonic()
        server.note_mcp("/api/set", {"prop": "isospeedvalue", "value": "400"})
        t.join()
        self.assertEqual(got, [True])
        self.assertLess(time.monotonic() - t0, 0.5)  # at once, not after the timeout

    def test_mcp_client_marks_its_posts(self):
        seen = {}

        class Opener:
            def open(self, req, timeout=None):
                seen.update(req.header_items())
                raise OSError("stop here")
        c = mcp_server.HttpClient(allow_write=True)
        c._opener = Opener()
        with self.assertRaises(Exception):
            c.post_json("/api/set", {"prop": "isospeedvalue", "value": "400"})
        self.assertEqual(seen.get("X-client"), "mcp")

    def test_page_shows_and_activates_the_control(self):
        html = read_html()
        for needle in ("mcpSeen(st.mcp_n,st.mcp_log)", 'id="mcpBox"', "function mcpActive(e)",
                       "b.dataset.mode=o", "/api/mcpwait?after="):
            self.assertIn(needle, html)


if __name__ == "__main__":
    unittest.main()
