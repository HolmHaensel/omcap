"""Simulated E-M1 Mark I on Wi-Fi (OI.Share HTTP CGIs + RTP live view), for tests and demos.

No camera needed. Start it and point the app at it:

    python3 -m omcap.sim_wifi --port 8090
    em1-capture --host 127.0.0.1:8090 --allow-write

It answers the 23 CGIs of the E-M1 command list (protocol 2.60, `data/commandlist.xml`) with the
formats `omcap/camera.py` parses, starting from a property table read from a real E-M1
(`data/sim_desclist.xml`). Behaviour the app relies on is modelled: get_* answer 520 in mode
"shutter", exec_shutter only works there, starttake/2ndpush add a picture to the card, live view
goes as RTP/UDP to the port given in startliveview with the OPC status extension in the first packet.
Values the real camera would compute (exposure, AF) are plausible fakes, not measurements.
Writes (set_utctimediff, req_storegpsinfo, req_attachexifgps) are recorded in `SimCamera.log` so tests
can check what the app sent.
"""
import argparse
import os
import socket
import struct
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
XML_HEAD = '<?xml version="1.0"?>'
RTP_CHUNK = 1400  # payload bytes per UDP packet, like a Wi-Fi MTU


def _read(name, mode="rb"):
    with open(os.path.join(DATA, name), mode) as f:
        return f.read()


class SimError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class SimCamera:
    """State of the simulated camera. Thread-safe enough for one app and the tests."""

    def __init__(self, model="E-M1", pictures=3, frame=None):
        self.model = model
        self.mode = "play"
        self.lvqty = "0640x0480"
        self.frame = frame or _read("sim_frame.jpg")
        self.commandlist = _read("commandlist.xml")
        self.props = {}
        for d in ET.fromstring(_read("sim_desclist.xml")).iter("desc"):
            self.props[d.findtext("propname")] = {
                "attribute": d.findtext("attribute") or "get",
                "value": d.findtext("value") or "",
                "enum": (d.findtext("enum") or "").split(),
            }
        self.files = {}  # "/DCIM/100OLYMP/P1010001.JPG" -> bytes
        self.counter = 0
        self.lock = threading.Lock()
        self.log = []  # (cgi, query, body) of every write, for tests
        self.utc = None  # last set_utctimediff (utctime, diff)
        self.gps_logs = []  # bodies of req_storegpsinfo
        self.power = True
        self._lv = None  # (thread, stop event)
        for _ in range(pictures):
            self.add_picture()

    # --- card --------------------------------------------------------------
    def add_picture(self):
        with self.lock:
            self.counter += 1
            self.files["/DCIM/100OLYMP/P%07d.JPG" % (1010000 + self.counter)] = self.frame
            return self.counter

    def imglist(self, directory):
        d = directory.rstrip("/")
        stamp = "%d,%d" % ((46 << 9) | (12 << 5) | 18, (12 << 11) | (0 << 5))  # FAT date 2026-12-18, 12:00
        if d == "/DCIM":
            return "VER_100\r\n/DCIM,100OLYMP,0,16,%s\r\n" % stamp
        rows = ["VER_100"]
        for path, data in sorted(self.files.items()):
            parent, name = path.rsplit("/", 1)
            if parent == d:
                rows.append("%s,%s,%d,0,%s" % (parent, name, len(data), stamp))
        if len(rows) == 1 and d != "/DCIM/100OLYMP":
            raise SimError(404)
        return "\r\n".join(rows) + "\r\n"

    # --- CGIs --------------------------------------------------------------
    def handle(self, cgi, q, body):
        """Answer one CGI; returns (content_type, bytes) or raises SimError(http_code)."""
        if not self.power:
            raise SimError(503)
        reading = cgi.startswith("get_")
        if reading and self.mode == "shutter" and cgi != "get_commandlist":
            raise SimError(520)  # as the E-M1: no reads in mode "shutter"
        fn = getattr(self, "cgi_" + cgi, None)
        if fn is None:
            raise SimError(404)
        if not reading:
            self.log.append((cgi, dict(q), body))
        out = fn(q, body)
        if isinstance(out, tuple):
            return out
        return "text/xml", (out or "").encode("latin-1") if isinstance(out, str) else out

    def cgi_get_commandlist(self, q, body):
        return self.commandlist

    def cgi_get_connectmode(self, q, body):
        return XML_HEAD + "<connectmode>OPC</connectmode>"

    def cgi_get_caminfo(self, q, body):
        return XML_HEAD + "<caminfo><model>%s</model></caminfo>" % self.model

    def cgi_get_activate(self, q, body):
        return XML_HEAD + "<activate>enable</activate>"

    def cgi_get_gpsdivunit(self, q, body):
        return XML_HEAD + "<gpsdivunit>200</gpsdivunit>"

    def cgi_get_dcffilenum(self, q, body):
        return XML_HEAD + "<dcffilenum>%d</dcffilenum>" % (1010000 + self.counter)

    def cgi_get_unusedcapacity(self, q, body):
        return XML_HEAD + "<unusedcapacity>28907798528</unusedcapacity>"

    def cgi_get_rsvimglist(self, q, body):
        return "VER_100\r\n"

    def cgi_get_movplaytime(self, q, body):
        if self.mode != "play":
            return XML_HEAD + "<response><errorcode>1001</errorcode></response>"
        return XML_HEAD + "<playtime>0:00:10</playtime>"

    def cgi_get_imglist(self, q, body):
        return "text/plain", self.imglist(q.get("DIR", "/DCIM")).encode("latin-1")

    def _file(self, q):
        data = self.files.get(q.get("DIR", ""))
        if data is None:
            raise SimError(404)
        return "image/jpeg", data

    def cgi_get_thumbnail(self, q, body):
        return self._file(q)

    def cgi_get_screennail(self, q, body):
        return self._file(q)

    def cgi_get_resizeimg(self, q, body):
        if self.mode != "play":
            raise SimError(520)
        return self._file(q)

    def cgi_get_camprop(self, q, body):
        if self.mode != "rec":
            raise SimError(520)  # property table only in shooting mode (E-M1 Mark II quirk, the Mark I too)
        if q.get("com") == "desc":
            parts = []
            for name, p in self.props.items():
                enum = "<enum>%s</enum>" % " ".join(p["enum"]) if p["enum"] else ""
                parts.append("<desc><propname>%s</propname><attribute>%s</attribute><value>%s</value>%s</desc>"
                             % (name, p["attribute"], p["value"], enum))
            return XML_HEAD + "<desclist>%s</desclist>" % "".join(parts)
        p = self.props.get(q.get("propname"))
        if p is None:
            raise SimError(400)
        return XML_HEAD + "<get><value>%s</value></get>" % p["value"]

    def cgi_set_camprop(self, q, body):
        if self.mode != "rec":
            raise SimError(520)
        p = self.props.get(q.get("propname"))
        try:
            value = ET.fromstring(body or b"").findtext("value")
        except ET.ParseError:
            value = None
        if p is None or "set" not in p["attribute"] or value is None or (p["enum"] and value not in p["enum"]):
            raise SimError(400)
        p["value"] = value
        return ""

    def cgi_switch_cammode(self, q, body):
        mode = q.get("mode")
        if mode not in ("play", "rec", "shutter"):
            raise SimError(400)
        if mode != "rec":
            self.stop_liveview()
        if mode == "rec" and q.get("lvqty"):
            self.lvqty = q["lvqty"]
        self.mode = mode
        return ""

    def cgi_exec_takemisc(self, q, body):
        com = q.get("com")
        if com == "startliveview":
            if self.mode != "rec":
                raise SimError(520)
            self.start_liveview(self._client, int(q.get("port", "5555")))
        elif com == "stopliveview":
            self.stop_liveview()
        elif com != "ctrlzoom":
            raise SimError(400)
        return ""

    def cgi_exec_takemotion(self, q, body):
        com = q.get("com")
        if self.mode != "rec":
            raise SimError(520)
        if com == "assignafframe":
            return (XML_HEAD + "<response><affocus>ok</affocus><afframepoint>%s</afframepoint>"
                    "<afframesize>0040x0040</afframesize></response>" % q.get("point", "0000x0000"))
        if com == "starttake":
            self.add_picture()
            return XML_HEAD + "<response><take>ok</take></response>"
        if com in ("takeready", "releaseafframe", "stoptake", "startmovietake", "stopmovietake"):
            return ""
        raise SimError(400)

    def cgi_exec_shutter(self, q, body):
        if self.mode != "shutter":
            raise SimError(520)
        if q.get("com") in ("2ndpush", "1st2ndpush"):
            self.add_picture()
        return ""

    def cgi_exec_pwoff(self, q, body):
        self.stop_liveview()
        self.power = False
        return ""

    def cgi_clear_resvflg(self, q, body):
        return ""

    def cgi_set_utctimediff(self, q, body):
        if not q.get("utctime") or not q.get("diff"):
            raise SimError(400)
        self.utc = (q["utctime"], q["diff"])
        return ""

    def cgi_req_storegpsinfo(self, q, body):
        if q.get("mode") not in ("new", "append"):
            raise SimError(400)
        self.gps_logs.append(body or b"")
        return ""

    def cgi_req_attachexifgps(self, q, body):
        return ""

    # --- live view ---------------------------------------------------------
    _client = "127.0.0.1"

    def start_liveview(self, host, port, fps=15):
        self.stop_liveview()
        stop = threading.Event()
        t = threading.Thread(target=self._send_frames, args=(host, port, fps, stop), daemon=True)
        self._lv = (t, stop)
        t.start()

    def stop_liveview(self):
        if self._lv:
            self._lv[1].set()
            self._lv = None

    def extension(self):
        """OPC status entries as the E-M1 sends them (layouts as decoded in omcap/liveview.py)."""
        def entry(fid, *words):
            return struct.pack(">HH", fid, len(words)) + b"".join(struct.pack(">I", w & 0xFFFFFFFF) for w in words)
        shots = max(0, 2000 - self.counter)
        data = (entry(1, len(self.frame)) + entry(4, 1) + entry(5, shots) + entry(2, 1, 100, 80, 40, 40)
                + entry(8, (60 << 16) | 1, (1 << 16) | 8000, (1 << 16) | 250)
                + entry(9, 220, 35, 56) + entry(10, 50, -50, 0) + entry(12, 200)
                + entry(18, 12, (40 << 16) | 40))
        return struct.pack(">HH", 0, len(data) // 4) + data

    def _send_frames(self, host, port, fps, stop):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        seq, ts = 0, 0
        try:
            while not stop.is_set():
                frame = self.frame
                chunks = [frame[i:i + RTP_CHUNK] for i in range(0, len(frame), RTP_CHUNK)]
                for i, chunk in enumerate(chunks):
                    first, last = i == 0, i == len(chunks) - 1
                    hdr = struct.pack(">BBHII", 0x90 if first else 0x80, (0x80 if last else 0) | 96,
                                      seq & 0xFFFF, ts & 0xFFFFFFFF, 0x4F4C5950)
                    s.sendto(hdr + (self.extension() if first else b"") + chunk, (host, port))
                    seq += 1
                ts += 90000 // fps
                stop.wait(1.0 / fps)
        except OSError:
            pass
        finally:
            s.close()


class Handler(BaseHTTPRequestHandler):
    cam = None  # set by serve()

    def log_message(self, fmt, *args):
        pass

    def _answer(self, body=None):
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query, keep_blank_values=True))
        path = urllib.parse.unquote(u.path)
        try:
            if path.startswith("/DCIM/"):
                ctype, data = self.cam._file({"DIR": path})
            elif path.endswith(".cgi"):
                self.cam._client = self.client_address[0]
                ctype, data = self.cam.handle(path[1:-4], q, body)
            else:
                raise SimError(404)
        except SimError as e:
            self.send_response(e.code)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._answer()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self._answer(self.rfile.read(n) if n else b"")


def serve(host="127.0.0.1", port=0, cam=None):
    """Start the simulator in a thread. Returns (server, cam); server.server_address has the port."""
    cam = cam or SimCamera()
    handler = type("SimHandler", (Handler,), {"cam": cam})
    srv = ThreadingHTTPServer((host, port), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    return srv, cam


def main(argv=None):
    p = argparse.ArgumentParser(description="Simulated Olympus E-M1 (Wi-Fi) for tests and demos, no camera needed.")
    p.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=8090, help="HTTP port (default 8090)")
    p.add_argument("--pictures", type=int, default=3, help="pictures on the simulated card at start")
    a = p.parse_args(argv)
    srv, _ = serve(a.host, a.port, SimCamera(pictures=a.pictures))
    print("Simulated E-M1 on http://%s:%d  ->  em1-capture --host %s:%d --allow-write"
          % (a.host, srv.server_address[1], a.host, srv.server_address[1]), flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    main()
