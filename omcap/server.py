"""Local web UI for the E-M1 (on 127.0.0.1 only).

  .venv/bin/python -m omcap.server                 # read only
  .venv/bin/python -m omcap.server --allow-write   # shooting/settings possible

The connection (USB or Wi-Fi) is chosen on the start screen.
"""
import argparse
import base64
import collections
import contextlib
import errno
import glob
import hmac
import http.cookies
import io
import json
import math
import os
import re
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import traceback
import time
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, ai_models, battery, exif, geotag, qr, star_af, usb_camera
from .camera import Camera, CameraError, WriteBlocked, ZOOM_MOVES
from .liveview import LiveView

ROOT = os.path.dirname(os.path.abspath(__file__))
# working folder (--data-dir, default: current folder): shots and preview cache live below it
CAPTURES = os.path.join(os.getcwd(), "captures")
PREVIEW_CACHE = os.path.join(os.getcwd(), "out", "cache", "previews")  # previews from the card
SETTINGS_FILE = os.path.join(os.getcwd(), "omcap-settings.json")
SAVE_SCHEMES = ("original", "datetime", "prefix")
save_cfg = {"dir": "", "scheme": "original", "prefix": ""}  # dir "" = default captures/
# Folders that must never receive pictures: firmware material and camera dumps of the project
PROTECTED_DIRS = [os.path.join(os.path.dirname(ROOT), d) for d in ("download", "out", "camera")]
# ... except the HSL and AI results folders inside out/
PROTECTED_EXCEPT = [os.path.join(os.path.dirname(ROOT), "out", d) for d in ("hsl", "ai")]
PREVIEW_CACHE_MAX = 500 << 20  # bytes; above that the oldest previews are dropped
IMAGE_MAX_AGE = 7 * 24 * 3600  # image URLs contain the file size, so they change with the file
LV_PORT = 5555
MIN_INTERVAL = 5  # one shot takes about 4 s (focus, release, save)

WIFI_FEATURES = ["liveview", "lvsize", "af_area", "stages", "scp", "time_lapse", "ae_bkt", "movie",
                 "long", "playback", "transfer", "share_order", "poweroff", "focus_tone", "star_af",
                 "power_zoom", "rotate"]
POWER_ZOOM_MAX_S = 10.0  # safety cap: stop continuous zoom if a client release is lost (REQ-F22)
POWER_ZOOM_RETRY_S = 0.5  # retry delay when an automatic or cleanup zoom("off") fails
POWER_ZOOM_RETRIES = 3    # automatic retry attempts after a failed watchdog stop
POWER_ZOOM_STOP_TIMEOUT = 2.0  # cleanup stop: do not stall disconnect when the Wi-Fi is gone
zoom_lock = threading.Lock()
zoom_state = {"moving": None, "token": 0, "stop_req": 0, "timer": None, "gave_up": 0}

cam = None   # active connection, None before the choice on the start screen
live = None
conn_type = None
options = {"host": "192.168.0.10", "allow_write": False,
           "usb_backend": "ptp" if os.name == "nt" else "gphoto2"}  # no libgphoto2 on Windows
allowed_hosts = set()
# Phone in the home network (--lan, REQ-F47): a fresh random key per start; another device needs it once from the
# QR code, then keeps it as a cookie. The computer itself (loopback) needs no key.
lan = {"key": None, "url": None}
LAN_COOKIE = "omcap_key"
LAN_COOKIE_AGE = 12 * 3600


def lan_address():
    """IPv4 address of this computer in the home network (not the camera's Wi-Fi 192.168.0.x), or None.

    A UDP connect sends nothing; it only asks the system which address it would use."""
    found = []
    for target in ("10.255.255.255", "172.31.255.255", "192.168.255.255"):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((target, 1))
            found.append(s.getsockname()[0])
        except OSError:
            pass
        finally:
            s.close()
    try:
        found += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    for ip in found:
        if not ip.startswith(("127.", "0.", "192.168.0.", "169.254.")):
            return ip
    return None
movtime_cache = {}  # (path, size) -> seconds
lens_cache = {}  # card path -> lens data from EXIF
exif_cache = {}  # card path -> picture info (shooting data) from EXIF
# Last JPGs read completely (USB: shooting data uses partial reads): /api/full and /api/exif share them,
# so opening a picture over USB reads the file from the card only once.
jpg_cache = {}  # card path -> bytes, oldest first
JPG_CACHE_MAX = 40 << 20
cache_lock = threading.RLock()  # the caches are touched by parallel requests and cleared by disconnect()


def read_jpg(path):
    """Whole JPG from the card, kept for a short while (size-limited)."""
    with cache_lock:
        if path in jpg_cache:
            return jpg_cache[path]
    data = cam.read_file(path)  # slow: outside the lock
    with cache_lock:
        jpg_cache[path] = data
        while len(jpg_cache) > 1 and sum(len(v) for v in list(jpg_cache.values())) > JPG_CACHE_MAX:
            jpg_cache.pop(next(iter(jpg_cache)))
    return data

busy = threading.Lock()  # only one shooting sequence at a time
# Wi-Fi: when the Wi-Fi drops and comes back the camera answers again but has ended the live view; the app restarts
# it once the camera answers (REQ-Q14, seen 2026-11-15). lost: the camera does not answer; backoff after a failed restart
WIFI_STALL, WIFI_CHECK = 3.0, 1.0
WIFI_BACKOFF_INIT, WIFI_BACKOFF_MAX = 2.0, 30.0
# After a long exposure stop (BULB/LIVE TIME) the camera sends no frames during noise reduction and answers the live view
# restart with 520 until it is done: the watchdog then looks every second (fast_until, monotonic) instead of backing off (REQ-F31)
WIFI_FAST_STALL, WIFI_FAST_CHECK, WIFI_NR_BASE, WIFI_NR_MAX = 1.0, 1.0, 8.0, 60.0
wifi_watch = {"gen": 0, "lost": False, "backoff": WIFI_BACKOFF_INIT, "retry_at": 0.0, "seq": -1, "fast_until": 0.0}  # seq: live.seq at the last restart
connecting = threading.Lock()  # one connect at a time (auto-connect and a click came together, 2026-11-15)
stop_job = threading.Event()
TAKE_STOP_WAIT = 30.0  # s Disconnect and Quit wait for a running Stop over USB, plus the noise reduction
job_lock = threading.Lock()  # one start at a time: series, long exposure, movie
job = {"name": None, "running": False, "done": 0, "total": 0, "error": None}
star_af_lock = threading.Lock()  # serializes Star AF start/stop and thread lifecycle
star_af_thread = None
star_af_restore = {}  # what a running Star AF changed ("boost": d0ea before), for disconnect()
star_af_state = {"running": False, "phase": "idle", "code": None, "hfr": None, "best_hfr": None,
                 "start_hfr": None, "step": 0, "message": None, "error": None,
                 "saturated": False, "switched_to_mf": False, "boost_on": False,
                 "priority": "speed", "samples": []}
state = {"transfer": "sd", "latest": None, "transfer_error": None,
         "take": None, "movie": None, "resume_live": False, "seen": None, "wifi_field": 41,
         "wifi_af": None, "pressing": False, "indexing": False, "card_index": None, "play": None,
         "last_shot": None, "last_shot_jpeg": None, "fast_n": 0,
         "props_rev": 0,  # props_rev: counts /api/set calls, so pages see changes made by another client (MCP)
         "mcp_n": 0, "mcp_log": []}  # POSTs from the MCP server (header X-Client: mcp), newest last, shown on the page


DEVICE_TTL = 30  # seconds; do not query card space and battery on every tick
device = {"at": 0.0, "card": None, "battery": None, "battery_fine": None}
batt_model = battery.BatteryModel()  # smoothed % and V from USB d0de (REQ-F19), reset per connection


def _battery_fine():
    """Fine battery {'pct', 'volts'} from USB d0de on patched bodies, else None."""
    read = getattr(cam, "battery_raw", None)
    if read is None:
        return None
    probes = 1 if batt_model.confirmed else batt_model.min_stable
    res = None
    for _ in range(probes):
        counts = read()
        res = batt_model.add(counts)
        if counts is None:
            break
    if batt_model.confirmed and hasattr(cam, "_vbat_d0de_active"):
        cam._vbat_d0de_active = True
    return res


def device_status(force=False):
    """Free card space (bytes), coarse battery (%) and optional fine battery level, cached."""
    now = time.time()
    if cam is None:
        return {"card": None, "battery": None, "battery_fine": None}
    # do not ask the camera during a shot, movie, long exposure or half press
    busy_now = (busy.locked() or state["pressing"] or cam.stage or state["movie"] or state["take"]
                or state["indexing"])
    if (force or now - device["at"] >= DEVICE_TTL) and not busy_now:
        for key, read in (("card", cam.free_bytes), ("battery", cam.battery), ("battery_fine", _battery_fine)):
            try:
                device[key] = read()
            except (CameraError, ET.ParseError, OSError, ValueError):
                device[key] = None
        device["at"] = now
    return {"card": device["card"], "battery": device["battery"], "battery_fine": device["battery_fine"]}


def invalidate_device():
    device["at"] = 0.0


# --- Verbindung --------------------------------------------------------------
def wifi_name():
    """Model name via get_caminfo (read-only) or None if no camera answers."""
    try:
        return Camera(options["host"], timeout=1).caminfo() or "Camera"
    except (CameraError, WriteBlocked, ET.ParseError):
        return None


stay_off = {"on": False}  # after "Disconnect" no page connects by itself (another open tab did); a connect ends it


def connections():
    """Detected connections with camera names for the start screen."""
    if conn_type is not None:
        return {"connected": conn_type, "wifi": conn_type == "wifi", "usb": conn_type == "usb",
                "names": {}, "lan": bool(lan["key"])}
    names = {"wifi": wifi_name(), "usb": usb_camera.detect_name()}
    return {"connected": None, "wifi": names["wifi"] is not None, "usb": names["usb"] is not None,
            "names": names, "lan": bool(lan["key"]), "stay_off": stay_off["on"]}


# Panorama guide (REQ-F78, USB only): MF from the first picture to the end, so the AF does not pick another distance.
# The AF mode before is written down first: a lost page, server or cable must not leave the camera in MF.
FOCUS_HOLD_S = 180  # set back when the page does not ask again (it does every 30 s)
focus_hold_lock = threading.RLock()
focus_hold_timer = None


def _focus_note(rec):
    with _settings_lock:
        data = _read_settings_file()
        data.pop("focus_hold", None)
        if rec:
            data["focus_hold"] = rec
        _write_settings_file(data)


def _focus_noted():
    rec = _read_settings_file().get("focus_hold")
    return rec if isinstance(rec, dict) and rec.get("mode") else None


def focus_hold():
    """Switch to MF for the series. True: held (again), False: the camera was in MF already."""
    global focus_hold_timer
    if conn_type != "usb":
        raise CameraError("The focus can only be held over USB")
    with focus_hold_lock:
        before = cam.focus_mode()
        body, rec = cam.body_id(), _focus_noted()
        if before != "1":
            if rec and rec.get("body") == body:  # changed on the camera during the series: the user's choice
                return False
            _focus_note({"mode": before, "body": body})
            cam.set_prop("focusmode", "1")
            state["props_rev"] += 1
        elif not rec:
            return False
        if focus_hold_timer:
            focus_hold_timer.cancel()
        focus_hold_timer = threading.Timer(FOCUS_HOLD_S, _focus_free_quiet)
        focus_hold_timer.daemon = True
        focus_hold_timer.start()
        state["focus_left"] = None
        return True


def focus_free():
    """Set the AF mode back that the series found; the note goes only when the camera has it."""
    global focus_hold_timer
    with focus_hold_lock:
        if focus_hold_timer:
            focus_hold_timer.cancel()
            focus_hold_timer = None
        rec = _focus_noted()
        if not rec or conn_type != "usb":
            return
        state["focus_left"] = rec["mode"]
        if rec.get("body") != cam.body_id():
            return  # another body, or not known: only tell the user
        if cam.focus_mode() == "1":  # else changed by hand meanwhile: leave it
            cam.set_prop("focusmode", rec["mode"])
            state["props_rev"] += 1
        _focus_note(None)
        state["focus_left"] = None


def _focus_free_quiet():
    try:
        focus_free()
    except (CameraError, WriteBlocked, OSError, AttributeError) as e:  # the note stays: next try at the next connect
        print("Setting the AF mode back failed:", e, flush=True)


def connect(kind):
    global cam, live, conn_type
    disconnect()
    state["last_shot_jpeg"] = None  # never show a picture of an earlier session
    if kind == "wifi":
        c = Camera(options["host"], allow_write=options["allow_write"])
        c.features = WIFI_FEATURES
        c.caminfo()  # reports at once if the camera does not answer
        cam, live = c, LiveView(LV_PORT)
        wifi_watch.update(gen=wifi_watch["gen"] + 1, lost=False, backoff=WIFI_BACKOFF_INIT, retry_at=0.0, seq=-1, fast_until=0.0)
        threading.Thread(target=wifi_watchdog, args=(c, wifi_watch["gen"]), daemon=True).start()
    elif kind == "usb":
        c = usb_camera.UsbCamera(allow_write=options["allow_write"], backend=options["usb_backend"])
        c.on_fast_jpeg = remember_fast_shot
        c.on_direct_file = save_direct
        cam, live = c, c.live
        start_index(c)
    else:
        raise ValueError("Unknown connection")
    conn_type = kind
    if kind == "usb" and options["allow_write"]:
        _focus_free_quiet()  # left over from a series that lost the camera
    start_clock_sync()


# --- Camera clock (REQ-F33) --------------------------------------------------
CLOCK_MIN_DIFF = 3  # seconds; the camera clock has whole seconds, so 1-2 s are not a difference
CLOCK_RETRY = 5  # seconds until the next look while the camera is busy
CLOCK_TRIES = 3  # failed reads or writes before giving up until the next connection
# auto: saved in the settings file. set_at/diff: last automatic setting and how far the clock was off before
clock_sync = {"auto": True, "set_at": None, "diff": None, "error": None}
_clock_lock = threading.Lock()  # one automatic setting at a time


def clock_diff(c):
    """Camera clock minus computer clock in whole seconds (USB only: Wi-Fi has no command that reads it)."""
    return round(c.get_clock() - time.time())


def start_clock_sync():
    """Set the camera clock by itself after connecting, unless switched off. USB only, needs --allow-write."""
    if clock_sync["auto"] and conn_type == "usb" and cam.allow_write:
        threading.Thread(target=_clock_sync_run, args=(cam,), daemon=True).start()


def _clock_idle(c):
    """True while nothing runs on the camera, it is still connected and the option is on."""
    try:
        ensure_idle()
    except (CameraError, AttributeError):  # AttributeError: disconnected in between
        return False
    return (cam is c and clock_sync["auto"]
            and not (busy.locked() or state["pressing"] or getattr(c, "gone", False)))


def _clock_sync_run(c):
    """Waits while the camera is busy (card index, exposure, sequence), then sets a clock that is off, once."""
    with _clock_lock:  # a run of the connection before ends at its next look
        failed = 0
        while cam is c and clock_sync["auto"]:
            if _clock_idle(c):
                try:
                    diff = clock_diff(c)
                    if abs(diff) >= CLOCK_MIN_DIFF:
                        # Something may have started during the read. "busy" is not taken for this short write:
                        # a release at that moment would be refused.
                        if not _clock_idle(c):
                            continue
                        c.set_clock()
                        clock_sync.update(set_at=time.time(), diff=diff)
                        print("Camera clock was off by %d s: set to the computer's time" % diff, flush=True)
                    clock_sync["error"] = None
                    return
                except Exception as e:  # noqa: BLE001 - camera libraries raise their own errors
                    failed += 1
                    if failed >= CLOCK_TRIES:
                        if cam is c:
                            clock_sync["error"] = str(e)
                        print("Camera clock could not be set: %s" % e, flush=True)
                        return
            time.sleep(CLOCK_RETRY)


def set_clock_auto(on):
    if not isinstance(on, bool):
        raise ValueError("auto must be true or false")
    with _settings_lock:
        _write_settings_file({**_read_settings_file(), "clock_auto": on})
    clock_sync["auto"] = on
    if on and cam is not None:
        start_clock_sync()


http_server = None  # set by main(), used by /api/quit


def disconnect():
    global cam, live, conn_type, star_af_thread
    wifi_watch["gen"] += 1  # ends the Wi-Fi watchdog
    batt_model.reset()
    device["battery_fine"] = None
    if cam is None:
        return
    # Stop any running Star AF first so its finally restores Zoom AF and Live View Boost before closing cam
    t = star_af_thread
    if t is not None and t.is_alive():
        stop_job.set()
        t.join(timeout=3.0)
        if t.is_alive():  # still busy: put the camera back ourselves before the session closes
            print("Star AF did not stop within 3 s: restoring Zoom AF and Live View Boost", flush=True)
            for undo in (lambda: cam.loupe(False),
                         lambda: "boost" in star_af_restore and cam.set_lv_boost(star_af_restore["boost"])):
                try:
                    undo()
                except Exception:
                    pass
    star_af_thread = None
    if conn_type == "usb":
        _focus_free_quiet()
    stop_index()  # the card index read ends at its next step (what it read is kept)
    end = time.monotonic() + TAKE_STOP_WAIT + 1.2 * (time.time() - (state.get("take") or time.time()))  # noise reduction
    while conn_type == "usb" and state.get("take_saving") and time.monotonic() < end:
        time.sleep(0.05)  # a Stop still waits for its picture (noise reduction): closing now would lose it
    if conn_type == "usb" and state.get("take"):
        try:
            cam.take_stop()  # BULB: let go of the shutter button before the session closes
        except (CameraError, WriteBlocked):
            pass
        state["take"] = None
    if conn_type == "usb" and state.get("movie"):
        try:
            cam.movie_stop()  # end the recording before the session closes
        except (CameraError, WriteBlocked):
            pass
        state["movie"] = None
    _stop_power_zoom()
    try:
        if live.running:
            cam.stop_liveview()
    except (CameraError, WriteBlocked):
        pass
    live.stop()
    if conn_type == "usb":
        cam.close()
    cam, live, conn_type = None, None, None
    pano_forget_card()
    with zoom_lock:
        zoom_state["token"] += 1
        zoom_state["moving"] = None
        _cancel_zoom_timer()
    with cache_lock:
        lens_cache.clear()
        exif_cache.clear()
        jpg_cache.clear()
        movtime_cache.clear()
    device.update(at=0.0, card=None, battery=None)
    stop_index()
    clock_sync.update(set_at=None, diff=None, error=None)
    state.update(play=None, indexing=False, card_index=None)
    state.update(transfer="sd", latest=None, transfer_error=None, take=None, movie=None,
                 resume_live=False, seen=None, wifi_field=41, wifi_af=None, last_shot=None,
                 last_shot_jpeg=None)
    star_af_state.update(running=False, phase="idle", code=None, hfr=None, best_hfr=None,
                         start_hfr=None, step=0, message=None, error=None,
                         saturated=False, switched_to_mf=False, boost_on=False,
                         priority="speed", samples=[])


def af_area():
    """Over Wi-Fi there is no AF mode command: always a single field there."""
    if conn_type == "usb":
        return {**cam.af_area(), "modes": True}
    f = cam.touch_frame()
    bw, bh = f["base_w"], f["base_h"]
    g = usb_camera.AF_GRID  # the camera's real 9x9 grid in the base_w x base_h space
    return {"mode": 33025, "field": state["wifi_field"], "modes": False, "last_af": state["wifi_af"],
            "area": {"x0": round(g[0] * bw), "x1": bw - round(g[0] * bw), "y0": round(g[2] * bh),
                     "y1": bh - round(g[2] * bh), "w": bw, "h": bh}}


def set_af_area(mode, field):
    if conn_type == "usb":
        if field is not None and cam.stage:
            cam.press(0)  # a latched "Press halfway" would block the new focus
        cam.set_af_area(mode, field)
        if field is not None:
            cam.focus()
        return
    if mode not in (None, 33025):
        raise CameraError("AF modes can only be changed over USB")
    field = int(field)
    if not 1 <= field <= 81:
        raise CameraError("AF point must be between 1 and 81")
    a = af_area()["area"]
    row, col = divmod(field - 1, 9)
    state["wifi_af"] = None
    # the camera also takes points outside touchactiveframe (affocus ok at 0061x0239 of 638x478, tested 2026-11-24)
    x = a["x0"] + (col + .5) / 9 * (a["x1"] - a["x0"])
    y = a["y0"] + (row + .5) / 9 * (a["y1"] - a["y0"])
    res = cam.af_focus(x / a["w"], y / a["h"])
    state["wifi_field"] = field
    # Report the frame centre only for affocus=ok; the UI then colours the field green
    if res["ok"] and res["x"] is not None:
        state["wifi_af"] = {"x": res["x"], "y": res["y"]}
        # the field of the frame the camera really placed, so the target and the green field agree
        state["wifi_field"] = 9 * min(max(int((res["y"] - a["y0"]) * 9 / (a["y1"] - a["y0"])), 0), 8) \
            + min(max(int((res["x"] - a["x0"]) * 9 / (a["x1"] - a["x0"])), 0), 8) + 1


# --- Shooting sequences ------------------------------------------------------
def ensure_idle(allow_zoom=False):
    if state["indexing"]:
        raise CameraError("Reading the card index, please wait")
    if (cam.stage or state["take"] or state["movie"] or job["running"]
            or star_af_state["running"] or state["play"] is not None
            or (not allow_zoom and zoom_state["moving"] is not None)):
        raise CameraError("Camera is busy")


def _cancel_zoom_timer():
    t = zoom_state["timer"]
    if t is not None:
        t.cancel()
        zoom_state["timer"] = None


def _arm_zoom_timer(c, token, delay, retries=0):
    _cancel_zoom_timer()
    t = threading.Timer(delay, _power_zoom_timeout, args=(c, token, retries))
    t.daemon = True
    zoom_state["timer"] = t
    t.start()


def _power_zoom_timeout(c, token, retries=0):
    with zoom_lock:
        if zoom_state["token"] != token or zoom_state["moving"] not in ("widemove", "telemove"):
            return
        zoom_state["timer"] = None
    if cam is c and conn_type == "wifi" and getattr(c, "allow_write", False):
        try:
            c.zoom("off")
        except (CameraError, WriteBlocked) as e:
            print("Wi-Fi: power zoom auto-stop failed (%s)" % e, flush=True)
            with zoom_lock:
                if zoom_state["token"] == token and zoom_state["moving"] in ("widemove", "telemove"):
                    if not isinstance(e, WriteBlocked) and retries < POWER_ZOOM_RETRIES:
                        _arm_zoom_timer(c, token, POWER_ZOOM_RETRY_S, retries + 1)
                    else:
                        zoom_state["moving"] = None
                        zoom_state["gave_up"] += 1  # the page warns: the lens may still be running
            return
        with zoom_lock:
            if zoom_state["token"] == token:
                zoom_state["moving"] = None
        print("Wi-Fi: power zoom stopped by the server (safety stop)", flush=True)
    else:
        with zoom_lock:
            if zoom_state["token"] == token:
                zoom_state["moving"] = None


def _stop_power_zoom():
    """Stop any running continuous power zoom (cleanup on disconnect, live view start/stop, playback, power off)."""
    with zoom_lock:
        was_cont = zoom_state["moving"] in ("widemove", "telemove")
        if not was_cont:
            return  # leave wideterm/teleterm state for its own finally (or disconnect) so ensure_idle sees busy
        token = zoom_state["token"]
        c = cam
        if not (c is not None and conn_type == "wifi" and getattr(c, "allow_write", False)):
            zoom_state["token"] += 1
            zoom_state["moving"] = None
            _cancel_zoom_timer()
            return
    stopped = False
    for attempt in range(2):
        try:
            c.zoom("off", timeout=POWER_ZOOM_STOP_TIMEOUT)
            stopped = True
            break
        except (CameraError, WriteBlocked):
            if attempt == 0:
                time.sleep(0.05)
    with zoom_lock:
        if stopped or not (cam is c and conn_type == "wifi"):
            zoom_state["token"] += 1
            zoom_state["moving"] = None
            _cancel_zoom_timer()
        elif zoom_state["token"] == token and zoom_state["moving"] in ("widemove", "telemove"):
            # Still connected and off failed: keep moving state and re-arm watchdog retry
            _arm_zoom_timer(c, token, POWER_ZOOM_RETRY_S, 0)


def power_zoom(move):
    """Electronic zoom for power zoom lenses over Wi-Fi (REQ-F22).

    Continuous moves (widemove/telemove) arm a server-side watchdog (POWER_ZOOM_MAX_S)
    so a lost release from the browser never leaves the lens running. Failed stops
    keep the active state and re-arm a retry rather than dropping the watchdog.
    """
    if conn_type != "wifi":
        raise CameraError("Power zoom only over Wi-Fi (no USB command)")
    if move not in ZOOM_MOVES:
        raise CameraError("Unknown zoom move: %r" % move)
    if move == "off":
        c = cam
        with zoom_lock:
            prev_token = zoom_state["token"]
            was_cont = zoom_state["moving"] in ("widemove", "telemove")
            zoom_state["stop_req"] = prev_token
        try:
            c.zoom("off")
        except (CameraError, WriteBlocked) as e:
            with zoom_lock:
                if (was_cont and not isinstance(e, WriteBlocked)
                        and zoom_state["token"] == prev_token
                        and zoom_state["moving"] in ("widemove", "telemove")):
                    _arm_zoom_timer(c, prev_token, POWER_ZOOM_RETRY_S, 0)
            raise
        with zoom_lock:
            if zoom_state["token"] == prev_token:
                zoom_state["token"] += 1
                zoom_state["moving"] = None
                _cancel_zoom_timer()
            cur = zoom_state["moving"]
        return {"moving": cur}
    with zoom_lock:
        if not live.running:
            raise CameraError("Start the live view first")
        if busy.locked() or state["pressing"]:
            raise CameraError("Camera is busy")
        ensure_idle(allow_zoom=(move in ("widemove", "telemove") and zoom_state["moving"] in ("widemove", "telemove")))
        c = cam
        prev_moving = zoom_state["moving"]
        zoom_state["token"] += 1
        token = zoom_state["token"]
        zoom_state["moving"] = move
        _cancel_zoom_timer()
    if move in ("widemove", "telemove"):
        try:
            c.zoom(move)
        except Exception as err:
            off_ok = False
            if not isinstance(err, WriteBlocked):
                try:
                    c.zoom("off")
                    off_ok = True
                except (CameraError, WriteBlocked):
                    pass
            with zoom_lock:
                if zoom_state["token"] == token:
                    if off_ok or isinstance(err, WriteBlocked) or prev_moving not in ("widemove", "telemove"):
                        zoom_state["moving"] = None
                    else:
                        zoom_state["moving"] = prev_moving
                        _arm_zoom_timer(c, token, POWER_ZOOM_RETRY_S, 0)
            raise
        state["wifi_af"] = None  # the zoom released the AF frame of a tap focus
        need_off = False
        with zoom_lock:
            if zoom_state["token"] == token and zoom_state["stop_req"] < token:
                _arm_zoom_timer(c, token, POWER_ZOOM_MAX_S, 0)
            elif ((zoom_state["token"] == token and zoom_state["stop_req"] >= token)
                  or (zoom_state["token"] != token and zoom_state["moving"] is None)):
                # An off was requested or completed while start was in flight: ensure the lens stops
                need_off = True
        if need_off:
            try:
                c.zoom("off")
                with zoom_lock:
                    if zoom_state["token"] == token:
                        zoom_state["token"] += 1
                        zoom_state["moving"] = None
                        _cancel_zoom_timer()
            except (CameraError, WriteBlocked):
                with zoom_lock:
                    # after a disconnect nobody can stop this lens any more: no state on the next camera
                    if cam is c and (zoom_state["token"] == token or zoom_state["moving"] is None):
                        if zoom_state["moving"] is None:
                            zoom_state["moving"] = move
                            zoom_state["token"] += 1
                        _arm_zoom_timer(c, zoom_state["token"], POWER_ZOOM_RETRY_S, 0)
            return {"moving": zoom_state["moving"]}
        return {"moving": move}
    # wideterm / teleterm: blocks until the lens arrives at the end (~3 s on 14-42 EZ)
    try:
        c.zoom(move)
        state["wifi_af"] = None
    finally:
        with zoom_lock:
            if zoom_state["token"] == token:
                zoom_state["moving"] = None
    return {"moving": None}


card_index = {"stop": None}  # stop event of the running card index read (start_index)


def start_index(c):
    """USB: read the card index in the background.

    Own PTP layer: in short steps, live view and shooting stay usable; state "card_index" shows the progress
    and POST /api/card_index stops it (what was read is kept on disk, the next connect goes on from there).
    libgphoto2: in one go (about 1 min), shooting waits meanwhile (state "indexing")."""
    stop = threading.Event()
    old, card_index["stop"] = card_index["stop"], stop
    if old is not None:
        old.set()
    state["card_index"] = {"running": True, "read": 0, "total": None, "done": False}

    def progress(read, total):
        if card_index["stop"] is stop:
            state["card_index"] = {"running": True, "read": read, "total": total, "done": False}

    def run():
        t0 = time.monotonic()
        done = False
        try:
            done = c.read_card_index(stop, progress)
            if done is None:  # libgphoto2: the old way, shown as "indexing" (shooting waits)
                state.update(indexing=True, card_index=None)
                done = True
            if done and getattr(c, "card", None) is False:
                print("USB card index: no card", flush=True)
            elif done:
                newest = c.warm_index()  # own layer: the index is complete, this only finds the newest JPG
                print("USB card index: %.1f s, newest JPG %s" % (time.monotonic() - t0, newest), flush=True)
            else:
                print("USB card index stopped after %.1f s (%s of %s read, the rest next time)"
                      % ((time.monotonic() - t0,) + c.card_index_progress()), flush=True)
        except Exception as e:  # reading it in is only a speed-up
            print("USB card index failed:", e, flush=True)
        finally:
            if cam is c and card_index["stop"] is stop:
                state["indexing"] = False
                ci = state["card_index"]
                if ci is not None:
                    state["card_index"] = dict(ci, running=False, done=bool(done))
    threading.Thread(target=run, daemon=True).start()


def stop_index():
    if card_index["stop"] is not None:
        card_index["stop"].set()


def power_off():
    """Switch the camera off via Wi-Fi and return to the start screen."""
    if conn_type != "wifi":
        raise CameraError("Only available over Wi-Fi")
    _stop_power_zoom()
    ensure_idle()
    # check first so that a real error is not swallowed as "Wi-Fi gone"
    if not cam.allow_write:
        raise WriteBlocked("Writing not enabled (--allow-write)")
    if not cam.supports("exec_pwoff"):
        raise CameraError("exec_pwoff is not in the camera's command list")
    try:
        if live.running:
            cam.stop_liveview()
    except CameraError:
        pass  # live view does not matter, the camera is about to switch off
    live.stop()
    try:
        cam.power_off()
    except CameraError:
        pass  # the camera cuts the Wi-Fi, often without an answer
    disconnect()


def wifi_watchdog(c, gen):
    while cam is c and wifi_watch["gen"] == gen:
        time.sleep(WIFI_FAST_CHECK if time.monotonic() < wifi_watch["fast_until"] else WIFI_CHECK)
        try:
            wifi_check(c, gen)
        except Exception as e:  # unexpected errors only; the watchdog must not die
            print("Wi-Fi watchdog:", e, flush=True)


def _wifi_stall():
    return WIFI_FAST_STALL if time.monotonic() < wifi_watch["fast_until"] else WIFI_STALL


def _wifi_paused(c, gen, held=False):
    """True when the watchdog must not act: another connection, live view off or flowing, or paused on purpose."""
    return (cam is not c or wifi_watch["gen"] != gen or conn_type != "wifi" or not live.running
            or live.age is None or live.age < _wifi_stall() or (busy.locked() and not held) or state["pressing"] or state["take"]
            or state["movie"] or job["running"] or state["play"] is not None or c.stage or zoom_state["moving"] is not None)


def wifi_check(c, gen):
    """One look: live view stalled while nothing else holds the camera -> does the camera answer -> restart."""
    if cam is not c or wifi_watch["gen"] != gen:
        return
    if live.running and live.seq != wifi_watch["seq"] and live.age is not None and live.age < _wifi_stall():
        wifi_watch.update(lost=False, backoff=WIFI_BACKOFF_INIT, retry_at=0.0, seq=-1)  # real new frames: the wait starts over
    if _wifi_paused(c, gen):
        if not live.running or (live.age is not None and live.age < _wifi_stall()):
            wifi_watch["lost"] = False
        return
    now = time.monotonic()
    if now < wifi_watch["retry_at"]:
        return
    probe_busy = False
    try:
        c.get("get_connectmode", timeout=2)  # short: the camera lock is held meanwhile
    except CameraError as e:
        if e.code != 520:  # 520: the camera is there, only busy (shutter/NR/body playback answers get_* so)
            wifi_watch["lost"] = True
            return
        probe_busy = True
    was_lost = wifi_watch["lost"]
    wifi_watch["lost"] = False
    if was_lost:
        wifi_watch["backoff"] = WIFI_BACKOFF_INIT  # camera just came back: start fresh
    if probe_busy:
        return  # camera is busy on its own (e.g. body long exposure, NR, playback): stay passive, no switch_cammode
    if not c.allow_write or not busy.acquire(blocking=False):
        return
    try:
        if _wifi_paused(c, gen, held=True):  # the probe took a while: Playback, a stop or a new connection may have come
            return
        fast = now < wifi_watch["fast_until"]
        stalled = live.age
        try:
            try:
                c.set_mode("rec", c.lvqty)  # play -> rec, as after a connect: the camera takes lvqty only then
            except CameraError as e:
                if fast or e.code != 520:
                    raise
                time.sleep(0.5)
                if _wifi_paused(c, gen, held=True):  # disconnect/playback/shutter may have started during the sleep
                    return
                c.set_mode("rec", c.lvqty)
            start_live()
            done = time.monotonic()
            if fast:  # accepted: give the first frame the normal time, only a 520 retries every second
                wifi_watch.update(retry_at=done + WIFI_STALL, seq=live.seq)
            else:
                # wait WIFI_STALL + backoff before retrying if frames still do not arrive (e.g. firewall)
                wifi_watch.update(retry_at=done + WIFI_STALL + wifi_watch["backoff"],
                                  backoff=min(wifi_watch["backoff"] * 2, WIFI_BACKOFF_MAX), seq=live.seq)
            print("Wi-Fi: live view restarted after %.0f s without frames" % stalled, flush=True)
        except CameraError as e:
            done = time.monotonic()
            if fast:  # camera still busy with noise reduction: try again in a second, no back-off
                wifi_watch.update(retry_at=done + WIFI_FAST_CHECK, seq=live.seq)
            else:
                # restart already failed: no need to wait WIFI_STALL on top of backoff
                wifi_watch.update(retry_at=done + wifi_watch["backoff"],
                                  backoff=min(wifi_watch["backoff"] * 2, WIFI_BACKOFF_MAX), seq=live.seq)
            print("Wi-Fi: live view restart failed (%s)" % e, flush=True)
    finally:
        busy.release()


def start_live():
    if conn_type == "usb":
        cam.start_liveview(LV_PORT)  # checks the write permission
        live.start()
    else:
        live.start()
        # Right after switch_cammode the camera may answer 520 for a moment; if frames
        # already arrive, the live view runs anyway
        for attempt in range(4):
            try:
                cam.start_liveview(LV_PORT)
                return
            except CameraError as e:
                if e.code != 520 or attempt == 3:
                    raise
                if live.age is not None and live.age < 1:
                    return
                time.sleep(0.5)


@contextlib.contextmanager
def capture():
    """Locks the camera for a sequence and restarts the live view afterwards."""
    if not busy.acquire(blocking=False):
        raise CameraError("Camera is busy")
    was_live = live.running
    if hasattr(cam, "mode_switched"):
        cam.mode_switched = True  # only a starttake shot inside clears it
    try:
        yield
    finally:
        try:
            # a mode switch ends the live view (Wi-Fi shutter-button route); starttake keeps it running
            if was_live and (getattr(cam, "mode_switched", True) or not live.running
                             or live.age is None or live.age > 2):
                start_live()
        finally:
            busy.release()


def jpg_last(items, name=lambda x: x):
    """JPG last, so that it is shown as the newest image."""
    return sorted(items, key=lambda x: name(x).lower().endswith((".jpg", ".jpeg")))


def dcf_number(name):
    """DCF file number (characters 5-8, e.g. PB082156 / _B082156 -> 2156); -1 if not numeric."""
    digits = name[4:8]
    return int(digits) if digits.isdigit() else -1


def wifi_images_newest():
    """Wi-Fi after a shot: re-read only the newest DCIM folder and merge it into the saved list.

    The camera needs ~3 ms per file, so the whole card (2900 files) takes ~8 s and blocks
    the camera; one folder is enough to find new shots. Without a saved list: whole card."""
    cached = card_cache("wifi")
    folders = [e for e in cam.listdir("/DCIM") if e["isdir"] and e["name"][:3].isdigit()]
    if cached is None or not folders:
        imgs = cam.images("/DCIM")
    else:
        newest = "/DCIM/" + max(folders, key=lambda e: e["name"][:3])["name"]
        imgs = [e for e in cached if not e["path"].startswith(newest + "/")] + cam.images(newest)
    imgs.sort(key=lambda e: (e["date"], e["time"]), reverse=True)
    return card_cache("wifi", imgs)


DCF_JPG = re.compile(r"(/DCIM/\d{3}\w{5}/)([P_])([1-9ABC])(\d\d)(\d{4})\.JPG")
MONTHS = "123456789ABC"


def wifi_guess_new(before, rounds=8):
    """Wi-Fi after a shot: (path, thumbnail) of the next picture without reading the folder.

    DCF names count up (PB122211.JPG -> PB122212.JPG). A hit costs 0.4 s, a miss 1.2 s
    (measured, 2500 files in the folder), so the likely name is asked again while the camera
    still writes, and the other color space prefix and today's date only now and then."""
    m = DCF_JPG.fullmatch(before or "")
    if not m:
        return None
    folder, pre, stamp, num = m.group(1), m.group(2), m.group(3) + m.group(4), int(m.group(5))
    if num >= 9999:  # the camera starts a new folder
        return None
    t = time.localtime()
    today = "%s%02d" % (MONTHS[t.tm_mon - 1], t.tm_mday)
    name = "%04d.JPG" % (num + 1)
    likely = folder + pre + stamp + name
    others = [folder + p + d + name for p in (pre, "_" if pre == "P" else "P")
              for d in dict.fromkeys((stamp, today)) if folder + p + d + name != likely]
    for i in range(rounds):
        for path in [likely] + (others if i % 4 == 3 else []):
            try:
                data = cam.thumbnail(path)
            except CameraError:
                continue
            if data[:2] == b"\xff\xd8":
                return path, data
    return None


def newest_jpg(paths):
    """Card path of the JPG among the new files of one shot, or None (RAW only)."""
    jpgs = [p for p in paths if p.lower().endswith((".jpg", ".jpeg"))]
    return jpgs[-1] if jpgs else None


def remember_shot(paths):
    """USB: keep the newest JPG of the last shot for the "last shot" thumbnail."""
    p = newest_jpg(paths)
    if p:
        state["last_shot"] = p
        state["last_shot_jpeg"] = None  # the card copy takes over from the fast one


def remember_fast_shot(data):
    """USB: JPEG straight from the camera (0x9485), shown at once; shown only, never saved (the card copy is)."""
    state["last_shot_jpeg"] = data
    state["last_shot"] = None  # the old card path belongs to the previous shot
    state["fast_n"] = state.get("fast_n", 0) + 1


def captures_dir():
    """Folder for pictures on the computer: the chosen one, else the default captures/."""
    return save_cfg["dir"] or CAPTURES


def _inside(p, root):
    """True if p is root or below it. Case-insensitive (APFS), symlinks resolved."""
    rp = os.path.normcase(os.path.realpath(p)).lower()
    rr = os.path.normcase(os.path.realpath(root)).lower()
    if rp == rr or rp.startswith(rr + os.sep):
        return True
    # samefile catches other spellings of an existing folder (e.g. Unicode, hard-to-compare case)
    if os.path.exists(root):
        q = os.path.realpath(p)
        while True:
            if os.path.exists(q) and os.path.samefile(q, root):
                return True
            up = os.path.dirname(q)
            if up == q:
                return False
            q = up
    return False


def _check_prefix(prefix):
    if not prefix or re.search(r'[/\\:\x00]', prefix) or ".." in prefix or prefix in (".", ".."):
        raise ValueError("Prefix contains characters that are not allowed")


def validate_save_dir(d):
    """Return the absolute, created, writable folder or raise ValueError."""
    d = str(d or "").strip()
    if not d:
        return ""
    d = os.path.expanduser(d)
    if not os.path.isabs(d):
        raise ValueError("Folder must be an absolute path (or start with ~)")
    d = os.path.normpath(d)
    for bad in PROTECTED_DIRS:
        if _inside(d, bad) and not any(_inside(d, ok) for ok in PROTECTED_EXCEPT):
            raise ValueError("This folder is not allowed: %s" % bad)
    try:
        os.makedirs(d, exist_ok=True)
    except OSError as e:
        raise ValueError("Cannot create folder: %s" % e)
    if not os.path.isdir(d) or not os.access(d, os.W_OK | os.X_OK):
        raise ValueError("Folder is not writable")
    return d


def folder_changed(d):
    """True if d names another folder than the current one (a phone over --lan may not change it)."""
    d = str(d or "").strip()
    cur = save_cfg["dir"] or ""
    if not d:
        return bool(cur)
    return os.path.normpath(os.path.expanduser(d)) != os.path.normpath(cur)


def set_save_cfg(b):
    """Validate and store the save settings (folder, naming scheme, prefix)."""
    scheme = b.get("scheme", "original")
    if scheme not in SAVE_SCHEMES:
        raise ValueError("Unknown naming scheme")
    prefix = str(b.get("prefix") or "").strip()
    if scheme == "prefix":
        if not prefix:
            raise ValueError("Prefix is empty")
        _check_prefix(prefix)
    cfg = {"dir": validate_save_dir(b.get("dir")), "scheme": scheme, "prefix": prefix}
    with _settings_lock:
        _write_settings_file({**_read_settings_file(), **cfg})
        save_cfg.update(cfg)
    return public_save_cfg()


_settings_lock = threading.Lock()


def _read_settings_file():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _write_settings_file(data):
    parent = os.path.dirname(SETTINGS_FILE) or "."
    os.makedirs(parent, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=parent, suffix=".part", delete=False, encoding="utf-8") as f:
        tmp = f.name
        try:
            json.dump(data, f, indent=1)
        except Exception:
            f.close()
            os.unlink(tmp)
            raise
    os.replace(tmp, SETTINGS_FILE)


def load_save_cfg():
    """Read the settings file at start; a broken or now-invalid file falls back to defaults."""
    try:
        c = _read_settings_file()
        if not c:
            return
        if isinstance(c.get("open_app"), str) and c["open_app"].strip():
            open_app_cfg["id"] = c["open_app"].strip()
        pano_state["auto"] = c.get("pano_auto") is True
        clock_sync["auto"] = c.get("clock_auto") is not False  # on unless switched off
        cfg = {"dir": validate_save_dir(c.get("dir")), "scheme": c.get("scheme", "original"),
               "prefix": str(c.get("prefix") or "")}
        if cfg["scheme"] not in SAVE_SCHEMES:
            raise ValueError
        if cfg["scheme"] == "prefix":
            _check_prefix(cfg["prefix"])
        save_cfg.update(cfg)
    except (OSError, ValueError, TypeError, AttributeError):
        pass


_dialog_lock = threading.Lock()
_DIALOG_PROMPT = "Choose the folder for the pictures"


class Forbidden(Exception):
    """Request refused for who asks (not for what failed): answered with 403, never 502."""


def pick_folder_dialog():
    """Open the OS folder dialog on the machine the server runs on; returns the path, "" on cancel.

    Fixed argument lists only, nothing from the page reaches a shell. Raises ValueError when no dialog is
    possible (the typed field keeps working)."""
    if sys.platform == "darwin":
        # activate first: a dialog started from a background process opens behind the browser
        cmd = ["osascript", "-e", 'tell application "System Events" to activate',
               "-e", 'POSIX path of (choose folder with prompt "%s")' % _DIALOG_PROMPT]
    elif sys.platform.startswith("win"):
        cmd = ["powershell", "-NoProfile", "-STA", "-Command",
               "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
               "Add-Type -AssemblyName System.Windows.Forms; "
               "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
               "if ($d.ShowDialog() -eq 'OK') { $d.SelectedPath }"]
    elif shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--directory", "--title=" + _DIALOG_PROMPT]
    else:
        raise ValueError("No folder dialog on this system (install zenity); type the folder instead")
    if not _dialog_lock.acquire(blocking=False):
        raise ValueError("A folder dialog is already open")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError("Folder dialog failed: %s; type the folder instead" % e)
    finally:
        _dialog_lock.release()
    if r.returncode == 1 and (sys.platform != "darwin" or "-128" in r.stderr):
        return ""  # cancel (osascript "User canceled" -128, zenity 1) is not an error
    if r.returncode != 0:
        raise ValueError("Folder dialog failed: %s" % (r.stderr.strip() or r.returncode))
    return r.stdout.strip()  # PowerShell prints nothing on cancel; validate_save_dir normalises the path


def public_save_cfg():
    return {**save_cfg, "effective_dir": captures_dir()}


def target_name(name, now=None):
    """Local file name by the chosen scheme (name = original name on the card)."""
    scheme = save_cfg["scheme"]
    if scheme == "datetime":
        # the file is fetched right after the shot, so the fetch time stands for the shot time
        return time.strftime("%Y%m%d_%H%M%S", now or time.localtime()) + "_" + name
    if scheme == "prefix" and save_cfg["prefix"]:
        return save_cfg["prefix"] + name
    return name


position = geotag.Position()  # REQ-F67 variant B: browser position for the saved copies
series_frames = []  # JPGs saved on the computer during the last time lapse series (for the deflicker)
deflicker_state = {"running": False, "done": 0, "total": 0, "error": None, "folder": None, "movie": None}


def note_series_frame(dest):
    if job["running"] and job["name"] == "Intervall" and dest.lower().endswith((".jpg", ".jpeg")):
        series_frames.append(dest)


astro = {"root": None, "kind": "lights", "stacking": False, "result": None, "error": None, "tool": None}


def astro_folder():
    """While an astro session runs, saved pictures go to its lights/darks/flats/biases folder."""
    return os.path.join(astro["root"], astro["kind"]) if astro["root"] else None


def astro_status():
    from . import stacking
    out = {k: v for k, v in astro.items()}
    out["counts"] = stacking.counts(astro["root"]) if astro["root"] else None
    out["stackers"] = {k: bool(v) for k, v in stacking.stackers().items()}
    return out


def astro_action(b):
    from . import stacking
    action = b.get("action")
    if action == "start":
        name = time.strftime("astro_%Y%m%d_%H%M%S")
        astro.update(root=stacking.make_session(os.path.join(captures_dir(), name)), kind="lights",
                     result=None, error=None)
    elif action == "kind":
        if not astro["root"]:
            raise ValueError("Start an astro session first")
        if b.get("kind") not in stacking.KINDS:
            raise ValueError("kind: one of %s" % ", ".join(stacking.KINDS))
        astro["kind"] = b["kind"]
    elif action == "end":
        astro.update(root=None, kind="lights")
    elif action == "stack":
        root = b.get("root") or astro["root"]
        if not root:
            raise ValueError("No astro session")
        root = os.path.realpath(root)
        if not root.startswith(os.path.realpath(captures_dir()) + os.sep):
            raise Forbidden("Only sessions in the save folder")
        if astro["stacking"]:
            raise CameraError("Stacking is already running")
        if job["running"]:
            raise CameraError("Wait until the series has ended")
        tool = b.get("tool")
        astro.update(stacking=True, result=None, error=None, tool=tool)

        def run():
            try:
                astro["result"] = stacking.stack(root, tool)
            except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
                astro["error"] = str(e)
            finally:
                astro["stacking"] = False
        threading.Thread(target=run, daemon=True).start()
    elif action is not None:
        raise ValueError("action: start, kind, end or stack")
    return astro_status()


def start_deflicker(window=15, fps=25, movie=True, size=None):
    """Deflicker the last time lapse series' JPGs into captures/timelapse_<time>/ and make an MP4 (if ffmpeg)."""
    from . import deflicker as dfl
    if deflicker_state["running"]:
        raise CameraError("Deflicker is already running")
    if job["running"]:
        raise CameraError("Wait until the time lapse series has ended")
    frames = [p for p in series_frames if os.path.isfile(p)]
    if len(frames) < 2:
        raise ValueError("No time lapse series on the computer: switch on Copy to computer before the series")
    window, fps = int(window), int(fps)
    if not 1 <= window <= 99 or not 1 <= fps <= 60:
        raise ValueError("Window 1 to 99 frames, 1 to 60 fps")
    size = size or dfl.DEFAULT_SIZE
    if size not in dfl.MOVIE_SIZES:
        raise ValueError("Movie size: one of %s" % ", ".join(dfl.MOVIE_SIZES))
    folder = os.path.join(captures_dir(), time.strftime("timelapse_%Y%m%d_%H%M%S"))
    deflicker_state.update(running=True, done=0, total=2 * len(frames), error=None, folder=folder, movie=None)

    def run():
        try:
            dfl.deflicker(frames, folder, window, progress=lambda d, t: deflicker_state.update(done=d, total=t))
            if movie:
                try:
                    deflicker_state["movie"] = dfl.make_movie(folder, folder + ".mp4", fps, size)
                except RuntimeError as e:
                    deflicker_state["error"] = str(e)
        except (ImportError, OSError, ValueError) as e:
            deflicker_state["error"] = ("numpy and imageio are needed: pip install numpy imageio"
                                        if isinstance(e, ImportError) else str(e))
        finally:
            deflicker_state["running"] = False

    threading.Thread(target=run, daemon=True).start()


# ---------- Panorama: join the frames of an SCN Panorama series (runs on the computer, USB and Wi-Fi) ----------
PANO_SCAN = 60  # newest JPGs looked at per place; each needs its file head from the camera once
pano_state = {"running": False, "done": 0, "total": 0, "error": None, "result": None, "id": None, "auto": False,
              "card_skipped": False}
pano_series = {}   # id (= name of the joined picture) -> {"files": [...], "local": all frames on the computer, ...}
_pano_tried = set()  # ids joined or found not to fit together: the automatic mode leaves them alone
_pano_lock = threading.Lock()
_pano_loaded = {}  # (path, size) on the card -> copy of an earlier try; its size differs once the position is in it
_pano_heads = {}   # (path, mtime_ns) -> picture info of a file on the computer


def _pano_idle(c):
    """The same camera is still connected and does nothing a file read would disturb (Playback is fine)."""
    return (c is not None and cam is c and not (
        busy.locked() or state["indexing"] or c.stage or state["take"] or state["movie"] or job["running"]
        or star_af_state["running"] or zoom_state["moving"] is not None))


def _pano_key(info):
    return (info["datetime"],) + tuple(info["panorama"])


def _pano_local_items():
    """Frames among the newest JPGs in the save folder, in shooting order, each frame once."""
    frames = {}
    for e in [e for e in local_files() if e["name"].lower().endswith((".jpg", ".jpeg"))][:PANO_SCAN]:
        p = os.path.join(captures_dir(), e["name"])
        try:
            key = (p, os.stat(p).st_mtime_ns)
            if key not in _pano_heads:
                with open(p, "rb") as f:
                    _pano_heads[key] = exif.picture_info(f.read(exif.HEAD_BYTES)) or {}
        except OSError:
            continue
        info = _pano_heads[key]
        if info.get("panorama") and info.get("datetime"):  # several copies of a frame count once
            frames[_pano_key(info)] = {"path": p, "name": e["name"], "local": True, "info": info}
    # files are not always saved in shooting order
    return [frames[k] for k in sorted(frames, key=lambda k: (k[0], k[2]))]


def _pano_card_items():
    """The newest JPGs on the card in shooting order; sets card_skipped when the camera could not be asked for all."""
    c, pano_state["card_skipped"] = cam, False
    if c is None:
        return []
    newest = [e for e in card_cache(conn_type) or [] if e["name"].lower().endswith((".jpg", ".jpeg"))][:PANO_SCAN]
    out = []
    for e in reversed(newest):
        it = {"path": e["path"], "name": e["name"], "size": e["size"], "local": False, "info": {}}
        try:
            if not _pano_idle(c):
                raise CameraError("Camera is busy")
            it["info"] = picture_info(e["path"]) or {}
        except (CameraError, OSError, AttributeError):  # AttributeError: disconnected meanwhile
            it["unread"] = pano_state["card_skipped"] = True
        out.append(it)
    return out


def pano_scan():
    """Panorama series among the newest pictures on the computer and on the card, newest first."""
    from . import panorama
    c = cam
    local, card = _pano_local_items(), _pano_card_items()
    copies = {_pano_key(i["info"]): i for i in local}
    for it in local + card:
        it["pano"] = it["info"].get("panorama") if it["info"].get("datetime") else None
    best = {}  # first frame -> series; the longer one wins (only some frames copied), on a tie the card's
    for s in panorama.find_series(card) + panorama.find_series(local):
        k = _pano_key(s[0]["info"])
        if k not in best or len(s) > len(best[k]):
            best[k] = s
    found = {}
    for s in best.values():
        files = [copies.get(_pano_key(f["info"]), f) for f in s]  # what is on the computer is not loaded again
        found[panorama.series_name(s[0]["info"], len(s))] = {
            "files": [{k: f[k] for k in ("path", "name", "size", "local") if k in f} for f in files],
            "local": all(f["local"] for f in files), "direction": s[0]["pano"][0],
            "datetime": s[0]["info"]["datetime"]}
    with _pano_lock:
        pano_series.clear()
        pano_series.update({k: s for k, s in found.items() if s["local"] or cam is c})
    if pano_state["auto"]:
        pano_auto()
    return pano_public()


def pano_forget_card():
    """After a disconnect: another camera may have other pictures under the same paths."""
    with _pano_lock:
        _pano_loaded.clear()
        for k in [k for k, s in pano_series.items() if not s["local"]]:
            del pano_series[k]


def pano_public():
    with _pano_lock:
        rows = sorted(pano_series.items(), key=lambda kv: kv[1]["datetime"], reverse=True)
    return {**pano_state, "series": [
        {"id": k, "names": [f["name"] for f in s["files"]], "local": s["local"], "direction": s["direction"],
         "datetime": s["datetime"], "joined": os.path.isfile(os.path.join(captures_dir(), k))} for k, s in rows]}


def pano_set_auto(on):
    pano_state["auto"] = bool(on)
    _pano_tried.clear()
    with _settings_lock:
        _write_settings_file({**_read_settings_file(), "pano_auto": bool(on)})


def pano_auto():
    """Join the next series without a result; called after each scan and after each finished picture."""
    for s in pano_public()["series"]:
        if not s["joined"] and s["id"] not in _pano_tried:
            try:
                start_pano(s["id"])
            except (CameraError, ValueError):
                pass  # already running: the end of that run calls again
            return


def pano_join_shots(files, way):
    """Join pictures taken with the Panorama guide of the page, in shooting order. files: [{"path", "size"}] on the
    card or [{"local": name}] in the save folder; way: pan direction in the stored picture."""
    from . import panorama
    if way not in panorama.WAYS:
        raise ValueError("Unknown pan direction")
    if not 2 <= len(files) <= panorama.MAX_FRAMES:
        raise ValueError("A panorama needs 2 to %d frames" % panorama.MAX_FRAMES)
    rows = []
    for f in files:
        name = str(f.get("local") or f.get("path") or "")
        if not name.lower().endswith((".jpg", ".jpeg")):
            raise ValueError("The panorama needs JPG pictures")
        if f.get("local"):
            in_astro = os.path.join(astro_folder() or "", os.path.basename(name))  # an astro session saves there
            rows.append({"path": in_astro if astro_folder() and os.path.isfile(in_astro) else capture_path(name), "name": os.path.basename(name), "local": True})
        else:
            rows.append({"path": name, "name": name.rsplit("/", 1)[-1], "size": f.get("size") or None, "local": False})
    sid = "PANO_%s_%d.jpg" % (time.strftime("%Y%m%d%H%M%S"), len(rows))
    with _pano_lock:
        pano_series[sid] = {"files": rows, "local": all(r["local"] for r in rows), "direction": None, "way": way,
                            "datetime": time.strftime("%Y-%m-%d %H:%M:%S")}
    start_pano(sid)


def start_pano(sid):
    """Copy the frames of a series to the computer if needed and join them there; the frames stay unchanged."""
    from . import panorama
    with _pano_lock:
        s = pano_series.get(sid)
        if s is None:
            raise ValueError("Panorama series not found, reload the card list")
        if pano_state["running"]:
            raise CameraError("A panorama is already being joined")
        dest = os.path.join(captures_dir(), sid)
        if os.path.exists(dest):
            raise ValueError("%s exists already" % sid)
        c, n = cam, len(s["files"])
        load = sum(not f["local"] for f in s["files"])
        if load and not _pano_idle(c):
            raise CameraError("Camera is busy" if c else "Not connected")
        total = load + 2 * n - 1
        pano_state.update(running=True, done=0, total=total, error=None, result=None, id=sid)

    def run():
        go_on = True
        try:
            paths = []
            for f in s["files"]:
                if f["local"]:
                    paths.append(f["path"])
                    continue
                key = (f["path"], f.get("size"))
                if not os.path.isfile(_pano_loaded.get(key, "")):
                    if not _pano_idle(c):
                        raise CameraError("Camera is busy" if cam is c else "Not connected")
                    _pano_loaded[key] = save_capture(*key)
                paths.append(_pano_loaded[key])
                pano_state["done"] += 1
            panorama.stitch(paths, dest, s["direction"], way=s.get("way"),
                            progress=lambda d, t: pano_state.update(done=load + d))
            pano_state["result"] = sid
            _pano_tried.add(sid)
            state["latest"] = sid
        except ImportError:
            pano_state["error"] = "numpy and Pillow are needed: pip install numpy Pillow"
            go_on = False
        except panorama.StitchError as e:
            pano_state["error"] = str(e)
            _pano_tried.add(sid)
        except (CameraError, AttributeError) as e:  # AttributeError: disconnected while the frames were loading
            pano_state["error"] = str(e) if isinstance(e, CameraError) else "Not connected"
            go_on = False  # passing trouble: the next scan tries again
        except (OSError, ValueError, MemoryError) as e:
            pano_state["error"] = str(e) or type(e).__name__
            go_on = False
        finally:
            pano_state["running"] = False
        if pano_state["auto"] and go_on:
            pano_auto()
    threading.Thread(target=run, daemon=True).start()


def geotag_saved(dest):
    """Write the page's GPS position into a saved copy (never to the camera); a failure only logs."""
    pos = position.fresh()
    if pos is None:
        return
    try:
        geotag.tag_file(dest, pos)
    except (OSError, ValueError, OverflowError, struct.error) as e:  # the picture itself is saved already
        print("GPS tag failed for %s: %s" % (dest, e), flush=True)


def save_capture(path, size=None):
    """Fetch a file from the card without overwriting existing ones."""
    folder = astro_folder() or captures_dir()
    os.makedirs(folder, exist_ok=True)
    stem, ext = os.path.splitext(target_name(os.path.basename(path)))
    dest = os.path.join(folder, stem + ext)
    n = 0
    while os.path.exists(dest):
        if size is not None and save_cfg["scheme"] != "datetime" and os.path.getsize(dest) == size:
            return dest
        n += 1
        dest = os.path.join(folder, "%s-%d%s" % (stem, n, ext))
    cam.fetch_file(path, dest + ".part")
    os.replace(dest + ".part", dest)
    geotag_saved(dest)
    note_series_frame(dest)
    if _hsl_auto_snapshot()["enabled"] and ext.lower() in (".jpg", ".jpeg", ".orf"):
        hsl_auto_run(dest)
    if ext.lower() in (".jpg", ".jpeg") or state["latest"] is None or \
            not state["latest"].lower().endswith((".jpg", ".jpeg")):
        state["latest"] = os.path.basename(dest)
    return dest


direct_shot = {"base": None, "t": 0.0, "exts": set()}  # base name of the shot being saved without a card


def direct_name(ext, now=None, late=False):
    """Camera-like base name for a picture that comes without a card (E-M1_YYYYMMDD-HHMMSS, the time it is
    saved). ORF and JPG of one shot share it: a new base starts when the extension was seen already or the
    last file is older than 15 s. `late`: a picture left over from an earlier shot, marked `_late`."""
    now = time.time() if now is None else now
    ext = ext.upper()
    if late:
        return time.strftime("E-M1_%Y%m%d-%H%M%S", time.localtime(now)) + "_late" + ext
    d = direct_shot
    if d["base"] is None or ext in d["exts"] or now - d["t"] > 15:
        d.update(base=time.strftime("E-M1_%Y%m%d-%H%M%S", time.localtime(now)), exts=set())
    d["exts"].add(ext)
    d["t"] = now
    return d["base"] + ext


DIRECT_MARGIN = 64 << 20  # free space kept beyond the picture size


def save_direct(ext, size, pieces, late=False):
    """USB without a card: store a picture the camera hands over in pieces (REQ-F61). Same folder and prefix
    scheme as save_capture. The pieces go to `name.part` as they arrive; the last one is requested from the
    camera with clear=1 (the camera then drops its copy), so folder, space and the .part file are checked
    BEFORE the first piece: a failure there leaves the picture in the camera. If only the final write fails,
    the bytes go to the temp folder and the error names that path. Never overwrites. Returns the path."""
    ext = ext if re.fullmatch(r"\.[A-Za-z0-9]{1,4}", ext or "") else ".BIN"
    folder = astro_folder() or captures_dir()
    try:
        os.makedirs(folder, exist_ok=True)
        free = shutil.disk_usage(folder).free
        if free < size + DIRECT_MARGIN:
            raise OSError("only %d MB free in %s, the picture needs %d MB" % (free >> 20, folder, size >> 20))
        name = direct_name(ext, late=late)
        if save_cfg["scheme"] == "prefix" and save_cfg["prefix"]:
            name = save_cfg["prefix"] + name  # "datetime" adds nothing: the name has the time already
        stem, ext = os.path.splitext(name)
        dest, n = os.path.join(folder, stem + ext), 0
        while os.path.exists(dest):
            n += 1
            dest = os.path.join(folder, "%s-%d%s" % (stem, n, ext))
        tmp = dest + ".part"
        f = open(tmp, "wb")
    except OSError as e:
        raise CameraError("Picture stays in the camera, not saved: %s" % e)
    jpeg, got, ok = bytearray(), 0, False
    try:
        with f:
            for piece in pieces:
                got += len(piece)
                final = got >= size
                if ext.lower() in (".jpg", ".jpeg"):
                    jpeg += piece
                try:
                    f.write(piece)
                    f.flush()
                    if final:
                        os.fsync(f.fileno())
                except OSError as e:
                    if not final:
                        raise
                    # the camera has dropped its copy already: keep the bytes somewhere
                    fd, rescue = tempfile.mkstemp(prefix="omcap-", suffix=ext)
                    with os.fdopen(fd, "wb") as g:
                        g.write(piece)
                    raise CameraError("Last piece could not be written (%s); it is in %s and the first part in %s"
                                      % (e, rescue, tmp))
        try:
            os.replace(tmp, dest)
        except OSError as e:
            # the camera has dropped its copy already: the .part file is the only one
            raise CameraError("Picture could not be renamed (%s); the picture is in %s" % (e, tmp))
        ok = True
    finally:
        if not ok and os.path.exists(tmp) and got < size:
            os.remove(tmp)  # the camera still has the file: nothing worth keeping
    geotag_saved(dest)
    note_series_frame(dest)
    if _hsl_auto_snapshot()["enabled"] and ext.lower() in (".jpg", ".jpeg", ".orf"):
        hsl_auto_run(dest)
    if ext.lower() in (".jpg", ".jpeg"):
        remember_fast_shot(bytes(jpeg))  # shown as the last shot; there is no card copy to take over
        state["latest"] = os.path.basename(dest)
    elif state["latest"] is None or not state["latest"].lower().endswith((".jpg", ".jpeg")):
        state["latest"] = os.path.basename(dest)
    return dest


def card_snapshot():
    if state["transfer"] != "both" or conn_type == "usb":
        return None
    return {e["path"] for e in cam.images()}


def pull_new(seen):
    """Fetch new files from the card; the card needs a moment after the shot."""
    state["transfer_error"] = None
    try:
        for attempt in range(3):
            new = [e for e in cam.images() if e["path"] not in seen]
            if new:
                for e in jpg_last(new, lambda e: e["name"]):
                    save_capture(e["path"], e["size"])
                    seen.add(e["path"])
                return
            time.sleep(1.5)
        state["transfer_error"] = "No new file found on the card"
    except (CameraError, OSError, ET.ParseError) as e:
        state["transfer_error"] = str(e)


def shot(seen):
    new = cam.shoot()
    invalidate_device()  # card space has changed
    if conn_type == "usb":  # USB reports the new files directly
        cam.refresh_card()  # the card may have been taken out or put in; cached for the state
        if not new:
            return cam.take_direct_files()  # no card: saved to the computer already (REQ-F61)
        remember_shot(new)
        if state["transfer"] == "both":
            state["transfer_error"] = None
            try:
                for path in jpg_last(new):
                    save_capture(path)
            except (CameraError, OSError) as e:
                state["transfer_error"] = str(e)
    elif seen is not None:
        pull_new(seen)


def run_job(name, total, work):
    with job_lock:  # two requests at once: only one may start
        if job["running"]:
            raise CameraError("A series is already running")
        ensure_idle()
        stop_job.clear()
        job.update(name=name, running=True, done=0, total=total, error=None)

    def runner():
        try:
            with capture():
                work(card_snapshot())
        except (CameraError, WriteBlocked, OSError, ValueError, ET.ParseError) as e:
            job["error"] = str(e)
        finally:
            job["running"] = False

    threading.Thread(target=runner, daemon=True).start()


def start_interval(count, seconds):
    count, seconds = int(count), float(seconds)
    if not 1 <= count <= 999:
        raise ValueError("Frame count must be between 1 and 999")
    if not (math.isfinite(seconds) and seconds >= MIN_INTERVAL):  # "NaN" and "inf" as text pass float()
        raise ValueError("Interval must be at least %d s" % MIN_INTERVAL)

    def work(seen):
        for i in range(count):
            if stop_job.is_set():
                return
            begin = time.monotonic()
            shot(seen)
            job["done"] = i + 1
            if i + 1 < count:
                stop_job.wait(max(0, seconds - (time.monotonic() - begin)))

    series_frames.clear()
    run_job("Intervall", count, work)


def bracket_plan(enum, current, frames, step):
    """Exposure values of a series, step in thirds of the camera grid."""
    if frames not in (3, 5, 7) or step not in (1, 2, 3):
        raise ValueError("Bracketing: 3, 5 or 7 frames, step 1 to 3")
    i = enum.index(current)
    wanted = [i + k * step for k in range(-(frames // 2), frames // 2 + 1)]
    if wanted[0] < 0 or wanted[-1] >= len(enum):
        raise ValueError("Bracketing exceeds the camera's compensation range")
    return [enum[j] for j in wanted]


def start_bracket(frames, step):
    p = cam.props()["expcomp"]
    plan = bracket_plan(p["enum"], p["value"], int(frames), int(step))

    def work(seen):
        try:
            for i, value in enumerate(plan):
                if stop_job.is_set():
                    return
                cam.set_prop("expcomp", value)
                shot(seen)
                job["done"] = i + 1
        finally:
            cam.set_prop("expcomp", p["value"])

    run_job("Reihe", len(plan), work)


def start_star_af(x=None, y=None, zoom=True, boost=True, priority="speed"):
    """Automatic USB Star AF (REQ-F24): temporary LV Boost (d0ea), optional full-frame star search,
    Zoom AF x10, coarse-to-fine V-curve via OMD_MFDrive (0x9487), and switch S-AF+MF -> MF on success."""
    global star_af_thread
    if conn_type != "usb":
        raise CameraError("Auto Star AF needs a USB cable. Turn the focus ring and watch the number.")
    if not cam.allow_write:
        raise WriteBlocked("Read-only mode: start with --allow-write")
    if not live.running:
        raise CameraError("Start the live view first")
    if state.get("movie") is not None or (hasattr(cam, "take_mode") and cam.take_mode() == "movie"):
        raise CameraError("Star AF is only available in photo shooting modes")
    prio = str(priority or "speed").lower()
    if prio not in star_af.PRIORITIES:
        raise CameraError("Unknown Star AF priority: %s" % priority)
    frames_per_step, settle_s = star_af.PRIORITIES[prio]
    star_af._image_deps()
    explicit_pt = x is not None and y is not None
    cx = max(0.05, min(0.95, float(x))) if explicit_pt else 0.5
    cy = max(0.05, min(0.95, float(y))) if explicit_pt else 0.5

    with star_af_lock:
        if job["running"] or star_af_state["running"]:
            raise CameraError("A series or Star AF is already running")
        ensure_idle()
        fm = cam.focus_mode()
        if fm not in ("1", "32769"):  # MF (1) or S-AF+MF (32769): 0x9487 is ignored in S-AF/C-AF
            raise CameraError("Star AF needs AF mode MF or S-AF+MF (switch AF mode first)")
        stop_job.clear()
        star_af_state.update(running=True, phase="coarse", code="starting", hfr=None, best_hfr=None,
                             start_hfr=None, step=0, message="Star AF running", error=None,
                             saturated=False, switched_to_mf=False, boost_on=False,
                             priority=prio, samples=[])
        cam_ref, live_ref = cam, live

        def runner():
            try:
                with capture():
                    boost_before = None
                    zoomed_by_us = False
                    try:
                        def grab():
                            _, frame, _ = live_ref.wait_frame(live_ref.seq, 1.5)
                            return frame

                        # d0ea is the Live View Boost of the "Others" row: it acts in P/A/S only (M has its own rows)
                        if boost and hasattr(cam_ref, "set_lv_boost") and cam_ref.take_mode() in ("P", "A", "S"):
                            try:
                                boost_before = cam_ref.set_lv_boost(3)  # d0ea = 3 (On2) for dim night live view
                                if boost_before is not None:
                                    star_af_state["boost_on"] = True
                                    star_af_restore["boost"] = boost_before
                                if boost_before is not None and boost_before != 3:
                                    if stop_job.wait(0.35):
                                        star_af_state.update(phase="stopped", code="stopped", message="Star AF stopped")
                                        return
                            except (CameraError, WriteBlocked):
                                boost_before = None

                        mx, my = cx, cy
                        if not explicit_pt and not getattr(cam_ref, "loupe_on", False):
                            star_af_state.update(code="searching", message="Searching for a star…")
                            f0 = grab()
                            if stop_job.is_set():
                                star_af_state.update(phase="stopped", code="stopped", message="Star AF stopped")
                                return
                            if f0:
                                hit = star_af.find_brightest_star_jpeg(f0)
                                if hit.get("found"):
                                    mx, my = hit["x"], hit["y"]

                        if zoom and not getattr(cam_ref, "loupe_on", False):
                            star_af_state.update(code="zooming", message="Zooming to ×10…")
                            cam_ref.loupe(True, 10, mx, my)
                            zoomed_by_us = True
                            if stop_job.wait(0.6):
                                star_af_state.update(phase="stopped", code="stopped", message="Star AF stopped")
                                return
                            mx, my = 0.5, 0.5
                        elif getattr(cam_ref, "loupe_on", False):
                            mx, my = 0.5, 0.5

                        def on_progress(info):
                            star_af_state.update(
                                phase=info.get("phase"),
                                code=info.get("code"),
                                message=info.get("message"),
                                step=info.get("step", star_af_state["step"]),
                                hfr=info.get("hfr"),
                                best_hfr=info.get("best_hfr"),
                                start_hfr=info.get("start_hfr"),
                                saturated=bool(info.get("saturated")),
                                samples=info.get("samples", []),
                            )

                        res = star_af.AutoStarAF(
                            drive_fn=cam_ref.mf_drive,
                            grab_fn=grab,
                            stop_event=stop_job,
                            on_progress=on_progress,
                            cx=mx,
                            cy=my,
                            frames_per_step=frames_per_step,
                            settle_s=settle_s,
                        ).run()
                        if res.get("phase") == "error":
                            star_af_state["error"] = res.get("message")
                        elif res.get("phase") == "done" and fm == "32769":
                            # In S-AF+MF the next Take picture would refocus and lose star focus: switch to MF
                            try:
                                cam_ref.set_prop("focusmode", "1")
                                star_af_state["switched_to_mf"] = True
                                star_af_state["message"] = (star_af_state["message"] or "") + " · switched to MF"
                            except (CameraError, WriteBlocked):
                                star_af_state["message"] = (star_af_state["message"] or "") + " · switch to MF before shooting"
                    finally:
                        star_af_restore.clear()
                        if zoomed_by_us and hasattr(cam_ref, "loupe"):
                            try:
                                cam_ref.loupe(False)
                            except Exception:
                                pass
                        if boost_before is not None and boost_before != 3 and hasattr(cam_ref, "set_lv_boost"):
                            try:
                                cam_ref.set_lv_boost(boost_before)
                            except Exception:
                                pass
                        star_af_state["boost_on"] = False
            except Exception as e:
                star_af_state.update(phase="error", code="error", error=str(e), message=str(e))
            finally:
                star_af_state["running"] = False

        t = threading.Thread(target=runner, daemon=True)
        star_af_thread = t
        t.start()


def orf_preview(path):
    """Largest embedded JPEG of an ORF file (browsers cannot show ORF)."""
    with open(path, "rb") as f:
        data = f.read()
    best, i = b"", data.find(b"\xff\xd8\xff")
    while i >= 0:
        end = data.find(b"\xff\xd9", i)
        if end < 0:
            break
        if end + 2 - i > len(best):
            best = data[i:end + 2]
        i = data.find(b"\xff\xd8\xff", end)
    return best


def local_files():
    folder = captures_dir()
    if not os.path.isdir(folder):
        return []
    out = []
    for name in os.listdir(folder):
        p = os.path.join(folder, name)
        if name.lower().endswith((".jpg", ".jpeg", ".orf")) and os.path.isfile(p):
            out.append({"name": name, "size": os.path.getsize(p), "mtime": os.path.getmtime(p)})
    return sorted(out, key=lambda e: e["mtime"], reverse=True)


# ---------- Software HSL (runs on the computer, so it works over USB and Wi-Fi) ----------
HSL_OUT = os.path.join(os.getcwd(), "out", "hsl")
hsl_lock = threading.Lock()      # one render at a time (an ORF needs a few 100 MB)
_hsl_store_lock = threading.Lock()
_hsl_preview_cache = collections.OrderedDict()  # (path, mtime_ns, max_width | "crop", auto_bright) -> (float32 rgb, full_width)
_HSL_CACHE_MAX = 6
hsl_auto = {"enabled": False, "preset": "Neutral", "intensity": 1.0, "auto_bright": False, "error": None}


def _hsl_module():
    try:
        from omcap import hsl
        import imageio.v2  # noqa: F401
    except ImportError as e:
        raise ValueError("HSL needs numpy and imageio (RAW also rawpy): %s" % e)
    return hsl


def _hsl_my_looks_file():
    return os.path.join(HSL_OUT, "my_looks.json")


def _hsl_slots_file():
    return os.path.join(HSL_OUT, "hsl_slots.json")


def _atomic_json_write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _read_my_looks_locked():
    hsl = _hsl_module()
    path = _hsl_my_looks_file()
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        out = []
        for item in data.get("looks", []):
            prof = hsl.validate_profile(item)
            lid = str(item.get("id") or ("my_" + re.sub(r"[^a-zA-Z0-9_-]+", "_", prof["name"]).strip("_").lower()))
            entry = {"id": lid, "name": prof["name"], "sectors": prof["sectors"]}
            if prof.get("tone"):
                entry["tone"] = prof["tone"]
            out.append(entry)
        return out
    except (ValueError, OSError, json.JSONDecodeError, TypeError, AttributeError):
        with contextlib.suppress(OSError):
            os.replace(path, path + ".bad")
        return []


def hsl_my_looks():
    """Return user-saved looks from HSL_OUT/my_looks.json."""
    with _hsl_store_lock:
        return _read_my_looks_locked()


def hsl_save_my_look(look):
    """Save or update a user look in HSL_OUT/my_looks.json."""
    hsl = _hsl_module()
    if not isinstance(look, dict):
        raise ValueError("look must be an object")
    prof = hsl.validate_profile(look)
    name = prof["name"].strip() or "My look"
    if any(p["name"].lower() == name.lower() for p in hsl.load_presets()):
        raise ValueError("Cannot overwrite a built-in look: %s" % name)
    with _hsl_store_lock:
        existing = _read_my_looks_locked()
        match = next((e for e in existing if e.get("name", "").lower() == name.lower()), None)
        lid = str(look.get("id") or (match["id"] if match else "my_%d" % int(time.time() * 1000)))
        if match and match["id"] != lid:
            lid = match["id"]
        entry = {"id": lid, "name": name, "sectors": prof["sectors"]}
        if prof.get("tone"):
            entry["tone"] = prof["tone"]
        updated = [e for e in existing if e.get("id") != lid and e.get("name", "").lower() != name.lower()]
        updated.append(entry)
        _atomic_json_write(_hsl_my_looks_file(), {"looks": updated})
        return _read_my_looks_locked()


def hsl_delete_my_look(look_id):
    """Delete a user look by id from HSL_OUT/my_looks.json."""
    lid = str(look_id or "")
    with _hsl_store_lock:
        existing = _read_my_looks_locked()
        updated = [e for e in existing if e.get("id") != lid]
        if os.path.isfile(_hsl_my_looks_file()) or updated:
            _atomic_json_write(_hsl_my_looks_file(), {"looks": updated})
        return _read_my_looks_locked()


def _read_slots_locked():
    hsl = _hsl_module()
    path = _hsl_slots_file()
    if os.path.isfile(path):
        try:
            slots = hsl.load_slots(path)
            while len(slots) < 3:
                slots.append(hsl.neutral_profile("COLOR%d" % (len(slots) + 1)))
            return slots[:3]
        except (ValueError, OSError, json.JSONDecodeError, TypeError):
            with contextlib.suppress(OSError):
                os.replace(path, path + ".bad")
    return [hsl.neutral_profile("COLOR%d" % (i + 1)) for i in range(3)]


def hsl_slots():
    """Return the 3 COLOR1-3 slots from HSL_OUT/hsl_slots.json."""
    with _hsl_store_lock:
        return _read_slots_locked()


def hsl_save_slot(slot_idx, profile):
    """Save a profile into COLOR1-3 slot (0..2)."""
    hsl = _hsl_module()
    if isinstance(slot_idx, bool) or not isinstance(slot_idx, int) or not 0 <= slot_idx <= 2:
        raise ValueError("slot must be 0, 1 or 2")
    prof = hsl.validate_profile(profile)
    prof["name"] = "COLOR%d" % (slot_idx + 1)
    with _hsl_store_lock:
        slots = _read_slots_locked()
        slots[slot_idx] = prof
        _atomic_json_write(_hsl_slots_file(), {"slots": slots})
        return slots


def _resolve_hsl_profile(hsl, profile):
    if isinstance(profile, dict):
        return hsl.validate_profile(profile)
    ref = str(profile or "Neutral")
    for p in hsl.load_presets():
        if p["name"].lower() == ref.lower():
            return p
    for look in hsl_my_looks():
        if look["id"] == ref or look["name"].lower() == ref.lower():
            return hsl.validate_profile(look)
    raise ValueError("no such preset or look: %s" % ref)


def _clamp01(v):
    f = float(1.0 if v is None else v)
    return 1.0 if not math.isfinite(f) else max(0.0, min(1.0, f))


def hsl_presets_payload():
    hsl = _hsl_module()
    looks = hsl.load_presets()
    return {
        "presets": [p["name"] for p in looks],
        "looks": looks,
        "my_looks": hsl_my_looks(),
        "slots": hsl_slots(),
        "auto": dict(hsl_auto),
    }


def _hsl_decode_inline(image, max_width, hsl):
    s = str(image)
    if "," in s and s.startswith("data:"):
        s = s.split(",", 1)[1]
    if len(s) > 12_000_000:
        raise ValueError("Preview image too large")
    raw_bytes = base64.b64decode(s)
    import imageio.v2 as imageio
    import numpy as np
    try:
        from PIL import Image, ImageOps
        try:
            im = Image.open(io.BytesIO(raw_bytes))
        except Image.DecompressionBombError:
            raise ValueError("Preview image too many pixels")
        with im:
            if im.width * im.height > 30_000_000:
                raise ValueError("Preview image too many pixels")
            im = ImageOps.exif_transpose(im).convert("RGB")
            if max(im.size) > max_width:
                im.thumbnail((max_width, max_width))
            return np.asarray(im, dtype=np.float32) / np.float32(255.0)
    except ImportError:
        img = np.asarray(imageio.imread(io.BytesIO(raw_bytes)))[..., :3]
        if img.shape[0] * img.shape[1] > 30_000_000:
            raise ValueError("Preview image too many pixels")
        rgb = img.astype(np.float32) / np.float32(255.0)
        return hsl._resize_max_width(rgb, max_width)


def hsl_preview(name=None, profile=None, max_width=960, intensity=1.0, auto_bright=False, image=None, crop=False):
    """Render a downscaled (or 100 % centre crop) JPEG preview in memory (writes nothing to disk).

    Source is either a file in captures/ (name) or an inline base64 JPEG (image, for shots still on the camera).
    """
    if not isinstance(crop, bool):
        raise ValueError("crop must be a boolean")
    hsl = _hsl_module()
    prof = _resolve_hsl_profile(hsl, profile)
    mw = max(64, min(1600, int(max_width or 960)))
    k = _clamp01(intensity)
    ab = bool(auto_bright)
    import imageio.v2 as imageio
    if name:
        src = capture_path(name)
        st_mtime = os.stat(src).st_mtime_ns
        key = (src, st_mtime, "crop" if crop else mw, ab)
        with hsl_lock:
            entry = _hsl_preview_cache.get(key)
            rgb, full_w = entry if entry is not None else (None, None)
            if rgb is None and not crop:
                for ckey, (crgb, _) in reversed(_hsl_preview_cache.items()):
                    if (ckey[0] == src and ckey[1] == st_mtime and ckey[3] == ab
                            and isinstance(ckey[2], int) and ckey[2] >= mw):
                        rgb = hsl._resize_max_width(crgb, mw)
                        break
            if rgb is None:
                if crop:
                    rgb, _, full_w = hsl.read_crop_preview_source(src, auto_bright=ab)
                else:
                    rgb, _ = hsl.read_preview_source(src, max_width=mw, auto_bright=ab)
                _hsl_preview_cache[key] = (rgb, full_w)
                while len(_hsl_preview_cache) > _HSL_CACHE_MAX:
                    _hsl_preview_cache.popitem(last=False)
            elif key in _hsl_preview_cache:
                _hsl_preview_cache.move_to_end(key)
            u8 = hsl.render_preview(rgb, prof, intensity=k, full_width=full_w)
    elif image:
        with hsl_lock:
            rgb = _hsl_decode_inline(image, mw, hsl)
            u8 = hsl.render_preview(rgb, prof, intensity=k)
    else:
        raise ValueError("Need name or image for HSL preview")
    buf = io.BytesIO()
    imageio.imwrite(buf, u8, format="JPEG", quality=90 if (crop and name) else 85)
    return buf.getvalue()


def hsl_apply(name, profile, tiff=False, intensity=1.0, auto_bright=False):
    """Apply a profile (preset name or profile dict) to a file in captures/.

    Writes <stem>_<EXT>_hsl.jpg (and <stem>_<EXT>_hsl.tif for ORF if tiff) to HSL_OUT, never next to the source.
    """
    hsl = _hsl_module()
    src = capture_path(name)
    prof = _resolve_hsl_profile(hsl, profile)
    k = _clamp01(intensity)
    ab = bool(auto_bright)
    import imageio.v2 as imageio
    import numpy as np
    with hsl_lock:
        rgb, is_raw = hsl._read_image(src, auto_bright=ab)
        res = hsl.apply_hsl(rgb, prof, intensity=k)
        stem, ext = os.path.splitext(os.path.basename(src))
        stem += "_" + ext[1:].upper()  # x.JPG and x.ORF must not overwrite each other
        os.makedirs(HSL_OUT, exist_ok=True)
        out = stem + "_hsl.jpg"
        imageio.imwrite(os.path.join(HSL_OUT, out), hsl._to_u8(res), quality=95)
        res_tif = None
        if is_raw and tiff:
            res_tif = stem + "_hsl.tif"
            imageio.imwrite(os.path.join(HSL_OUT, res_tif), (np.clip(res, 0, 1) * 65535 + 0.5).astype("uint16"))
    return {"name": out, "tiff": res_tif, "source": os.path.basename(src)}


def _hsl_auto_snapshot():
    with _hsl_store_lock:
        return dict(hsl_auto)


def hsl_out_path(name):
    return served_path(HSL_OUT, name)


def hsl_auto_run(dest):
    """After a save to the computer: extra _hsl.jpg in a background thread (errors go to state)."""
    cfg = _hsl_auto_snapshot()

    def run():
        try:
            hsl_apply(os.path.basename(dest), cfg["preset"],
                      intensity=cfg["intensity"],
                      auto_bright=cfg["auto_bright"])
            with _hsl_store_lock:
                hsl_auto["error"] = None
        except (ValueError, KeyError, OSError) as e:
            with _hsl_store_lock:
                hsl_auto["error"] = str(e)
    threading.Thread(target=run, daemon=True).start()


# Computer-side AI Denoise & Upscaler (REQ-F58): never touches the camera, writes only to AI_OUT.
AI_OUT = os.path.join(os.getcwd(), "out", "ai")
AI_MODELS = os.path.join(os.getcwd(), "out", "ai_models")
ai_lock = threading.Lock()


def _ai_module():
    try:
        from . import ai
        return ai
    except ImportError as e:
        raise ValueError("AI denoise/upscale needs numpy and Pillow (install with: pip install '.[ai]')") from e


def _ai_model_dirs():
    env = os.environ.get("OMCAP_AI_MODELS", "").strip()
    return [d for d in (env, AI_MODELS) if d]


def ai_out_path(name):
    return served_path(AI_OUT, name)


def ai_status():
    return _ai_module().status(_ai_model_dirs())


def _decode_inline_rgb(image_b64):
    if not isinstance(image_b64, str) or not image_b64 or len(image_b64) > 12 * 1024 * 1024:
        raise ValueError("Inline image missing or too large (max 12 MB)")
    if "," in image_b64[:64] and image_b64.startswith("data:"):
        image_b64 = image_b64.split(",", 1)[1]
    raw = base64.b64decode(image_b64, validate=True)
    import numpy as np
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(raw))
    except Image.DecompressionBombError:
        raise ValueError("Inline image exceeds 30 MP limit")
    with im:
        if im.width * im.height > 30_000_000:
            raise ValueError("Inline image exceeds 30 MP limit")
        im = ImageOps.exif_transpose(im).convert("RGB")
        return np.asarray(im, dtype=np.float32) / np.float32(255.0)


def _norm_strength(v):
    f = float(50.0 if v is None else v)
    if not (0.0 <= f <= 100.0):
        raise ValueError("strength must be between 0 and 100")
    return f / 100.0


def _norm_ai_params(denoise, strength, scale, iso):
    if not isinstance(denoise, bool):
        raise ValueError("denoise must be a boolean")
    if isinstance(scale, bool) or not isinstance(scale, int) or scale not in (1, 2, 4):
        raise ValueError("scale must be 1, 2, or 4")
    if iso is not None:
        if isinstance(iso, bool) or not isinstance(iso, int) or not (50 <= iso <= 102400):
            raise ValueError("iso must be an integer between 50 and 102400")
    return denoise, _norm_strength(strength), scale, iso


def ai_preview(name=None, denoise=True, strength=75.0, scale=1, iso=None, max_width=960, image=None,
               crop=False, before=False):
    ai = _ai_module()
    if isinstance(max_width, bool) or not isinstance(max_width, int):
        raise ValueError("max_width must be an integer")
    mw = max(64, min(1600, max_width))
    dn, s01, sc, iso_val = _norm_ai_params(denoise, strength, scale, iso)
    if not isinstance(crop, bool) or not isinstance(before, bool):
        raise ValueError("crop and before must be booleans")
    try:
        if crop and name and not image:
            # 100 % centre crop, so the effect of Denoise/Upscale is visible (a 960 px preview hides it)
            with ai_lock:
                return ai.process_crop_preview(
                    capture_path(name), scale=sc, denoise=dn, strength=s01, iso=iso_val,
                    models_dir=_ai_model_dirs(), before=before,
                )
        src = _decode_inline_rgb(image) if image else capture_path(name)
        with ai_lock:
            return ai.process_preview(
                src, max_width=mw, denoise=dn, strength=s01,
                scale=sc, iso=iso_val, models_dir=_ai_model_dirs(),
            )
    except (ImportError, RuntimeError) as e:
        raise ValueError("AI preview failed: %s (install with: pip install '.[ai]')" % e) from e


def ai_apply(name, denoise=True, strength=75.0, scale=1, iso=None, tiff=False):
    ai = _ai_module()
    dn, s01, sc, iso_val = _norm_ai_params(denoise, strength, scale, iso)
    if not isinstance(tiff, bool):
        raise ValueError("tiff must be a boolean")
    src = capture_path(name)
    try:
        with ai_lock:
            return ai.process_image(
                src, AI_OUT, denoise=dn, strength=s01,
                scale=sc, iso=iso_val, tiff=tiff, models_dir=_ai_model_dirs(),
            )
    except (ImportError, RuntimeError) as e:
        raise ValueError("AI processing failed: %s (install with: pip install '.[ai]')" % e) from e


# OM Workspace (OM System's free raw developer) for "Open in OM Workspace": the macOS app bundle and the
# Windows program folder. All of them are checked on every system - a path that does not exist is one stat.
OM_WORKSPACE_DIRS = (
    "/Applications/OM Workspace.app",
    os.path.expanduser("~/Applications/OM Workspace.app"),
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "OM System", "OM Workspace"),
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "OM Digital Solutions", "OM Workspace"),
    os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "OM System", "OM Workspace"),
    os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 "OM Digital Solutions", "OM Workspace"),
)


def om_workspace_exe():
    """The Windows program in one of those folders, or None (macOS starts the bundle with `open -a`)."""
    for d in OM_WORKSPACE_DIRS:
        if d.endswith(".app") or not os.path.isdir(d):
            continue
        for name in ("OM Workspace.exe", "OMWorkspace.exe", "OMWorkspaceWin.exe"):
            exe = os.path.join(d, name)
            if os.path.isfile(exe):
                return exe
    return None


# Known photo / RAW editors for "Open with ..." (REQ-F57): OM Workspace is the reference default on install,
# and users can freely switch to any other installed editor (remembered in SETTINGS_FILE).
# Entries are an allowlist: /api/open never launches arbitrary command strings.
_PF = os.environ.get("ProgramFiles", r"C:\Program Files")
OPEN_APP_CANDIDATES = (
    ("om_workspace", "OM Workspace", (), ()),
    ("topaz_photo", "Topaz Photo", ("Topaz Photo.app", "Topaz Photo AI.app"),
     (os.path.join(_PF, "Topaz Labs LLC", "Topaz Photo AI", "Topaz Photo AI.exe"),
      os.path.join(_PF, "Topaz Labs LLC", "Topaz Photo", "Topaz Photo.exe"))),
    ("photoshop", "Adobe Photoshop",
     ("Adobe Photoshop */Adobe Photoshop *.app", "Adobe Photoshop *.app", "Adobe Photoshop.app"),
     (os.path.join(_PF, "Adobe", "Adobe Photoshop*", "Photoshop.exe"),)),
    ("lightroom", "Adobe Lightroom Classic",
     ("Adobe Lightroom Classic/Adobe Lightroom Classic.app", "Adobe Lightroom Classic.app"),
     (os.path.join(_PF, "Adobe", "Adobe Lightroom Classic", "Lightroom.exe"),)),
    ("photomator", "Photomator", ("Photomator.app",), ()),
    ("pixelmator", "Pixelmator Pro", ("Pixelmator Pro.app",), ()),
    ("affinity", "Affinity", ("Affinity.app", "Affinity Photo *.app", "Affinity Photo.app"),
     (os.path.join(_PF, "Affinity", "Photo*", "Photo.exe"),)),
    ("dxo_pureraw", "DxO PureRAW", ("DxO PureRAW *.app", "DxO PureRAW.app"),
     (os.path.join(_PF, "DxO", "DxO PureRAW*", "DxO.PureRAW.exe"),)),
    ("darktable", "darktable", ("darktable.app",),
     (os.path.join(_PF, "darktable", "bin", "darktable.exe"),)),
    ("rawtherapee", "RawTherapee", ("RawTherapee.app",),
     (os.path.join(_PF, "RawTherapee", "rawtherapee.exe"),)),
)
MAC_APP_DIRS = ("/Applications", os.path.expanduser("~/Applications"))
open_app_cfg = {"id": None}


def installed_open_apps():
    """Return installed photo editors from OPEN_APP_CANDIDATES as [{id, name, target}]."""
    found = []
    for app_id, label, mac_bundles, win_exes in OPEN_APP_CANDIDATES:
        target = None
        if app_id == "om_workspace":
            if sys.platform == "darwin":
                for d in OM_WORKSPACE_DIRS:
                    if d.endswith(".app") and os.path.isdir(d):
                        target = d
                        break
            else:
                target = om_workspace_exe()
        elif sys.platform == "darwin":
            for b in mac_bundles:
                for root in MAC_APP_DIRS:
                    p = os.path.join(root, b)
                    if "*" in b or "?" in b:
                        hits = [m for m in sorted(glob.glob(p), reverse=True) if os.path.isdir(m)]
                        if hits:
                            target = hits[0]
                            break
                    elif os.path.isdir(p):
                        target = p
                        break
                if target:
                    break
        elif sys.platform.startswith("win"):
            for exe in win_exes:
                if "*" in exe or "?" in exe:
                    hits = [m for m in sorted(glob.glob(exe), reverse=True) if os.path.isfile(m)]
                    if hits:
                        target = hits[0]
                        break
                elif os.path.isfile(exe):
                    target = exe
                    break
        if target:
            found.append({"id": app_id, "name": label, "target": target})
    return found


def current_open_app(apps=None):
    """Remembered workflow app if installed, else OM Workspace (install reference), else first installed app."""
    apps = installed_open_apps() if apps is None else apps
    ids = {a["id"] for a in apps}
    with _settings_lock:
        saved = open_app_cfg["id"]
    if saved and saved in ids:
        return saved
    if "om_workspace" in ids:
        return "om_workspace"
    return apps[0]["id"] if apps else None


def set_open_app(app_id, apps=None):
    """Validate and persist the remembered target editor in SETTINGS_FILE."""
    apps = installed_open_apps() if apps is None else apps
    if not any(a["id"] == app_id for a in apps):
        raise ValueError("Program not installed: %s" % app_id)
    with _settings_lock:
        open_app_cfg["id"] = app_id
        _write_settings_file({**_read_settings_file(), "open_app": app_id})
    return app_id


def finite(text):
    """JSON number for _body: NaN and Infinity (also 1e999) pass every "less than" check, so refuse them."""
    v = float(text)
    if not math.isfinite(v):
        raise ValueError("Numbers must be finite")
    return v


PICTURE_EXT = (".jpg", ".jpeg", ".orf", ".tif", ".tiff")  # the only files the app serves from its folders


def served_path(folder, name):
    """A picture directly in folder: no other file type and no symlink (a phone over --lan reads these)."""
    p = os.path.join(folder, os.path.basename(str(name)))
    if (not p.lower().endswith(PICTURE_EXT) or os.path.islink(p) or not os.path.isfile(p)
            or os.path.dirname(os.path.realpath(p)) != os.path.realpath(folder)):
        raise KeyError("File not found: %s" % name)
    return p


def capture_path(name):
    return served_path(captures_dir(), name)


def card_cache(kind, imgs=None):
    """Card list saved on the computer per connection type (the camera needs ~3 ms per file,
    about 8 s for 2900 files over Wi-Fi). With `imgs` store it, else return it or None."""
    path = os.path.join(os.path.dirname(PREVIEW_CACHE), "cardlist_%s.json" % kind)
    if imgs is not None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=os.path.dirname(path), suffix=".part", delete=False,
                                         encoding="utf-8") as f:
            json.dump(imgs, f)  # own temp file per request: two tabs may save at once
        os.replace(f.name, path)
        return imgs
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def cached_preview(kind, path, size, fetch):
    """Preview from the card, cached on disk (key: path, file size, kind).

    Without a file size nothing is cached, because a different image could hide behind the path.
    """
    if not size:
        return fetch()
    # one plain file name: no separator of any system may leave the cache folder
    name = re.sub(r"[^A-Za-z0-9._-]", "_", "%s_%s_%s.jpg" % (path.strip("/"), int(size), kind))
    dest = os.path.join(PREVIEW_CACHE, name)
    if os.path.isfile(dest):
        with open(dest, "rb") as f:
            return f.read()
    data = fetch()
    if data[:2] == b"\xff\xd8":
        os.makedirs(PREVIEW_CACHE, exist_ok=True)
        with open(dest + ".part", "wb") as f:
            f.write(data)
        os.replace(dest + ".part", dest)
        prune_preview_cache()
    return data


def prune_preview_cache():
    """Limit the cache to PREVIEW_CACHE_MAX, deleting the oldest files first (down to 80 %)."""
    files = [e for e in os.scandir(PREVIEW_CACHE) if e.is_file()]
    total = sum(e.stat().st_size for e in files)
    if total <= PREVIEW_CACHE_MAX:
        return
    for e in sorted(files, key=lambda e: e.stat().st_mtime):
        if total <= PREVIEW_CACHE_MAX * 0.8:
            break
        total -= e.stat().st_size
        os.remove(e.path)


def playback(enter):
    """Wi-Fi: for playback switch to mode "play", only there the camera delivers medium previews.

    The live view pauses meanwhile and resumes on leaving.
    """
    if conn_type != "wifi":
        return
    if enter:
        if state["play"] is not None:
            return
        _stop_power_zoom()
        ensure_idle()
        resume = live.running
        if resume:
            cam.stop_liveview()
            live.stop()
        cam.set_mode("play")
        state["play"] = {"resume": resume}
    elif state["play"] is not None:
        resume = state["play"]["resume"]
        state["play"] = None
        cam.set_mode("rec")
        if resume:
            start_live()


def movie_length(path, size):
    """Movie length only in mode "play" (otherwise errorcode 1001), read once per path and size."""
    if conn_type != "wifi":
        raise CameraError("Movie length only over Wi-Fi")
    if state["play"] is None:
        raise CameraError("Movie length only in Playback")
    key = (path, size)
    with cache_lock:
        known = movtime_cache.get(key)
    if known is None:
        known = cam.movie_length(path)
        with cache_lock:
            movtime_cache[key] = known
    return known


def reset_share_order():
    """Reset Share Order: changes the card, so never during a shot."""
    if conn_type != "wifi":
        raise CameraError("Share Order only over Wi-Fi")
    if cam.stage or state["take"] or state["movie"] or job["running"] or busy.locked():
        raise CameraError("Camera is busy")
    cam.reset_share_order()


def usb_lens():
    """USB: lens from the last reported JPG, otherwise only the focal length range (d04a).

    Searching the card for the newest JPG takes over 30 s over USB and stops the live view.
    """
    if conn_type != "usb":
        raise CameraError("Lens without a file only over USB")
    path = getattr(cam, "last_jpg", None)
    info = None
    if path:
        try:
            info = lens(path)
        except (CameraError, OSError):
            info = None
    try:
        lo, hi, now = cam.lens_focal()
        if info is None:
            info = {"focal_min": lo or now, "focal_max": hi or now, "focal": now}
        else:
            info = dict(info)
            if not info.get("focal_min"):
                info["focal_min"] = lo or now
                info["focal_max"] = hi or now
            if now:
                info["focal"] = now
    except CameraError as e:
        if info is None:
            print("USB lens: d04a not readable:", e)
    return info


def picture_info(path):
    """Shooting data of a JPG on the card for the playback info display, read once per path.

    Both connections read only the file head (USB: partial read, whole file as fallback).
    """
    if not path.lower().endswith((".jpg", ".jpeg")):
        raise CameraError("Picture info only from JPG files")
    with cache_lock:
        known = exif_cache.get(path)
        head = jpg_cache.get(path)
    if known is None:
        # a file already read in full for /api/full is reused (USB); otherwise only the head
        info = exif.picture_info(head or cam.read_head(path, exif.HEAD_BYTES))
        with cache_lock:
            if len(exif_cache) > 2000:
                exif_cache.clear()
            exif_cache[path] = known = info
    return known


def lens(path):
    """Lens data of the shot path (JPG on the card), read only once per path."""
    if not path.lower().endswith((".jpg", ".jpeg")):
        raise CameraError("Lens data only from JPG files")
    with cache_lock:
        known = lens_cache.get(path)
    if known is None:
        known = exif.lens_info(cam.read_head(path, exif.HEAD_BYTES))
        with cache_lock:
            lens_cache[path] = known
    return known


def preview_path(path):
    """For previews use the JPG of the same shot if present (instead of the small preview in the ORF)."""
    stem, ext = os.path.splitext(path)
    if ext.lower() != ".orf":
        return path
    for jpg in (".JPG", ".jpg", ".JPEG", ".jpeg"):
        if os.path.isfile(stem + jpg) and not os.path.islink(stem + jpg):  # as in served_path
            return stem + jpg
    return path


client_seen = {}  # page id -> last time that page polled or sent a zoom command (monotonic seconds)
CLIENT_LIVE_S = 4  # a page counts as open when it was seen within this (the page polls every 1.5 s)


def clean_client(v):
    """A page id as sent by the page: a short alphanumeric string, else None."""
    return v if isinstance(v, str) and v.isascii() and v.isalnum() and len(v) <= 32 else None


client_lock = threading.Lock()  # the server handles requests in threads


def note_client(v):
    v = clean_client(v)
    if not v:
        return None
    now = time.monotonic()
    with client_lock:
        client_seen[v] = now
        if len(client_seen) > 32:  # forgotten tabs: keep the dict small (drop the old, then the oldest)
            for k in [k for k, t in client_seen.items() if now - t > 60]:
                client_seen.pop(k, None)
            while len(client_seen) > 32:
                client_seen.pop(min(client_seen, key=client_seen.get), None)
    return v


def _live_info():
    if hasattr(live, "live_values"):
        return live.live_values()
    fn = getattr(cam, "live_focal", None)
    if conn_type == "usb" and callable(fn):
        focal = fn()
        if focal:
            return {"focal": focal}
    return None


def public_state():
    now = time.time()
    return {
        # busy: shooting sequence or shutter command running (camera may not be in mode "rec")
        "stage": cam.stage, "busy": busy.locked() or state["pressing"], "indexing": state["indexing"], "card_index": state["card_index"], "live": live.running, "lv_age": live.age, "lvqty": cam.lvqty, "gone": bool(getattr(cam, "gone", False)) or (conn_type == "wifi" and wifi_watch["lost"]),
        "lvperf": getattr(live, "performance", lambda: None)(), "job": job,
        "transfer": state["transfer"], "latest": state["latest"], "play": state["play"] is not None,
        # USB: True card, False none, None unknown (cached, not read on every tick); Wi-Fi: always None
        "card": getattr(cam, "card", None) if conn_type == "usb" else None,
        "transfer_error": state["transfer_error"],
        "hsl_auto": _hsl_auto_snapshot(),
        "clock": dict(clock_sync),
        "take": now - state["take"] if state["take"] else None,
        "movie": now - state["movie"]["since"] if state["movie"] else None,
        # Wi-Fi: values with every live view frame (REQ-F29); USB: current focal length via PTP 0x1015 on d04a (REQ-F08)
        "lvinfo": _live_info(),
        # USB: time the mode dial was last turned (the session was rebuilt, values are new)
        "mode_at": getattr(cam, "mode_changed_at", None),
        "fast_n": state["fast_n"] if conn_type == "usb" and state["last_shot_jpeg"] else 0,
        "loupe": bool(getattr(cam, "loupe_on", False)),  # USB Zoom AF (camera magnification) on
        "loupe_ratio": getattr(cam, "loupe_ratio", 5),
        "loupe_x": getattr(cam, "loupe_x", None), "loupe_y": getattr(cam, "loupe_y", None),  # wanted centre, for pages that follow
        "loupe_owner": getattr(cam, "loupe_owner", None),
        "loupe_owner_live": time.monotonic() - client_seen.get(getattr(cam, "loupe_owner", None), -1e9) < CLIENT_LIVE_S,  # is that page still open?
        "power_zoom": zoom_state["moving"],
        "power_zoom_gave_up": zoom_state["gave_up"],
        "star_af": dict(star_af_state),
        "focus_left": state.get("focus_left"),  # AF mode that could not be set back after a panorama (REQ-F78)
        "props_rev": state["props_rev"] + (conn_type == "usb" and getattr(cam, "body_rev", 0) or 0),  # a page reloads the settings when
        # this changes (e.g. set by MCP, or the record mode on the camera over USB)
        "mcp_n": state["mcp_n"], "mcp_log": state["mcp_log"],
    }


mcp_lock = threading.Condition()  # also wakes pages waiting in /api/mcpwait


def note_mcp(path, body, err=None):
    """Remember a POST of the MCP server so the page can show what it did (the user follows it there)."""
    keep = {k: v for k, v in (body or {}).items() if isinstance(v, (str, int, float, bool)) and len(str(v)) <= 40}
    with mcp_lock:  # handler threads run in parallel
        state["mcp_n"] += 1
        state["mcp_log"] = (state["mcp_log"] + [{"n": state["mcp_n"], "t": round(time.time()), "path": path.split("?")[0],
                                                 "body": keep, "error": err and err[:120]}])[-10:]
        mcp_lock.notify_all()


# --- HTTP --------------------------------------------------------------------
def take_stop():
    """End the running long exposure and save what it brought; the answer of /api/take."""
    t_start = state.get("take")
    try:
        cam.take_stop()
    finally:
        if conn_type == "wifi" and t_start:  # noise reduction follows: restart the live view as soon as the camera is ready
            wifi_watch.update(fast_until=time.monotonic() + WIFI_NR_BASE + min((time.time() - t_start) * 1.2, WIFI_NR_MAX),
                              retry_at=0.0, backoff=WIFI_BACKOFF_INIT)  # before take is cleared: the watchdog never sees one without the other
        if conn_type != "usb" or getattr(cam, "_take_t0", None) is None:
            state["take"] = None  # else the press failed: still exposing, Stop and Disconnect may try again
        state["take_stopping"] = False  # a new exposure may start while the files are saved
    invalidate_device()  # card space has changed
    if conn_type == "usb":
        t_card = time.monotonic()
        cam.refresh_card()
        print("USB long stop: card state %.1f s" % (time.monotonic() - t_card), flush=True)
        new = cam.take_new_files() if hasattr(cam, "take_new_files") else []
        if new:
            remember_shot(new)
            if state["transfer"] == "both":
                state["transfer_error"] = None
                try:
                    for p in jpg_last(new):
                        save_capture(p)
                except (CameraError, OSError) as e:
                    state["transfer_error"] = str(e)
        saved = cam.take_direct_files()  # no card: saved straight to the computer (REQ-F61)
        out = {}
        if saved:
            out["saved"] = saved
        if new:
            out["new_files"] = new
        return out or None
    return None


class Handler(BaseHTTPRequestHandler):
    timing = False  # --timing: print each API request with its duration (performance checks)

    def log_message(self, *a):
        pass

    def handle_one_request(self):
        """A page that went away (reload, closed window, a cancelled live frame request) is no error: no traceback."""
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def log_request(self, code="-", size="-"):
        t0 = getattr(self, "_t0", None)
        if self.timing and t0 is not None and not self.path.startswith(("/api/state", "/api/connections")):
            print("%s %6.0f ms %s %s %s" % (time.strftime("%H:%M:%S"), (time.monotonic() - t0) * 1000,
                                              code, self.command, self._log_path()), flush=True)

    def _log_path(self):
        path = self.path[:80]
        return "/?key=…" if path.startswith("/?key=") else path  # never print the --lan key

    def _send(self, body, ctype="application/json", code=200):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _image(self, body, q):
        """Send JPG; with the file size in the URL the browser may keep it for a week."""
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        if q.get("size"):
            self.send_header("Cache-Control", "private, max-age=%d, immutable" % IMAGE_MAX_AGE)
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(n) or b"{}", parse_float=finite, parse_constant=finite)
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _lan_ok(self):
        """The computer itself always; another device only with the --lan key in its cookie."""
        if self._local():
            return True
        if not lan["key"]:
            return False
        cookie = http.cookies.SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie") or "")
        except http.cookies.CookieError:
            return False
        c = cookie.get(LAN_COOKIE)
        # compare bytes: compare_digest refuses non-ASCII str (a crafted cookie would raise)
        return bool(c) and hmac.compare_digest(c.value.encode(), lan["key"].encode())

    def _lan_login(self, u):
        """Phone opened the QR link /?key=...: keep the key as a cookie and continue without it in the URL."""
        if not lan["key"] or self._local() or u.path != "/" or self.headers.get("Host") not in allowed_hosts:
            return False
        key = urllib.parse.parse_qs(u.query).get("key", [""])[0]
        if not key or not hmac.compare_digest(key.encode(), lan["key"].encode()):
            return False
        self.send_response(303)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", "%s=%s; Max-Age=%d; Path=/; HttpOnly; SameSite=Strict"
                         % (LAN_COOKIE, lan["key"], LAN_COOKIE_AGE))
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def _trusted(self):
        """Only our own UI may control the camera, no foreign web page; other devices only with the --lan key."""
        if self.headers.get("Host") not in allowed_hosts or not self._lan_ok():
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {"http://" + h for h in allowed_hosts}

    def do_GET(self):
        self._t0 = time.monotonic()
        u = urllib.parse.urlparse(self.path)
        if self._lan_login(u):
            return None
        if not self._trusted():
            if lan["key"] and not self._local() and u.path == "/":
                return self._send(b"<!doctype html><meta name=viewport content='width=device-width'>"
                                  b"<p style='font:18px system-ui;padding:24px'>E-M1 Capture: scan the QR code "
                                  b"(button Phone) on the computer to open the app here.</p>",
                                  "text/html; charset=utf-8", code=403)
            return self._send({"error": "Access denied"}, code=403)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            if u.path == "/":
                with open(os.path.join(ROOT, "web", "index.html"), "rb") as f:
                    return self._send(f.read(), "text/html; charset=utf-8")
            if u.path in ("/vendor/leaflet/leaflet.js", "/vendor/leaflet/leaflet.css"):  # map in the picture info (BSD-2)
                with open(os.path.join(ROOT, "web", u.path.lstrip("/")), "rb") as f:
                    return self._send(f.read(), "text/javascript; charset=utf-8" if u.path.endswith(".js")
                                      else "text/css; charset=utf-8")
            if u.path == "/api/gps":  # GPS position written into a saved copy (REQ-F40/F67), or null
                return self._send({"gps": geotag.read_position(capture_path(q["name"]))})
            if u.path == "/api/exif" and "name" in q:  # picture on the computer: works without a camera
                with open(capture_path(q["name"]), "rb") as f:
                    return self._send({"exif": exif.picture_info(f.read(exif.HEAD_BYTES))})
            if u.path == "/api/app":
                # Lets a second start recognise that this app already runs on the port.
                return self._send({"app": APP_ID, "version": __version__,
                                   "allow_write": options.get("allow_write", False)})
            if u.path == "/api/mcpwait":  # long poll: answers as soon as the MCP does something (at most 20 s)
                after = int(q.get("after", -1))
                with mcp_lock:
                    mcp_lock.wait_for(lambda: state["mcp_n"] != after, timeout=20)
                    return self._send({"mcp_n": state["mcp_n"]})
            if u.path == "/api/connections":
                return self._send(connections())
            if u.path == "/api/savecfg":
                return self._send(public_save_cfg())
            if u.path == "/api/astro":
                return self._send(astro_status())
            if u.path == "/api/deflicker":
                return self._send({**deflicker_state, "frames": len(series_frames)})
            if u.path == "/api/panorama":
                return self._send(pano_public())
            if u.path == "/api/position":
                return self._send(position.public())
            if u.path == "/api/local":
                return self._send(local_files())
            if u.path == "/api/ai/status":
                return self._send(ai_status())
            if u.path == "/api/ai/models":
                return self._send({"models": ai_models.listing(_ai_model_dirs()), "dir": AI_MODELS})
            if u.path.startswith("/out-ai/"):
                p = ai_out_path(urllib.parse.unquote(u.path[len("/out-ai/"):]))
                with open(p, "rb") as f:
                    return self._send(f.read(), "image/tiff" if p.lower().endswith(".tif") else "image/jpeg")
            if u.path == "/api/hsl/presets":
                return self._send(hsl_presets_payload())
            if u.path.startswith("/out-hsl/"):
                p = hsl_out_path(urllib.parse.unquote(u.path[len("/out-hsl/"):]))
                with open(p, "rb") as f:
                    return self._send(f.read(), "image/tiff" if p.lower().endswith(".tif") else "image/jpeg")
            if u.path.startswith("/captures/"):
                p = preview_path(capture_path(urllib.parse.unquote(u.path[len("/captures/"):])))
                if p.lower().endswith(".orf"):
                    return self._send(orf_preview(p), "image/jpeg")
                with open(p, "rb") as f:
                    return self._send(f.read(), "image/jpeg")
            if u.path == "/api/lanlink":  # QR code for the phone, only on the computer itself (REQ-F47)
                if not self._local() or not lan["url"]:
                    return self._send({"error": "Phone link only with --lan, on the computer"}, code=404)
                return self._send({"url": lan["url"], "svg": qr.svg(lan["url"], scale=5)})
            if cam is None:
                return self._send({"error": "Not connected"}, code=409)
            if u.path == "/api/status":
                apps = installed_open_apps()
                return self._send({
                    "type": conn_type, "features": cam.features,
                    "model": cam.caminfo(), "host": cam.host,
                    "cgis": sorted(cam.commandlist()), "allow_write": cam.allow_write,
                    "om_workspace": any(a["id"] == "om_workspace" for a in apps),
                    "open_apps": [{"id": a["id"], "name": a["name"]} for a in apps],
                    "open_app": current_open_app(apps),
                    "lan": bool(lan["key"]),
                    "usb_backend": getattr(cam, "backend", None),
                })
            if u.path == "/api/clock":  # REQ-F33: camera minus computer in seconds; null = cannot be read
                # Wi-Fi has no CGI that reads the clock; without write access it could not be set anyway.
                if conn_type != "usb" or not cam.allow_write:
                    return self._send({"diff": None})
                return self._send({"diff": clock_diff(cam)})
            if u.path == "/api/level":
                if conn_type != "usb":
                    raise CameraError("Level gauge: the camera reports no live tilt over Wi-Fi")
                return self._send(cam.level() or {"a": None, "b": None})  # no reading yet right after connecting
            if u.path == "/api/staraf":
                return self._send(dict(star_af_state))
            if u.path == "/api/afarea":
                return self._send(af_area())
            if u.path == "/api/usbprops":  # research: read USB properties, e.g. ?codes=d003,d004
                if conn_type != "usb":
                    raise CameraError("Only over USB")
                return self._send(cam.read_props(q.get("codes", "").lower().split(",")))
            if u.path == "/api/lvext":  # research: camera status sent with the Wi-Fi live view
                return self._send(live.ext_info() if hasattr(live, "ext_info") else {"error": "no Wi-Fi live view"})
            if u.path == "/api/state":
                note_client(q.get("client"))  # which page asks: tells the others whether the zoom owner is still there
                return self._send(public_state())
            if u.path == "/api/device":
                return self._send(device_status(force=q.get("fresh") == "1"))
            if u.path == "/api/props":
                return self._send(cam.props())
            if u.path == "/api/afframe":
                return self._send(cam.touch_frame())
            if u.path == "/api/images":
                if q.get("cached") == "1":  # last list of this connection type, instant
                    return self._send(card_cache(conn_type) or [])
                if q.get("newest") == "1" and conn_type == "wifi":
                    return self._send(wifi_images_newest())
                root = q.get("dir", "/DCIM")
                if root == "/DCIM" and conn_type == "usb" and hasattr(cam, "refresh_images"):
                    cam.refresh_images()
                imgs = cam.images(root)
                imgs.sort(key=lambda e: (e["date"], e["time"], e.get("dir", ""),
                                         dcf_number(e.get("name", "")), e["path"]), reverse=True)
                if root == "/DCIM":  # only the whole card replaces the saved list
                    card_cache(conn_type, imgs)
                    if conn_type == "usb" and not state.get("last_shot_jpeg"):
                        newest = next((e["path"] for e in imgs if e["path"].lower().endswith((".jpg", ".jpeg"))), None)
                        if newest:
                            state["last_shot"] = newest
                return self._send(imgs)
            if u.path == "/api/shareorder":
                if conn_type != "wifi":
                    raise CameraError("Share Order only over Wi-Fi")
                return self._send(cam.share_order())
            if u.path == "/api/movlength":
                return self._send({"seconds": movie_length(q["path"], q.get("size"))})
            if u.path == "/api/newshot":  # Wi-Fi: thumbnail of the next picture after q["before"]
                hit = wifi_guess_new(q.get("before")) if conn_type == "wifi" else None
                if not hit:
                    return self._send({"error": "not found"}, code=404)
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(hit[1])))
                self.send_header("X-Path", hit[0])
                self.end_headers()
                return self.wfile.write(hit[1])
            if u.path == "/api/lastshot":
                # USB: the camera reports the new files of a shot (Wi-Fi uses /api/newshot)
                usb = conn_type == "usb"
                return self._send({"path": state["last_shot"] if usb else None,
                                   "fast": state["fast_n"] if usb and state["last_shot_jpeg"] else None})
            if u.path == "/api/lastfast":  # USB: the JPEG of the last shot from memory, until the card path is known
                if conn_type != "usb" or not state["last_shot_jpeg"]:
                    return self._send({"error": "not found"}, code=404)
                return self._image(state["last_shot_jpeg"], q)
            if u.path == "/api/exif":
                return self._send({"exif": picture_info(q["path"])})
            if u.path == "/api/lens":
                return self._send({"lens": lens(q["path"]) if q.get("path") else usb_lens()})
            if u.path == "/api/thumb":
                return self._image(cached_preview("thumb", q["path"], q.get("size"),
                                                  lambda: cam.thumbnail(q["path"])), q)
            if u.path == "/api/resize":  # only in mode "play" (playback over Wi-Fi)
                px = q.get("px", "1024")
                return self._image(cached_preview("r" + px, q["path"], q.get("size"),
                                                  lambda: cam.resizeimg(q["path"], px)), q)
            if u.path == "/api/screen":
                return self._image(cam.screennail(q["path"]), q)
            if u.path == "/api/full":  # in shooting mode there are no large previews
                if not q["path"].lower().endswith((".jpg", ".jpeg")):
                    raise CameraError("Only JPG files can be shown this way")
                return self._image(read_jpg(q["path"]) if conn_type == "usb" else cam.read_file(q["path"]), q)
            if u.path == "/live.mjpg":
                return self._mjpeg()
            if u.path == "/live.jpg":
                return self._live_frame(int(q.get("seq") or 0))
            self._send({"error": "not found"}, code=404)
        except (CameraError, WriteBlocked, KeyError, OSError, ValueError, ET.ParseError) as e:
            self._send({"error": str(e)}, code=502)
        except AttributeError:
            if cam is not None:
                raise
            traceback.print_exc()  # logged: an offline endpoint bug must not hide behind "Not connected"
            self._send({"error": "Not connected"}, code=409)  # a disconnect ran in parallel

    def _live_frame(self, seq):
        """Next live frame after `seq` (waits up to 3 s); 204 if none. The main page and the ?view= windows
        show the live view this way: a browser can stop showing an MJPEG stream after one bad part (seen 2026-11-13)."""
        new_seq, frame, stamp = live.wait_frame(seq)  # stamp: the zoom state valid when the frame was fetched (REQ-F54)
        if frame is None or new_seq == seq:
            self.send_response(204)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(frame)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Seq", str(new_seq))
        self.send_header("X-Loupe", str(stamp[1]))
        self.send_header("X-Loupe-Rev", str(stamp[0]))
        self.send_header("X-Rotate", str(getattr(live, "rotation", lambda: 0)()))  # portrait camera (REQ-F32)
        self.send_header("X-Mode-At", str(getattr(cam, "mode_changed_at", None) or ""))  # USB: dial turn, faster than the state tick
        self.end_headers()
        self.wfile.write(frame)

    def _mjpeg(self):
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f")
        self.end_headers()
        seq = 0
        stream = live  # stays valid even if the connection is switched; a closed window ends it (handle_one_request)
        while live is stream:
            seq, frame, _ = stream.wait_frame(seq)
            if frame is None:
                continue
            self.wfile.write(b"--f\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(frame))
            self.wfile.write(frame + b"\r\n")

    def do_POST(self):
        self._t0 = time.monotonic()
        if not self._trusted():
            return self._send({"error": "Access denied"}, code=403)
        b, err, extra = {}, None, None
        try:
            b = self._body()
            if self.path == "/api/hsl/preview":
                jpg = hsl_preview(b.get("name"), b.get("profile"),
                                  max_width=b.get("max_width") or b.get("max_px") or 960,
                                  intensity=b.get("intensity", 1.0),
                                  auto_bright=bool(b.get("auto_bright", False)),
                                  image=b.get("image"),
                                  crop=b.get("crop", False))
            elif self.path == "/api/ai/preview":
                jpg = ai_preview(
                    name=b.get("name"), denoise=b.get("denoise", True),
                    strength=b.get("strength", 75.0), scale=b.get("scale", 1),
                    iso=b.get("iso"), max_width=b.get("max_width", 960),
                    image=b.get("image"), crop=b.get("crop", False), before=b.get("before", False),
                )
            else:
                jpg = None
            if jpg is not None:
                return self._send(jpg, "image/jpeg")
            extra = self._action(self.path, b)
            if extra is False:
                err = "not found"
                return self._send({"error": err}, code=404)
            self._send({"ok": True, **(extra or {})})
        except (WriteBlocked, Forbidden) as e:
            err = str(e)
            self._send({"error": err}, code=403)
        except (CameraError, KeyError, OSError, ValueError, TypeError,
                ET.ParseError, subprocess.SubprocessError) as e:
            err = str(e)
            self._send({"error": err}, code=502)
        except AttributeError:
            if cam is not None:
                raise
            traceback.print_exc()  # logged: an offline endpoint bug must not hide behind "Not connected"
            err = "Not connected"
            self._send({"error": err}, code=409)  # a disconnect ran in parallel
        finally:
            if self.headers.get("X-Client") == "mcp":
                out = extra.get("name") if isinstance(extra, dict) and self.path.split("?")[0] == "/api/ai" else None
                note_mcp(self.path, {**(b or {}), **({"out": out} if out else {})}, err)

    def _shutter(self, stage):
        """Set shutter stage: 0 release, 1 half, 2 full."""
        if cam.stage == 0 and stage:
            ensure_idle()
            state["resume_live"] = live.running
            state["seen"] = card_snapshot()  # no longer readable in mode "shutter"
        cam.press(stage)
        if conn_type == "usb":  # over USB the live view simply keeps running
            state["resume_live"] = False
            if stage == 0:
                cam.refresh_card()  # released after a shot or a half press: the card may have changed
                new = cam.take_new_files()
                saved = cam.take_direct_files()  # no card: pictures saved straight to the computer (REQ-F61)
                if saved:
                    return {"saved": saved}
                remember_shot(new)
                if state["transfer"] == "both":
                    for p in jpg_last(new):
                        save_capture(p)
            if stage == 1:
                # same grid as /api/afarea (focus position comes in 1280x960)
                return {"last_af": cam.af_area()["last_af"]}
        elif stage == 0:
            if state["seen"] is not None:
                if cam.released_full:  # a half press without a shot must stay silent
                    pull_new(state["seen"])
                state["seen"] = None
            if state["resume_live"]:
                state["resume_live"] = False
                start_live()
        return None

    def _action(self, path, b):
        if path == "/api/connect":
            with connecting:  # a second request waits and keeps the connection the first one made
                if not (cam is not None and conn_type == b["type"]):
                    connect(b["type"])
                stay_off["on"] = False
            return {"type": conn_type}
        if path == "/api/disconnect":
            with connecting:  # a Disconnect during a slow connect waits for it, then really disconnects
                stay_off["on"] = True  # first: another tab may ask as soon as the camera is gone
                disconnect()
            return None
        if path == "/api/quit":
            if not self._local():  # a phone over --lan must not stop the app on the computer
                raise Forbidden("Quit only from the computer itself")
            try:
                with connecting:  # like Disconnect: wait for a running connect
                    disconnect()
            except (CameraError, WriteBlocked, OSError) as e:  # quit anyway
                print("Quit: disconnecting the camera failed:", e)
            # delay so the answer is sent before main() returns
            if http_server is not None:
                threading.Timer(0.3, http_server.shutdown).start()
            return None
        if path == "/api/poweroff":
            power_off()
            return None
        if path == "/api/savecfg":
            if not self._local() and folder_changed(b.get("dir")):
                raise Forbidden("Choose the folder on the computer itself")
            return {"cfg": set_save_cfg(b)}
        if path == "/api/astro":
            return {"astro": astro_action(b)}
        if path == "/api/deflicker":
            start_deflicker(b.get("window", 15), b.get("fps", 25), bool(b.get("movie", True)),
                            b.get("size"))
            return {"deflicker": dict(deflicker_state)}
        if path == "/api/panorama":
            if "auto" in b:
                pano_set_auto(b["auto"])
            if b.get("scan"):  # reads the heads of the newest pictures; may start the automatic joining
                pano_scan()
            if b.get("id"):
                start_pano(str(b["id"]))
            if b.get("shots"):  # series taken with the Panorama guide of the page
                pano_join_shots(b["shots"], b.get("way"))
            return {"panorama": pano_public()}
        if path == "/api/position":
            # REQ-F67 variant B: {"enabled": bool} and/or {"lat", "lon", "alt", "accuracy"} from the page
            if "enabled" in b:
                position.enabled = bool(b["enabled"])
            if b.get("lat") is not None and b.get("lon") is not None:
                position.update(b["lat"], b["lon"], b.get("alt"), b.get("accuracy"))
            return {"position": position.public()}
        if path == "/api/clock" and "auto" in b:  # the option only; without "auto" the clock is set now (below)
            set_clock_auto(b["auto"])
            return {"clock": dict(clock_sync)}
        if path == "/api/pickfolder":
            if not self._local():  # a phone over --lan must not open dialogs on the computer
                raise Forbidden("The folder dialog only opens from the computer itself")
            return {"dir": pick_folder_dialog()}
        if path == "/api/open":
            if not self._local():  # opens a program on the computer: not from a phone over --lan
                raise Forbidden("Open in external program only from the computer itself")
            apps = installed_open_apps()
            if b.get("action") == "set_default":
                return {"open_app": set_open_app(str(b.get("app") or ""), apps)}
            file = capture_path(b["name"])
            req_app = b.get("app")
            app_id = str(req_app) if req_app else current_open_app(apps)
            entry = next((a for a in apps if a["id"] == app_id), None)
            if entry is None:
                raise ValueError("Program not found; open the file from the program itself")
            if sys.platform == "darwin":
                subprocess.run(["open", "-a", entry["target"], file], check=True)
            else:
                subprocess.Popen([entry["target"], file])  # do not wait until the program is closed
            if req_app and entry["id"] != current_open_app(apps):
                try:
                    set_open_app(entry["id"], apps)
                except OSError:
                    pass
            return {"open_app": entry["id"], "app_name": entry["name"]}
        if path == "/api/ai/models/download":
            # only on the user's click in the AI panel; files are checked against pinned SHA-256 values
            ids = b.get("ids")
            if ids is None:
                ids = [m["id"] for m in ai_models.MODELS]
            if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                raise ValueError("ids must be a list of model ids")
            ai_models.start(ids, AI_MODELS, _ai_model_dirs())
            return {"models": ai_models.listing(_ai_model_dirs())}
        if path == "/api/ai/models/cancel":
            ai_models.cancel()
            return {"models": ai_models.listing(_ai_model_dirs())}
        if path == "/api/ai":
            return ai_apply(
                b["name"], denoise=b.get("denoise", True),
                strength=b.get("strength", 75.0), scale=b.get("scale", 1),
                iso=b.get("iso"), tiff=b.get("tiff", False),
            )
        if path == "/api/hsl":
            return hsl_apply(b["name"], b.get("profile"), bool(b.get("tiff")),
                             intensity=b.get("intensity", 1.0),
                             auto_bright=bool(b.get("auto_bright", False)))
        if path == "/api/hslauto":
            if b.get("enabled"):
                _hsl_module()   # clear error if numpy is missing
            with _hsl_store_lock:
                if "enabled" in b:
                    hsl_auto["enabled"] = bool(b["enabled"])
                if "preset" in b and b["preset"]:
                    hsl_auto["preset"] = str(b["preset"])
                if "intensity" in b and b["intensity"] is not None:
                    hsl_auto["intensity"] = _clamp01(b["intensity"])
                if "auto_bright" in b:
                    hsl_auto["auto_bright"] = bool(b["auto_bright"])
                return {"auto": dict(hsl_auto)}
        if path == "/api/hsl/looks":
            act = b.get("action")
            if act == "save":
                return {"my_looks": hsl_save_my_look(b.get("look"))}
            if act == "delete":
                return {"my_looks": hsl_delete_my_look(b.get("id"))}
            raise ValueError("unknown action: %r" % (act,))
        if path == "/api/hsl/slots":
            return {"slots": hsl_save_slot(b.get("slot"), b.get("profile"))}
        if cam is None:
            raise CameraError("Not connected")
        if path == "/api/card_index":  # stop reading the card index; the rest is read at the next connect
            stop_index()
            return None
        if path == "/api/refresh":
            if conn_type != "usb":
                raise CameraError("Only needed over USB")
            ensure_idle()
            cam.refresh()
            return None
        if path == "/api/afarea":
            if b.get("focus") and conn_type == "usb":  # All Targets: focus only
                cam.focus()
            else:
                set_af_area(b.get("mode"), b.get("field"))
                state["props_rev"] += 1  # AF mode / MF is shown in the settings (e.g. set by MCP)
            return af_area()
        if path == "/api/playback":
            playback(b.get("action") == "enter")
            return {"play": state["play"] is not None}
        if path == "/api/liveview":
            _stop_power_zoom()
            if b.get("action") == "start":
                cam.set_mode("rec", b.get("lvqty", "0800x0600") if conn_type == "wifi" else b.get("lvqty"))
                start_live()
            else:
                cam.stop_liveview()
                live.stop()
        elif path == "/api/clock":
            # REQ-F33: camera clock = this computer's time. Wi-Fi goes through "play", so the live view restarts
            ensure_idle()
            was_live = conn_type == "wifi" and live.running
            if was_live:
                cam.stop_liveview()
                live.stop()
            try:
                sent = cam.set_clock()
            finally:
                if was_live:
                    cam.set_mode("rec")
                    start_live()
            return {"clock": sent}
        elif path == "/api/mode":
            if conn_type == "usb":
                cam.press(0)
            cam.set_mode(b["mode"])
            if b["mode"] == "rec":
                cam.stage = 0  # emergency exit in case the camera is stuck in "shutter"
        elif path == "/api/set":
            if conn_type == "wifi" and b["prop"] in ("colorcreatorhue", "colorcreatorsat"):
                raise CameraError("Color Creator is not available over Wi-Fi (no camera command)")
            if b["prop"] in ("focusstacking", "focusbkt"):
                ensure_idle()  # switching rebuilds the USB session
            val = cam.set_prop(b["prop"], b["value"])
            state["props_rev"] += 1
            if isinstance(val, str):
                return {"value": val}
        elif path == "/api/shoot":
            ensure_idle()
            with capture():
                saved = shot(card_snapshot())
            note = "stackOne" if conn_type == "usb" and getattr(cam, "stack_note", None) else None
            if saved or note:
                return {"saved": saved or [], "note": note}
        elif path == "/api/shutter":
            state["pressing"] = True
            try:
                return self._shutter(int(b["stage"]))
            finally:
                state["pressing"] = False
        elif path == "/api/focushold":
            if b.get("on"):
                return {"held": focus_hold()}
            focus_free()
        elif path == "/api/interval":
            start_interval(b["count"], b["seconds"])
        elif path == "/api/bracket":
            start_bracket(b["frames"], b["step"])
        elif path == "/api/job/stop":
            stop_job.set()
        elif path == "/api/mfdrive":
            if conn_type != "usb":
                raise CameraError("Focus drive only over USB (no Wi-Fi command)")
            ensure_idle()
            cam.mf_drive(b.get("direction"), int(b.get("step", 1)))
        elif path == "/api/staraf":
            if b.get("action") == "stop":
                if star_af_state["running"]:  # stop_job is shared: must not stop a series or time-lapse
                    stop_job.set()
            else:
                start_star_af(
                    b.get("x"),
                    b.get("y"),
                    zoom=bool(b.get("zoom", True)),
                    boost=bool(b.get("boost", True)),
                    priority=b.get("priority", "speed"),
                )
            return {"star_af": dict(star_af_state)}
        elif path == "/api/powerzoom":
            return power_zoom(b.get("move"))
        elif path == "/api/loupe":
            if conn_type != "usb":
                raise CameraError("Zoom AF only over USB (no Wi-Fi command)")
            if not live.running:
                raise CameraError("Start the live view first")
            ensure_idle()
            if b.get("move"):
                cam.loupe_move(b["move"])
            elif "on" in b or "ratio" in b:
                cam.loupe(bool(b.get("on")), b.get("ratio"), b.get("x"), b.get("y"))
            else:
                raise CameraError("Zoom AF: on, ratio or move")
            cam.loupe_owner = note_client(b.get("client"))  # the page that sent the last request drives the zoom, others follow
            return {"loupe": cam.loupe_on, "rev": cam.loupe_rev}  # rev: the page waits for frames stamped with it
        elif path == "/api/take":
            if b.get("action") == "prepare":
                with job_lock:
                    ensure_idle()
                    cam.take_prepare()
            elif b.get("action") == "start":
                with job_lock:  # a second start would press again and end the exposure
                    ensure_idle()
                    cam.take_start(b.get("exposuremin"), b.get("upperlimit"))
                    state["take"] = time.time()
            else:
                if state.get("take_stopping"):  # a second stop during the noise reduction wait would press again and may restart the exposure
                    return {"stopping": True}
                if not state["take"] and (job["running"] or state["movie"]):
                    raise CameraError("No long exposure is running")
                state["take_stopping"] = state["take_saving"] = True  # saving: Disconnect waits for it
                try:
                    return take_stop()
                finally:
                    state["take_stopping"] = state["take_saving"] = False
        elif path == "/api/movie" and conn_type == "usb":
            # USB: the movie button records in every shooting mode (manual p.26), no mode switch
            # the REC button toggles: never press it for Stop when the app did not start a recording
            if b.get("action") == "start":
                with job_lock:  # a second start would press again and end the recording
                    ensure_idle()
                    cam.movie_start()
                    state["movie"] = {"since": time.time()}
            else:
                if not state["movie"]:
                    raise CameraError("No recording is running")
                try:
                    cam.movie_stop()
                finally:
                    state["movie"] = None
        elif path == "/api/movie":
            if b.get("action") == "start":
                # Over Wi-Fi the camera only records movies in Movie mode (n): switch briefly
                with job_lock:
                    ensure_idle()
                    before = cam.prop("takemode")
                    if before != "movie":
                        cam.set_prop("takemode", "movie")
                    try:
                        cam.movie_start()
                    except (CameraError, WriteBlocked):
                        if before != "movie":
                            cam.set_prop("takemode", before)
                        raise
                    state["movie"] = {"since": time.time(), "before": before}
            else:
                before = (state["movie"] or {}).get("before")
                try:
                    cam.movie_stop()
                finally:
                    state["movie"] = None
                if before and before != "movie":
                    cam.set_prop("takemode", before)
        elif path == "/api/transfer":
            if b["target"] not in ("sd", "both"):
                raise ValueError("Unknown target")
            state["transfer"] = b["target"]
        elif path == "/api/shareorder/clear":
            reset_share_order()
        elif path == "/api/erase":
            if conn_type != "usb":
                raise CameraError("Erase is not available over Wi-Fi (the camera has no command for it)")
            ensure_idle()
            res = cam.erase([str(p) for p in b["paths"]])
            gone = set(res["erased"])
            if gone:  # keep the saved card list in step, no re-index needed
                saved = card_cache("usb")
                if saved is not None:
                    card_cache("usb", [e for e in saved if e["path"] not in gone])
            return res
        elif path == "/api/download":
            dest = save_capture(b["path"], b.get("size"))
            return {"saved": dest, "name": os.path.basename(dest)}
        else:
            return False


APP_ID = "em1-capture"


def running_app(port, timeout=1.5):
    """Info dict if E-M1 Capture already answers on this port, else None."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/app" % port, timeout=timeout) as r:
            info = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) and info.get("app") == APP_ID else None


def open_browser(url, delay=0.6):
    """Open the app in the default browser shortly after the server is up."""
    threading.Timer(delay, webbrowser.open, (url,)).start()


class _LocalServer(ThreadingHTTPServer):
    """The app's web server. macOS and Linux reuse the address; on Windows that also lets a second process
    bind the same port, so a second start would never reach the "already running" message and two servers
    would share 8765. Without SO_REUSEADDR Windows refuses the second bind (tested 2026-11-24: 10048), and a
    restart after a client connection still binds at once."""
    allow_reuse_address = os.name != "nt"


def _port_taken(e):
    """True if bind() failed because another program holds the port. Unix: EADDRINUSE. Windows: WSAEADDRINUSE
    (10048) or WSAEACCES (10013, PermissionError) when that program did not share the address."""
    if e.errno == errno.EADDRINUSE:
        return True
    return os.name == "nt" and (getattr(e, "winerror", None) in (10048, 10013) or e.errno == errno.EACCES)


def main(argv=None):
    global CAPTURES, PREVIEW_CACHE, SETTINGS_FILE, HSL_OUT, AI_OUT, AI_MODELS, http_server
    p = argparse.ArgumentParser(prog="em1-capture", description="Local web app to control an Olympus OM-D E-M1 over Wi-Fi or USB.")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    p.add_argument("--host", default="192.168.0.10", help="camera IP in the camera's Wi-Fi (default 192.168.0.10)")
    p.add_argument("--port", type=int, default=8765, help="local port of the web app (default 8765)")
    p.add_argument("--allow-write", action="store_true",
                   help="allow taking pictures and changing settings (default: read only)")
    p.add_argument("--data-dir", default=os.getcwd(),
                   help="folder for saved pictures (captures/) and the preview cache (out/cache/); default: current folder")
    p.add_argument("--no-browser", action="store_true", help="do not open the browser at start")
    p.add_argument("--timing", action="store_true", help="print every request with its duration")
    p.add_argument("--lan", action="store_true",
                   help="also open the app on a phone in the home network: shows a QR code with a one-time key "
                        "(button Phone); other devices need that key")
    p.add_argument("--usb-backend", choices=("auto", "ptp", "gphoto2"),
                   default=("auto" if sys.platform == "darwin" else "ptp" if os.name == "nt" else "gphoto2"),
                   help="USB: own PTP layer (ptp), libgphoto2 (gphoto2) or the PTP layer with libgphoto2 as fallback "
                        "(auto, default on macOS; Windows has no libgphoto2 and uses the PTP layer; Linux uses libgphoto2)")
    a = p.parse_args(argv)
    Handler.timing = a.timing
    url = "http://127.0.0.1:%d/" % a.port
    try:
        lan_ip = lan_address() if a.lan else None  # no home network address: stay on this computer only
        server = _LocalServer(("0.0.0.0" if lan_ip else "127.0.0.1", a.port), Handler)
    except OSError as e:
        if not _port_taken(e):
            raise
        info = running_app(a.port)
        if info is None:
            print("Port %d is used by another program. Start with --port 8766 (or another free port)." % a.port)
            return 1
        print("E-M1 Capture is already running: %s (%s)" % (url, "WRITE ENABLED" if info.get("allow_write") else "read only"))
        if a.allow_write and not info.get("allow_write"):
            print("It runs read only. To take pictures, stop it and start again.")
        if os.name == "nt":
            print("This window can be closed. To stop the app, close its own window.")
        else:
            print("This window can be closed. To stop the app: Ctrl+C in its own window, "
                  "or in a Terminal: pkill -f 'omcap\\.server|bin/em1-capture'")
        if not a.no_browser:
            webbrowser.open(url)
        return 0
    http_server = server
    CAPTURES = os.path.join(a.data_dir, "captures")
    PREVIEW_CACHE = os.path.join(a.data_dir, "out", "cache", "previews")
    SETTINGS_FILE = os.path.join(a.data_dir, "omcap-settings.json")
    load_save_cfg()
    HSL_OUT = os.path.join(a.data_dir, "out", "hsl")
    AI_OUT = os.path.join(a.data_dir, "out", "ai")
    AI_MODELS = os.path.join(a.data_dir, "out", "ai_models")
    options.update(host=a.host, allow_write=a.allow_write, usb_backend=a.usb_backend)
    from . import ptp_gphoto
    ptp_gphoto.Camera.index_cache = os.path.join(a.data_dir, "out", "cache", "ptp_index.json")
    allowed_hosts.update({"127.0.0.1:%d" % a.port, "localhost:%d" % a.port})
    if a.lan:
        ip = lan_ip
        if ip:
            lan["key"] = secrets.token_urlsafe(16)
            lan["url"] = "http://%s:%d/?key=%s" % (ip, a.port, lan["key"])
            allowed_hosts.add("%s:%d" % (ip, a.port))
            print("Phone in the home network: scan the QR code (button Phone) or open " + lan["url"])
        else:
            print("--lan: no home network address found; the app stays on this computer only.")
    print("em1-capture %s  %s  (%s)" % (__version__, url, "WRITE ENABLED" if a.allow_write else "read only"))
    print("Keep this window open while you use the app; stop with Ctrl+C.")
    if not a.no_browser:
        open_browser(url)

    def stop(*_):
        raise KeyboardInterrupt  # kill / logout: end like Ctrl+C, so the camera is released below
    signal.signal(signal.SIGTERM, stop)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nE-M1 Capture stopped.")
    else:
        print("E-M1 Capture stopped.")
    finally:
        try:
            disconnect()  # USB: leave PC control and close the session, else the camera may hang until power off
        except Exception as e:
            print("Disconnecting the camera failed:", e)
        server.server_close()
        http_server = None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
