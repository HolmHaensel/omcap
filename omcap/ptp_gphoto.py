"""The part of the python-gphoto2 API that UsbCamera uses, on top of the own PTP layer (omcap/ptp.py).

UsbCamera talks to `self.gp` (a module) and `self._c` (a Camera). With this module as `self.gp` the app runs
on the own PTP layer without libgphoto2; libgphoto2 stays the fallback (and the backend on Linux).

Widget names and value texts follow libgphoto2 (camlibs/ptp2/config.c, Olympus OM-D), so the app sees the
same strings with both backends: shutterspeed "1/250", "60", "32/10", "Composite", "Bulb"; aperture "3.5";
exposurecompensation "-0.3"; iso "Auto", "Low", "200"; liveviewsize "1280x960"; batterylevel "100%";
other properties as "dXXX" with the decimal value; opcode "0x9481,0x3" runs an operation.

What is faster than libgphoto2 (measured 2026-11-13, out/research/usb_performance.md):
- card index: all object handles in one call (0.01 s); object infos are kept on disk by handle, so only new
  files are asked for after the first connect (libgphoto2 reads all 2900 files at every connect, 51-72 s);
- event check: one asynchronous interrupt transfer stays submitted (omcap/ptp.py), an idle check costs ~10 ms
  instead of ~0.3 s;
- live view size: any size the camera offers, also with libgphoto2 2.5.34 installed.
"""
import json
import os
import struct
import tempfile
import time

from . import ptp

# Constants with the names of python-gphoto2 (values only used inside this module and UsbCamera)
GP_WIDGET_TEXT, GP_WIDGET_RANGE, GP_WIDGET_RADIO, GP_WIDGET_MENU = 2, 3, 5, 6
GP_EVENT_UNKNOWN, GP_EVENT_TIMEOUT, GP_EVENT_FILE_ADDED, GP_EVENT_FOLDER_ADDED = 0, 1, 2, 3
GP_FILE_TYPE_PREVIEW, GP_FILE_TYPE_NORMAL = 0, 1
GP_ERROR, GP_ERROR_NOT_SUPPORTED, GP_ERROR_IO = -1, -6, -7

EV_OBJECT_ADDED = (0x4002, 0xC002, 0xC102)  # standard and Olympus OM-D "object added"
EV_PROP_CHANGED = (0xC008, 0xC108)
FOLDER_FORMAT = 0x3001
# Properties polled with 0x9486 (all in OM Capture's own poll list): the mode d006 and what the page shows
# (UsbCamera.PROPS), Focus Stacking helpers and the lens limits. Only codes the camera lists are sent.
POLL_CODES = (0xD006, 0xD01C, 0xD002, 0xD008, 0xD007, 0xD01E, 0xD009, 0xD010, 0xD003, 0xD004, 0xD005, 0xD00D,
              0xD01B, 0xD01D, 0xD01A, 0xD0CB, 0xD0CE, 0xD0A6, 0xD07F, 0xD080)
INDEX_VERSION = 1


class GPhoto2Error(Exception):
    def __init__(self, message, code=GP_ERROR):
        super().__init__(message)
        self.code = code


def _wrap(fn):
    """PTP and USB errors look like libgphoto2 errors to the caller."""
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ptp.PtpError as e:
            raise GPhoto2Error("PTP: %s" % e, GP_ERROR_IO)
        except (struct.error, IndexError, KeyError, ValueError, TypeError) as e:
            raise GPhoto2Error("PTP: unexpected answer (%s)" % e)
    call.__name__ = fn.__name__
    return call


# --- Value texts like libgphoto2 ---------------------------------------------------------------
SHUTTER_SPECIAL = {0xFFFFFFFF: "Auto", 0xFFFFFFFC: "Bulb", 0xFFFFFFFA: "Composite", 0xFFFFFFFB: "Time"}
ISO_SPECIAL = {65535: "Auto", 65533: "Low"}


def shutter_text(v):
    if v in SHUTTER_SPECIAL:
        return SHUTTER_SPECIAL[v]
    x, y = v >> 16, v & 0xFFFF
    if x % 10 == 0 and y % 10 == 0:  # libgphoto2: 600/10 -> 60/1
        x, y = x // 10, y // 10
    return "%d" % x if y == 1 else "%d/%d" % (x, y)


def signed(v, dtype):
    bits = {1: 8, 3: 16, 5: 32, 7: 64}.get(dtype)
    return v - (1 << bits) if bits and v >= 1 << (bits - 1) else v


def generic_text(v, dtype):
    return str(v) if isinstance(v, str) else str(signed(v, dtype))


def parse_int(text, dtype):
    """Decimal text to the raw value of the type (accepts negative values for unsigned types)."""
    v = int(float(text))
    size = struct.calcsize("<" + ptp.DTYPES[dtype])
    return v & ((1 << (8 * size)) - 1)


# widget name -> (property code, raw -> text, widget type)
NAMED = {
    "shutterspeed": (0xD01C, lambda v, t: shutter_text(v), GP_WIDGET_RADIO),
    "aperture": (0xD002, lambda v, t: "%.1f" % (v / 10.0), GP_WIDGET_RADIO),
    "exposurecompensation": (0xD008, lambda v, t: "%g" % (signed(v, 3) / 1000.0), GP_WIDGET_RADIO),
    "iso": (0xD007, lambda v, t: ISO_SPECIAL.get(v, str(v)), GP_WIDGET_RADIO),
    "whitebalance": (0xD01E, generic_text, GP_WIDGET_RADIO),
    "liveviewsize": (0xD06D, lambda v, t: "%dx%d" % (v >> 16, v & 0xFFFF), GP_WIDGET_RADIO),
}


class Widget:
    def __init__(self, name, value, choices=(), readonly=False, wtype=GP_WIDGET_MENU, rng=None, apply=None):
        self.name, self._value, self._choices = name, value, list(choices)
        self._readonly, self._type, self._range, self._apply = readonly, wtype, rng, apply

    def get_value(self):
        return self._value

    def set_value(self, value):
        self._value = str(value)

    def get_choices(self):
        return iter(self._choices)

    def count_choices(self):
        return len(self._choices)

    def get_choice(self, i):
        return self._choices[i]

    def get_readonly(self):
        return int(self._readonly)

    def get_type(self):
        return self._type

    def get_range(self):
        if self._range is None:
            raise GPhoto2Error("not a range widget", GP_ERROR_NOT_SUPPORTED)
        return self._range


class CameraFile:
    def __init__(self, data):
        self._data = data

    def get_data_and_size(self):
        return self._data

    def save(self, dest):
        with open(dest, "wb") as f:
            f.write(self._data)


class CameraList:
    def __init__(self, names):
        self._names = list(names)

    def count(self):
        return len(self._names)

    def get_name(self, i):
        return self._names[i]


class _Info:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class CameraFilePath:
    def __init__(self, folder, name):
        self.folder, self.name = folder, name


def ptp_time(text):
    """PTP date "20261113T142530" (optionally with ".s" or a zone) -> epoch seconds, local time; 0 if missing."""
    try:
        return time.mktime(time.strptime(text[:15], "%Y%m%dT%H%M%S"))
    except (TypeError, ValueError):
        return 0


# --- Card index ------------------------------------------------------------------------------------
class CardIndex:
    """Object handle -> (storage, parent, name, size, mtime, folder), kept on disk between sessions.

    The E-M1 keeps the handles of a card across sessions. A cached entry is trusted only after a spot check:
    the oldest and the three newest cached files must still have the same name, size and date, otherwise the
    cache is dropped (other card, or the card was formatted)."""

    def __init__(self, cache_path=None):
        self.cache_path = cache_path
        self.objects = {}
        self._by_name = {}  # (storage, parent, name) -> handle
        self.loaded = False  # every handle of the card has its entry
        self.started = False  # handles read (begin), infos may still be missing (todo)
        self.total = 0  # handles on the card at begin
        self._todo = []  # handles whose infos are still to be read
        self._fresh = set()  # added from an event this session: the camera may still be writing, not saved yet

    def _set(self, objects):
        self.objects = objects
        self._by_name = {(v[0], v[1], v[2]): h for h, v in objects.items()}

    def _put(self, handle, entry):
        self.objects[handle] = entry
        self._by_name[(entry[0], entry[1], entry[2])] = handle

    def _read_cache(self):
        if not self.cache_path:
            return {}
        try:
            with open(self.cache_path, encoding="utf-8") as f:
                data = json.load(f)
            if data.get("version") != INDEX_VERSION:
                return {}
            return {int(h): tuple(v) for h, v in data["objects"].items()}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def save(self):
        """Also a partly read index: the next connect only asks for the infos still missing."""
        if not self.cache_path:
            return
        objects = {h: v for h, v in self.objects.items() if h not in self._fresh}
        try:
            os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.cache_path), suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"version": INDEX_VERSION, "objects": {str(h): list(v) for h, v in objects.items()}}, f)
            os.replace(tmp, self.cache_path)
        except OSError:
            pass

    @staticmethod
    def entry(info):
        return (info["storage"], info["parent"], info["name"], info["size"],
                ptp_time(info["modified"] or info["captured"]), bool(info["folder"]))

    def begin(self, cam):
        """Read the handles of all storages (one call) and take what the disk cache knows of them.
        The infos still missing are read by step(), a little at a time, so the camera stays usable."""
        handles = cam.handles()
        cached = self._read_cache()
        files = [h for h in handles if h in cached and not cached[h][5]]
        for h in dict.fromkeys(files[:1] + files[-3:]):
            if self.entry(cam.object_info(h)) != cached[h]:
                cached = {}
                break
        known = dict(self.objects)  # entries read this session (events) are newer than the cache
        self._set({h: known.get(h) or cached[h] for h in handles if h in known or h in cached})
        self._fresh &= set(self.objects)
        self._todo = [h for h in handles if h not in self.objects]
        self.total = len(handles)
        self.started = True
        self.loaded = not self._todo
        if {h: v for h, v in self.objects.items() if h not in self._fresh} != cached:
            self.save()  # erased files gone, or another card

    def step(self, cam, budget=None):
        """Read missing infos for up to `budget` seconds (None: all); True when the index is complete."""
        if not self.started:
            self.begin(cam)
        deadline = None if budget is None else time.monotonic() + budget
        read = 0
        while self._todo and (deadline is None or time.monotonic() < deadline or not read):
            h = self._todo.pop(0)
            if h in self.objects:  # came in by an event meanwhile
                continue
            try:
                self._put(h, self.entry(cam.object_info(h)))
            except ptp.PtpError as e:
                if e.code != 0x2009:  # only a handle erased meanwhile is skipped; other errors: try again later
                    self._todo.insert(0, h)
                    raise
            read += 1
        self.loaded = not self._todo
        if read:
            self.save()
        return self.loaded

    def progress(self):
        """(entries read, handles on the card) of the running read."""
        return self.total - len(self._todo), self.total

    def load(self, cam):
        """Read the handles of all storages and the infos of handles not in the cache."""
        self.begin(cam)
        self.step(cam)

    def add(self, cam, handle):
        # not saved: at the "object added" event the camera may still be writing the file (size and date
        # changed later, measured 2026-11-13), and a wrong entry would fail the spot check at the next connect
        v = self.entry(cam.object_info(handle))
        self._put(handle, v)
        self._fresh.add(handle)
        return v

    def add_with_folders(self, cam, handle):
        """A new file while the index is still being read: also read its folders, so its path is known."""
        v = self.add(cam, handle)
        parent, guard = v[1], 0
        while parent and parent not in self.objects and guard < 16:
            self._put(parent, self.entry(cam.object_info(parent)))
            parent, guard = self.objects[parent][1], guard + 1
        return v

    def keep_fresh(self, cam):
        """At the end of a session the new files are complete: read them once more and save them."""
        for h in list(self._fresh):
            try:
                self.objects[h] = self.entry(cam.object_info(h))
            except ptp.PtpError:
                self.objects.pop(h, None)
            self._fresh.discard(h)
        self._set(self.objects)
        if self.started:
            self.save()

    # paths like libgphoto2: /store_00010001/DCIM/100OLYMP/P1010001.JPG
    def path(self, handle):
        parts = []
        storage = None
        while handle in self.objects and len(parts) < 16:  # 16: guard against a parent loop
            storage, parent, name = self.objects[handle][:3]
            parts.append(name)
            handle = parent
        return "/store_%08x/" % (storage or 0) + "/".join(reversed(parts))

    def folder_of(self, handle):
        return self.path(handle).rsplit("/", 1)[0]

    def storages(self):
        return sorted({v[0] for v in self.objects.values()})

    def find(self, path):
        """Handle of a folder or file path; 0 for a storage root; None if unknown."""
        parts = [p for p in path.split("/") if p]
        if not parts or not parts[0].startswith("store_"):
            return None
        try:
            storage = int(parts[0][6:], 16)
        except ValueError:
            return None
        handle = 0
        for name in parts[1:]:
            handle = self._by_name.get((storage, handle, name))
            if handle is None:
                return None
        return handle

    def children(self, path, folders):
        parts = [p for p in path.split("/") if p]
        if not parts:
            return ["store_%08x" % s for s in self.storages()] if folders else []
        parent = self.find(path)
        if parent is None:
            raise GPhoto2Error("folder not found: %s" % path)
        storage = int(parts[0][6:], 16)
        return sorted(v[2] for v in self.objects.values()
                      if v[0] == storage and v[1] == parent and v[5] == folders)


# --- Camera ----------------------------------------------------------------------------------------
class Camera:
    """One USB session over the own PTP layer, with the method names of gphoto2.Camera."""

    index_cache = None  # path of the card index on disk, set by the app

    def __init__(self):
        self._ptp = None
        self._model = None
        self._types = {}  # property code -> PTP data type, for get_prop_value
        self._polled = {}  # property code -> descriptor from the last 0x9486 poll (fresher than 0x1014)
        self.polling = False  # the camera took the poll list: poll_props() follows camera-side changes
        self.light_polling = False  # the camera took the light list: light_props() works (0x948B/0x948A)
        self._index = CardIndex(Camera.index_cache)

    @_wrap
    def init(self):
        last = [time.monotonic()]
        steps = []  # (name, seconds) for one log line: where connecting spends its time

        def lap(name):
            now = time.monotonic()
            steps.append((name, now - last[0]))
            last[0] = now
        transport = ptp.UsbTransport(tries=4)
        lap("USB open")
        cam = ptp.PtpCamera(transport)
        try:
            cam.open()
            info = cam.device_info()
            self._model = info["model"]
            lap("session")
            # No card work here: with many files on the card a body can take minutes to list them, and the
            # connect would wait for it (2026-12-13, fast again after formatting). The index is read later, a
            # little at a time (index_step), or at once when the card list is asked for.
            # PC control: needed for live view and shooting (libgphoto2 does the same at init)
            if not cam.pc_mode(True):
                raise ptp.PtpError("camera did not switch to computer control")
            lap("PC control")
            self.polling = self._start_poll(cam, info)
            self.light_polling = self.polling and self._start_light(cam, info)
            lap("poll list")
            print("USB connect: " + ", ".join("%s %.1f s" % st for st in steps)
                  + " (camera answer %.1f s)" % cam.pc_answer_s, flush=True)
        except Exception:
            transport.close()
            raise
        self._ptp = cam

    def _start_poll(self, cam, info):
        """Set the 0x9486 poll list and read it once; False (fallback: session rebuild) if the camera refuses."""
        codes = [c for c in POLL_CODES if c in info["properties"]] \
            if ptp.OP_CHANGED_PROPS in info["operations"] and ptp.OP_SET_POLL_LIST in info["operations"] else []
        if not codes:
            return False
        self._poll_codes = codes
        try:
            # not gated by --allow-write: 0x9489 only chooses what 0x9486 reports, no camera setting changes
            cam.set_poll_list(codes)
            self._polled = cam.changed_props()
        except (ptp.PtpError, struct.error, IndexError, KeyError, ValueError) as e:
            print("USB: no change poll (%s), a mode dial turn rebuilds the session" % e, flush=True)
            self._polled = {}
            return False
        return ptp.DPC_MODE in self._polled

    def _start_light(self, cam, info):
        """Set the 0x948A light list and read it once; False (only the heavy poll runs) if the camera lacks or refuses it."""
        codes = [c for c in ptp.LIGHT_CODES if c in info["properties"]] \
            if ptp.OP_LIGHT_PROPS in info["operations"] and ptp.OP_SET_LIGHT_LIST in info["operations"] else []
        if not codes:
            return False
        self._light_codes = codes
        try:
            # not gated by --allow-write: 0x948B only chooses what 0x948A reports, no camera setting changes
            cam.set_light_list(codes)
            cam.light_props()
        except (ptp.PtpError, struct.error, IndexError, KeyError, ValueError) as e:
            print("USB: no light poll (%s), only the change poll runs" % e, flush=True)
            return False
        return True

    @_wrap
    def recover(self):
        """Quick recovery of a stuck session without a rebuild (not a gphoto2 method): USB Device Reset, session
        open again, PC control back on if the reset dropped it, poll lists sent again. Raises on failure."""
        cam = self._cam()
        cam.reset()
        if cam.prop_value(ptp.DPC_CONTROL_MODE, 4) != 1 and not cam.pc_mode(True):
            raise ptp.PtpError("camera did not switch to computer control")
        if getattr(self, "_poll_codes", None):  # also after the failures that stopped the polls
            cam.set_poll_list(self._poll_codes)
            self.polling = True
            if getattr(self, "_light_codes", None):
                cam.set_light_list(self._light_codes)
                self.light_polling = True

    @_wrap
    def light_props(self):
        """Current descriptors of the light list (0x948A, not a gphoto2 method). Kept apart from _polled on purpose:
        reads like d05d/d05e after AF must keep asking the camera (0x1014) while the light poll pauses."""
        return self._cam().light_props()

    @_wrap
    def poll_props(self):
        """Current descriptors of the poll list (0x9486, not a gphoto2 method); later reads of these
        properties (get_single_config) use them instead of the stale session-start descriptor."""
        descs = self._cam().changed_props()
        self._polled.update(descs)
        return descs

    def exit(self):
        cam, self._ptp = self._ptp, None
        if cam is None:
            return
        try:
            self._index.keep_fresh(cam)
        except Exception:  # noqa: BLE001 - only a speed-up for the next connect; the camera may be gone
            pass
        try:
            cam.pc_mode(False, wait=2.0)
        except ptp.PtpError:
            pass
        try:
            cam.close()
        except ptp.PtpError:
            cam.t.close()

    def _cam(self):
        if self._ptp is None:
            raise GPhoto2Error("camera not initialised")
        return self._ptp

    @_wrap
    def omd_get_image(self, wait=None):
        """JPEG of the shot just taken (PTP 0x9485), b"" if none. Not a gphoto2 method; libgphoto2 has no such call."""
        return self._cam().get_image() if wait is None else self._cam().get_image(wait=wait)

    @_wrap
    def omd_direct_info(self):
        """Info of the next picture offered without a card (PTP 0x9495) or None. Own layer only (libgphoto2 has none)."""
        return self._cam().direct_store_info()

    def omd_direct_fetch(self, info):
        """The picture described by `info` as an iterator of pieces (PTP 0x9493); the camera is read lazily,
        so the caller can write each piece before the last one (clear=1) is requested."""
        try:
            yield from self._cam().direct_store_read(info["id"], info["size"])
        except ptp.PtpError as e:
            raise GPhoto2Error("PTP: %s" % e, GP_ERROR_IO)

    @_wrap
    def get_prop_value(self, code):
        """Live raw value of a property (not a gphoto2 method): GetDevicePropValue with the descriptor's type;
        the caller interprets it (e.g. the E-M1 tilt is unsigned 16 bit holding a signed value)."""
        cam = self._cam()
        if code not in self._types:
            self._types[code] = cam.prop_desc(code)["type"]
        return cam.prop_value(code, self._types[code])

    @_wrap
    def omd_set_datetime(self, text):
        """PTP DateTime 0x5011 as a string "YYYYMMDDThhmmss" (local time). Not a gphoto2 method."""
        self._cam().set_prop(0x5011, text, ptp.DT_STRING)

    # Settings
    @_wrap
    def get_single_config(self, name):
        cam = self._cam()
        if name == "cameramodel":
            return Widget(name, self._model or "", readonly=True, wtype=GP_WIDGET_TEXT)
        if name == "batterylevel":
            return Widget(name, "%d%%" % cam.prop_desc(0x5001)["value"], readonly=True, wtype=GP_WIDGET_TEXT)
        if name == "opcode":
            return Widget(name, "0x1001,0xparam1,0xparam2", wtype=GP_WIDGET_TEXT)
        code, text, wtype = self._lookup(name)
        desc = self._polled.get(code) or cam.prop_desc(code)
        dtype = desc["type"]
        values = desc.get("enum", [])
        if name == "liveviewsize":
            values = [v for v in values if v]  # 0 = no live view (the E-M1 lists it first)
            if not values:
                raise GPhoto2Error("no live view sizes offered", GP_ERROR_NOT_SUPPORTED)
        choices = [text(v, dtype) for v in values]
        rng = desc.get("range")
        if rng and wtype == GP_WIDGET_MENU:
            wtype = GP_WIDGET_RANGE
        return Widget(name, text(desc["value"], dtype), choices, not desc["writable"], wtype,
                      rng=tuple(signed(v, dtype) for v in rng) if rng else None)

    @staticmethod
    def _lookup(name):
        if name in NAMED:
            return NAMED[name]
        if len(name) == 4 and name[0] == "d":
            try:
                return int(name, 16), generic_text, GP_WIDGET_MENU
            except ValueError:
                pass
        raise GPhoto2Error("unknown setting: %s" % name, GP_ERROR_NOT_SUPPORTED)

    @_wrap
    def set_single_config(self, name, widget):
        cam = self._cam()
        value = widget.get_value()
        if name == "opcode":
            code, *params = [int(p, 16) for p in value.split(",")]
            cam.transact(code, tuple(params))
            return
        code, text, _ = self._lookup(name)
        desc = self._polled.get(code) or cam.prop_desc(code)  # 0x1014 keeps the session-start choices
        dtype = desc["type"]
        # the raw value whose text is the wanted one (as libgphoto2 does); else a number for dXXX
        raw = next((v for v in desc.get("enum", []) if text(v, dtype) == value), None)
        if raw is None:
            if name in NAMED:
                raise GPhoto2Error("value not offered: %s=%s" % (name, value), GP_ERROR_NOT_SUPPORTED)
            raw = parse_int(value, dtype)
        end = time.monotonic() + 3.0
        while True:
            try:
                cam.set_prop(code, raw, dtype)
                if code in self._polled:  # until the next poll: the value just written
                    self._polled[code] = dict(self._polled[code], value=raw)
                return
            except ptp.PtpError as e:  # busy shortly after a shot (noise reduction, saving)
                if e.code != ptp.RC_BUSY or time.monotonic() > end:
                    raise
                time.sleep(0.2)

    @_wrap
    def get_storageinfo(self):
        cam = self._cam()
        return [_Info(freekbytes=cam.storage_info(s)["free"] // 1024) for s in cam.storage_ids()]

    # Live view and events
    @_wrap
    def capture_preview(self):
        data = self._cam().liveview_frame()
        if not data:
            raise GPhoto2Error("no live view image (%s)" % getattr(self._cam(), "lv_reason", "?"), GP_ERROR_IO)
        return CameraFile(data)

    @_wrap
    def wait_for_event(self, timeout):
        """Next event within `timeout` ms: (GP_EVENT_*, data) like gphoto2.Camera.wait_for_event."""
        cam = self._cam()
        end = time.monotonic() + timeout / 1000.0
        while True:
            left = int((end - time.monotonic()) * 1000)
            ev = cam.event(max(1, min(left, 50)))  # libusb: 0 would mean "wait forever"
            if ev:
                return self._event(*ev)
            if left <= 0:
                return GP_EVENT_TIMEOUT, None

    def _event(self, code, params):
        p1 = params[0] if params else 0
        if code in EV_OBJECT_ADDED and p1:
            if self._index.loaded:
                entry = self._index.add(self._cam(), p1)
            else:  # index still being read: this file and its folders now, the rest stays in the background
                entry = self._index.add_with_folders(self._cam(), p1)
            path = self._index.path(p1)
            folder, name = path.rsplit("/", 1)
            return (GP_EVENT_FOLDER_ADDED if entry[5] else GP_EVENT_FILE_ADDED), CameraFilePath(folder, name)
        if code in EV_PROP_CHANGED:
            return GP_EVENT_UNKNOWN, "PTP Property %04x changed" % (p1 & 0xFFFF)
        # all parameters: 0xC003 carries the AF result and position after Param1 (diagnosis 2026-11-13)
        return GP_EVENT_UNKNOWN, "PTP Event %04x, " % code + ", ".join(
            "Param%d %08x" % (i + 1, p) for i, p in enumerate(params or [0]))

    # Card
    def _ensure_index(self):
        if not self._index.loaded:
            self._index.step(self._cam())

    @_wrap
    def index_step(self, budget):
        """Read the card index for up to `budget` seconds; (done, read, total). Not a gphoto2 method."""
        done = self._index.step(self._cam(), budget)
        return (done,) + self._index.progress()

    @_wrap
    def refresh_index(self):
        """Re-read object handles from the camera so new or erased card files show up (existing handles stay cached)."""
        self._index.load(self._cam())

    def _handle(self, folder, name):
        path = folder.rstrip("/") + "/" + name
        h = self._index.find(path)  # a file already known (e.g. a new shot during the read): no need to wait
        if h:
            return h
        self._ensure_index()
        h = self._index.find(path)
        if not h:
            raise GPhoto2Error("file not found: %s/%s" % (folder, name))
        return h

    @_wrap
    def file_paths(self):
        """Paths of all files in the card index (not a gphoto2 method; used after a rebuilt session)."""
        self._ensure_index()
        return [self._index.path(h) for h, v in self._index.objects.items() if not v[5]]

    @_wrap
    def folder_list_folders(self, folder):
        self._ensure_index()
        return CameraList(self._index.children(folder, True))

    @_wrap
    def folder_list_files(self, folder):
        self._ensure_index()
        return CameraList(self._index.children(folder, False))

    @_wrap
    def file_get_info(self, folder, name):
        v = self._index.objects[self._handle(folder, name)]
        return _Info(file=_Info(size=v[3], mtime=v[4]))

    @_wrap
    def file_delete(self, folder, name):
        h = self._handle(folder, name)
        cam = self._cam()
        if self._index.objects[h][5] or CardIndex.entry(cam.object_info(h))[:3] != self._index.objects[h][:3]:
            # never a folder, and the handle must still be this file on the camera (the saved index may be stale)
            raise GPhoto2Error("Erase refused: %s/%s is a folder or no longer matches the card" % (folder, name))
        cam.delete_object(h)
        v = self._index.objects.pop(h, None)
        if v:
            self._index._by_name.pop((v[0], v[1], v[2]), None)
        self._index.save()  # the camera really dropped it: keep the saved index in step

    @_wrap
    def file_get(self, folder, name, kind):
        h = self._handle(folder, name)
        cam = self._cam()
        return CameraFile(cam.get_thumb(h) if kind == GP_FILE_TYPE_PREVIEW else cam.get_object(h))

    @_wrap
    def file_read(self, folder, name, kind, offset, buf):
        if kind != GP_FILE_TYPE_NORMAL:
            raise GPhoto2Error("partial read only for files", GP_ERROR_NOT_SUPPORTED)
        try:
            data = self._cam().get_partial(self._handle(folder, name), offset, len(buf))
        except ptp.PtpError as e:
            if e.code == 0x2005:  # OperationNotSupported: the caller reads the whole file
                raise GPhoto2Error("partial read not supported", GP_ERROR_NOT_SUPPORTED)
            raise
        buf[:len(data)] = data
        return len(data)
