"""Offline tests for REQ-F57 Open with ... (OM Workspace install default + remembered workflow)."""
import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

from omcap import server
from tests.helpers import HTML_PATH


class TestOpenWith(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig = (
            server.CAPTURES, server.SETTINGS_FILE, dict(server.save_cfg),
            dict(server.open_app_cfg), server.lan.copy(), set(server.allowed_hosts),
        )
        server.CAPTURES = os.path.join(self.tmp.name, "captures")
        os.makedirs(server.CAPTURES, exist_ok=True)
        with open(os.path.join(server.CAPTURES, "PB010001.ORF"), "wb") as f:
            f.write(b"II*\x00fakeorf")
        server.SETTINGS_FILE = os.path.join(self.tmp.name, "omcap-settings.json")
        server.save_cfg.update({"dir": "", "scheme": "original", "prefix": ""})
        server.open_app_cfg["id"] = None
        server.lan.update({"key": None, "url": None})
        self.fake_apps = [
            {"id": "om_workspace", "name": "OM Workspace", "target": "/Applications/OM Workspace.app"},
            {"id": "topaz_photo", "name": "Topaz Photo", "target": "/Applications/Topaz Photo.app"},
            {"id": "photomator", "name": "Photomator", "target": "/Applications/Photomator.app"},
        ]
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.srv.server_address[1]
        server.allowed_hosts.add("127.0.0.1:%d" % self.port)
        self.t = threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.t.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        server.CAPTURES, server.SETTINGS_FILE, sc, oa, ln, ah = self._orig
        server.save_cfg.clear(); server.save_cfg.update(sc)
        server.open_app_cfg.clear(); server.open_app_cfg.update(oa)
        server.lan.clear(); server.lan.update(ln)
        server.allowed_hosts.clear(); server.allowed_hosts.update(ah)
        self.tmp.cleanup()

    def _post(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        raw = json.dumps(body).encode("utf-8")
        c.request("POST", path, raw, {"Content-Type": "application/json", "X-Requested-With": "omcap"})
        r = c.getresponse()
        data = json.loads(r.read().decode("utf-8"))
        c.close()
        return r.status, data

    def test_default_prefers_om_workspace_then_first_installed(self):
        self.assertEqual(server.current_open_app(self.fake_apps), "om_workspace")
        no_om = [a for a in self.fake_apps if a["id"] != "om_workspace"]
        self.assertEqual(server.current_open_app(no_om), "topaz_photo")
        self.assertIsNone(server.current_open_app([]))

    def test_set_default_and_open_remember_workflow_without_clobbering_save_cfg(self):
        server.set_save_cfg({"dir": "", "scheme": "prefix", "prefix": "trip"})
        with mock.patch.object(server, "installed_open_apps", return_value=self.fake_apps), \
             mock.patch.object(server.subprocess, "run") as m_run, \
             mock.patch.object(server.subprocess, "Popen") as m_popen:
            code, res = self._post("/api/open", {"action": "set_default", "app": "topaz_photo"})
            self.assertEqual(code, 200)
            self.assertEqual(res["open_app"], "topaz_photo")
            # Reloading settings preserves both open_app and save_cfg
            server.open_app_cfg["id"] = None
            server.save_cfg.update({"dir": "", "scheme": "original", "prefix": ""})
            server.load_save_cfg()
            self.assertEqual(server.current_open_app(self.fake_apps), "topaz_photo")
            self.assertEqual(server.save_cfg["scheme"], "prefix")
            self.assertEqual(server.save_cfg["prefix"], "trip")
            # Backward-compatible /api/open without app uses remembered workflow
            code, res = self._post("/api/open", {"name": "PB010001.ORF"})
            self.assertEqual(code, 200)
            self.assertEqual(res["open_app"], "topaz_photo")
            self.assertEqual(res["app_name"], "Topaz Photo")
            self.assertTrue(m_run.called or m_popen.called)
            # Switching app on open remembers the new workflow
            code, res = self._post("/api/open", {"name": "PB010001.ORF", "app": "photomator"})
            self.assertEqual(code, 200)
            self.assertEqual(res["open_app"], "photomator")
            self.assertEqual(server.current_open_app(self.fake_apps), "photomator")
            # Reverse order: updating save_cfg preserves remembered open_app
            server.set_save_cfg({"dir": "", "scheme": "datetime", "prefix": ""})
            server.open_app_cfg["id"] = None
            server.load_save_cfg()
            self.assertEqual(server.current_open_app(self.fake_apps), "photomator")

    def test_windows_uses_popen_and_real_dir_detection(self):
        with tempfile.TemporaryDirectory() as appdir:
            os.makedirs(os.path.join(appdir, "Topaz Photo.app"))
            os.makedirs(os.path.join(appdir, "Adobe Photoshop 2025", "Adobe Photoshop 2025.app"))
            os.makedirs(os.path.join(appdir, "Adobe Photoshop 2027", "Adobe Photoshop 2027.app"))
            os.makedirs(os.path.join(appdir, "DxO PureRAW 6.app"))
            with mock.patch.object(server, "MAC_APP_DIRS", (appdir,)), \
                 mock.patch.object(server, "OM_WORKSPACE_DIRS", ()), \
                 mock.patch.object(server.sys, "platform", "darwin"):
                apps = server.installed_open_apps()
                by_id = {a["id"]: a["target"] for a in apps}
                self.assertEqual(set(by_id), {"topaz_photo", "photoshop", "dxo_pureraw"})
                self.assertTrue(by_id["photoshop"].endswith("Adobe Photoshop 2027.app"))
                self.assertTrue(by_id["dxo_pureraw"].endswith("DxO PureRAW 6.app"))
        with mock.patch.object(server, "installed_open_apps", return_value=self.fake_apps), \
             mock.patch.object(server.sys, "platform", "win32"), \
             mock.patch.object(server.subprocess, "Popen") as m_popen:
            code, res = self._post("/api/open", {"name": "PB010001.ORF", "app": "topaz_photo"})
            self.assertEqual(code, 200)
            self.assertEqual(res["open_app"], "topaz_photo")
            m_popen.assert_called_once()

    def test_open_succeeds_even_if_settings_write_fails(self):
        with mock.patch.object(server, "installed_open_apps", return_value=self.fake_apps), \
             mock.patch.object(server.subprocess, "run") as m_run, \
             mock.patch.object(server.subprocess, "Popen") as m_popen, \
             mock.patch.object(server, "set_open_app", side_effect=OSError("read-only")):
            code, res = self._post("/api/open", {"name": "PB010001.ORF", "app": "topaz_photo"})
            self.assertEqual(code, 200)
            self.assertEqual(res["open_app"], "topaz_photo")
            self.assertTrue(m_run.called or m_popen.called)

    def test_unknown_app_rejected_never_executes(self):
        with mock.patch.object(server, "installed_open_apps", return_value=self.fake_apps), \
             mock.patch.object(server.subprocess, "run") as m_run, \
             mock.patch.object(server.subprocess, "Popen") as m_popen:
            code, _ = self._post("/api/open", {"name": "PB010001.ORF", "app": "rm -rf /"})
            self.assertGreaterEqual(code, 400)
            code2, _ = self._post("/api/open", {"action": "set_default", "app": "evil"})
            self.assertGreaterEqual(code2, 400)
            m_run.assert_not_called()
            m_popen.assert_not_called()

    def test_remote_lan_client_forbidden(self):
        with mock.patch.object(server.Handler, "_local", return_value=False), \
             mock.patch.object(server.Handler, "_trusted", return_value=True), \
             mock.patch.object(server, "installed_open_apps", return_value=self.fake_apps):
            code, data = self._post("/api/open", {"name": "PB010001.ORF", "app": "topaz_photo"})
            self.assertEqual(code, 403)
            self.assertIn("computer", data.get("error", "").lower())
            code2, _ = self._post("/api/open", {"action": "set_default", "app": "topaz_photo"})
            self.assertEqual(code2, 403)

    def test_web_ui_has_open_with_picker_and_i18n(self):
        with open(HTML_PATH, encoding="utf-8") as f:
            html = f.read()
        for token in ('id="vWs"', 'id="vWsApp"', 'id="localWsApp"', '"view.openIn"', '"view.openWith"', '"msg.openedIn"'):
            self.assertIn(token, html)
        self.assertNotIn('"view.ws"', html)


if __name__ == "__main__":
    unittest.main()
