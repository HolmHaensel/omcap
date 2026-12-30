"""USB connection to the E-M1 via libgphoto2 (package gphoto2 in .venv).

Offers the same methods as camera.Camera, as far as they make sense over USB.
Everything runs through a single session: live view, settings and shooting
take turns via self._lock.

The values were determined on the real camera:
  d00c  AF mode: 33024 All, 33025 Single, 33026 Group (3x3), 33027 Small
  d051  AF field 1..81, row by row from top left; for Group the centre of the block
"""
import hashlib
import os
import re
import subprocess
import sys
import threading
import time

from .color_names import CC_HUE_NAMES, CC_SAT_NAMES, COLORPHASE_NAMES
from .camera import CameraError, WriteBlocked
from .ptp import (LOUPE_X_GAIN, LOUPE_MOVES, LOUPE_OFF, LOUPE_ON, LOUPE_RATIOS, OP_LOUPE_MOVE, OP_LOUPE_POINT,
                  loupe_grid, loupe_point, trim_jpeg)


def _check_usb_path(path):
    """Card paths over USB look like /store_00010001/DCIM/111OLYMP/P1012345.JPG."""
    if not re.match(r"^/store_[0-9A-Fa-f]{8}/DCIM/", path) or ".." in path:
        raise CameraError("Invalid path: %r" % path)

AF_MODES = (33024, 33025, 33026, 33027)
AF_ALL = 33024
EXPOSURE_PROGRAM = {"1": "M", "2": "P", "3": "A", "4": "S", "8": "movie", "11": "B"}
WB_NAMES = ["AUTO", "5300K", "7500K", "6000K", "3000K", "4000K", "Underwater", "5500K Flash",
            "One-touch 1", "One-touch 2", "One-touch 3", "One-touch 4", "CWB"]


def _wb_names(choices):
    """Names for the full list; in Picture Mode Color Creator only "1" (AUTO) is offered (E-M1 manual p.60)."""
    if len(choices) == len(WB_NAMES):
        return dict(zip(choices, WB_NAMES))
    return {c: "AUTO" for c in choices if c == "1"}


FEATURES = ["liveview", "af_area", "af_modes", "stages", "scp", "time_lapse", "ae_bkt",
            "playback", "transfer", "long", "mf_drive", "movie", "erase", "loupe", "star_af"]

# Movie button, PTP 0x948C (Olympus OM-D MovieRecButton): 1 press, 0 release; each press toggles recording.
# The camera records in all shooting modes except PHOTO STORY, not during BULB / LIVE TIME / LIVECOMP,
# sequential shooting or time lapse (E-M1 manual, p.26-27).
OP_MOVIE_BUTTON = 0x948C

# Manual focus drive, PTP 0x9487 (Olympus OM-D MFDrive): direction 1 near / 2 far, step size as libgphoto2
# ("manualfocusdrive": Near/Far 1 = 0x03, 2 = 0x0e, 3 = 0x3c). Basis for the Star AF aid (REQ-F24).
OP_MF_DRIVE = 0x9487
MF_DIRECTION = {"near": 1, "far": 2}
MF_STEPS = {1: 0x03, 2: 0x0E, 3: 0x3C}

# d01c: special exposure time values, order as in the Wi-Fi list (still untested)
LONG_EXPOSURE = {"livecomp": "4294967290", "livetime": "4294967293", "livebulb": "4294967292"}
# This is how libgphoto2 names these values, partly translated
LONG_LABELS = {"Composite": "livecomp", "Time": "livetime", "Selbstauslöser": "livetime",
               "Bulb": "livebulb", "Langzeitbelichtung": "livebulb",
               # without a name libgphoto2 shows the raw value as a fraction (seen for Time, 2026-11-13)
               "65535/65530": "livecomp", "65535/65533": "livetime", "65535/65532": "livebulb"}

# Order of the picture mode values (d010) as in the colortone list over Wi-Fi
PICTURE_NAMES = ["i-Enhance", "Vivid", "Natural", "Muted", "Portrait", "Monotone", "Custom", "e-Portrait",
                 "Underwater", "Color Creator", "Pop Art", "Soft Focus", "Pale&Light Color", "Light Tone",
                 "Grainy Film", "Pin Hole", "Diorama", "Cross Process", "Gentle Sepia", "Dramatic Tone",
                 "Key Line", "Watercolor", "Vintage", "Partial Color"]
DRIVE_KIND = {1: "Single", 2: "Sequential L", 3: "Sequential H", 4: "Self-timer 12s", 5: "Self-timer 2s",
              6: "Custom Self-timer"}
DRIVE_STYLE = {0: "", 1: "Anti-Shock ", 2: "Silent "}

# Shutter stages of PTP 0x9481, matching exec_shutter over Wi-Fi.
# 1 and 6 are tested on the camera, 3 and 6 are what libgphoto2 uses to release.
OP_FIRST, OP_SECOND, OP_FULL, OP_SECOND_BACK, OP_RELEASE = 1, 2, 3, 4, 6
# 5 releases the half press without a shot (OM Capture trace, Zoom AF); used when only focusing while zoomed
OP_RELEASE_NOSHOT = 5
# Turning the mode dial sends event 0xC003 with param1 = 3 (E-M1 Mark I, tested 2026-11-12);
# the new value only arrives with a new session. d006 knows only M, P, A, S, Movie: iAUTO, ART, SCN
# and PHOTO STORY read as P
DIAL_EVENT = re.compile(r"c003, Param1 0*3\b", re.I)
# AF result of a half press, mapped on the camera 2026-11-13: Param1 1 = in focus, Param2 = focus position
# (x << 16 | y in the 1280×960 grid), Param3 = frame size (99×67); Param1 2 = no focus (Param2/3 = 0).
# 0xC003/3 also follows a written setting or a shot. Counting any c003 reported "in focus" also when AF failed.
FOCUS_EVENT = re.compile(r"c003, Param1 0*([12])\b(?:, Param2 ([0-9a-f]{8}))?", re.I)


AF_SINGLE = 2  # d003 value of S-AF


# The 9x9 AF grid as fractions of the picture (x0, x1, y0, y1), read on the camera 2026-11-22 (single target,
# fields 1/41/81 from the AF event; matches the camera monitor, user): wider than the Wi-Fi touch frame (~60 %).
AF_GRID = (0.046, 0.955, 0.107, 0.894)
# The AF event 0xC003 gives positions in a ~920x696 space (field 41 = 460/348), not 1280x960 like d05d/d05e
# (measured once, live view 1024x768 or 1280x960; other live view sizes unchecked)
AF_EVENT_SPACE = (920, 696)


def parse_af_result(text):
    """(in focus, position or None) from a c003 AF event text, None if it is no AF result.
    The position is returned in the 1280x960 grid of d05d/d05e."""
    m = FOCUS_EVENT.search(text or "")
    if not m:
        return None
    pos = int(m.group(2), 16) if m.group(2) else 0
    ok = m.group(1) == "1"
    if not (ok and pos):
        return ok, None
    return ok, {"x": round((pos >> 16) * 1280 / AF_EVENT_SPACE[0]), "y": round((pos & 0xFFFF) * 960 / AF_EVENT_SPACE[1])}
DIAL_EVERY = 3.0  # seconds between event checks; each costs ~0.3 s of live view (measured 2026-11-12)
# seconds after a shutter command, written setting or live view start in which 0xC003/3 is not the dial.
# Two check intervals: the camera also sends it a little after a shot, and it is only read every DIAL_EVERY s
# (seen 3.1 s after a shot, 2026-11-13). A real dial turn in that time is missed; turn it again.
DIAL_QUIET = 2 * DIAL_EVERY
# Own PTP layer: the change poll 0x9486 (as OM Capture, every 0.6 s, ~26 ms) shows a mode dial turn without
# rebuilding the session (~9 s); the event check above stays the fallback when the camera has no poll.
POLL_EVERY = 0.6
# Light poll 0x948A (as OM Capture, every 0.1 s, ~5-7 ms, 310 bytes; probe on body 2, 2026-12-18) next to the
# heavy poll: AF frame and AF state without the 0.6 s wait. Off for the session when the camera lacks it.
LIGHT_EVERY = 0.1
# Meaning of the light codes the AF state uses: LIKELY, from what was seen (half press, single AF target, body 2,
# 2026-12-18, 38 presses): d084 7 idle -> 1 AF running -> 2 focus locked, 7 again on release; d05c 1 = AF frame
# shown (in focus) / 3 = none; d05d/d05e frame position (1280x960 grid), d074/d075 frame width/height, 0 without a
# frame. Not seen yet: AF failing to focus, other AF modes, d084 = 8 (seen once in the probe).
AF_LIGHT_CODES = {"status": 0xD05C, "x": 0xD05D, "y": 0xD05E, "w": 0xD074, "h": 0xD075, "state": 0xD084}
FOCUS_WAIT = 2.0
FOCUS_POSITION_WAIT = 1.5
SHOT_TIMEOUT = 20
# Direct store (no card): after a shot the camera sends 0xC004 (DirectStoreImage) and property d0de changes;
# then the picture is read with PTP 0x9495/0x9493 (REQ-F61). Events as the own PTP layer words them.
DIRECT_EVENT = re.compile(r"PTP Event c004\b|PTP Property d0de changed", re.I)
# When d0de carries live battery voltage (REQ-F19), voltage drift can fire "PTP Property d0de changed":
# match only 0xC004 so voltage drift never triggers a false direct-store "next file".
DIRECT_EVENT_C004 = re.compile(r"PTP Event c004\b", re.I)
DIRECT_GRACE = 0.5  # after the event: a card file may still be announced (then the card path stays the truth)
SECOND_FORMAT_WAIT = 1.5  # s to wait for the second format (ORF or JPG) of a card shot
DIRECT_NEXT_WAIT = 1.0  # seconds without a new event after a non-JPG file (ORF): no JPG follows; after a JPG we stop at once
TAKE_STOP_NR_BASE = 8.0  # s extra wait for a real exposure (camera test 2026-12-06: file came about 8-10 s after a 4-6 s exposure)
TAKE_STOP_NR_MAX = 60.0  # s cap for the extra wait after a long exposure (noise reduction)
SHOOTING_STATE = "d084"  # read live; body 2: 7 at rest (2026-12-18), 4 during BULB, LIVE TIME and LIVECOMP (2026-12-30)
SHOOTING_EXPOSING, SHOOTING_IDLE = 4, 7
SHOOTING_ENDED = (5, 6, SHOOTING_IDLE, 8)  # 5 noise reduction, 6 seen after the first press of LIVECOMP, 8 done
STATE_WAIT = 2.0  # s a Stop waits for a clear shooting state
TAKE_STOP_EVENTS = 2.0  # s of events read after a long-exposure Stop with a card (the card announces the file)


def _gp():
    try:
        import gphoto2
    except ImportError:
        raise CameraError('USB needs the gphoto2 package: install it with .venv/bin/pip install ".[usb]" and start the app from .venv')
    return gphoto2


def detect_name():
    """Name of the first camera on USB, or None.

    libgphoto2 answers first when it is installed (macOS, Linux). On Windows there is no libgphoto2, so the
    own libusb layer enumerates the Olympus vendor id instead - otherwise the start screen said "not found"
    for a camera the app can drive (E-M1 Mark II, Windows, 2026-11-24).

    Does not claim the camera on macOS and Linux (libgphoto2 only lists). On Windows the fallback opens a short
    PTP session, so callers must not use it while their own session holds the camera.
    """
    try:
        found = _gp().Camera.autodetect()
        name = found.get_name(0) if found.count() > 0 else None
        if name:
            return name
    except Exception:
        pass
    if os.name != "nt":
        return None  # the probe claims the camera (and kills ptpcamerad on macOS): Windows only
    try:
        from . import ptp
        return ptp.usb_model_name()
    except Exception:
        return None


LV_SIZES = ((640, 480), (800, 600), (1024, 768), (1280, 960))


def af_raster(area):
    """Grid of the AF area from its position: centred, so width x0+x1 and height y0+y1.

    Rounded to the nearest usual live view size (values are accurate to ±4 px).
    """
    w, h = area["x0"] + area["x1"], area["y0"] + area["y1"]
    return min(LV_SIZES, key=lambda s: abs(s[0] - w) + abs(s[1] - h))


def focus_in_raster(pos, area):
    """Focus position (d05d/d05e) is always in 1280×960 (its PTP range); map it to the AF area grid."""
    if not pos or not (pos.get("x") or pos.get("y")):
        return None  # 0,0: the camera found no focus
    return {"x": pos["x"] * area["w"] / 1280.0, "y": pos["y"] * area["h"] / 960.0}


def lv_size_from_d06d(value, area=None):
    """d06d: width in the upper 16 bits, height in the lower (e.g. 0x04000300 = 1024x768).

    If it is 0 (no live view), take the smallest usual size the AF area fits into.
    """
    try:
        v = int(float(value))
    except (TypeError, ValueError):
        v = 0
    w, h = v >> 16, v & 0xFFFF
    if w and h:
        return w, h
    for w, h in LV_SIZES:
        if not area or (area["x1"] <= w and area["y1"] <= h):
            return w, h
    return 1280, 960


SHUTTER_VALUE = re.compile(r"\d+(/\d+)?")  # libgphoto2: "60", "1/250", "32/10" (3.2 s), "10/13" (1/1.3 s)


def _shutter_names(choices):
    """Camera style: 1/250 s -> "250", 1/1.3 s -> "1.3", 3.2 s -> '3.2"', 60 s -> '60"'."""
    names = {}
    for c in choices:
        n, _, d = c.partition("/")
        n, d = int(n), int(d or 1)
        if n >= d:
            names[c] = "%g\"" % (n / d)
        else:
            names[c] = str(d) if n == 1 else "%g" % (d / n)
    return names


def _iso_names(choices):
    """By value, not by position: libgphoto2 names AUTO and LOW "Auto" / "Low"."""
    return {c: {"auto": "AUTO", "low": "LOW"}.get(c.lower(), c) for c in choices}


def _ev_names(choices):
    return {c: ("%+.1f" % float(c) if float(c) else "0.0") for c in choices}


def _drive_names(choices):
    return {c: DRIVE_STYLE.get(int(c) >> 4, "") + DRIVE_KIND.get(int(c) & 15, c) for c in choices}


# d010 values in the order of PICTURE_NAMES; 33537 = Vivid and 2 = Natural are confirmed
PICTURE_VALUES = [33281, 33537, 2, 1, 32771, 32769, 33025, 33793, 34561, 34049] + list(range(34305, 34319))


def _picture_names(choices):
    table = dict(zip(map(str, PICTURE_VALUES), PICTURE_NAMES))
    return {c: table.get(str(c), c) for c in choices}


# Super Control Panel settings over USB, values mapped on the camera 2026-11-13 and written from the app
# (out/research/usb_value_mapping.md, usb_control_matrix.md); "inferred" values follow the pattern but were not seen
USB_TABLES = {
    "d003": {"2": "S-AF", "32770": "C-AF", "1": "MF", "32769": "S-AF+MF"},
    "d004": {"32769": "Digital ESP", "2": "Center weighted", "4": "Spot", "32785": "Spot HI",
             "32786": "Spot SH"},  # 32786 inferred
    "d005": {"1": "Flash Auto", "3": "Fill-in", "2": "Flash Off", "32784": "Red-eye reduction",
             "40960": "Manual"},  # Slow and rear-curtain modes are not mapped yet
    "d01f": {"1": "On", "2": "Off"},  # Keep Warm Color of WB AUTO
    "d00d": {"257": "LF", "258": "LN", "259": "MN", "260": "SN", "32": "RAW", "289": "LF+RAW",
             "290": "LN+RAW", "291": "MN+RAW", "292": "SN+RAW"},  # SN and LF/MN/SN+RAW inferred
    "d01d": {"0": "S-IS Off", "1": "S-IS1", "2": "S-IS2", "3": "S-IS3", "4": "S-IS AUTO"},
    "d01a": {"0": "Face Priority Off", "32769": "Face Priority On", "32770": "Face & Eye Priority On",
             "32771": "Face & R. Eye Priority On", "32772": "Face & L. Eye Priority On"},  # 32771 inferred
    "d0cb": {"1": "On", "2": "Off"},  # Focus BKT (user's firmware: d0ce is Focus Stacking, mapped 2026-11-16)
    "d0ea": {"1": "Off", "2": "On1", "3": "On2"},  # Live View Boost, Others row (P/A/S; E-M1 manual p.176/179)
    # Movie settings over USB (REQ-F11; read-only camera-verified on E-M1 fw 4.6, 2026-12-08;
    # d08b "21" M-JPEG HD inferred/unverified, not offered by the camera in that read)
    "d08b": {"17": "FHD F", "18": "FHD N", "19": "HD F", "20": "HD N", "21": "M-JPEG HD"},
    "d08e": {"1": "M-IS Off", "3": "M-IS1", "4": "M-IS2"},
    "d0c5": {"2": "S-AF", "32770": "C-AF", "1": "MF", "32769": "S-AF+MF"},
}
# White balance and flash values that depend on another setting (seen in OM Capture 2026-12-14, body 2).
# d01e over USB counts the presets from 1 in the order of WB_NAMES (1 AUTO ... 13 CWB; Wi-Fi uses other numbers).
# A-B compensation per preset: d031 + 2 x (preset - 1), G-M is the next code. CWB has no compensation code.
WB_SHIFT_CODES = {str(n): "%04x" % (0xD031 + 2 * (n - 1)) for n in range(1, 13)}
# Only these presets were seen on the camera (AUTO, 5300K, 7500K, 5500K Flash, One-touch 4); the others follow the
# pattern and are shown read-only until a camera test
WB_SHIFT_CONFIRMED = ("1", "2", "3", "8", "12")
WB_SHIFT_CHOICES = tuple(str(n) for n in range(-7, 8))
WB_AUTO, WB_CWB = "1", "13"
FLASH_OFF, FLASH_MANUAL = "2", "40960"
DEPENDENT_PROPS = ("wbkelvin", "wbshiftab", "wbshiftgm", "wbkeepwarm", "flashcomp", "flashpower")


def _signed16(value):
    n = int(float(value))
    return n - 0x10000 if 0x8000 <= n <= 0xFFFF else n


def _kelvin_names(choices):
    return {c: "%dK" % int(float(c)) for c in choices}


def _shift_names(choices):
    return {c: "%+d" % _signed16(c) if _signed16(c) else "0" for c in choices}


def _flash_comp_names(choices):  # d00f: thousandths of an EV
    return {c: "%+.1f" % (_signed16(c) / 1000) if _signed16(c) else "0.0" for c in choices}


def _flash_power_names(choices):
    """d04c: 0xFFFFFFFF = Full, else high word x / low word y = power 1/(y/x), e.g. 0x10002 = 1/2."""
    names = {}
    for c in choices:
        n = int(float(c)) & 0xFFFFFFFF
        if n == 0xFFFFFFFF:
            names[c] = "Full"
        elif n >> 16 and n & 0xFFFF:
            names[c] = "1/%g" % round((n & 0xFFFF) / (n >> 16), 1)
    return names


# d08c P/A/S/M and d0bc..d0bf 24p/25p/30p read-only camera-verified on E-M1 fw 4.6 (2026-12-08)
MOVIE_EXPOSURE_FROM_USB = {"1": "P", "2": "A", "3": "S", "4": "M"}
MOVIE_EXPOSURE_TO_USB = {v: k for k, v in MOVIE_EXPOSURE_FROM_USB.items()}
MOVIE_EXPOSURE_NAMES = {
    "P": "P Program Auto", "A": "A Aperture priority",
    "S": "S Shutter priority", "M": "M Manual",
}
MOVIE_FRAMERATE_SLOT = {"17": "d0bc", "18": "d0bd", "19": "d0be", "20": "d0bf"}
MOVIE_FRAMERATE_NAMES = {"1": "24p", "2": "25p", "3": "30p"}
# Focus Stacking = Bracketing On + Focus BKT + stacking flag; the camera then switches by itself to Silent Sequential H,
# electronic shutter (1/16000 … 1/8 s) and flash off (E-M1 manual, p.174). d020 is not written: a
# value the camera sets itself (3 with Bracketing On, 2 with Off; OM Capture never writes it, trace round C 2026-11-22;
# named RC flash Group A there): never written by the app.
BKT_MAIN = "d0a6"  # Bracketing On (1) / Off (2), the main switch of Shooting Menu 2 (found 2026-11-22 by diff)
LV_BOOST = "d0ea"  # Live View Boost, Others row: 1 = Off, 2 = On1, 3 = On2 (M row d0e7: 1 Off, 2 On1 seen 2026-12-14; d0e8/d0e9 not watched; none in the app)
STACK_FRAMES_WAIT = 6.0  # the 8 frames are on the card ~3.5 s after the release; then decide whether to wait on
STACK_WAIT = 16.0  # 8 frames (16 files with JPG+ORF) in ~3.5 s, the merged JPG ~13.6 s after the release (2026-11-13)
FOCUS_BKT_QUIET = 2.5  # plain Focus BKT series: stop waiting once no new file arrives for this long (up to STACK_WAIT)

# Colour rings over USB on bodies that offer them (REQ-F74; a stock E-M1 4.6 uses d0b3..d0b5 for PixelSet2..4
# with enum [1]/[1,2]/[3], so the app checks the exact descriptor form and values before offering or writing them):
#   d0b4  Color Creator hue, Range 0..29 step 1 (no firmware clamp -> clamp in the app)
#   d0b5  Color Creator saturation, Enum 65532..65535, 0..3 (= -4..+3; write the enum value, not the index)
#   d0b3  Partial Color hue, Enum 0..17 (= Wi-Fi colorphase step0..step17)
PC_HUE_CODE, CC_HUE_CODE, CC_SAT_CODE = "d0b3", "d0b4", "d0b5"
CC_HUE_MIN, CC_HUE_MAX = 0, 29
CC_SAT_MIN, CC_SAT_MAX = -4, 3
PC_HUE_MIN, PC_HUE_MAX = 0, 17
CC_SAT_RAW = tuple(str(s & 0xFFFF) for s in range(CC_SAT_MIN, CC_SAT_MAX + 1))
RING_CHECK_TRIES = 3
PC_HUE_RAW = tuple(str(i) for i in range(PC_HUE_MIN, PC_HUE_MAX + 1))


def _is_cc_hue_widget(w, gp):
    if not hasattr(w, "get_type") or not hasattr(w, "get_readonly"):
        return False
    if w.get_readonly() or w.get_type() != getattr(gp, "GP_WIDGET_RANGE", None):
        return False
    try:
        lo, hi, step = w.get_range()
    except Exception:
        return False
    return (float(lo), float(hi), float(step)) == (float(CC_HUE_MIN), float(CC_HUE_MAX), 1.0)


def _is_enum_widget(w, gp, expected):
    if not hasattr(w, "get_type") or not hasattr(w, "get_readonly") or not hasattr(w, "get_choices"):
        return False
    if w.get_readonly() or w.get_type() not in (getattr(gp, "GP_WIDGET_MENU", None), getattr(gp, "GP_WIDGET_RADIO", None)):
        return False
    return tuple(w.get_choices()) == expected


def _is_cc_sat_widget(w, gp):
    return _is_enum_widget(w, gp, CC_SAT_RAW)


def _is_pc_hue_widget(w, gp):
    return _is_enum_widget(w, gp, PC_HUE_RAW)


def _parse_ring_int(value, prefix=""):
    if isinstance(value, bool):
        raise CameraError("Invalid value: %r" % (value,))
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if prefix and text.lower().startswith(prefix):
        text = text[len(prefix):]
    if text == "±0":
        return 0
    try:
        num = float(text)
    except ValueError:
        raise CameraError("Invalid value: %r" % (value,))
    if not num.is_integer():
        raise CameraError("Invalid value: %r" % (value,))
    return int(num)


def clamp_cc_hue(value):
    return min(max(_parse_ring_int(value), CC_HUE_MIN), CC_HUE_MAX)


def clamp_cc_sat(value):
    n = _parse_ring_int(value)
    if 0x8000 <= n <= 0xFFFF:  # unsigned 16-bit two's complement (65532..65535 = -4..-1)
        n -= 0x10000
    return min(max(n, CC_SAT_MIN), CC_SAT_MAX)


def cc_sat_raw(value):
    """Signed saturation (-4..+3) -> u16 enum value (65532..65535, 0..3), never the enum index."""
    return clamp_cc_sat(value) & 0xFFFF


def clamp_pc_hue(value):
    return min(max(_parse_ring_int(value, prefix="step"), PC_HUE_MIN), PC_HUE_MAX)


def _table_names(code):
    return lambda choices: {c: USB_TABLES[code][c] for c in choices if c in USB_TABLES[code]}


def _aspect_names(choices):
    """d01b: width << 16 | height, e.g. 262147 = 4:3."""
    return {c: "%d:%d" % (int(c) >> 16, int(c) & 0xFFFF) for c in choices if int(c) >> 16 and int(c) & 0xFFFF}


def parse_battery(value):
    """Battery level in percent from the gphoto2 value ('80%', '80', 80), else None."""
    m = re.fullmatch(r"\s*(\d{1,3})\s*%?\s*", str(value))
    return int(m.group(1)) if m and int(m.group(1)) <= 100 else None


def _no_card_error(e):
    """Without a card the camera still lists a slot but refuses it: 0x2008 InvalidStorageID or 0x2013
    StoreNotAvailable (no-card test 2026-11-21). A card just put in also answers 0x2013 for 1-2 s."""
    return any(c in str(e) for c in ("0x2008", "0x2013"))


def free_kbytes(infos):
    """Sum of the free space (KB) from get_storageinfo(), None if not given."""
    total = None
    for i in infos or []:
        free = getattr(i, "freekbytes", None)
        if isinstance(free, int) and free >= 0:
            total = (total or 0) + free
    return total


class UsbLive:
    """Same interface as liveview.LiveView, images arrive over USB."""

    rot = 0  # degrees the page turns the picture (class default: stand-ins built without __init__)

    def __init__(self, camera):
        self.camera = camera
        self.frame = None
        self.rot = 0         # degrees the page turns the picture for a portrait camera (REQ-F32)
        self.stamp = (0, 0)  # (zoom revision, zoom on) of the camera when `frame` was fetched (REQ-F54)
        self.seq = 0
        self.last_frame = None
        self.cond = threading.Condition()
        self._run = False
        self._thread = None
        self._backoff = 0.0      # seconds to wait after a failed rebuild (5, 10, ... 60)
        self._retry_at = 0.0     # monotonic time of the next rebuild attempt
        self._back_since = None  # when the missing camera showed up on USB again
        self._quick_tried = False  # quick recovery (Device Reset) tried in this run of failures

    @property
    def running(self):
        return self._run

    @property
    def age(self):
        return None if self.last_frame is None else time.monotonic() - self.last_frame

    def start(self):
        self.stop()
        self.rot = 0
        self.last_frame = time.monotonic()
        self.camera.last_press = time.monotonic()  # the camera also sends 0xC003/3 when live view starts
        self._run = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._run = False
        if self._thread:
            self._thread.join(3)
            self._thread = None

    def _loop(self):
        failures, next_dial, next_poll, next_light = 0, 0.0, 0.0, 0.0
        while self._run:
            if self.camera.hold:  # shooting or card list: do not disturb the connection
                failures = 0
                time.sleep(0.05)
                continue
            poll = getattr(self.camera, "can_poll", False)  # (camera stand-ins in tests may lack it)
            polled = None  # result of this pass's poll; "no" = no poll ran
            if poll and time.monotonic() >= next_poll:
                next_poll = time.monotonic() + POLL_EVERY
                polled = self.camera.poll_mode()
            else:
                polled = "no"
            if getattr(self.camera, "can_light_poll", False) and time.monotonic() >= next_light:
                next_light = time.monotonic() + LIGHT_EVERY
                self.camera.poll_light()
            if time.monotonic() >= next_dial:
                next_dial = time.monotonic() + DIAL_EVERY
                if poll and polled == "no":
                    polled = self.camera.poll_mode()
                if self.camera.dial_turned() and (not poll or polled is None) \
                        and self.camera.reopen_if_idle(
                        "mode dial turned, %s" % getattr(self.camera, "dial_reason", "?")):
                    self.camera.mode_changed_at = time.time()
                    continue
            # read before the fetch: a write in between only makes the stamp older, never newer than the frame
            stamp = (getattr(self.camera, "loupe_rev", 0), int(getattr(self.camera, "loupe_on", False)))
            data = self.camera.preview_frame()
            if data is None:
                failures += 1
                # not during an exposure or its noise reduction (last_press lies in the future then)
                if failures >= 10 and not self.camera.shooting and not self.camera.stage \
                        and time.monotonic() >= self.camera.last_press:
                    if self._rebuild():
                        failures = 0
                time.sleep(0.3)
                continue
            failures, self._backoff, self.camera.gone, self._quick_tried = 0, 0.0, False, False
            self.rot = getattr(self.camera, "live_rotation", lambda: 0)()
            with self.cond:
                self.frame, self.stamp = data, stamp
                self.seq += 1
                self.last_frame = time.monotonic()
                self.cond.notify_all()
            time.sleep(0.005)  # leave other commands to the camera

    def _rebuild(self):
        """Live view keeps failing: rebuild the session, but not in a loop (seen 2026-11-15).

        Camera gone from USB (cable pulled, switched off): no rebuild - each one stops the macOS camera service and
        claims the bus, which blocked other apps - but a quiet check every 2 s without claiming the camera, and a
        rebuild once it is back. Camera there but the rebuild fails: wait 5, 10, 20 ... 60 s before the next try.
        Returns True when a rebuild was tried (the failure count starts again)."""
        # Windows: the probe opens a session and cannot claim a camera our own session still holds, so it would
        # call a live camera "gone". Only probe once the session is given up.
        held = os.name == "nt" and not self.camera.gone
        if not held and detect_name() is None:
            if not self.camera.gone:
                print("USB: camera gone, waiting for it (cable, power, USB menu)", flush=True)
                # give up the dead session now, while the camera is away: a handle still open on the vanished
                # device made libusb crash when the camera came back (segmentation fault, camera test 2026-11-15)
                self.camera.release()
            self.camera.gone, self._back_since = True, None
            time.sleep(1.7)  # with the 0.3 s of the loop: one check every 2 s
            return False
        if self.camera.gone:
            # back on USB: the camera shows its USB menu first and appears and vanishes while the entry is chosen
            # (camera test 2026-11-15), so it has to stay for 3 s before the rebuild
            if self._back_since is None:
                self._back_since = time.monotonic()
            if time.monotonic() - self._back_since < 3.0:
                time.sleep(0.7)
                return False
        if time.monotonic() < self._retry_at:
            return False
        # first once per run of failures: USB Device Reset keeps the session's state (card list, zoom, size)
        if not self._quick_tried and getattr(self.camera, "quick_recover", None):
            self._quick_tried = True
            if self.camera.quick_recover():
                return True
        # session broken: rebuild; name the camera's last answer for the diagnosis
        ok = self.camera.reopen("live view failed 10x: %s" % getattr(self.camera, "lv_reason", None))
        self._back_since = None  # reopen() clears camera.gone when the camera answers
        self._backoff = 0.0 if ok else min(60.0, max(5.0, self._backoff * 2))
        self._retry_at = time.monotonic() + self._backoff
        return True

    def rotation(self):
        return self.rot

    def wait_frame(self, last_seq, timeout=3.0):
        """(seq, frame, stamp): stamp = (zoom revision, zoom on) of the camera when that frame was fetched."""
        with self.cond:
            self.cond.wait_for(lambda: self.seq != last_seq, timeout)
            return self.seq, self.frame, self.stamp


class UsbCamera:
    usb = True
    host = "USB"
    stage = 0
    card = None  # cached card flag for the page (True / False / None unknown), see refresh_card
    _card_read = False  # _pre_release just read the card: the next refresh_card reuses it
    _card_due = False  # a rebuilt session must read the card again (_settle_card, outside the lock)
    gone = False  # set by the live view loop while the camera is missing from USB
    lvqty = None
    features = FEATURES
    shooting = False
    _take_t0 = None  # start of a running long exposure (BULB, LIVE TIME, LIVECOMP)
    _take_bulb = False  # the exposure started here is BULB
    _stop_lock = threading.Lock()
    _last_level = None  # last level gauge reading, returned while a shot, movie or card read holds the camera
    _focal_range = None  # (min_mm, max_mm) from d04a descriptor, read once per session
    _last_focal = None   # last [min_mm, max_mm, now_mm] from d04a (PTP 0x1015), returned when throttled or busy
    _focal_at = -1e9     # monotonic time of the last d04a 0x1015 read (-1e9 so the first call never skips)
    _focal_fails = 0
    _focal_unsupported = False
    FOCAL_POLL_S = 1.5   # minimum interval between d04a 0x1015 reads (never slow the live view loop)
    last_press = 0.0  # time of the last shutter command or written setting (see __init__)
    _rot, _rot_at, _rot_fails = 0, -1e9, 0
    ROT_POLL_S = 0.5
    # d057 in live view (read on the E-M1 2026-12-14): 1 landscape, 4 shutter button up, 2 shutter button down.
    # The frames stay unrotated, so the page has to turn them by these degrees (clockwise).
    ROTATIONS = {4: -90, 2: 90}
    saf_shot = False  # S-AF during the running shot: no focus means no release
    _fast_note = ""  # what the last fast picture attempt did (shown in the shot log line)
    on_direct_file = None  # (class default: objects built without __init__)
    _direct_hit = _direct_wait = False  # 0xC004 seen / waiting for it (direct store, REQ-F61)
    _vbat_d0de_active = False  # True once d0de is confirmed to report battery voltage (REQ-F19)
    _fast_empty = 0  # empty 0x9485 answers in a row (RAW only, no card): then only a short probe
    loupe_on = False  # Zoom AF (camera magnification) switched on by the app
    loupe_ratio = 5  # magnification last sent (x)
    loupe_x = loupe_y = None  # wanted zoom centre as last requested (picture fractions, before the x gain)
    loupe_owner = None  # client id of the page that sent the last zoom request; None when the server ended the zoom
    loupe_rev = 0  # counts every change of the camera's zoom state; live frames carry it (REQ-F54)
    mode_changed_at = None  # time.time() of the last mode dial turn (the page reloads the values)
    body_rev = 0  # counts record mode changes seen by the change poll; part of props_rev, so the page reloads the values
    _record = None  # record mode (d00d) at the last change poll
    _mode = None  # (d006, writable flags) seen by the last change poll
    live = None  # UsbLive (class default: objects built without __init__)
    _poll_failed = 0  # change polls failed in a row (3: back to the event check and session rebuild)
    _light_failed = 0  # light polls failed in a row (3: light poll off, the heavy poll stays)
    light_values = None  # {code: value} from the last light poll 0x948A, None before the first
    af_light = None  # AF frame/state from the light poll (meaning likely, see AF_LIGHT_CODES), None before the first
    _cc_ok = None  # per-session cache for the Color Creator descriptors (d0b4/d0b5); None = unchecked
    _cc_fails = _pc_fails = 0  # failed descriptor checks in this session
    _pc_ok = None  # per-session cache for the Partial Color descriptor (d0b3); None = unchecked

    # setting named as over Wi-Fi -> gphoto name, display names from the choice values
    PROPS = {
        "shutspeedvalue": ("shutterspeed", _shutter_names),
        "focalvalue": ("aperture", None),
        "expcomp": ("exposurecompensation", _ev_names),
        "isospeedvalue": ("iso", _iso_names),
        "wbvalue": ("whitebalance", _wb_names),
        "drivemode": ("d009", _drive_names),
        "colortone": ("d010", _picture_names),
        "artfilter": ("d010", _picture_names),
        "focusmode": ("d003", _table_names("d003")),
        "metering": ("d004", _table_names("d004")),
        "flashmode": ("d005", _table_names("d005")),
        "recordmode": ("d00d", _table_names("d00d")),
        "aspect": ("d01b", _aspect_names),
        "stabilizer": ("d01d", _table_names("d01d")),
        "facepriority": ("d01a", _table_names("d01a")),
        "focusstacking": ("d0cb", _table_names("d0cb")),
        "focusbkt": ("d0cb", _table_names("d0cb")),
        "lvboost": ("d0ea", _table_names("d0ea")),
        "exposemovie": ("d08c", lambda cs: {c: MOVIE_EXPOSURE_NAMES[c] for c in cs if c in MOVIE_EXPOSURE_NAMES}),
        "moviequality": ("d08b", _table_names("d08b")),
        "moviestabilizer": ("d08e", _table_names("d08e")),
        "moviefocusmode": ("d0c5", _table_names("d0c5")),
    }
    OPTIONAL = {"focusstacking", "focusbkt", "lvboost", "exposemovie", "moviequality",
                "moviestabilizer", "moviefocusmode"}  # not on every body / firmware

    def __init__(self, allow_write=False, backend="gphoto2"):
        """backend: "ptp" (own PTP layer, omcap/ptp_gphoto.py), "gphoto2" (libgphoto2) or "auto"
        (own PTP layer, libgphoto2 if it cannot connect, e.g. on Linux)."""
        self.allow_write = allow_write
        self.stage = 0
        self._new_files = []
        self.on_direct_file = None  # server callback(ext, size, pieces, late=False) -> saved path (REQ-F61)
        self.direct_paths = []  # paths saved for the shot just taken
        self.on_fast_jpeg = None  # server callback(bytes): JPEG of a shot before the card lists it (REQ-F60)
        self.last_jpg = None  # JPG last reported by the camera
        self.last_press = 0.0  # time of the last shutter command (AF also sends 0xC003)
        self.mode_changed_at = None  # set when the mode dial was turned (page reloads values)
        self._model = None    # model name, read once
        self._pending = []
        self._files = None
        self._event_log = []
        self.last_af = None
        self._lock = threading.Lock()
        self._hold, self._hold_lock = 0, threading.Lock()
        self.shooting = False  # short image dropouts are normal while shooting
        self._stop_lock = threading.Lock()
        self._reset_ring_cache()
        self._reset_focal_cache()
        self._connect(backend)
        # libgphoto2 2.5.34 forces 1024x768 on every live image; newer versions (master 2.5.34.1,
        # 2026-11-12) keep a chosen size and offer the widget "liveviewsize" (REQ-F36)
        self.features = FEATURES + (["lvsize"] if self._has_widget("liveviewsize") else [])
        if hasattr(self._c, "get_prop_value"):  # PTP backend: live tilt (REQ-F23)
            self.features = self.features + ["level", "rotate"]  # rotate: REQ-F32
        self.live = UsbLive(self)
        self.card = self._card_state_settled()

    def _connect(self, backend):
        if backend not in ("ptp", "gphoto2", "auto"):
            raise CameraError("Unknown USB backend: %s" % backend)
        if backend in ("ptp", "auto"):
            from . import ptp_gphoto
            self.gp, self.backend = ptp_gphoto, "ptp"
            self._c = self.gp.Camera()
            try:
                # auto: three tries before libgphoto2, which reads the whole card at every connect (51-72 s);
                # a single failed try (macOS still holding the camera) used to switch for the whole session
                self._open(tries=4 if backend == "ptp" else 3)
                return
            except CameraError as e:
                if backend == "ptp":
                    raise
                print("USB: own PTP layer could not connect (%s), using libgphoto2 (slower: it reads the whole "
                      "card at every connect)" % e, flush=True)
        self.gp, self.backend = _gp(), "gphoto2"
        self._c = self.gp.Camera()
        self._open()

    def _reset_ring_cache(self):
        self._cc_ok = None
        self._pc_ok = None
        self._cc_fails = self._pc_fails = 0

    def _reset_focal_cache(self):
        self._focal_range = None
        self._last_focal = None
        self._focal_at = -1e9
        self._focal_fails = 0
        self._focal_unsupported = False
        self._rot, self._rot_at, self._rot_fails = 0, -1e9, 0

    def _open(self, tries=4):
        self._reset_ring_cache()
        self._reset_focal_cache()
        error = None
        for _ in range(tries):
            # The macOS service ptpcamerad claims the camera as soon as it is plugged in. Windows has no
            # killall, and calling it aborted every USB connect there (E-M1 Mark II, 2026-11-24).
            if sys.platform == "darwin":
                subprocess.run(["killall", "-9", "ptpcamerad"], capture_output=True)
            try:
                self._c.init()
                self._c.get_single_config("d00c")  # session fully established?
                self._probe_vbat_d0de()
                return
            except self.gp.GPhoto2Error as e:
                error = e
                try:
                    self._c.exit()
                except self.gp.GPhoto2Error:
                    pass
                self._c = self.gp.Camera()
        raise CameraError("USB camera not reachable (%s). Quit the Photos app and choose the computer + camera entry "
                          "in the camera's USB menu; after plugging the cable in again, wait a few seconds or restart E-M1 Capture." % error)

    def release(self):
        """Close the session of a camera that is gone from USB; reopen() starts a fresh one later."""
        with self._lock:
            self._reset_ring_cache()
            self.af_light = self.light_values = None
            try:
                self._c.exit()
            except Exception:  # noqa: BLE001 - the device is gone, every call may fail
                pass
            self._c = self.gp.Camera()
            if not self.shooting:
                self._take_t0 = None  # after a lost camera nobody knows whether the exposure still runs

    def reopen(self, reason="?"):
        """Rebuild the session; True if the camera answered again."""
        with self._lock:
            ok = self._reopen_locked(reason)
        self._settle_card()
        return ok

    def reopen_if_idle(self, reason):
        """Rebuild the session unless a shot or card read started meanwhile (checked under the lock)."""
        with self._lock:
            if self.hold or self.stage:
                return False
            self._reopen_locked(reason)
        self._settle_card()
        return True

    def _reopen_locked(self, reason):
        # logged: a rebuilt session drops live view for ~9 s and loses libgphoto2's file index
        print("USB session reopened (%s)" % reason, flush=True)
        self._reset_ring_cache()
        if not self.shooting:
            self._take_t0 = None  # as in release()
        self._reset_focal_cache()
        try:
            self._c.exit()
        except self.gp.GPhoto2Error:
            pass
        self._c = self.gp.Camera()
        try:
            self._open()
            self._loupe_off_locked()  # a magnified view outlives the session; the page shows it off
            self._apply_lv_size_locked()  # keep the chosen size after a rebuilt session
            self._resync_files_locked()
            self._card_due = True  # a card may have been put in or taken out: read after the lock (_settle_card)
            self.gone = False  # also after reload (refresh) or a rebuild without live view
            self._poll_failed = 0  # the new session sets its own poll list
            self._light_failed = 0
            self.af_light = self.light_values = None  # a new session starts without an old AF frame
            return True
        except (CameraError, self.gp.GPhoto2Error):
            return False

    def _resync_files_locked(self):
        """After a rebuilt session: files whose "added" event was lost go to the card list (PTP backend)."""
        if getattr(self, "_files", None) is None or not hasattr(self._c, "file_paths"):
            return
        for path in self._c.file_paths():
            if path not in self._files and path not in self._pending:
                self._pending.append(path)
                if path.lower().endswith((".jpg", ".jpeg")):
                    self.last_jpg = path

    @property
    def hold(self):
        """> 0 while a shot, card list or file read pauses the live view."""
        return self._hold

    def _hold_add(self, n):
        # several request threads pause the live view at once; a lost update would pause it for good
        with self._hold_lock:
            self._hold += n

    def dial_turned(self):
        """Read pending events without waiting; True if the mode dial was turned.

        Files shot on the camera body go to the card list only, not to the app's next shot."""
        if self.hold or self.stage or self.shooting or self.gone:  # a long exposure also sends 0xC003
            return False
        turned = False
        with self._lock:
            for _ in range(8):
                try:
                    kind, data = self._c.wait_for_event(1)
                except self.gp.GPhoto2Error:
                    return False
                if kind == self.gp.GP_EVENT_TIMEOUT:
                    break
                self._on_event(kind, data, shot=False)
                if kind == self.gp.GP_EVENT_UNKNOWN and DIAL_EVENT.search(str(data)):
                    turned = True
        since = time.monotonic() - self.last_press
        # named in the rebuild message: tells a real dial turn from an event after AF or a setting
        self.dial_reason = "%.1f s after the last command" % since
        return turned and since > DIAL_QUIET

    @property
    def can_poll(self):
        """Own PTP layer and the camera took the poll list: camera-side changes arrive without a new session."""
        return bool(getattr(self._c, "polling", False))

    def poll_mode(self):
        """Change poll (0x9486): the settings the page shows are current afterwards (get_single_config uses them).
        True when the mode dial was turned (mode_changed_at is set, the page reloads), False when not,
        None when there is no poll or it failed (the caller may rebuild the session instead).
        A turn is d006 or a writable flag changing: iAUTO, ART, SCN and PHOTO STORY all read d006 = P but may lock
        other settings. Choices are not compared: the aperture list also changes when zooming."""
        if not self.can_poll:
            return None
        if self.hold or self.stage or self.shooting or self.gone:
            return False
        try:
            descs = self._call(self._c.poll_props)
        except CameraError as e:
            self._poll_failed += 1
            if self._poll_failed == 1:  # logged once per run of failures
                print("USB: change poll failed (%s)" % e, flush=True)
            if self._poll_failed >= 3:  # each failure can hold the lock for seconds: stop polling this session
                print("USB: change poll off for this session, a mode dial turn rebuilds it", flush=True)
                self._c.polling = False
            return None
        self._poll_failed = 0
        record = descs.get(0xD00D, {}).get("value")
        if record is not None:  # RAW only stops the panorama guide, so the page must know (REQ-F78)
            if self._record not in (None, record):
                self.body_rev += 1
            self._record = record
        mode = descs.get(0xD006, {}).get("value")
        sig = (mode, tuple(sorted((c, d.get("writable")) for c, d in descs.items())))
        old, self._mode = self._mode, sig
        if old is None or mode is None or sig == old:
            return False
        old = old[0]
        self.mode_changed_at = time.time()
        print("USB: mode dial turned (%s -> %s), values from the change poll"
              % (EXPOSURE_PROGRAM.get(str(old), old), EXPOSURE_PROGRAM.get(str(mode), mode)), flush=True)
        return True

    def quick_recover(self):
        """USB Device Reset instead of a rebuilt session (own PTP layer only). True when the camera answers again."""
        if not hasattr(self._c, "recover") or self.gone or self.hold or self.stage or self.shooting:
            return False
        t0 = time.monotonic()
        try:
            self._call(self._c.recover)
        except CameraError as e:
            print("USB: quick recovery failed (%s), rebuilding the session" % e, flush=True)
            return False
        self._poll_failed = self._light_failed = 0
        self.af_light = self.light_values = None
        print("USB: quick recovery (device reset) %.1f s" % (time.monotonic() - t0), flush=True)
        return True

    @property
    def can_light_poll(self):
        """Own PTP layer and the camera took the light list (0x948B/0x948A); stops with the change poll."""
        return self.can_poll and bool(getattr(self._c, "light_polling", False))

    def poll_light(self):
        """Light poll (0x948A): updates light_values and af_light. True when the AF state changed, False when not,
        None when there is no light poll or it failed (the heavy poll goes on either way)."""
        if not self.can_light_poll:
            return None
        if self.hold or self.stage or self.shooting or self.gone:
            return False
        try:
            descs = self._call(self._c.light_props)
        except CameraError as e:
            self._light_failed += 1
            if self._light_failed == 1:
                print("USB: light poll failed (%s)" % e, flush=True)
            if self._light_failed >= 3:
                print("USB: light poll off for this session, the change poll stays", flush=True)
                self._c.light_polling = False
            return None
        self._light_failed = 0
        self.light_values = {c: d.get("value") for c, d in descs.items()}
        af = {k: self.light_values.get(c) for k, c in AF_LIGHT_CODES.items()}
        old = self.af_light
        if old is not None and all(old.get(k) == v for k, v in af.items()):
            return False
        af["at"] = time.time()
        self.af_light = af
        return old is not None

    def refresh(self):
        """Mode dial and other camera changes only arrive with a new session."""
        self._hold_add(1)
        try:
            self.reopen()
        finally:
            self._hold_add(-1)

    def close(self):
        self.live.stop()
        self._loupe_off()
        with self._lock:
            try:
                self._c.exit()
            except self.gp.GPhoto2Error:
                pass

    def _call(self, fn, *args):
        # while the camera is gone from USB, libgphoto2 would open the fresh camera object by itself on any call
        # (without the 3 s wait or stopping ptpcamerad), so nothing touches it until the live view loop reopens it
        if self.gone:
            raise CameraError("USB: camera not found")
        with self._lock:
            try:
                return fn(*args)
            except self.gp.GPhoto2Error as e:
                raise CameraError("USB: %s" % e)

    def _need_write(self):
        if not self.allow_write:
            raise WriteBlocked("Writing not enabled (--allow-write)")

    def _value(self, name):
        return self._call(lambda: self._c.get_single_config(name).get_value())

    def read_props(self, codes):
        """Research: value and choices of single properties ("d003"), one by one.

        Never reads the whole group "other" (empty values crash libgphoto2)."""
        out = {}
        for code in codes:
            if not re.fullmatch(r"d[0-9a-f]{3}", code):
                continue
            def read(c=code):
                w = self._c.get_single_config(c)
                choices = [w.get_choice(i) for i in range(w.count_choices())] \
                    if w.get_type() in (self.gp.GP_WIDGET_MENU, self.gp.GP_WIDGET_RADIO) else None
                return {"value": w.get_value(), "choices": choices}
            try:
                out[code] = self._call(read)
            except CameraError as e:
                out[code] = {"error": str(e)}
        return out

    def _within_lens_limits(self, choices):
        """d07f / d080: smallest and largest f-number x10 of the lens (E-M1: 35 / 220 with a 14-140)."""
        try:
            lo, hi = (int(float(self._value(c))) / 10 for c in ("d07f", "d080"))
        except (CameraError, ValueError):
            return choices
        if not (lo and hi):
            return choices
        return [c for c in choices if not re.fullmatch(r"[\d.]+", c) or lo - 0.05 <= float(c) <= hi + 0.05]

    def _has_widget(self, name):
        try:
            self._call(lambda: self._c.get_single_config(name))
            return True
        except CameraError:
            return False

    def _apply_lv_size_locked(self, lvqty=None):
        """Set a live view size ("1280x0960"; default: the chosen one); caller holds the lock.

        A new session starts at 0, which libgphoto2 turns into 1024x768."""
        lvqty = lvqty or self.lvqty
        if not lvqty or "lvsize" not in self.features:
            return
        w, h = (int(v) for v in lvqty.split("x"))
        widget = self._c.get_single_config("liveviewsize")
        label = "%dx%d" % (w, h)
        if label not in [widget.get_choice(i) for i in range(widget.count_choices())]:
            raise CameraError("Live view size not offered by the camera: %s" % label)
        widget.set_value(label)
        self._c.set_single_config("liveviewsize", widget)

    def _set(self, name, value):
        self._need_write()

        def apply():
            w = self._c.get_single_config(name)
            is_range = hasattr(w, "get_type") and w.get_type() == getattr(self.gp, "GP_WIDGET_RANGE", object())
            w.set_value(float(value) if is_range else str(value))
            self._c.set_single_config(name, w)
        self._call(apply)
        # a written setting (e.g. the tapped AF field) may also send 0xC003/3; keep a later end (exposure)
        self.last_press = max(self.last_press, time.monotonic())

    def set_clock(self, now=None):
        """Set the camera clock to this computer's local time (REQ-F33): PTP DateTime 0x5011."""
        self._need_write()
        now = now if now is not None else time.time()
        text = time.strftime("%Y%m%dT%H%M%S", time.localtime(now))
        if hasattr(self._c, "omd_set_datetime"):
            self._call(lambda: self._c.omd_set_datetime(text))
        else:  # libgphoto2: widget "datetime" (date widget, Unix time)
            def apply():
                w = self._c.get_single_config("datetime")
                w.set_value(int(now))
                self._c.set_single_config("datetime", w)
            self._call(apply)
        return {"localtime": text}

    def get_clock(self):
        """The camera clock (local time) as Unix seconds (REQ-F33): PTP DateTime 0x5011, a read."""
        if hasattr(self._c, "get_prop_value"):
            text = str(self._call(lambda: self._c.get_prop_value(0x5011)))
            try:
                return time.mktime(time.strptime(text[:15], "%Y%m%dT%H%M%S"))
            except ValueError:
                raise CameraError("USB: unreadable camera clock %r" % text)
        return float(self._call(lambda: self._c.get_single_config("datetime").get_value()))  # libgphoto2

    def _has_color_creator(self):
        if self.gone:
            raise CameraError("USB: camera not found")
        if self._cc_ok is not None:
            return self._cc_ok
        try:
            ok = self._call(lambda: (
                _is_cc_hue_widget(self._c.get_single_config(CC_HUE_CODE), self.gp)
                and _is_cc_sat_widget(self._c.get_single_config(CC_SAT_CODE), self.gp)
            ))
        except CameraError:
            if self.gone:
                raise
            self._cc_fails += 1  # a passing USB error must not hide the rings for the whole session,
            if self._cc_fails >= RING_CHECK_TRIES:  # a property that is really missing must not be asked on every poll
                self._cc_ok = False
            return False
        self._cc_ok = bool(ok)
        return self._cc_ok

    def _has_partial_color_hue(self):
        if self.gone:
            raise CameraError("USB: camera not found")
        if self._pc_ok is not None:
            return self._pc_ok
        try:
            ok = self._call(lambda: _is_pc_hue_widget(self._c.get_single_config(PC_HUE_CODE), self.gp))
        except CameraError:
            if self.gone:
                raise
            self._pc_fails += 1
            if self._pc_fails >= RING_CHECK_TRIES:
                self._pc_ok = False
            return False
        self._pc_ok = bool(ok)
        return self._pc_ok

    # --- Read ---------------------------------------------------------------
    def caminfo(self):
        # kept: the page asks on every load, and the camera is busy while the card index is read
        if not self._model:
            self._model = self._value("cameramodel")
        return self._model

    def commandlist(self):
        return []

    def props(self):
        if self.can_poll and not (self.live and self.live.running):  # nothing polls without live view: read the poll list now
            try:
                self._call(self._c.poll_props)
            except CameraError:
                pass  # descriptors as last polled or 0x1014
        out = {"takemode": {"value": EXPOSURE_PROGRAM.get(str(self._value("d006")), "?"),
                            "writable": False, "enum": []}}
        bkt_cache = None  # read d0a6/d0cb/d0ce once per props() for focusstacking + focusbkt
        for key, (name, namer) in self.PROPS.items():
            try:
                value, choices, writable = self._call(self._read_slot, name)
            except CameraError:
                if key in self.OPTIONAL:
                    continue  # e.g. firmware without Focus Stacking: hide the setting, keep the panel
                raise
            if key in ("focusstacking", "focusbkt"):
                if bkt_cache is None:
                    series_on = self._bkt_series_on()
                    has_flag = self._has_stack_flag()
                    flag_on = self._stack_flag_on() if has_flag else True
                    bkt_cache = (series_on, has_flag, flag_on)
                series_on, has_flag, flag_on = bkt_cache
                if key == "focusstacking":  # On only when the camera really stacks: Bracketing, Focus BKT and d0ce (live)
                    value = "1" if (series_on and flag_on) else "2"
                else:  # Plain Focus BKT series (d0a6 On, d0cb On, d0ce Off); only on bodies with d0ce
                    if not has_flag:
                        continue
                    value = "1" if (series_on and not flag_on) else "2"
            if key in ("lvboost", "exposemovie", "moviequality", "moviestabilizer", "moviefocusmode"):
                # live 0x1015 value so menu/dial/app changes reflect immediately even if 0x1014 stays cached
                try:
                    value = self._prop_now(name)
                except (CameraError, AttributeError, TypeError, ValueError):
                    pass
            if key == "artfilter":  # d010 also holds the kind of filter (from 34305)
                choices = [c for c in choices if int(c) >= 34305]
            if key == "shutspeedvalue":  # M only: BULB, LIVE TIME, LIVECOMP are in d01c
                choices = [c for c in choices if SHUTTER_VALUE.fullmatch(c) and c not in LONG_LABELS]
                specials = list(LONG_EXPOSURE)
                value = LONG_LABELS.get(value, value)
                choices = specials + choices
            if key == "exposemovie":  # translate USB 1..4 to Wi-Fi P/A/S/M so UI & MCP mode gating match
                value = MOVIE_EXPOSURE_FROM_USB.get(str(value), str(value))
                choices = [MOVIE_EXPOSURE_FROM_USB[c] for c in choices if c in MOVIE_EXPOSURE_FROM_USB]
            if name in USB_TABLES:  # offer only mapped values
                choices = [c for c in choices if c in USB_TABLES[name]]
            if key == "moviequality":  # 21 (M-JPEG HD) is unverified and set_prop refuses it: do not offer it
                choices = [c for c in choices if c in MOVIE_FRAMERATE_SLOT]
            if key == "focalvalue":  # the lens limits (current at session setup, at the current focal length)
                choices = self._within_lens_limits(choices)
            out[key] = {"value": value, "writable": writable, "enum": choices,
                        "names": namer([c for c in choices if not c.startswith("live")]) if namer else {}}
        self._dependent_props(out)
        # Movie frame rate (REQ-F11): per-slot property d0bc..d0bf follows the active movie quality slot (d08b 17..20)
        slot_code = MOVIE_FRAMERATE_SLOT.get(str((out.get("moviequality") or {}).get("value", "")))
        if slot_code:
            try:
                fr_val, fr_choices, fr_writable = self._call(lambda: self._read_slot(slot_code))
                try:
                    fr_val = self._prop_now(slot_code)
                except (CameraError, AttributeError, TypeError, ValueError):
                    pass
                fr_choices = [c for c in fr_choices if c in MOVIE_FRAMERATE_NAMES]
                out["movieframerate"] = {
                    "value": str(fr_val),
                    "writable": fr_writable,
                    "enum": fr_choices,
                    "names": {c: MOVIE_FRAMERATE_NAMES[c] for c in fr_choices},
                }
            except CameraError as e:
                print("USB movie frame rate read failed (%s): %s" % (slot_code, e), flush=True)
        # USB colour rings (REQ-F74): dyn flag is 0, so re-read live via GetDevicePropValue (0x1015).
        if self._has_color_creator():
            out["colorcreatorhue"] = {
                "value": str(clamp_cc_hue(self._prop_now(CC_HUE_CODE))),
                "writable": True,
                "enum": [str(i) for i in range(CC_HUE_MIN, CC_HUE_MAX + 1)],
                "names": dict(CC_HUE_NAMES),
            }
            out["colorcreatorsat"] = {
                "value": str(clamp_cc_sat(self._prop_now(CC_SAT_CODE))),
                "writable": True,
                "enum": [str(s) for s in range(CC_SAT_MIN, CC_SAT_MAX + 1)],
                "names": dict(CC_SAT_NAMES),
            }
        if self._has_partial_color_hue():
            out["colorphase"] = {
                "value": "step%d" % clamp_pc_hue(self._prop_now(PC_HUE_CODE)),
                "writable": True,
                "enum": ["step%d" % i for i in range(PC_HUE_MIN, PC_HUE_MAX + 1)],
                "names": dict(COLORPHASE_NAMES),
            }
        return out

    def free_bytes(self):
        """Free card space; also keeps the card flag current: right after a connect the camera can answer
        0x2013 for a moment although a card is in (USB test 2026-11-22), and that must not stick."""
        try:
            kb = free_kbytes(self._call(self._c.get_storageinfo))
        except Exception as e:
            if _no_card_error(e):
                self.card = False
            raise
        self.card = kb is not None
        return kb * 1024 if kb is not None else None

    def battery(self):
        # read only this one value, get_value() on the whole "other" group crashes libgphoto2
        try:
            return parse_battery(self._value("batterylevel"))
        except CameraError:
            return None

    def _probe_vbat_d0de(self):
        """Arm the direct-store d0de guard at connect if d0de reports battery voltage (REQ-F19).

        Called from _open() (may run with self._lock already held): reads self._c directly.
        Two consecutive readings in 2400..3800 within MAX_STEP confirm the voltage patch;
        stock firmware (0 or out of range) returns after one read.
        """
        from .battery import MAX_STEP, counts_from_d0de
        self._vbat_d0de_active = False

        def read_once():
            if hasattr(self._c, "get_prop_value"):
                return int(self._c.get_prop_value(0xD0DE))
            return int(float(self._c.get_single_config("d0de").get_value()))

        try:
            v1 = counts_from_d0de(read_once())
            if v1 is None:
                return
            v2 = counts_from_d0de(read_once())
            if v2 is not None and abs(v2 - v1) <= MAX_STEP:
                self._vbat_d0de_active = True
        except Exception:  # noqa: BLE001 - optional probe must never block USB connect
            self._vbat_d0de_active = False

    def battery_raw(self):
        """Read raw u16 from PTP 0xd0de (battery voltage ADC sum on patched bodies, REQ-F19), else None."""
        from .battery import counts_from_d0de
        try:
            raw = self._live_int("d0de")
        except (CameraError, ValueError, TypeError):
            return None
        counts = counts_from_d0de(raw)
        if counts is None:
            self._vbat_d0de_active = False
        return counts

    def _direct_event_re(self):
        """Ignore d0de property-change events when d0de reports battery voltage."""
        return DIRECT_EVENT_C004 if self._vbat_d0de_active else DIRECT_EVENT

    def level(self):
        """Horizon (a, d053) and tilt (b, d055) in degrees, as the camera's Level gauge (manual p.37).

        The descriptor of d053/d055 keeps the session-start value; GetDevicePropValue follows the camera
        live under PC control (camera-tested 2026-11-14). Only the PTP backend can read it, so the
        Level Gauge is shown with that backend only (feature "level"). While a shot or card read holds
        the connection the last values (or None) are returned, so the gauge stands still meanwhile."""
        if not hasattr(self._c, "get_prop_value"):
            raise CameraError("Level gauge needs the own PTP backend (--usb-backend ptp or auto)")
        if self.hold or self.shooting:
            return self._last_level
        def tenths(v):  # the E-M1 reports d053/d055 as unsigned 16 bit: 65532 = -0.4 degrees
            return (v - 65536 if v > 32767 else v) / 10
        a, b = (tenths(self._call(self._c.get_prop_value, code)) for code in (0xD053, 0xD055))
        self._last_level = {"a": a, "b": b}  # no mode: d006 only changes with a new session (mode dial events)
        return self._last_level

    def _live_int(self, name):
        """Own PTP backend: GetDevicePropValue follows the camera live, the descriptor (_value) keeps a stale
        value inside a session (see level()). gphoto2 backend: the descriptor is all there is."""
        if hasattr(self._c, "get_prop_value"):
            return int(self._call(self._c.get_prop_value, int(name, 16)))
        return int(float(self._value(name)))

    # The AF area of the E-M1 is fixed: AF_GRID (read on the camera 2026-11-22), centred in 1280x960.
    # d05a/d05b/d071/d072 are NOT this area: they are the Zoom AF frame-centre limits for the current
    # zoom ratio d0cf, [0.1+0.5/r, 0.9-0.5/r] of the picture (measured 2026-11-18).
    AF_AREA = {"x0": 59, "x1": 1221, "y0": 103, "y1": 857, "w": 1280, "h": 960}

    def af_area(self):
        area = dict(self.AF_AREA)  # centred, so its grid is (x0+x1) x (y0+y1) as with Wi-Fi
        area["w"], area["h"] = af_raster(area)
        self.af_mode = self._live_int("d00c")
        return {"mode": self.af_mode, "field": self._live_int("d051"), "area": area,
                "last_af": focus_in_raster(self.last_af, area), "focus_ok": getattr(self, "focus_ok", None)}

    def preview_frame(self):
        if self.gone:  # camera gone from USB: only the live view loop may open it again (REQ-Q11)
            return None
        with self._lock:
            try:
                f = self._c.capture_preview()
                data = bytes(memoryview(f.get_data_and_size()))
                data = trim_jpeg(data) if data[:2] == b"\xff\xd8" else data
                # no valid images during and right after shooting
                ok = data[:2] == b"\xff\xd8" and b"\xff\xd9" in data[-64:]
                self.lv_reason = None if ok else "incomplete JPEG (%d bytes)" % len(data)
                return data if ok else None
            except self.gp.GPhoto2Error as e:
                self.lv_reason = str(e)  # shown when the session is rebuilt
                return None

    def fetch_file(self, path, dest):
        _check_usb_path(path)
        folder, name = path.rsplit("/", 1)

        def get():
            self._c.file_get(folder, name, self.gp.GP_FILE_TYPE_NORMAL).save(dest)
        self._call(get)

    def erase(self, paths):
        """Delete files from the card (PTP DeleteObject). One failing file (e.g. protected picture) does not stop
        the others. Returns {"erased": [...], "failed": [...]}."""
        self._need_write()
        paths = list(dict.fromkeys(paths))  # each file once
        for p in paths:
            _check_usb_path(p)
            if not re.search(r"/[^/]+\.[A-Za-z0-9]{3,4}$", p):  # a file, never a folder
                raise CameraError("Invalid path: %r" % p)
        erased, failed = [], []
        self._hold_add(1)  # live view paused, as for every card access
        try:
            for p in paths:
                folder, name = p.rsplit("/", 1)
                try:
                    self._call(self._c.file_delete, folder, name)
                except CameraError as e:
                    print("USB erase failed: %s (%s)" % (p, e), flush=True)
                    failed.append(p)
                    continue
                erased.append(p)
                print("USB erased: %s" % p, flush=True)  # every delete is in the log, so it can be traced later
                if getattr(self, "_files", None) is not None:
                    self._files.pop(p, None)
                if p in self._pending:
                    self._pending.remove(p)
                if self.last_jpg == p:
                    self.last_jpg = None
        finally:
            self._hold_add(-1)
        return {"erased": erased, "failed": failed}

    def _file_bytes(self, path, kind):
        _check_usb_path(path)
        folder, name = path.rsplit("/", 1)

        def get():
            f = self._c.file_get(folder, name, kind)
            return bytes(memoryview(f.get_data_and_size()))
        return self._call(get)

    def thumbnail(self, path):
        return self._file_bytes(path, self.gp.GP_FILE_TYPE_PREVIEW)

    def screennail(self, path):
        raise CameraError("No medium-size preview over USB")

    def resizeimg(self, path, size):
        raise CameraError("No medium-size preview over USB")

    def read_file(self, path):
        return self._file_bytes(path, self.gp.GP_FILE_TYPE_NORMAL)

    def read_head(self, path, size):
        """First `size` bytes of a file by a partial read (libgphoto2 2.5+).

        Falls back to reading the whole file when the binding or the camera cannot do it.
        """
        _check_usb_path(path)
        folder, name = path.rsplit("/", 1)
        if hasattr(self._c, "file_read") and not getattr(self, "_no_partial", False):
            def part():
                buf = bytearray(size)
                try:
                    got = self._c.file_read(folder, name, self.gp.GP_FILE_TYPE_NORMAL, 0, memoryview(buf))
                except self.gp.GPhoto2Error as e:
                    if getattr(e, "code", None) == self.gp.GP_ERROR_NOT_SUPPORTED:
                        raise NotImplementedError(str(e))  # the camera cannot read partially
                    raise CameraError("USB: %s" % e)  # passing error (busy, timeout)
                # the binding returns the count read; anything else (0, error code) means no data
                if not isinstance(got, int) or got <= 0:
                    raise CameraError("USB: partial read returned nothing")
                return bytes(buf[:min(got, size)])
            try:
                return self._call(part)
            except (TypeError, AttributeError, NotImplementedError):
                self._no_partial = True  # binding or camera cannot do it: stop trying this session
            except CameraError:
                pass  # passing problem: full read for this file only, try partial again next time
        return self.read_file(path)[:size]

    INDEX_STEP = 0.3  # s the card index may hold the camera at a time; live view and commands go in between

    def read_card_index(self, stop=None, progress=None):
        """Own PTP layer: read the card index in short steps, the camera stays usable meanwhile.
        True when complete (or no card), False when stopped or the camera is gone, None with libgphoto2
        (no stepwise read there: warm_index reads it in one go)."""
        if not hasattr(self._c, "index_step"):
            return None
        no_card = 0  # "no card" answers in a row: a card just woken up also answers so for 1-2 s
        while not (stop is not None and stop.is_set()):
            if self.gone:
                return False
            if self.card is False:
                return True  # no card: nothing to read
            if self.hold or self.stage or self.shooting:  # a shot or card read first
                time.sleep(0.2)
                continue
            try:
                done, read, total = self._call(self._c.index_step, self.INDEX_STEP)
            except CameraError as e:
                if not _no_card_error(e):
                    raise
                no_card += 1
                if no_card > len(self.CARD_SETTLE):
                    self.card = False  # really no card: nothing to read
                    return True
                time.sleep(self.CARD_SETTLE[no_card - 1])
                continue
            no_card = 0
            if progress is not None:
                progress(read, total)
            if done:
                return True
            time.sleep(0.05)
        return False

    def card_index_progress(self):
        """(entries read, files and folders on the card) of the own PTP layer's index, else (None, None)."""
        index = getattr(self._c, "_index", None)
        return index.progress() if index is not None and index.started else (None, None)

    def warm_index(self):
        """Read the card directory once so that the first photo of the session does not wait ~60 s.

        libgphoto2 reads the whole card on the first new image (measured: 1st photo 60 s,
        2nd photo 6 s). Listing the newest DCIM folder triggers the same read.
        Returns the newest JPG (for the lens data) or None.
        """
        self._hold_add(1)  # live view paused, otherwise the read aborts
        try:
            folders = []
            for store in self._list(self._c.folder_list_folders, "/"):
                base = "/" + store + "/DCIM"
                try:
                    folders += [base + "/" + f for f in self._list(self._c.folder_list_folders, base)]
                except CameraError:
                    continue
            newest = None
            # DCF folders start with the number (100…999): the highest is the current one
            for folder in sorted(folders, key=lambda f: f.rsplit("/", 1)[1][:3], reverse=True):
                jpgs = [n for n in self._list(self._c.folder_list_files, folder)
                        if n.lower().endswith((".jpg", ".jpeg"))]
                if jpgs:
                    # DCF file number is in characters 5–8 (PB082156, _B082156)
                    newest = folder + "/" + max(jpgs, key=lambda n: n[4:8])
                    break
            if newest and not self.last_jpg:
                self.last_jpg = newest
            return newest
        finally:
            self._hold_add(-1)

    def lens_focal(self):
        """Focal length range of the lens from d04a (range = shortest/longest, value = current).

        On the own PTP backend, GetDevicePropValue (0x1015) returns the current focal length
        while the descriptor (0x1014) can keep an older value (USB test 2026-11-28/29, REQ-F08).
        """
        def read():
            w = self._c.get_single_config("d04a")
            now = int(float(w.get_value()))
            if hasattr(self._c, "get_prop_value"):
                try:
                    live_val = int(self._c.get_prop_value(0xD04A))
                    if live_val > 0:
                        now = live_val
                except Exception:
                    pass
            lo = hi = None
            try:
                lo, hi, _ = w.get_range()  # range widgets
            except Exception:
                try:
                    vals = [int(float(c)) for c in w.get_choices() if float(c) > 0]
                    if vals:
                        lo, hi = min(vals), max(vals)
                except Exception:
                    lo = hi = None
            lo_i = int(lo) if lo else None
            hi_i = int(hi) if hi else None
            self._focal_range = (lo_i, hi_i)
            if now > 0:
                self._last_focal = [lo_i or now, hi_i or now, now]
            return lo_i, hi_i, now
        return self._call(read)

    def live_focal(self):
        """Current focal length [wide, tele, now] over USB via PTP 0x1015 on d04a (REQ-F08).

        Throttled (FOCAL_POLL_S) and skipped while the camera is held, shooting or gone so the
        live view loop is never slowed down. Returns None if unavailable or on gphoto2.
        """
        c = getattr(self, "_c", None)
        if c is None or not hasattr(c, "get_prop_value"):
            return None
        if self._focal_unsupported or self.hold or self.shooting or self.gone or self.stage:
            return self._last_focal
        now_t = time.monotonic()
        if now_t - self._focal_at < self.FOCAL_POLL_S:
            return self._last_focal
        self._focal_at = now_t
        try:
            if self._focal_range is None:
                lo, hi, val = self.lens_focal()
                self._focal_fails = 0
                return [lo or val, hi or val, val] if val > 0 else None
            val = int(self._call(self._c.get_prop_value, 0xD04A))
            self._focal_fails = 0
            if val <= 0:
                return None
            lo, hi = self._focal_range
            self._last_focal = [lo or val, hi or val, val]
            return self._last_focal
        except CameraError:
            self._focal_fails += 1
            if self._focal_fails >= 3:
                self._focal_unsupported = True
            return self._last_focal

    def live_rotation(self):
        """Degrees for a portrait camera (-90, 90, else 0); throttled like live_focal, own PTP backend only."""
        c = getattr(self, "_c", None)
        if (c is None or not hasattr(c, "get_prop_value") or self._rot_fails >= 3
                or self.hold or self.shooting or self.gone or self.stage):
            return self._rot
        now_t = time.monotonic()
        if now_t - self._rot_at >= self.ROT_POLL_S:
            self._rot_at = now_t
            try:
                self._rot = self.ROTATIONS.get(int(self._call(c.get_prop_value, 0xD057)), 0)
                self._rot_fails = 0
            except CameraError:
                self._rot_fails += 1  # keep the last one; give up after three in a row, like the focal length
        return self._rot

    def _list(self, fn, folder):
        names = self._call(fn, folder)
        return [names.get_name(i) for i in range(names.count())]

    def _entry(self, folder, name):
        full = self._call(self._c.file_get_info, folder, name)  # keeps the data of .file alive
        info = full.file
        t = time.localtime(info.mtime)
        if self.backend == "gphoto2":
            time.sleep(0.002)  # do not starve live view and commands (libgphoto2 reads each file here)
        return {
            "dir": folder, "name": name, "size": info.size, "isdir": False,
            "date": ((t.tm_year - 1980) << 9) | (t.tm_mon << 5) | t.tm_mday,
            "time": (t.tm_hour << 11) | (t.tm_min << 5) | (t.tm_sec // 2),
            "path": folder.rstrip("/") + "/" + name,
        }

    def refresh_images(self):
        """Reload the card file list from the camera so new or erased shots appear on refresh."""
        if not hasattr(self._c, "refresh_index"):
            return  # libgphoto2 has no fast index refresh (a full re-walk takes 30-70 s)
        self._hold_add(1)  # live view paused while reading handles
        try:
            self._call(self._c.refresh_index)
        finally:
            self._hold_add(-1)
        self._files = None
        self._pending = []

    def images(self, root="/"):
        """All files on the card, date and time in FAT format as over Wi-Fi.

        The list takes about 30 s over USB and is therefore fetched only once;
        new shots are added via the camera events.
        """
        if self._files is None:
            files = {}
            stack = ["/"]
            self._hold_add(1)  # live view paused, otherwise the list aborts
            try:
                while stack:
                    folder = stack.pop()
                    for sub in self._list(self._c.folder_list_folders, folder):
                        stack.append(folder.rstrip("/") + "/" + sub)
                    for name in self._list(self._c.folder_list_files, folder):
                        e = self._entry(folder, name)
                        files[e["path"]] = e
            finally:
                self._hold_add(-1)
            self._files = files
        pending, self._pending = self._pending, []
        for path in pending:
            folder, name = path.rsplit("/", 1)
            self._files[path] = self._entry(folder, name)
        return list(self._files.values())

    # --- Write -----------------------------------------------------------
    def set_mode(self, mode, lvqty=None):
        """There are no modes over USB as with Wi-Fi; only the live view size can be chosen,
        and only with a libgphoto2 that keeps it (feature "lvsize", otherwise fixed 1024x768)."""
        if lvqty and "lvsize" in self.features:
            self._need_write()
            if not re.fullmatch(r"\d{4}x\d{4}", lvqty):
                raise CameraError("Unknown live view size: %s" % lvqty)
            self._call(self._apply_lv_size_locked, lvqty)
            self.lvqty = lvqty  # only once the camera took it

    def start_liveview(self, port):
        self._need_write()
        self._loupe_off()  # a magnified view can be left over from an earlier session (OM Capture, crash)
        self.refresh_card()  # the card may have changed since the connect

    def stop_liveview(self):
        self._loupe_off()

    # --- Zoom AF (the camera's magnified live view, E-M1 manual p.56; protocol in omcap/ptp.py) ---
    def loupe(self, on, ratio=None, x=None, y=None):
        """Zoom AF on or off. ratio: 3, 5, 7, 10 or 14 (x); x, y: centre of the zoom frame as a fraction
        of the live picture (0-1), sent before switching on. Order as OM Capture: d0cf, 0x9483, d04b; with the zoom already
        on and a new centre or ratio: d04b=2 first, so the camera never re-scales the old crop to the new ratio (it did when d0cf
        came first: old crop, re-scaled old crop, normal frames, new crop; camera test 2026-11-18)."""
        self._need_write()
        value = None
        if ratio is not None:
            value = next((k for k, v in LOUPE_RATIOS.items() if v == int(ratio)), None)
            if value is None:
                raise CameraError("Zoom ratio: one of %s" % ", ".join("%dx" % v for v in LOUPE_RATIOS.values()))
        point = on and x is not None and y is not None
        if point:
            fx, fy = float(x), float(y)
            if not (0 <= fx <= 1 and 0 <= fy <= 1):
                raise CameraError("Zoom frame: x and y between 0 and 1")
        # a new centre (0x9483 only takes effect while d04b goes to 1, camera test 2026-11-16) or a new ratio while the zoom
        # is on: off first
        if self.loupe_on and on and (point or value is not None):
            self._set("d04b", LOUPE_OFF)
            self.loupe_on = False  # frames in between are normal, and a failing 0x9483 leaves a true state
            self.loupe_rev += 1
        if value is not None:
            self._set("d0cf", value)
            self.loupe_ratio = int(ratio)
        if point:
            self.loupe_x, self.loupe_y = fx, fy
            fx = 0.5 + (fx - 0.5) / LOUPE_X_GAIN  # the camera overshoots x: send less so the crop lands where asked
            gw, gh = loupe_grid(self.lvqty)  # the camera reads the point in the grid of the live view size
            self._opcode(OP_LOUPE_POINT, loupe_point(fx * gw, fy * gh, (gw, gh)))
        self._set("d04b", LOUPE_ON if on else LOUPE_OFF)
        self.loupe_on = bool(on)
        self.loupe_rev += 1

    def loupe_move(self, direction):
        """Move the zoom frame one step: up, down, left or right."""
        self._need_write()
        if direction not in LOUPE_MOVES:
            raise CameraError("Zoom frame: direction up, down, left or right")
        self._opcode(OP_LOUPE_MOVE, LOUPE_MOVES[direction])

    def _loupe_off_locked(self):
        """d04b = 2 without raising; caller holds the lock. Only with the write permission."""
        self.loupe_on = False
        self.loupe_x = self.loupe_y = self.loupe_owner = None  # ended by the server: nobody owns the zoom
        self.loupe_rev += 1
        if not self.allow_write:
            return
        try:
            w = self._c.get_single_config("d04b")
            w.set_value(str(LOUPE_OFF))
            self._c.set_single_config("d04b", w)
        except self.gp.GPhoto2Error:
            pass  # body without d04b, or the camera is gone: nothing left to end

    def _loupe_off(self):
        if self.gone:
            self.loupe_on = False
            self.loupe_x = self.loupe_y = self.loupe_owner = None
            self.loupe_rev += 1
            return
        with self._lock:
            self._loupe_off_locked()

    def _dependent_code(self, prop, wb, flash):
        """Property behind a setting that only exists with a certain WB or flash mode, else None (not offered now)."""
        if prop in ("flashcomp", "flashpower"):
            if prop == "flashpower":
                return "d04c" if flash == FLASH_MANUAL else None
            return "d00f" if flash not in (FLASH_OFF, FLASH_MANUAL) else None
        if prop == "wbkelvin":
            return "d00e" if wb == WB_CWB else None
        if prop == "wbkeepwarm":
            return "d01f" if wb == WB_AUTO else None
        code = WB_SHIFT_CODES.get(wb)
        if code and prop == "wbshiftgm":
            code = "d%03x" % (int(code[1:], 16) + 1)
        return code

    def _dependent_slot(self, prop, wb, flash):
        """(code, value, choices, names, writable) as the camera has it now, None when not offered."""
        code = self._dependent_code(prop, wb, flash)
        if not code:
            return None
        _, choices, writable = self._call(lambda: self._read_slot(code))
        choices = [str(c) for c in choices]
        # fixed lists where the camera narrows the descriptor for an inactive preset (a stale read would hide values)
        if prop in ("wbshiftab", "wbshiftgm"):
            choices = list(WB_SHIFT_CHOICES)
            writable = writable and wb in WB_SHIFT_CONFIRMED
        elif prop == "wbkeepwarm":
            choices = ["1", "2"]
        namer = {"wbkelvin": _kelvin_names, "wbshiftab": _shift_names, "wbshiftgm": _shift_names,
                 "wbkeepwarm": _table_names("d01f"), "flashcomp": _flash_comp_names,
                 "flashpower": _flash_power_names}[prop]
        names = namer(choices)
        choices = [c for c in choices if c in names]
        value = self._prop_now(code)
        # the live value is the raw number: give it the spelling of the choice list (signed or unsigned)
        mask = 0xFFFFFFFF if prop == "flashpower" else 0xFFFF
        value = next((c for c in choices if int(float(c)) & mask == int(float(value)) & mask), value)
        return code, value, choices, names, writable

    def _wb_and_flash(self):
        """WB preset and flash mode as they are now, each None on a body that does not tell."""
        state = []
        for code in ("d01e", "d005"):
            try:
                state.append(self._prop_now(code))
            except (CameraError, ValueError, TypeError, KeyError, AttributeError):
                state.append(None)
        return state

    def _dependent_props(self, out):
        wb, flash = self._wb_and_flash()
        for prop in DEPENDENT_PROPS:
            if (flash if prop.startswith("flash") else wb) is None:
                continue
            try:
                slot = self._dependent_slot(prop, wb, flash)
            except (CameraError, ValueError, TypeError, KeyError, AttributeError):
                continue  # body without the property: hide the setting, keep the panel
            if slot and slot[2]:
                _, value, choices, names, writable = slot
                out[prop] = {"value": value, "writable": writable, "enum": choices, "names": names}

    def set_prop(self, prop, value):
        if prop in DEPENDENT_PROPS:
            self._need_write()
            wb, flash = self._wb_and_flash()
            known = (flash if prop.startswith("flash") else wb) is not None
            slot = self._dependent_slot(prop, wb, flash) if known else None
            if not slot:
                raise CameraError("Not available with the current white balance or flash mode: %s" % prop)
            if str(value) not in slot[2]:
                raise CameraError("Value not offered by the camera for %s: %s" % (prop, value))
            if prop in ("wbshiftab", "wbshiftgm") and wb not in WB_SHIFT_CONFIRMED:
                raise CameraError("WB compensation of this preset is not confirmed on the camera yet: read only")
            self._set(slot[0], value)
            return
        if prop == "colorcreatorhue":
            self._need_write()
            if not self._has_color_creator():
                raise CameraError("Not available on this camera: %s" % prop)
            self._set(CC_HUE_CODE, clamp_cc_hue(value))
            return str(clamp_cc_hue(self._prop_now(CC_HUE_CODE)))
        if prop == "colorcreatorsat":
            self._need_write()
            if not self._has_color_creator():
                raise CameraError("Not available on this camera: %s" % prop)
            self._set(CC_SAT_CODE, cc_sat_raw(value))
            return str(clamp_cc_sat(self._prop_now(CC_SAT_CODE)))
        if prop == "colorphase":
            self._need_write()
            if not self._has_partial_color_hue():
                raise CameraError("Not available on this camera: %s" % prop)
            self._set(PC_HUE_CODE, clamp_pc_hue(value))
            return "step%d" % clamp_pc_hue(self._prop_now(PC_HUE_CODE))
        if prop in ("exposemovie", "moviequality", "movieframerate", "moviestabilizer", "moviefocusmode"):
            self._need_write()
            if self.shooting:
                raise CameraError("Movie settings cannot be changed while recording")
            if self.take_mode() != "movie":
                raise CameraError("Movie settings are only available in Movie mode")
        if prop == "moviequality" and str(value) not in MOVIE_FRAMERATE_SLOT:  # 17..20; 21 (M-JPEG HD) is unverified
            raise CameraError("Unknown movie record mode: %s" % value)
        if prop == "movieframerate":
            if str(value) not in MOVIE_FRAMERATE_NAMES:
                raise CameraError("Unknown movie frame rate: %s" % value)
            # d08b is read live; on the libgphoto2 backend that is the cached value, so a record mode changed on the
            # body since the session start can still pick the old slot. A recording started with the body's REC
            # button is not seen either (`shooting` only covers the app's own recordings).
            slot_code = MOVIE_FRAMERATE_SLOT.get(str(self._prop_now("d08b")))
            if not slot_code:
                raise CameraError("Movie frame rate is not available for the current movie record mode")
            _, offered, _ = self._call(lambda: self._read_slot(slot_code))
            if str(value) not in offered:
                raise CameraError("Frame rate %s is not offered for the current record mode"
                                  % MOVIE_FRAMERATE_NAMES[str(value)])
            self._set(slot_code, value)
            return
        if prop not in self.PROPS:
            raise CameraError("Not available over USB: %s" % prop)
        if prop == "exposemovie":
            s = str(value).strip()
            raw = MOVIE_EXPOSURE_TO_USB.get(s.upper()) or (s if s in MOVIE_EXPOSURE_FROM_USB else None)
            if not raw:
                raise CameraError("Unknown movie exposure mode: %s" % value)
            self._set("d08c", raw)
        elif prop == "focusstacking":
            if str(value) == "1":
                self._set_focus_stacking(True)
            else:
                self._off_if_needed(stack=True)
        elif prop == "focusbkt":
            if str(value) == "1":
                self._set_focus_bkt(True)
            else:
                self._off_if_needed(stack=False)
        elif prop == "shutspeedvalue" and value in LONG_EXPOSURE:
            self._set("d01c", LONG_EXPOSURE[value])
        else:
            self._set(self.PROPS[prop][0], value)

    BUSY_RETRY = 8.0  # seconds: after a stacking shot the camera still writes and answers 0x2019 (2026-11-23)

    def _busy_retry(self, action):
        """Run `action`; while the camera answers busy (0x2019), try again for up to BUSY_RETRY seconds."""
        end = time.monotonic() + self.BUSY_RETRY
        while True:
            try:
                return action()
            except CameraError as e:
                if "0x2019" not in str(e) or time.monotonic() >= end:
                    raise
                time.sleep(0.5)

    def _set_focus_stacking(self, on):
        """Focus Stacking on or off: Bracketing d0a6 On, Focus BKT d0cb and the stacking flag d0ce;
        Bracketing comes back as it was on Off. d020 is left to the camera."""
        self._set_focus_bkt_mode(on, stack=True)

    def _set_focus_bkt(self, on):
        """Plain Focus BKT series on or off: Bracketing d0a6 On, Focus BKT d0cb On and stacking flag d0ce Off;
        Bracketing comes back as it was on Off."""
        self._set_focus_bkt_mode(on, stack=False)

    def _off_if_needed(self, stack):
        """Turn Focus Stacking or Focus BKT Off with busy-retry; skip only after a clean read confirms it is already Off."""
        started = [False]

        def step():
            if not started[0]:
                try:
                    if self._prop_now("d0cb") != "1":
                        return
                    try:
                        if self._prop_now(BKT_MAIN) == "2":
                            return
                    except CameraError as e:
                        if "0x2019" in str(e):
                            raise
                    if self._has_stack_flag():
                        flag_on = self._prop_now("d0ce") == "1"
                        if (stack and not flag_on) or (not stack and flag_on):
                            return
                    elif not stack:
                        return
                except CameraError as e:
                    if "0x2019" in str(e):
                        raise  # camera busy right after a series: let _busy_retry wait and re-read
                    # non-busy read error: unknown state, proceed to write Off rather than silently skipping
                started[0] = True
            self._set_focus_bkt_mode(False, stack=stack)

        self._busy_retry(step)

    def _set_focus_bkt_mode(self, on, stack):
        """Shared setter for Focus Stacking (stack=True, d0ce=1) and plain Focus BKT (stack=False, d0ce=2)."""
        self._need_write()
        label = "Focus Stacking" if stack else "Focus BKT"
        if not stack and not self._has_stack_flag():
            raise CameraError("Not available on this camera: focusbkt")
        if on:
            if LONG_LABELS.get(self._value("shutterspeed")):  # camera uses electronic shutter only
                raise CameraError("%s: choose a normal shutter speed first (not BULB, LIVE TIME, LIVECOMP)" % label)
            first = not (self._stacking_on() or self._focus_bkt_on())  # keep what to restore on retry or direct switch
            try:
                before = self._set_bkt_main(1)  # Bracketing On: else the camera takes one picture (2026-11-22)
                if first:
                    self._bkt_main_before = before  # lost after a reconnect: Off then sets Bracketing Off
                self._set("d0cb", 1)  # Focus BKT on
                try:
                    if stack:
                        self._set_stack_flag(1)  # d0ce: merge the series in the camera (Focus Stacking)
                    elif self._stack_flag_on():
                        self._set_stack_flag(2)  # plain series without in-camera merge (skip if already 2)
                except CameraError:
                    self._set("d0cb", 2)  # do not leave Focus BKT half-configured on error
                    raise
            except CameraError:  # e.g. a lens without Focus BKT (p.173): leave Bracketing as it was
                self._set_bkt_main(getattr(self, "_bkt_main_before", None) or 2)
                try:
                    self.refresh()
                except CameraError:
                    pass
                raise
        else:
            self._set_stack_flag(2)
            self._set("d0cb", 2)
            self._set_bkt_main(getattr(self, "_bkt_main_before", None) or 2)  # as it was (default Off)
        self.refresh()  # drive mode, shutter limits and flash change with it; they arrive with a new session

    def _has_stack_flag(self):
        try:
            self._value("d0ce")
            return True
        except (CameraError, AttributeError):
            return False

    def _set_stack_flag(self, value):
        """d0ce = Focus Stacking On (1) / Off (2), mapped 2026-11-16 (changed alone when the stacking switch was
        flipped on the camera). d0cb is only Focus BKT, a plain series. Not every body has it: then it is skipped."""
        if not self._has_stack_flag():
            return
        self._set("d0ce", value)

    def _read_slot(self, code):
        """(value, choices, writable) of one property from the camera config (own call, run it under ``_call``)."""
        w = self._c.get_single_config(code)
        return w.get_value(), list(w.get_choices()), not w.get_readonly()

    def _prop_now(self, code):
        """Property value as the camera has it now: live (GetDevicePropValue) on the own PTP layer, because the
        descriptor keeps the value from the session start (a change in the camera menu would not show)."""
        try:
            return str(self._live_int(code))
        except (CameraError, AttributeError):  # no live read (libgphoto2 backend): the descriptor value
            return str(self._value(code))

    def _set_bkt_main(self, value):
        """Bracketing main switch d0a6 (USB test 2026-11-22); returns the value before, None on a body without it."""
        try:
            before = self._prop_now(BKT_MAIN)
        except CameraError:
            return None
        self._set(BKT_MAIN, value)
        return before

    def _bkt_main_off(self):
        try:
            return self._prop_now(BKT_MAIN) == "2"
        except CameraError:
            return False  # a body without the switch

    def _stack_flag_on(self):
        try:
            return self._prop_now("d0ce") == "1"  # Focus BKT alone is a plain series, not stacking
        except CameraError:
            return True  # a body without d0ce: Focus BKT is the only switch

    def _bkt_series_on(self):
        try:
            return not self._bkt_main_off() and self._prop_now("d0cb") == "1"
        except (CameraError, AttributeError):
            return False

    def _stacking_on(self):
        return self._bkt_series_on() and self._stack_flag_on()

    def _focus_bkt_on(self):
        return self._bkt_series_on() and self._has_stack_flag() and not self._stack_flag_on()

    def set_af_area(self, mode=None, field=None):
        if mode is not None:
            if int(mode) not in AF_MODES:
                raise CameraError("Unknown AF mode: %r" % mode)
            self._set("d00c", int(mode))
            self.af_mode = int(mode)
        if field is not None:
            if not 1 <= int(field) <= 81:
                raise CameraError("AF point must be between 1 and 81")
            self._set("d051", int(field))

    def _pulse(self):
        self._shutter(OP_FULL)
        self._shutter(OP_RELEASE)

    def take_prepare(self):
        """LIVECOMP: first press, the camera prepares the exposure."""
        self._hold_add(1)
        try:
            self._pulse()
        finally:
            self._hold_add(-1)

    def _is_bulb(self):
        return self._long_kind() == "livebulb"

    def _long_kind(self):
        """"livebulb", "livetime", "livecomp" or None, live where possible: the polled value may be old."""
        if hasattr(self._c, "get_prop_value"):  # not on libgphoto2
            try:
                raw = str(self._live_int("d01c") & 0xFFFFFFFF)
                return next((k for k, v in LONG_EXPOSURE.items() if v == raw), None)
            except CameraError:
                pass
        return LONG_LABELS.get(self._value("shutterspeed"))

    def take_start(self, exposuremin=None, upperlimit=None):
        # BULB runs while the button is held; LIVE TIME and LIVECOMP take one press each
        if self.shooting:
            raise CameraError("Camera is busy")
        self.shooting, self._take_t0 = True, None  # no live view images during the exposure: never rebuild the session meanwhile
        try:
            self._new_files = []
            self.direct_paths, self._direct_hit = [], False
            self._pre_release()  # no card: decided here, while the camera is idle
            self._take_bulb = self._is_bulb()
            if self._take_bulb:
                self._shutter(OP_FULL)
            else:
                self._pulse()
            self._take_t0 = time.monotonic()  # only now there is something to stop
        except Exception:
            self.shooting = False
            raise

    def _check_exposing(self):
        """LIVE TIME and LIVECOMP stop with the same press that starts them, and outside them the press takes a
        picture. So press only when the camera itself says that it exposes. Where it cannot say (libgphoto2, failed
        read), only an exposure started here counts whose Stop was not tried yet.
        False: the exposure started here has already ended (on the camera, by its limit), nothing to press."""
        own, end = self._take_t0 is not None, time.monotonic() + STATE_WAIT
        while True:
            try:
                state = int(self._call(self._c.get_prop_value, int(SHOOTING_STATE, 16)))
            except (CameraError, AttributeError, TypeError, ValueError):  # AttributeError: libgphoto2 backend
                state = None
            if state is None or state == SHOOTING_EXPOSING:
                break
            # right after the start the camera is not at 4 yet (seen: 1)
            if state in SHOOTING_ENDED and not (own and time.monotonic() - self._take_t0 < STATE_WAIT / 2):
                if own:
                    return False
                if state == SHOOTING_IDLE:
                    raise CameraError("No long exposure is running")
            if time.monotonic() >= end:
                break
            time.sleep(0.05)
        if state == SHOOTING_EXPOSING:
            if not own and self._long_kind() not in ("livetime", "livecomp"):  # a normal picture, taken on the camera
                raise CameraError("No long exposure is running")
        elif not (state is None and own and self.shooting):
            raise CameraError("Not clear whether the camera is exposing: try again or end the exposure on the camera")
        return True

    def _press_stop(self):
        """End the exposure. One at a time: a second press (Disconnect or Quit during a Stop) would start a new one.
        A refusal changes nothing. If the press fails, _take_t0 stays where a repeated Stop is safe."""
        with self._stop_lock:
            if self.stage or (self.shooting and self._take_t0 is None):  # button held, movie, picture, or stopped already
                raise CameraError("No long exposure is running")
            own = self._take_t0 is not None
            try:
                bulb = self._take_bulb if own else self._is_bulb()
                running = bulb or self._check_exposing()  # BULB: a release never starts an exposure
                if not own:
                    self._new_files = []  # stop without a running take_start (e.g. stuck LIVECOMP): drop stale events
                if not running:
                    self.shooting, self._take_t0 = True, None  # only its files are left to collect
                    return
                if not bulb:
                    try:
                        self._shutter(OP_FULL)
                    except CameraError:
                        # the press may have reached the camera all the same: let go, and repeat it only if d084 can tell
                        if not hasattr(self._c, "get_prop_value"):
                            self._take_t0 = None
                        try:
                            self._shutter(OP_RELEASE)
                        except CameraError:
                            pass
                        raise
                    self._take_t0 = None  # this press ends the exposure, also if letting go fails
                try:
                    self._shutter(OP_RELEASE)
                except CameraError:
                    self._shutter(OP_RELEASE)  # the button must not stay down
            except Exception:
                self.shooting = False
                raise
            self.shooting, self._take_t0 = True, None  # until the files are there; a second Stop is refused

    def take_stop(self):
        self._need_write()
        t_start = self._take_t0
        self._hold_add(1)  # pause live view so frames do not collide with the stop command or file events
        t_stop = time.monotonic()
        try:
            self._press_stop()
            t_rel, t_events = time.monotonic() - t_stop, None
            try:
                if self._direct_wait:
                    # no card: noise reduction takes about as long as the exposure, then the camera offers the picture
                    t0 = time.monotonic()
                    wait = max(SHOT_TIMEOUT, (t0 - t_start if t_start else 0.0) * 1.2 + 15.0)
                    self._events(wait, "quiet")
                    self._direct_store(t0 + wait)
                else:
                    # noise reduction after the exposure takes about as long as the exposure: the card announces
                    # the file only afterwards (camera test 2026-12-06: 2 s BULB and 4 s LIVE TIME missed a 2 s window)
                    nr = TAKE_STOP_NR_BASE + min((time.monotonic() - t_start) * 1.2, TAKE_STOP_NR_MAX) if t_start else 0.0
                    self._events(TAKE_STOP_EVENTS + nr, "quiet")
                    t_events = time.monotonic() - t_stop
                    if self._new_files:
                        self._events(SECOND_FORMAT_WAIT)  # second format (ORF or JPG) follows shortly after
            finally:
                print("USB long stop: release %.1f s, file events %s, done %.1f s (exposure %.1f s)" % (
                    t_rel, "%.1f s" % t_events if t_events is not None else "-", time.monotonic() - t_stop,
                    time.monotonic() - t_start if t_start else 0.0), flush=True)
                self._direct_wait = False
                self.shooting = False
                # noise reduction after a long exposure takes about as long as the exposure and ends with
                # 0xC003/3 like the mode dial: keep the dial check and session rebuilds quiet for that time
                # (seen 2026-11-13). A Stop without a running exposure (e.g. to end a stuck LIVECOMP) only presses.
                if t_start is not None:
                    now = time.monotonic()
                    self.last_press = now + (now - t_start)
        finally:
            self._hold_add(-1)

    def _shutter(self, step):
        self._need_write()
        self.last_press = time.monotonic()
        self._opcode(0x9481, step)

    def _opcode(self, code, *params):
        """Run a PTP operation without data through the "opcode" widget (both backends)."""
        def send():
            w = self._c.get_single_config("opcode")
            w.set_value(",".join("0x%x" % v for v in (code,) + params))
            self._c.set_single_config("opcode", w)
        self._call(send)

    def _movie_button(self):
        self._need_write()
        self.last_press = time.monotonic()
        try:
            self._opcode(OP_MOVIE_BUTTON, 1)
        finally:
            self._opcode(OP_MOVIE_BUTTON, 0)  # always let go, or the camera may keep the button pressed

    def movie_start(self):
        """Start recording like the movie button; the session is not rebuilt while recording."""
        if self.shooting:
            raise CameraError("Camera is busy")
        self.shooting = True
        self._take_t0 = None
        try:
            self._movie_button()
        except Exception:
            self.shooting = False
            raise

    def movie_stop(self):
        """Stop recording; the new movie file goes to the card list when the camera reports it."""
        try:
            self._movie_button()
            self._events(3.0, "quiet")
        finally:
            self.shooting = False
            self.last_press = time.monotonic() + 5  # writing the file ends with events like the mode dial
        self._new_files = []  # the movie is no "new shot" of the shutter: card list only

    def focus_mode(self):
        """Current AF mode code as string ('1' = MF, '32769' = S-AF+MF, '2' = S-AF, '32770' = C-AF)."""
        return self._prop_now("d003")

    def body_id(self):
        """Tells two bodies apart (short hash, never the serial number itself); None when it cannot be read."""
        try:
            serial = self._call(lambda: self._c._ptp.device_info())["serial"]
        except (CameraError, AttributeError, KeyError):  # libgphoto2 backend
            return None
        return hashlib.sha256(serial.encode()).hexdigest()[:12] if serial else None

    def take_mode(self):
        """Current shooting mode name ('P', 'A', 'S', 'M', 'movie', or '?')."""
        return EXPOSURE_PROGRAM.get(self._prop_now("d006"), "?")  # live: the dial may have turned

    def set_lv_boost(self, value):
        """Set Live View Boost d0ea (1 Off, 2 On1, 3 On2); returns previous int value or None if unsupported."""
        self._need_write()
        try:
            before = int(float(self._prop_now(LV_BOOST)))
        except (CameraError, ValueError):
            return None
        want = int(value)
        if before != want:
            self._set(LV_BOOST, want)
        return before

    def mf_drive(self, direction, step):
        """Move the focus like turning the focus ring (MF, S-AF+MF): direction "near"/"far", step 1-3."""
        self._need_write()
        if direction not in MF_DIRECTION or step not in MF_STEPS:
            raise CameraError("Focus drive: direction near or far, step 1 to 3")
        self._opcode(OP_MF_DRIVE, MF_DIRECTION[direction], MF_STEPS[step])

    def _on_event(self, kind, data, shot=True):
        """Keep new files (card list; with `shot` also the app's current shot) and log unknown events."""
        if kind == self.gp.GP_EVENT_FILE_ADDED:
            path = "%s/%s" % (data.folder, data.name)
            if shot:
                self._new_files.append(path)
            if data.name.lower().endswith((".jpg", ".jpeg")):
                self.last_jpg = path  # for lens data
            self._pending.append(path)
        elif kind == self.gp.GP_EVENT_UNKNOWN:
            self._event_log.append(str(data))
            if shot and self._direct_event_re().search(str(data)):
                self._direct_hit = True

    def _events(self, seconds, stop=None):
        """Collect events without blocking the camera in between."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            kind, data = self._call(self._c.wait_for_event, 150)
            self._on_event(kind, data)
            if kind == self.gp.GP_EVENT_UNKNOWN and stop and (
                    stop.search(str(data)) if hasattr(stop, "search") else stop in str(data).lower()):
                return True
            if self._new_files and kind == self.gp.GP_EVENT_TIMEOUT and stop == "quiet":
                return True
            if stop == "quiet" and self._direct_wait and self._direct_hit and not self._new_files:
                return True  # no card: the camera offers the picture itself
            if stop == "quiet" and self.saf_shot and not self._new_files and kind == self.gp.GP_EVENT_UNKNOWN \
                    and parse_af_result(str(data)) == (False, None):
                # no focus in S-AF: the camera does not release (Release Priority S is off by default); C-AF
                # releases anyway by default, so only S-AF stops early
                self.af_failed = True
                end = min(end, time.monotonic() + 1.0)
        return False

    def _no_fast_picture(self):
        """True when 0x9485 could hand back the wrong picture: the previous shot's JPEG or one of many frames.

        Self-timer (the camera exposes seconds later), Focus Stacking (one of 8 source frames), movie,
        Bulb/Time/Composite, and S-AF without focus (no release). An unreadable value does not skip by itself.
        """
        if getattr(self, "af_failed", False):
            return "af failed"
        def read(name):
            try:
                return self._value(name)
            except Exception:
                return None
        drive = read("d009")  # the USB layer knows the drive mode only by its code
        try:
            if int(float(drive)) & 15 in (4, 5, 6):
                return "self-timer"
        except (TypeError, ValueError):
            pass
        if str(read("d006")) == "8":
            return "movie"
        if LONG_LABELS.get(read("shutterspeed")):
            return "long exposure"
        try:
            return "focus stacking" if self._stacking_on() else ("focus bkt" if self._focus_bkt_on() else "")
        except Exception:
            return ""

    def _fast_picture(self):
        """After a full release: fetch the shot's JPEG (PTP 0x9485) so it can be shown before the card lists it.

        Only the own PTP layer has the call; on libgphoto2 or on any error/empty answer nothing happens
        and the card path stays the only source.
        """
        self._fast_note = ""
        fetch = getattr(self._c, "omd_get_image", None)
        if not fetch or not self.on_fast_jpeg:
            return
        skip = self._no_fast_picture()
        if skip:
            self._fast_note = "skipped: %s" % skip
            return
        # after two empty answers in a row (RAW only, no card) only probe briefly, so shots are not held back
        wait = 1.2 if self._fast_empty < 2 else 0.2
        try:
            data = self._call(fetch, wait)
        except Exception as e:
            self._fast_note = "error: %s" % e
            return
        if data and data[:2] == b"\xff\xd8":
            self._fast_empty = 0
            self._fast_note = "delivered"
            self.on_fast_jpeg(data)
        else:
            self._fast_empty += 1
            self._fast_note = "empty (wait %.1f s)" % wait

    def _direct_capable(self):
        """The server wants direct files and the backend can read them (own PTP layer, not libgphoto2)."""
        return bool(self.on_direct_file and getattr(self._c, "omd_direct_info", None))

    def _card_state(self):
        """True: the camera lists a storage with a size (a card, also a write-protected one); False: none;
        None: unknown (read error). Unknown is treated like a card by the callers: the old behaviour."""
        try:
            return free_kbytes(self._call(self._c.get_storageinfo)) is not None
        except Exception as e:
            # no card: the camera still lists a slot (id 0x10000) but every request to it is refused: 0x2008
            # InvalidStorageID (GetStorageInfo / GetObjectHandles) or 0x2013 StoreNotAvailable (no-card test
            # 2026-11-21); that is "no card", not "unknown"
            return False if _no_card_error(e) else None

    CARD_SETTLE = (1.0, 1.0, 1.0)  # pauses: right after a (re)connect a card answers 0x2013 for 1-2 s

    def _card_state_settled(self):
        """Card state after a connect or a rebuilt session (e.g. after a card change): "no card" is only
        believed after a few tries, because a card that was just put in answers 0x2013 for a moment
        (USB test 2026-11-22). Costs up to 3 s only when there really is no card."""
        state = self._card_state()
        for pause in self.CARD_SETTLE:
            if state is not False:
                break
            time.sleep(pause)
            state = self._card_state()
        return state

    def _settle_card(self):
        """After a rebuilt session, outside the camera lock: the tries may sleep up to 3 s without a card."""
        if self._card_due:
            self._card_due = False
            self.card = self._card_state_settled()

    def refresh_card(self):
        """Read the card state once and keep it: the page asks often, the camera must not be polled for it.
        Right after a release that already read it (_pre_release) the stored value is kept: no second read."""
        if self._card_read:
            self._card_read = False
            return self.card
        self.card = self._card_state()
        return self.card

    def _pre_release(self, stacking=None, focus_bkt=None):
        """Decide ONCE, while the camera is idle, whether this shot comes without a card (then `_direct_wait`
        makes the wait end at the camera's own offer). Also saves a picture the camera still holds from an
        earlier shot, so it cannot show up under this shot's name. Focus Stacking and Focus BKT need a card."""
        self._need_write()  # first: saving a leftover picture also clears it in the camera
        self._direct_wait = False
        if not self._direct_capable():
            return
        self.card, self._card_read = self._card_state(), True
        if self.card is not False:
            return
        if self._stacking_on() if stacking is None else stacking:
            raise CameraError("Focus Stacking needs a card: the camera keeps the merged picture on the card")
        if self._focus_bkt_on() if focus_bkt is None else focus_bkt:
            raise CameraError("Focus BKT needs a card: the camera saves the series on the card")
        self._save_leftover()
        self._direct_wait = True

    def _save_leftover(self):
        """A picture still offered before the release belongs to an earlier shot: save it as `_late`."""
        last = None
        self._hold_add(1)  # no live view frame may slip between the pieces
        try:
            for _ in range(4):
                info = self._call(self._c.omd_direct_info)
                if not info:
                    return
                if (info["ext"], info["size"]) == last:
                    return  # same file again: the camera ignored clear=1, do not save it repeatedly
                last = (info["ext"], info["size"])
                path = self.on_direct_file(info["ext"], info["size"], self._pieces(info), True)
                print("USB direct store: saved a leftover picture first: %s" % path, flush=True)
        except (CameraError, OSError) as e:
            print("USB direct store: leftover picture not read: %s" % e, flush=True)
        finally:
            self._hold_add(-1)

    def _pieces(self, info):
        """The pieces of one picture, read lazily from the camera (the sink writes each to disk as it arrives)."""
        it = iter(self._call(self._c.omd_direct_fetch, info))
        while True:
            piece = self._call(next, it, None)
            if piece is None:
                return
            yield piece

    def _direct_store(self, deadline=None):
        """No card file came but the camera announced the picture: read it (ORF, then JPG) and hand each file
        to `on_direct_file`. Own PTP layer only. Raises CameraError on a failed read (what was saved stays).
        `deadline` (monotonic): when a card shows up after all, the card path waits until then."""
        wanted, self._direct_wait = self._direct_wait, False  # set before the release, only without a card
        if not (wanted and self._direct_hit and self._direct_capable()):
            return
        self._events(DIRECT_GRACE)  # a card file announced right after 0xC004 means the card is the truth
        if self._new_files or self._card_state() is True:
            if deadline:
                self._events(max(0.0, deadline - time.monotonic()), "quiet")
            return
        try:
            while True:
                self._drain_events()  # events of the file in hand (c004, d0de) must not count as "next file"
                info = self._call(self._c.omd_direct_info)
                if not info:
                    break
                t0 = time.monotonic()
                path = self.on_direct_file(info["ext"], info["size"], self._pieces(info))
                self._direct_hit = False
                self.direct_paths.append(path)
                print("USB direct store: %s %.1f MB in %.1f s" % (info["ext"], info["size"] / 1e6, time.monotonic() - t0),
                      flush=True)
                if str(info["ext"]).lower() in (".jpg", ".jpeg"):
                    break  # the camera sends ORF first, the JPG is last (by extension: the info kind differs)
                if not self._events(DIRECT_NEXT_WAIT, self._direct_event_re()):
                    break  # no further file announced
        except (CameraError, OSError) as e:
            if not self.direct_paths:  # nothing saved: a clean failure for the caller
                raise CameraError("Picture could not be read from the camera (no card): %s" % e)
            print("USB direct store: stopped after %d file(s): %s" % (len(self.direct_paths), e), flush=True)
        self._direct_hit = False

    def _drain_events(self):
        """Take every event that is already waiting (own layer: cheap, about 40 ms when idle)."""
        for _ in range(20):
            kind, data = self._call(self._c.wait_for_event, 40)
            self._on_event(kind, data)
            if kind == self.gp.GP_EVENT_TIMEOUT:
                return

    def take_direct_files(self):
        done, self.direct_paths = self.direct_paths, []
        return done

    def take_new_files(self):
        new = list(dict.fromkeys(self._new_files))
        self._new_files = []
        return new

    def press(self, stage):
        """Operate the shutter button independently: 0 release, 1 half, 2 full."""
        if stage not in (0, 1, 2):
            raise CameraError("Unknown shutter position: %r" % stage)
        if stage == self.stage:
            return
        if stage == 2:
            self._take_t0 = None  # as in _shoot
        if self.stage == 0:
            # keep last_af: _read_focus_position waits until the camera reports a new position
            if stage == 2:
                self.direct_paths, self._direct_hit = [], False
                self._pre_release()
            self._event_log = []  # _read_focus_position looks for this half press's AF event
            self._shutter(OP_FIRST)
            self.stage = 1
            if stage == 1:
                self._read_focus_position()
            else:
                self._events(FOCUS_WAIT)
                self._shutter(OP_SECOND)
                self.stage = 2
        elif stage == 2:
            self.direct_paths, self._direct_hit = [], False
            self._pre_release()
            self._shutter(OP_SECOND)
            self.stage = 2
        elif stage == 1:
            self._shutter(OP_SECOND_BACK)
            self.stage = 1
        else:
            full = self.stage == 2
            try:
                if full:
                    self._shutter(OP_SECOND_BACK)
            finally:
                self.stage = 0
                # half press only while zoomed: release without a shot, as OM Capture does (step 6 untested there)
                self._shutter(OP_RELEASE_NOSHOT if self.loupe_on and not full else OP_RELEASE)
            if full:
                self._fast_picture()
            t_ev = time.monotonic()
            self._events(2.0 if full else 0.2, "quiet" if full else None)
            if full and self._direct_wait:
                self._hold_add(1)  # no live view frames between the pieces of a picture
                try:
                    if not (self._new_files or self._direct_hit):
                        self._events(SHOT_TIMEOUT - 2.0, "quiet")  # no card: the camera takes longer than 2 s
                    self._direct_store(t_ev + SHOT_TIMEOUT)
                finally:
                    self._direct_wait = False
                    self._hold_add(-1)

    def _read_focus_position(self):
        """Focus position in the 1280x960 grid, valid only during half press.

        The camera only reports it once focus is locked.
        The value lags behind: right after AF it often still holds the previous position
        (measured 2026-11-09). So wait until it differs from the last known one; if it never
        changes within the wait (same spot again), keep it.
        """
        prev = (self.last_af or {}).get("x"), (self.last_af or {}).get("y")
        x = y = 0
        end = time.monotonic() + FOCUS_POSITION_WAIT
        while time.monotonic() < end:
            self._events(0.1)
            # own PTP layer: the AF event 0xC003 carries the exact position at once (d05d/d05e read through
            # 0x1014 can keep an old value for the whole session, USB test 2026-11-22)
            for text in reversed(self._event_log):
                result = parse_af_result(text)
                if result and (result[1] or not result[0]):  # libgphoto2 events carry no position: read below
                    self.focus_ok = bool(result[0])
                    self.last_af = result[1] or {"x": 0, "y": 0}
                    return
            x, y = int(float(self._value("d05d"))), int(float(self._value("d05e")))
            if (x or y) and (x, y) != prev:
                break
        self.last_af = {"x": x, "y": y}

    def focus(self):
        """Focus like half press and release. Returns True when the camera reports focus (event c003, Param1 1),
        False when it reports none (Param1 2) or sends no result.

        Live view is paused meanwhile: during AF the camera delivers no preview frames, and ten
        failed frames would make the live view loop rebuild the whole session (~9 s, file index lost).
        """
        self.focus_ok = None
        if self.stage:
            return None
        self._hold_add(1)
        try:
            with self._lock:  # let an in-flight preview request finish
                pass
            self._events(0.1)  # collect old events, otherwise the wait ends too early
            self._event_log = []
            self._shutter(OP_FIRST)
            try:
                result = parse_af_result(self._event_log[-1]) if self._events(FOCUS_WAIT, FOCUS_EVENT) else None
                self.focus_ok = bool(result and result[0])
                if result and result[1]:
                    self.last_af = result[1]  # exact and at once (d05d/d05e lag behind)
                elif result and not result[0]:
                    self.last_af = {"x": 0, "y": 0}  # no focus: no green field
                elif self.focus_ok and getattr(self, "af_mode", AF_ALL) == AF_ALL and not self.loupe_on:
                    self._read_focus_position()  # libgphoto2 backend: events carry Param1 only
                if result is None:
                    print("USB focus: no AF result from the camera within %.0f s" % FOCUS_WAIT, flush=True)
            finally:
                # zoomed: 5 ends the half press without a shot (the camera answers 0xC003 (1,0,0), no position)
                self._shutter(OP_RELEASE_NOSHOT if self.loupe_on else OP_RELEASE)
            # no extra event wait here: each idle libgphoto2 event check costs ~0.3 s (150 ms timeout
            # plus one retry); the next check (dial watch or next focus) collects what is left
        finally:
            self._hold_add(-1)
        return self.focus_ok

    def shoot(self):
        """Release once. Returns the new file paths (JPG and ORF)."""
        try:
            return self._shoot()
        except Exception:
            self._card_read = False  # the card read of a failed release must not stand in for a fresh one
            raise

    def _stack_events(self, until, marks, t0):
        """Collect the stacking files until `until`. While the camera merges the 8 frames it does not answer
        over USB for a while (USB test 2026-11-22: "camera not connected" although all files were written);
        that is waiting, not a lost camera."""
        busy = False
        while time.monotonic() < until:
            try:
                self._events(max(0.0, until - time.monotonic()))
            except CameraError:
                if self.gone:  # the live view loop saw the camera leave USB: not merging
                    raise
                if not busy:
                    busy = True
                    marks.append(("camera busy merging", time.monotonic() - t0))
                time.sleep(0.5)

    def _series_events(self, until, marks, t0):
        """Collect plain Focus BKT series files until no new file arrives for FOCUS_BKT_QUIET s (or until `until`)."""
        last_count, last_at, busy = 0, t0, False
        while time.monotonic() < until:
            rem = min(0.5, max(0.0, until - time.monotonic()))
            try:
                self._events(rem, None if self._new_files else "quiet")
            except CameraError:
                if self.gone:
                    raise
                if not busy:
                    busy = True
                    marks.append(("camera busy writing series", time.monotonic() - t0))
                time.sleep(0.5)
                continue
            if self.af_failed:
                break
            now = time.monotonic()
            if len(self._new_files) > last_count:
                last_count, last_at = len(self._new_files), now
            elif last_count > 0 and now - last_at >= FOCUS_BKT_QUIET:
                break

    def _shoot(self):
        self.stack_note = None
        self._new_files = []
        self.shooting = True  # the live view keeps running even if the camera does not release
        self._take_t0 = None  # a new picture: no failed Stop is left to repeat
        t0 = time.monotonic()
        marks = []
        # Stop the live view before shooting: a preview request running during
        # saving blocks the USB connection for up to a minute (measured 2026-11-09).
        self._hold_add(1)
        try:
            with self._lock:  # let a running preview request finish
                pass
            marks.append(("paused", time.monotonic() - t0))
            stacking = self._stacking_on()  # read before the release: the camera is busy afterwards
            series = False if stacking else self._focus_bkt_on()
            self.saf_shot = int(float(self._value("d003"))) == AF_SINGLE
            self.direct_paths, self._direct_hit = [], False
            self._pre_release(stacking, series)  # no card: decided once, before the release
            self._shutter(OP_FULL)
            self._shutter(OP_RELEASE)
            marks.append(("released", time.monotonic() - t0))
            self._fast_picture()
            marks.append(("fast picture [%s]" % self._fast_note, time.monotonic() - t0))
            self.af_failed = False
            self._event_log = []
            t_ev = time.monotonic()
            if stacking:  # 8 frames (16 files) come first, the merged picture last; the camera may go silent while
                # merging from a few seconds after the release (USB test 2026-11-23: read failed at 8.1 s)
                self._stack_events(t0 + STACK_FRAMES_WAIT, marks, t0)
                if 1 <= len(set(self._new_files)) <= 2:  # one frame (JPG+ORF): the camera did not stack
                    self.stack_note = True
                    marks.append(("stacking: 1 frame", time.monotonic() - t0))
                else:
                    self._stack_events(t0 + STACK_WAIT, marks, t0)
            elif series:  # plain Focus BKT series: keep shooting=True until frames stop arriving (up to STACK_WAIT)
                self._series_events(t0 + STACK_WAIT, marks, t0)
            else:
                self._events(SHOT_TIMEOUT, "quiet")
                self._direct_store(t_ev + SHOT_TIMEOUT)
            marks.append(("files" if not self.direct_paths else "direct store", time.monotonic() - t0))
            if self._new_files:
                self._events(SECOND_FORMAT_WAIT)  # the second format (ORF or JPG) follows shortly after
        except Exception as e:
            marks.append(("error [%s]" % e, time.monotonic() - t0))
            raise
        finally:
            self._direct_wait = False
            self._hold_add(-1)
            self.shooting = False
            marks.append(("done", time.monotonic() - t0))
            print("USB shot: " + ", ".join("%s %.1f s" % m for m in marks)
                  + ("" if self._new_files or self.direct_paths else ", events " + ("; ".join(self._event_log[-6:]) or "none")), flush=True)
        new = self.take_new_files()
        if not new and self.direct_paths:
            return []  # saved by the direct store: the caller reads take_direct_files()
        if not new:
            if getattr(self, "af_failed", False):
                raise CameraError("Camera did not release: no focus found (S-AF releases only in focus)")
            raise CameraError("Camera did not release, probably no focus found")
        return new
