"""Lens and picture data from the EXIF header of an Olympus JPG.

Over Wi-Fi the camera reports no lens data (focalvalue always lists
f/1.0 to f/91). Every shot contains it though: standard EXIF LensModel
and the Equipment group (0x2010) in the Olympus MakerNote.

The first ~128 KB of the file are enough.
"""
import struct

HEAD_BYTES = 1 << 17

_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8, 13: 4}

# Olympus Equipment (MakerNote 0x2010)
_EQ_MODEL, _EQ_AP_WIDE, _EQ_AP_TELE = 0x0203, 0x0205, 0x0206
_EQ_FOCAL_MIN, _EQ_FOCAL_MAX, _EQ_AP_NOW = 0x0207, 0x0208, 0x020A


class _Tiff:
    """Minimal IFD reader, offsets relative to base."""

    def __init__(self, data, base, order):
        self.data, self.base, self.e = data, base, "<" if order == b"II" else ">"

    def ifd(self, off):
        d, e, base = self.data, self.e, self.base
        n = struct.unpack_from(e + "H", d, base + off)[0]
        out = {}
        for i in range(n):
            tag, typ, cnt, val = struct.unpack_from(e + "HHI4s", d, base + off + 2 + 12 * i)
            size = _SIZES.get(typ, 1) * cnt
            if size <= 4:
                raw = val[:size]
            else:
                start = base + struct.unpack(e + "I", val)[0]
                raw = d[start:start + size]
                if len(raw) < size:  # lies beyond the bytes read
                    continue
            out[tag] = (typ, cnt, raw)
        return out

    def value(self, entry):
        typ, cnt, raw = entry
        e = self.e
        if not cnt:  # damaged entry without a value
            return None
        if typ == 2:
            return raw.split(b"\0")[0].decode("latin-1").strip()
        if typ == 3:
            return struct.unpack(e + "H" * cnt, raw)[0]
        if typ in (4, 13):
            return struct.unpack(e + "I" * cnt, raw)[0]
        if typ == 5:
            num, den = struct.unpack(e + "II", raw[:8])
            return num / den if den else None
        if typ == 10:
            num, den = struct.unpack(e + "ii", raw[:8])
            return num / den if den else None
        return None


def _fnumber(v):
    """Olympus stores apertures as 512 * log2(F)."""
    return round(2 ** (v / 512), 1) if v else None


def _locate(head):
    """(tiff, exif IFD dict, tiff start) of a JPG or TIFF/ORF head, or None if there is no readable EXIF."""
    try:
        if (head[:2] == b"II" and head[2:4] in (b"\x2a\x00", b"RO")) or head[:4] == b"MM\x00\x2a":
            t = 0
        else:
            t = head.index(b"Exif\0\0") + 6
        tiff = _Tiff(head, t, head[t:t + 2])
        ifd0 = tiff.ifd(struct.unpack_from(tiff.e + "I", head, t + 4)[0])
        ex = tiff.ifd(tiff.value(ifd0[0x8769])) if 0x8769 in ifd0 else ifd0
        return tiff, ex, t
    except (ValueError, KeyError, struct.error, TypeError):
        return None


def gps_position(head):
    """{"lat", "lon"[, "alt"]} from the GPS IFD of a JPG or TIFF/ORF head, or None."""
    loc = _locate(head)
    if not loc:
        return None
    tiff, _, t = loc
    try:
        gps = tiff.ifd(tiff.value(tiff.ifd(struct.unpack_from(tiff.e + "I", head, t + 4)[0])[0x8825]))

        def degrees(tag, negative):
            n = struct.unpack(tiff.e + "6I", gps[tag + 1][2])
            v = n[0] / n[1] + n[2] / n[3] / 60 + n[4] / n[5] / 3600
            return -v if tiff.value(gps[tag]) == negative else v
        out = {"lat": degrees(1, "S"), "lon": degrees(3, "W")}
        alt = tiff.value(gps[6]) if 6 in gps else None
        if alt is not None:
            out["alt"] = -alt if gps.get(5, (0, 0, b""))[2] == b"\1" else alt
        return out
    except (ValueError, KeyError, struct.error, TypeError, ZeroDivisionError):
        return None


def _maker_note(head, exif, t):
    """(reader, top IFD) of the Olympus MakerNote, or None. Its offsets count from its own start."""
    note = exif.get(0x927C)
    if not note or note[2][:8] != b"OLYMPUS\0":
        return None
    try:
        mn = _Tiff(head, head.index(note[2][:16], t), note[2][8:10])
        return mn, mn.ifd(12)
    except (ValueError, KeyError, struct.error, TypeError):
        return None


def lens_info(head):
    """Lens data as dict, or None if nothing readable is inside.

    Keys: model, focal_min, focal_max (mm), aperture_wide, aperture_tele
    (maximum aperture at the short/long end), focal, aperture_now (focal length and
    maximum aperture at the time of the shot).
    """
    loc = _locate(head)
    if not loc:
        return None
    tiff, exif, t = loc
    info = {"model": tiff.value(exif[0xA434]) if 0xA434 in exif else None,
            "focal": tiff.value(exif[0x920A]) if 0x920A in exif else None}
    note = _maker_note(head, exif, t)
    if note:
        mn, top = note
        try:
            eq = mn.ifd(mn.value(top[0x2010]))
            get = lambda tag: mn.value(eq[tag]) if tag in eq else None
            info.update(model=get(_EQ_MODEL) or info["model"],
                        focal_min=get(_EQ_FOCAL_MIN), focal_max=get(_EQ_FOCAL_MAX),
                        aperture_wide=_fnumber(get(_EQ_AP_WIDE)),
                        aperture_tele=_fnumber(get(_EQ_AP_TELE)),
                        aperture_now=_fnumber(get(_EQ_AP_NOW)))
        except (ValueError, KeyError, struct.error, TypeError):
            pass
    return info if info.get("model") or info.get("aperture_wide") else None


# --- picture info for the playback "Overall display" ---------------------------------------
# Codes only (the page translates them with the manual terms); codes not listed are left out.
METERING_CODES = {2, 3, 4, 5}  # EXIF MeteringMode: center weighted, spot, multi spot, ESP
# Olympus CameraSettings (0x2020) tag 0x0520 (exiftool table)
PICTURE_MODE_CODES = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 17, 18, 256, 512}
_MN_CAMERA_SETTINGS, _CS_PICTURE_MODE = 0x2020, 0x0520
# CameraSettings tag 0x0601: SHORT[2] = (pan direction, frame number) of an SCN Panorama series, (0, 0) otherwise.
# Seen on an E-M1 fw 4.6 (2026-12-23); direction 1 = left to right, the other codes are not verified.
_CS_PANORAMA = 0x0601
# Olympus FocusInfo (0x2050) tag 0x0305: focus distance as RATIONAL in centimetres (num/den = cm, e.g. 335/10);
# numerator 0xFFFFFFFF = infinity, 0 = not recorded (manual or adapted lens without a distance encoder)
_MN_FOCUS_INFO, _FI_DISTANCE = 0x2050, 0x0305
_INFINITY_NUM = 0xFFFFFFFF
COC_MM = 0.015  # circle of confusion for Micro Four Thirds (as ExifTool)


def _shutter(v):
    if not v or v <= 0:
        return None
    if v >= 0.5:
        return ("%.1f" % v).rstrip("0").rstrip(".") + " s"
    return "1/%d" % round(1 / v)


def depth_of_field(distance_m, focal_mm, fnumber, coc_mm=COC_MM):
    """(near, far) limits of sharpness in metres; far is None when it reaches infinity. None without usable input."""
    if not (distance_m and focal_mm and fnumber) or distance_m <= 0 or focal_mm <= 0 or fnumber <= 0:
        return None
    s, f = distance_m * 1000.0, float(focal_mm)
    h = f * f / (fnumber * coc_mm) + f  # hyperfocal distance
    near = s * (h - f) / (h + s - 2 * f)
    far = s * (h - f) / (h - s) if s < h else None
    return round(near / 1000, 3), (round(far / 1000, 3) if far is not None else None)


def _focus_distance(mn, top):
    """Focus distance of the shot in metres, "inf" for infinity, None when not recorded."""
    fi = mn.ifd(mn.value(top[_MN_FOCUS_INFO]))
    typ, cnt, raw = fi[_FI_DISTANCE]
    if typ != 5 or cnt < 1:
        return None
    num, den = struct.unpack(mn.e + "II", raw[:8])
    if num == _INFINITY_NUM:
        return "inf"
    return round(num / den / 100, 3) if num and den else None


def picture_info(head):
    """Shooting data of a JPG as dict; fields that are not in the file are left out.

    Keys: mode (ExposureProgram code: 1 M, 2 P, 3 A, 4 S), shutter ("1/250"), aperture (F number),
    compensation (EV), iso, white_balance (0 auto, 1 manual), metering (EXIF code), flash, focal (mm),
    lens, picture_mode (Olympus code), color_space, pixels ("4608x3456"), datetime
    ("2026-11-09 09:14:12"), focus_distance (m) or focus_infinity (True), dof_near / dof_far (m;
    dof_far missing = to infinity) from the distance, focal length and aperture of the shot, panorama
    ([direction code, frame number]) for a frame of an SCN Panorama series.
    None if there is no EXIF at all. Never raises on odd files.
    """
    loc = _locate(head)
    if not loc:
        return None
    tiff, ex, t = loc
    out = {}

    def put(key, val):
        if val not in (None, ""):
            out[key] = val
    try:
        get = lambda tag: tiff.value(ex[tag]) if tag in ex else None
        put("mode", get(0x8822))
        put("shutter", _shutter(get(0x829A)))
        fn = get(0x829D)
        put("aperture", round(fn, 1) if fn else None)
        bias = get(0x9204)
        put("compensation", round(bias, 1) if bias is not None else None)
        put("iso", get(0x8827))
        wb = get(0xA403)
        put("white_balance", wb if wb in (0, 1) else None)
        m = get(0x9207)
        put("metering", m if m in METERING_CODES else None)
        fl = get(0x9209)
        if fl is not None:
            out["flash"] = bool(fl & 1)
        fo = get(0x920A)
        put("focal", round(fo, 1) if fo else None)
        put("lens", get(0xA434))
        put("color_space", {1: "sRGB", 2: "Adobe RGB", 0xFFFF: "Adobe RGB"}.get(get(0xA001)))
        w, h = get(0xA002), get(0xA003)
        if w and h:
            out["pixels"] = "%dx%d" % (w, h)
        dt = get(0x9003)
        if isinstance(dt, str) and len(dt) >= 19:
            out["datetime"] = dt[:4] + "-" + dt[5:7] + "-" + dt[8:10] + dt[10:19]
    except (ValueError, KeyError, struct.error, TypeError):
        pass
    note = _maker_note(head, ex, t)
    if note:
        mn, top = note
        try:
            cs = mn.ifd(mn.value(top[_MN_CAMERA_SETTINGS]))
            pm = mn.value(cs[_CS_PICTURE_MODE])
            put("picture_mode", pm if pm in PICTURE_MODE_CODES else None)
        except (ValueError, KeyError, struct.error, TypeError):
            pass
        try:
            typ, cnt, raw = mn.ifd(mn.value(top[_MN_CAMERA_SETTINGS]))[_CS_PANORAMA]
            tag = struct.unpack(mn.e + "HH", raw[:4]) if typ == 3 and cnt >= 2 else (0, 0)
            put("panorama", list(tag) if all(tag) else None)
        except (ValueError, KeyError, struct.error, TypeError):
            pass
        if "lens" not in out:
            try:
                eq = mn.ifd(mn.value(top[0x2010]))
                put("lens", mn.value(eq[_EQ_MODEL]) if _EQ_MODEL in eq else None)
            except (ValueError, KeyError, struct.error, TypeError):
                pass
        try:
            dist = _focus_distance(mn, top)
        except (ValueError, KeyError, struct.error, TypeError):
            dist = None
        if dist == "inf":
            out["focus_infinity"] = True
            f, n = out.get("focal"), out.get("aperture")
            if f and n:  # focused at infinity: sharp from the hyperfocal distance to infinity
                out["dof_near"] = round((f * f / (n * COC_MM) + f) / 1000, 3)
        elif dist:
            out["focus_distance"] = dist
            dof = depth_of_field(dist, out.get("focal"), out.get("aperture"))
            if dof:
                out["dof_near"] = dof[0]
                if dof[1] is not None:
                    out["dof_far"] = dof[1]
    return out or None
