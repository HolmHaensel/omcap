"""Shared offline test helpers: web HTML path/reader and local HTTP test server."""
import contextlib
import functools
import socket
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from omcap import server

HTML_PATH = Path(__file__).resolve().parent.parent / "omcap" / "web" / "index.html"


@functools.lru_cache(maxsize=1)
def read_html():
    return HTML_PATH.read_text(encoding="utf-8")


class FakeTime:
    """Stands in for the `time` module of one omcap module: every look at the clock lets `step` seconds pass."""

    def __init__(self, step=0.05):
        self.now, self.step = 1000.0, step

    def monotonic(self):
        self.now += self.step
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def __getattr__(self, name):
        return getattr(time, name)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def test_server(handler_cls=None):
    """Run omcap.server.Handler on an ephemeral localhost port and clean up reliably."""
    port = free_port()
    host = "127.0.0.1:%d" % port
    server.allowed_hosts.add(host)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler_cls or server.Handler)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield httpd, host, port, thread
    finally:
        httpd.shutdown()
        httpd.server_close()
        server.allowed_hosts.discard(host)


class ServerTestCase(unittest.TestCase):
    """Base TestCase that starts a local ThreadingHTTPServer for omcap.server.Handler."""

    def setUp(self):
        super().setUp()
        self._srv_cm = test_server()
        self.httpd, self.host, self.port, self._srv_thread = self._srv_cm.__enter__()
        self.addCleanup(self._srv_cm.__exit__, None, None, None)

    def url(self, path):
        return "http://%s%s" % (self.host, path)
