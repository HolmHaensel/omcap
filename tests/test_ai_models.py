"""AI model download (REQ-F58): pinned SHA-256, no partial files, https only, nothing starts by itself."""
import hashlib
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from omcap import ai_models

BLOB = b"onnx-test-bytes" * 5000


class _H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = BLOB if self.path == "/ok" else BLOB + b"x"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class TestAiModels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def model(self, path="/ok", sha=None, size=None):
        return {"id": "t", "file": "t.onnx", "label": "T", "license": "x", "url": self.base + path,
                "sha256": sha or hashlib.sha256(BLOB).hexdigest(), "size": size or len(BLOB)}

    def test_download_ok_checks_hash_and_leaves_no_part_file(self):
        with tempfile.TemporaryDirectory() as d:
            ai_models._cancel.clear()
            ai_models.fetch(self.model(), d, allow_insecure=True)
            self.assertEqual(sorted(os.listdir(d)), ["t.onnx"])
            self.assertEqual(open(os.path.join(d, "t.onnx"), "rb").read(), BLOB)
            self.assertEqual(ai_models._state["t"]["state"], "done")

    def test_wrong_hash_is_deleted(self):
        with tempfile.TemporaryDirectory() as d:
            ai_models._cancel.clear()
            with self.assertRaises(ValueError):
                ai_models.fetch(self.model(sha="0" * 64), d, allow_insecure=True)
            self.assertEqual(os.listdir(d), [])
            self.assertEqual(ai_models._state["t"]["state"], "error")

    def test_larger_than_expected_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            ai_models._cancel.clear()
            with self.assertRaises(ValueError):
                ai_models.fetch(self.model(path="/big"), d, allow_insecure=True)
            self.assertEqual(os.listdir(d), [])

    def test_plain_http_is_refused_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                ai_models.fetch(self.model(), d)
            self.assertEqual(os.listdir(d), [])

    def test_cancel_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            ai_models._cancel.set()
            try:
                with self.assertRaises(InterruptedError):
                    ai_models.fetch(self.model(), d, allow_insecure=True)
            finally:
                ai_models._cancel.clear()
            self.assertEqual(os.listdir(d), [])
            self.assertEqual(ai_models._state["t"]["state"], "cancelled")

    def test_pinned_catalog_is_https_with_sha256(self):
        for m in ai_models.MODELS:
            self.assertTrue(m["url"].startswith("https://"))
            self.assertEqual(len(m["sha256"]), 64)
            self.assertGreater(m["size"], 1_000_000)

    def test_listing_and_start_skip_installed_models(self):
        with tempfile.TemporaryDirectory() as d:
            m = self.model()
            with mock.patch.object(ai_models, "MODELS", (m,)):
                self.assertFalse(ai_models.listing([d])[0]["installed"])
                open(os.path.join(d, "t.onnx"), "wb").close()
                self.assertTrue(ai_models.listing([d])[0]["installed"])
                with mock.patch.object(ai_models, "fetch") as f:
                    ai_models.start(["t"], d, [d])   # already there: nothing is fetched
                    time.sleep(0.1)
                    f.assert_not_called()
                with self.assertRaises(ValueError):
                    ai_models.start(["nope"], d, [d])


if __name__ == "__main__":
    unittest.main()
