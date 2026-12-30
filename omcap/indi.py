"""Minimal INDI server: KStars/Ekos (or any INDI client) uses the E-M1 as a CCD camera.

Speaks the INDI XML protocol on TCP itself (default port 7624, no indiserver needed) and drives the camera
through the running E-M1 Capture app, so the app's rules stay in charge: it must run with --allow-write.

  em1-capture --allow-write            # first, connected to the camera (Wi-Fi or USB)
  em1-capture-indi                     # then point Ekos at localhost:7624, device "E-M1 Capture"

Properties: CONNECTION, DRIVER_INFO, CCD_EXPOSURE (writing it takes a picture), CCD_ABORT_EXPOSURE,
CCD_ISO (switch, from the camera's ISO choices), CCD1 (BLOB, the JPEG of the shot).
Exposure: with Shutter speed BULB or LIVE TIME (mode M) the exposure lasts the seconds Ekos asks for;
otherwise the camera's own shutter speed is used and the requested time is ignored.

Protocol handling follows the idea of om-tether's indi.py (MIT, github.com/n0p/om-tether); the code is our own.
"""
import argparse
import base64
import math
import socket
import threading
import time
import xml.etree.ElementTree as ET

from .mcp_server import DEFAULT_URL, LONG_SHUTTER, ApiError, HttpClient

DEFAULT_PORT = 7624
DEVICE = "E-M1 Capture"
MAX_BLOB = 64 << 20
MAX_MESSAGE = 1 << 20  # bytes of an unfinished message; clients only send short ones
NR_BASE, NR_MAX = 8.0, 60.0  # s: as WIFI_NR_BASE / WIFI_NR_MAX in omcap/server.py


def _esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def split_messages(buf):
    """Complete top-level XML elements at the start of buf -> ([bytes], rest)."""
    out = []
    while True:
        start = buf.find(b"<")
        if start < 0:
            return out, b""
        buf = buf[start:]
        close = buf.find(b">")
        if close < 0:
            return out, buf
        head = buf[1:close]
        if head[:1] in (b"?", b"!"):
            buf = buf[close + 1:]
            continue
        if head.endswith(b"/"):
            out.append(buf[:close + 1])
            buf = buf[close + 1:]
            continue
        tag = head.split()[0] if head.split() else b""
        end = buf.find(b"</" + tag + b">")
        if end < 0:
            return out, buf
        end += len(tag) + 3
        out.append(buf[:end])
        buf = buf[end:]


class AppCamera:
    """The camera as the INDI server sees it, through the E-M1 Capture HTTP API."""

    def __init__(self, url=DEFAULT_URL, client=None):
        self.client = client or HttpClient(url, timeout=20.0, allow_write=True, allow_shutter=True)

    def _props(self):
        return self.client.get_json("/api/props") or {}

    def iso(self):
        """(choices, current) of the ISO setting, or ([], None)."""
        p = self._props().get("isospeedvalue") or {}
        return [str(v) for v in p.get("enum") or ()], (None if p.get("value") is None else str(p.get("value")))

    def set_iso(self, value):
        self.client.post_json("/api/set", {"prop": "isospeedvalue", "value": str(value)})

    def _jpgs(self):
        try:
            imgs = self.client.get_json("/api/images", {"newest": "1"}, timeout=30.0)
        except ApiError:
            return None
        return [e.get("path") for e in imgs or () if str(e.get("path", "")).lower().endswith((".jpg", ".jpeg"))]

    def shoot(self, seconds, abort):
        """Take one picture; BULB/LIVE TIME (mode M only) expose for `seconds`. Returns the JPEG bytes."""
        status = self.client.get_json("/api/status") or {}
        usb = status.get("type") == "usb"
        props = self._props()
        mode = str((props.get("takemode") or {}).get("value"))
        shutter = str((props.get("shutspeedvalue") or {}).get("value"))
        long_exp = mode == "M" and shutter in LONG_SHUTTER  # outside M the value is the last M one, not in use
        before = None if usb else self._jpgs()
        if not usb and before is None:  # without it an old picture could pass for the new one
            raise ApiError("Card list not readable, no picture taken: try again")
        last = (self.client.get_json("/api/lastshot") or {}) if usb else {}
        before_last, before_fast = last.get("path"), last.get("fast")
        wait = 6.0
        if long_exp and shutter == "livecomp":
            raise ApiError("LIVECOMP is not supported over INDI: use BULB or LIVE TIME")
        if abort.is_set():  # aborted while the settings were read: do not release
            raise ApiError("Aborted")
        if long_exp:
            self.client.post_json("/api/take", {"action": "start"}, timeout=30.0)
            end = time.monotonic() + seconds
            while time.monotonic() < end and not abort.is_set():
                abort.wait(min(0.2, max(0.0, end - time.monotonic())))
            try:
                self.client.post_json("/api/take", {"action": "stop"}, timeout=120.0 + seconds)
            except ApiError:
                if (self.client.get_json("/api/state") or {}).get("take") is None:
                    raise  # not running any more, or the app cannot tell
                time.sleep(1.0)
                self.client.post_json("/api/take", {"action": "stop"}, timeout=120.0 + seconds)
            # noise reduction after the exposure (same budget as the app's Wi-Fi watchdog)
            wait = NR_BASE + min(seconds * 1.2, NR_MAX)
        else:
            self.client.post_json("/api/shoot", {}, timeout=120.0)
        if abort.is_set():
            raise ApiError("Aborted")
        return self._new_jpeg(usb, before, before_last, before_fast, wait)

    def _new_jpeg(self, usb, before, before_last, before_fast=None, wait=6.0):
        end = time.monotonic() + wait
        while True:
            if usb:
                last = self.client.get_json("/api/lastshot") or {}
                path = last.get("path")
                if path and path != before_last and path.lower().endswith((".jpg", ".jpeg")):
                    return self._full(path)
                if last.get("fast") and last.get("fast") != before_fast:  # the JPEG of this shot from memory
                    try:
                        _, data, _ = self.client.get_bytes("/api/lastfast", max_bytes=MAX_BLOB)
                        if data:
                            return data
                    except ApiError:
                        pass
            else:
                new = [p for p in self._jpgs() or () if p not in before]
                if new:
                    return self._full(new[0])
            if time.monotonic() >= end:
                break
            time.sleep(1.0)
        raise ApiError("No new JPEG after the shot (set Record mode to JPEG or RAW+JPEG)")

    def _full(self, path):
        _, data, _ = self.client.get_bytes("/api/full", {"path": path}, timeout=60.0, max_bytes=MAX_BLOB)
        return data


class Client(threading.Thread):
    def __init__(self, sock, server):
        super().__init__(daemon=True)
        self.sock, self.server = sock, server
        self.connected = False  # INDI CONNECTION switch
        self.abort = threading.Event()
        self.busy = threading.Event()
        self._send_lock = threading.Lock()

    def send(self, xml):
        try:
            with self._send_lock:
                self.sock.sendall(xml.encode("utf-8"))
        except OSError:
            pass

    def _number(self, state, seconds):
        self.send('<setNumberVector device="%s" name="CCD_EXPOSURE" state="%s">'
                  '<oneNumber name="CCD_EXPOSURE">%.3f</oneNumber></setNumberVector>' % (_esc(DEVICE), state, seconds))

    def _iso_switches(self, tag, choices, current):
        return "".join('<%s name="%s"%s>%s</%s>' % (tag, _esc(v), ' label="%s"' % _esc(v) if tag == "defSwitch" else "",
                                                     "On" if v == current else "Off", tag) for v in choices)

    def send_defs(self):
        d = _esc(DEVICE)
        self.send('<defTextVector device="%s" name="DRIVER_INFO" label="Driver Info" group="General Info" state="Ok" '
                  'perm="ro"><defText name="DRIVER_NAME" label="Name">E-M1 Capture</defText>'
                  '<defText name="DRIVER_EXEC" label="Exec">em1-capture-indi</defText>'
                  '<defText name="DRIVER_VERSION" label="Version">1.0</defText>'
                  '<defText name="DRIVER_INTERFACE" label="Interface">2</defText></defTextVector>' % d)
        self.send('<defSwitchVector device="%s" name="CONNECTION" label="Connection" group="Main Control" state="Idle" '
                  'perm="rw" rule="OneOfMany"><defSwitch name="CONNECT" label="Connect">%s</defSwitch>'
                  '<defSwitch name="DISCONNECT" label="Disconnect">%s</defSwitch></defSwitchVector>'
                  % (d, "On" if self.connected else "Off", "Off" if self.connected else "On"))
        self.send('<defNumberVector device="%s" name="CCD_EXPOSURE" label="Expose" group="Main Control" state="Idle" '
                  'perm="rw" timeout="3660"><defNumber name="CCD_EXPOSURE" label="Duration (s)" format="%%5.2f" '
                  'min="0" max="3600" step="1">1</defNumber></defNumberVector>' % d)
        self.send('<defSwitchVector device="%s" name="CCD_ABORT_EXPOSURE" label="Abort" group="Main Control" '
                  'state="Idle" perm="rw" rule="AtMostOne"><defSwitch name="ABORT" label="Abort">Off</defSwitch>'
                  '</defSwitchVector>' % d)
        try:
            choices, current = self.server.camera.iso()
        except ApiError:
            choices, current = [], None
        if choices:
            self.send('<defSwitchVector device="%s" name="CCD_ISO" label="ISO" group="Main Control" state="Ok" '
                      'perm="rw" rule="OneOfMany">%s</defSwitchVector>'
                      % (d, self._iso_switches("defSwitch", choices, current)))
        self.send('<defBLOBVector device="%s" name="CCD1" label="Image" group="Image Info" state="Idle" perm="ro">'
                  '<defBLOB name="CCD1" label="Image"/></defBLOBVector>' % d)

    def run(self):
        buf = b""
        try:
            while True:
                data = self.sock.recv(65536)
                if not data:
                    break
                msgs, buf = split_messages(buf + data)
                if len(buf) > MAX_MESSAGE:
                    print("INDI: message without an end, connection closed", flush=True)
                    break
                for raw in msgs:
                    try:
                        self.handle(ET.fromstring(raw.decode("utf-8", "replace")))
                    except ET.ParseError:
                        continue
        except OSError:
            pass
        finally:
            self.abort.set()
            try:
                self.sock.close()
            except OSError:
                pass
            self.server.clients.discard(self)

    def handle(self, el):
        name, dev = el.get("name", ""), el.get("device", "")
        if el.tag == "getProperties":
            if dev in ("", DEVICE):
                self.send_defs()
            return
        if dev != DEVICE:
            return
        on = {s.get("name"): (s.text or "").strip() == "On" for s in el.findall("oneSwitch")}
        if el.tag == "newSwitchVector" and name == "CONNECTION":
            self.connected = bool(on.get("CONNECT"))
            self.send('<setSwitchVector device="%s" name="CONNECTION" state="Ok"><oneSwitch name="CONNECT">%s</oneSwitch>'
                      '<oneSwitch name="DISCONNECT">%s</oneSwitch></setSwitchVector>'
                      % (_esc(DEVICE), "On" if self.connected else "Off", "Off" if self.connected else "On"))
        elif el.tag == "newSwitchVector" and name == "CCD_ABORT_EXPOSURE":
            self.abort.set()
            self.send('<setSwitchVector device="%s" name="CCD_ABORT_EXPOSURE" state="Ok">'
                      '<oneSwitch name="ABORT">Off</oneSwitch></setSwitchVector>' % _esc(DEVICE))
        elif el.tag == "newSwitchVector" and name == "CCD_ISO":
            chosen = next((k for k, v in on.items() if v), None)
            state = "Ok"
            try:
                if not self.connected or chosen is None:
                    raise ApiError("not connected" if chosen else "no value chosen")
                self.server.camera.set_iso(chosen)
            except (ApiError, TypeError) as e:
                print("INDI: ISO %s refused: %s" % (chosen, e), flush=True)
                state = "Alert"
            try:
                choices, current = self.server.camera.iso()
            except ApiError:
                choices, current = [chosen], chosen
            self.send('<setSwitchVector device="%s" name="CCD_ISO" state="%s">%s</setSwitchVector>'
                      % (_esc(DEVICE), state, self._iso_switches("oneSwitch", choices, current)))
        elif el.tag == "newNumberVector" and name == "CCD_EXPOSURE":
            num = el.find("oneNumber")
            try:
                seconds = float((num.text or "").strip())
            except (AttributeError, ValueError):
                seconds = float("nan")
            if not self.connected or not math.isfinite(seconds) or seconds < 0 or self.busy.is_set():
                self._number("Alert", 0 if not math.isfinite(seconds) else seconds)
                return
            self.busy.set()
            self.abort.clear()
            threading.Thread(target=self._expose, args=(seconds,), daemon=True).start()

    def _expose(self, seconds):
        try:
            self._number("Busy", seconds)
            try:
                with self.server.shoot_lock:  # one exposure at a time, also across clients
                    jpeg = self.server.camera.shoot(seconds, self.abort)
            except (ApiError, OSError) as e:
                print("INDI: exposure failed: %s" % e, flush=True)
                self._number("Alert", seconds)
                return
            b64 = base64.b64encode(jpeg).decode("ascii")
            self.send('<setBLOBVector device="%s" name="CCD1" state="Ok"><oneBLOB name="CCD1" size="%d" format=".jpg" '
                      'enclen="%d">%s</oneBLOB></setBLOBVector>' % (_esc(DEVICE), len(jpeg), len(b64), b64))
            self._number("Ok", 0)
        finally:
            self.busy.clear()


class IndiServer:
    def __init__(self, camera, host="127.0.0.1", port=DEFAULT_PORT):
        self.camera = camera
        self.clients = set()
        self.shoot_lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.sock.listen(4)
        self.address = self.sock.getsockname()
        self._stop = threading.Event()

    def serve_forever(self):
        self.sock.settimeout(0.5)
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn.settimeout(None)
            c = Client(conn, self)
            self.clients.add(c)
            c.start()

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self._stop.set()
        try:
            self.sock.close()
        except OSError:
            pass
        for c in list(self.clients):
            try:
                c.sock.close()
            except OSError:
                pass


def main(argv=None):
    p = argparse.ArgumentParser(description="INDI server for KStars/Ekos: the E-M1 as a CCD camera, "
                                            "through a running E-M1 Capture (started with --allow-write).")
    p.add_argument("--url", default=DEFAULT_URL, help="E-M1 Capture address (default %s)" % DEFAULT_URL)
    p.add_argument("--host", default="127.0.0.1",
                   help="address to listen on (default 127.0.0.1; 0.0.0.0 lets KStars on another computer connect, "
                        "and anyone on the network can then take pictures)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="INDI port (default %d)" % DEFAULT_PORT)
    a = p.parse_args(argv)
    srv = IndiServer(AppCamera(a.url), a.host, a.port)
    print("INDI server on %s:%d, device \"%s\" -> %s" % (srv.address[0], srv.address[1], DEVICE, a.url), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.stop()


if __name__ == "__main__":
    main()
