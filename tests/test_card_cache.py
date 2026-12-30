"""Card list saved on the computer per connection type (instant start, REQ-F27)."""
import os
import tempfile
import unittest

from omcap import server


class CardCache(unittest.TestCase):
    def test_roundtrip_per_connection(self):
        old = server.PREVIEW_CACHE
        with tempfile.TemporaryDirectory() as d:
            server.PREVIEW_CACHE = os.path.join(d, "cache", "previews")
            try:
                self.assertIsNone(server.card_cache("wifi"))
                imgs = [{"path": "/DCIM/100OLYMP/P1.JPG", "size": 1, "date": 1, "time": 1}]
                server.card_cache("wifi", imgs)
                self.assertEqual(server.card_cache("wifi"), imgs)
                self.assertIsNone(server.card_cache("usb"))  # USB paths differ
            finally:
                server.PREVIEW_CACHE = old



class NewestFolderOnly(unittest.TestCase):
    """Wi-Fi after a shot: only the newest folder is read and merged into the saved list."""

    def test_merge(self):
        def e(folder, name, t):
            return {"dir": "/DCIM/" + folder, "name": name, "path": "/DCIM/%s/%s" % (folder, name),
                    "size": 1, "isdir": False, "date": 1, "time": t}
        read = []

        class Cam:
            def listdir(self, d):
                return [{"name": "108_PANA", "isdir": True}, {"name": "111OLYMP", "isdir": True}]

            def images(self, root):
                read.append(root)
                return [e("111OLYMP", "P2.JPG", 2), e("111OLYMP", "P3.JPG", 3)]
        old = server.PREVIEW_CACHE, server.cam
        with tempfile.TemporaryDirectory() as d:
            server.PREVIEW_CACHE, server.cam = os.path.join(d, "cache", "previews"), Cam()
            try:
                server.card_cache("wifi", [e("111OLYMP", "P2.JPG", 2), e("108_PANA", "P1.JPG", 1)])
                imgs = server.wifi_images_newest()
                self.assertEqual(read, ["/DCIM/111OLYMP"])
                self.assertEqual([x["name"] for x in imgs], ["P3.JPG", "P2.JPG", "P1.JPG"])
                self.assertEqual(server.card_cache("wifi"), imgs)
            finally:
                server.PREVIEW_CACHE, server.cam = old


class GuessNew(unittest.TestCase):
    """Wi-Fi: the next picture is asked by its DCF name instead of reading the folder."""

    def run_guess(self, exists, before="/DCIM/111OLYMP/PB122211.JPG", ready_after=0):
        from omcap.camera import CameraError
        asked = []

        class Cam:
            def thumbnail(self, path):
                asked.append(path)
                if path in exists and len(asked) > ready_after:
                    return b"\xff\xd8thumb"
                raise CameraError("404", code=404)
        old = server.cam
        server.cam = Cam()
        try:
            return server.wifi_guess_new(before), asked
        finally:
            server.cam = old

    def test_next_number(self):
        hit, asked = self.run_guess({"/DCIM/111OLYMP/PB122212.JPG"})
        self.assertEqual(hit[0], "/DCIM/111OLYMP/PB122212.JPG")
        self.assertEqual(len(asked), 1)

    def test_waits_while_writing(self):
        hit, asked = self.run_guess({"/DCIM/111OLYMP/PB122212.JPG"}, ready_after=2)
        self.assertEqual(asked, ["/DCIM/111OLYMP/PB122212.JPG"] * 3)

    def test_other_prefix(self):
        hit, _ = self.run_guess({"/DCIM/111OLYMP/_B122212.JPG"})
        self.assertEqual(hit[0], "/DCIM/111OLYMP/_B122212.JPG")

    def test_no_guess(self):
        self.assertEqual(self.run_guess(set(), before="/DCIM/111OLYMP/PB129999.JPG")[0], None)
        self.assertEqual(self.run_guess(set(), before=None)[0], None)
        hit, asked = self.run_guess(set())
        self.assertIsNone(hit)
        self.assertLess(len(asked), 25)  # bounded: misses cost 1.2 s each on the camera


class LiveStartRetry(unittest.TestCase):
    """Wi-Fi: startliveview right after switch_cammode may answer 520 for a moment."""

    def run_start(self, fails, age=None):
        from omcap.camera import CameraError

        class Cam:
            calls = 0

            def start_liveview(self, port):
                Cam.calls += 1
                if Cam.calls <= fails:
                    raise CameraError("HTTP Error 520", code=520)

        class Live:
            def start(self):
                pass
        Live.age = age
        saved = server.cam, server.live, server.conn_type, server.time.sleep
        server.cam, server.live, server.conn_type, server.time.sleep = Cam(), Live(), "wifi", lambda s: None
        try:
            server.start_live()
        finally:
            server.cam, server.live, server.conn_type, server.time.sleep = saved
        return Cam.calls

    def test_retries_then_ok(self):
        self.assertEqual(self.run_start(2), 3)

    def test_frames_already_arrive(self):
        self.assertEqual(self.run_start(9, age=0.1), 1)

    def test_gives_up(self):
        from omcap.camera import CameraError
        with self.assertRaises(CameraError):
            self.run_start(9)


class UsbRefreshAndTakeStop(unittest.TestCase):
    """USB card index refresh, last_shot update on /api/images, and /api/take stop."""

    def test_usb_refresh_images_reloads_index_and_clears_cache(self):
        from omcap.usb_camera import UsbCamera
        refreshed = []
        holds = []
        cam = UsbCamera.__new__(UsbCamera)
        cam._files = {"/old.JPG": {"path": "/old.JPG"}}
        cam._pending = ["/pending.JPG"]
        cam._hold_add = lambda d: holds.append(d)
        cam._call = lambda fn, *a, **kw: fn(*a, **kw)

        class _C:
            def refresh_index(self):
                refreshed.append(True)

        cam._c = _C()
        cam.refresh_images()
        self.assertEqual(refreshed, [True])
        self.assertEqual(holds, [1, -1])
        self.assertIsNone(cam._files)
        self.assertEqual(cam._pending, [])

    def test_usb_refresh_images_is_noop_on_libgphoto2(self):
        from omcap.usb_camera import UsbCamera
        holds = []
        cam = UsbCamera.__new__(UsbCamera)
        cam._files = {"/old.JPG": {"path": "/old.JPG"}}
        cam._pending = ["/pending.JPG"]
        cam._hold_add = lambda d: holds.append(d)
        cam._c = object()  # no refresh_index method
        cam.refresh_images()
        self.assertEqual(holds, [])
        self.assertEqual(cam._files, {"/old.JPG": {"path": "/old.JPG"}})
        self.assertEqual(cam._pending, ["/pending.JPG"])

    def test_ptp_gphoto_refresh_index_reloads_card_index(self):
        from omcap import ptp_gphoto
        loaded_with = []
        c = ptp_gphoto.Camera.__new__(ptp_gphoto.Camera)
        fake_ptp = object()
        c._cam = lambda: fake_ptp

        class _Idx:
            def load(self, cam):
                loaded_with.append(cam)

        c._index = _Idx()
        c.refresh_index()
        self.assertEqual(loaded_with, [fake_ptp])

    def test_usb_take_start_clears_stale_new_files(self):
        from omcap.usb_camera import UsbCamera
        cam = UsbCamera.__new__(UsbCamera)
        cam._new_files = ["/stale.JPG"]
        cam._pre_release = lambda: None
        cam._is_bulb = lambda: False
        cam._pulse = lambda: None
        cam.take_start()
        self.assertEqual(cam._new_files, [])

    def test_usb_take_prepare_and_stop_pause_liveview_and_wait_second_format(self):
        from omcap.usb_camera import UsbCamera, SECOND_FORMAT_WAIT
        holds = []
        ev_calls = []
        cam = UsbCamera.__new__(UsbCamera)
        cam._take_t0 = 100.0
        cam._direct_wait = False
        cam.shooting = cam.allow_write = True
        cam._new_files = []
        cam._hold_add = lambda d: holds.append(d)
        cam._is_bulb = lambda: False
        cam._pulse = lambda: None

        def fake_events(sec, stop=None):
            ev_calls.append((sec, stop))
            if len(ev_calls) == 1:
                cam._new_files.append("/store_00010001/DCIM/100OLYMP/PC060068.JPG")

        cam._events = fake_events
        cam.stage, cam._shutter = 0, lambda step: None
        cam.take_prepare()
        self.assertEqual(holds, [1, -1])
        holds.clear()
        cam.take_stop()
        self.assertEqual(holds, [1, -1])
        self.assertEqual(len(ev_calls), 2)
        self.assertEqual(ev_calls[1], (SECOND_FORMAT_WAIT, None))

    def test_api_images_usb_refreshes_and_updates_last_shot(self):
        import http.client
        import json
        import threading
        from http.server import ThreadingHTTPServer

        refreshed = []

        class _UsbCam:
            usb = True

            def refresh_images(self):
                refreshed.append(True)

            def images(self, root):
                # Ascending order with identical 2s FAT timestamp: DCF tie-breaker must still pick PC060074.JPG first
                return [
                    {"path": "/store_00010001/DCIM/100OLYMP/PC060048.JPG", "dir": "/store_00010001/DCIM/100OLYMP",
                     "name": "PC060048.JPG", "size": 10, "date": 2, "time": 2},
                    {"path": "/store_00010001/DCIM/100OLYMP/PC060074.JPG", "dir": "/store_00010001/DCIM/100OLYMP",
                     "name": "PC060074.JPG", "size": 10, "date": 2, "time": 2},
                ]

        old = (server.cam, server.conn_type, server.PREVIEW_CACHE,
               server.state["last_shot"], server.state["last_shot_jpeg"], set(server.allowed_hosts))
        with tempfile.TemporaryDirectory() as d:
            server.cam, server.conn_type = _UsbCam(), "usb"
            server.PREVIEW_CACHE = os.path.join(d, "cache", "previews")
            server.state["last_shot"] = "/store_00010001/DCIM/100OLYMP/PC060048.JPG"
            server.state["last_shot_jpeg"] = None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
            port = srv.server_address[1]
            server.allowed_hosts.add("127.0.0.1:%d" % port)
            t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            t.start()
            try:
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                c.request("GET", "/api/images")
                r = c.getresponse()
                data = json.loads(r.read().decode("utf-8"))
                c.close()
                self.assertEqual(r.status, 200)
                self.assertEqual(refreshed, [True])
                self.assertEqual(data[0]["name"], "PC060074.JPG")
                self.assertEqual(server.state["last_shot"], "/store_00010001/DCIM/100OLYMP/PC060074.JPG")
            finally:
                srv.shutdown()
                srv.server_close()
                server.cam, server.conn_type, server.PREVIEW_CACHE, server.state["last_shot"], server.state["last_shot_jpeg"], ah = old
                server.allowed_hosts.clear()
                server.allowed_hosts.update(ah)

    def test_api_take_stop_usb_remembers_new_files(self):
        import http.client
        import json
        import threading
        from http.server import ThreadingHTTPServer

        class _UsbCam:
            usb = True

            def take_stop(self):
                pass

            def refresh_card(self):
                return True

            def take_new_files(self):
                return [
                    "/store_00010001/DCIM/100OLYMP/PC060068.ORF",
                    "/store_00010001/DCIM/100OLYMP/PC060068.JPG",
                ]

            def take_direct_files(self):
                return []

        old = (server.cam, server.conn_type, server.state["take"], server.state["transfer"],
               server.state["last_shot"], server.state["last_shot_jpeg"], server.save_capture, set(server.allowed_hosts))
        saved_paths = []
        server.cam, server.conn_type = _UsbCam(), "usb"
        server.state["take"] = 1.0
        server.state["transfer"] = "both"
        server.state["last_shot"] = None
        server.state["last_shot_jpeg"] = None
        server.save_capture = lambda p, *a, **kw: saved_paths.append(p)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        port = srv.server_address[1]
        server.allowed_hosts.add("127.0.0.1:%d" % port)
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        t.start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("POST", "/api/take", json.dumps({"action": "stop"}).encode("utf-8"),
                      {"Content-Type": "application/json"})
            r = c.getresponse()
            data = json.loads(r.read().decode("utf-8"))
            c.close()
            self.assertEqual(r.status, 200)
            self.assertEqual(data["new_files"], [
                "/store_00010001/DCIM/100OLYMP/PC060068.ORF",
                "/store_00010001/DCIM/100OLYMP/PC060068.JPG",
            ])
            self.assertEqual(server.state["last_shot"], "/store_00010001/DCIM/100OLYMP/PC060068.JPG")
            self.assertEqual(saved_paths, [
                "/store_00010001/DCIM/100OLYMP/PC060068.ORF",
                "/store_00010001/DCIM/100OLYMP/PC060068.JPG",
            ])
        finally:
            srv.shutdown()
            srv.server_close()
            server.cam, server.conn_type, server.state["take"], server.state["transfer"], server.state["last_shot"], server.state["last_shot_jpeg"], server.save_capture, ah = old
            server.allowed_hosts.clear()
            server.allowed_hosts.update(ah)

    def test_second_take_stop_while_stopping_does_not_press_again(self):
        import http.client
        import json
        import threading
        from http.server import ThreadingHTTPServer
        calls = []

        class _Cam:
            def take_stop(self):
                calls.append(1)

        old = (server.cam, server.conn_type, server.state.get("take_stopping"), set(server.allowed_hosts))
        server.cam, server.conn_type = _Cam(), "usb"
        server.state["take_stopping"] = True
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        port = srv.server_address[1]
        server.allowed_hosts.add("127.0.0.1:%d" % port)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("POST", "/api/take", json.dumps({"action": "stop"}).encode("utf-8"),
                      {"Content-Type": "application/json"})
            r = c.getresponse()
            data = json.loads(r.read().decode("utf-8"))
            c.close()
            self.assertEqual(r.status, 200)
            self.assertTrue(data.get("stopping"))
            self.assertEqual(calls, [])
        finally:
            srv.shutdown()
            srv.server_close()
            server.cam, server.conn_type, server.state["take_stopping"], ah = old
            server.allowed_hosts.clear()
            server.allowed_hosts.update(ah)



class WifiTakeStop(unittest.TestCase):
    def test_wifi_take_stop_opens_the_noise_reduction_window(self):
        import http.client
        import json
        import threading
        from http.server import ThreadingHTTPServer

        class _Cam:
            def take_stop(self):
                pass

        old = (server.cam, server.conn_type, server.state["take"], server.wifi_watch["fast_until"], set(server.allowed_hosts))
        server.cam, server.conn_type = _Cam(), "wifi"
        server.state["take"] = server.time.time() - 5.0
        server.wifi_watch["fast_until"] = 0.0
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        port = srv.server_address[1]
        server.allowed_hosts.add("127.0.0.1:%d" % port)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("POST", "/api/take", json.dumps({"action": "stop"}).encode("utf-8"),
                      {"Content-Type": "application/json"})
            self.assertEqual(c.getresponse().status, 200)
            c.close()
            window = server.wifi_watch["fast_until"] - server.time.monotonic()
            self.assertGreater(window, 8.0 + 5.0 * 1.2 - 1.0)  # 8 s + 1.2 x exposure
            self.assertLess(window, 8.0 + 5.0 * 1.2 + 1.0)
            self.assertIsNone(server.state["take"])
        finally:
            srv.shutdown()
            srv.server_close()
            server.cam, server.conn_type, server.state["take"], server.wifi_watch["fast_until"], ah = old
            server.allowed_hosts.clear()
            server.allowed_hosts.update(ah)


if __name__ == "__main__":
    unittest.main()
