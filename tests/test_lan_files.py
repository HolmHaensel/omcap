"""Phone over --lan: save folder chosen only on the computer; only pictures are served (REQ-F47)."""
import os
import tempfile
import unittest

import omcap.server as server


class LanFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.old = (dict(server.save_cfg), server.CAPTURES, server.SETTINGS_FILE, server.HSL_OUT, server.AI_OUT)
        server.CAPTURES = os.path.join(self.tmp, "captures")
        server.HSL_OUT = os.path.join(self.tmp, "out-hsl")
        server.AI_OUT = os.path.join(self.tmp, "out-ai")
        server.SETTINGS_FILE = os.path.join(self.tmp, "omcap-settings.json")
        for d in (server.CAPTURES, server.HSL_OUT, server.AI_OUT):
            os.makedirs(d)
        server.save_cfg.update(dir="", scheme="original", prefix="")
        self.secret = os.path.join(self.tmp, "secret")
        os.makedirs(self.secret)
        with open(os.path.join(self.secret, "id_ed25519"), "w") as f:
            f.write("key")

    def tearDown(self):
        server.save_cfg.clear()
        server.save_cfg.update(self.old[0])
        server.CAPTURES, server.SETTINGS_FILE, server.HSL_OUT, server.AI_OUT = self.old[1:]

    def handler(self, ip):
        h = server.Handler.__new__(server.Handler)
        h.client_address = (ip, 50000)
        return h

    def test_phone_cannot_change_folder(self):
        with self.assertRaises(server.Forbidden):
            self.handler("192.168.1.20")._action("/api/savecfg", {"dir": self.secret, "scheme": "original"})
        self.assertEqual(server.save_cfg["dir"], "")

    def test_phone_keeps_folder_and_sets_naming(self):
        res = self.handler("192.168.1.20")._action("/api/savecfg", {"dir": "", "scheme": "datetime"})
        self.assertEqual(res["cfg"]["scheme"], "datetime")

    def test_computer_changes_folder(self):
        d = os.path.join(self.tmp, "shots")
        self.handler("127.0.0.1")._action("/api/savecfg", {"dir": d, "scheme": "original"})
        self.assertEqual(server.save_cfg["dir"], d)
        with self.assertRaises(server.Forbidden):  # and the phone cannot set it back to the default
            self.handler("192.168.1.20")._action("/api/savecfg", {"dir": "", "scheme": "original"})

    def test_only_pictures_are_served(self):
        server.save_cfg["dir"] = self.secret
        with self.assertRaises(KeyError):
            server.capture_path("id_ed25519")
        for name in ("my_looks.json", "notes.txt"):
            for folder, fn in ((server.HSL_OUT, server.hsl_out_path), (server.AI_OUT, server.ai_out_path)):
                with open(os.path.join(folder, name), "w") as f:
                    f.write("x")
                with self.assertRaises(KeyError):
                    fn(name)
        with open(os.path.join(self.secret, "P1.JPG"), "wb") as f:
            f.write(b"x")
        self.assertEqual(server.capture_path("P1.JPG"), os.path.join(self.secret, "P1.JPG"))

    def test_symlink_refused(self):
        target = os.path.join(self.secret, "id_ed25519")
        os.symlink(target, os.path.join(server.CAPTURES, "PB1.JPG"))
        with self.assertRaises(KeyError):
            server.capture_path("PB1.JPG")
        with self.assertRaises(KeyError):
            server.capture_path("../secret/id_ed25519")


if __name__ == "__main__":
    unittest.main()
