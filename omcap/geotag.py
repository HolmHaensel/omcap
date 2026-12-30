"""GPS position into the copies saved on the computer (REQ-F67 variant B). Never writes to the camera.

The page sends the browser's position (/api/position); every picture saved while it is fresh gets it as XMP:
a JPEG gets an XMP APP1 segment (only if it has none yet), a raw file a sidecar NAME.xmp next to it.
Lightroom, darktable, digiKam and exiftool read the exif:GPS* tags of XMP.
"""
import math
import os
import struct
import time

from . import exif

XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
MAX_AGE = 15 * 60  # s: an older position is not used
RAW_EXTS = (".orf", ".ors")


def _dm(value, pos, neg):
    """XMP GPS coordinate "DDD,MM.mmmmmmR" (XMP spec, EXIF schema)."""
    ref = pos if value >= 0 else neg
    value = abs(value)
    deg = int(value)
    return "%d,%.6f%s" % (deg, (value - deg) * 60, ref)


def check_position(lat, lon, alt=None, accuracy=None):
    lat, lon = float(lat), float(lon)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Position out of range")
    if not all(math.isfinite(float(v)) for v in (alt, accuracy) if v is not None):
        raise ValueError("Altitude and accuracy must be finite numbers")
    return {"lat": lat, "lon": lon,
            "alt": None if alt is None else float(alt),
            "accuracy": None if accuracy is None else float(accuracy)}


def xmp_packet(pos, when=None):
    when = time.time() if when is None else when
    alt = ""
    if pos.get("alt") is not None:
        alt = ('   exif:GPSAltitudeRef="%d"\n   exif:GPSAltitude="%d/10"\n'
               % (0 if pos["alt"] >= 0 else 1, round(abs(pos["alt"]) * 10)))
    body = ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
            '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
            ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
            '  <rdf:Description rdf:about="" xmlns:exif="http://ns.adobe.com/exif/1.0/"\n'
            '   exif:GPSVersionID="2.3.0.0"\n'
            '   exif:GPSLatitude="%s"\n'
            '   exif:GPSLongitude="%s"\n'
            '%s'
            '   exif:GPSMapDatum="WGS-84"\n'
            '   exif:GPSTimeStamp="%s"/>\n'
            ' </rdf:RDF>\n'
            '</x:xmpmeta>\n'
            '<?xpacket end="w"?>') % (
        _dm(pos["lat"], "N", "S"), _dm(pos["lon"], "E", "W"), alt,
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when)))
    return body.encode("utf-8")


def _segments(data):
    """(marker, start, end) of the JPEG segments before the image data."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("Not a JPEG")
    i = 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if marker == 0xDA:  # start of scan
            return
        size = struct.unpack(">H", data[i + 2:i + 4])[0]
        yield marker, i, i + 2 + size
        i += 2 + size


def add_xmp_to_jpeg(data, packet):
    """JPEG bytes with an XMP APP1 after the existing APP segments; unchanged if it has XMP already."""
    insert = 2
    for marker, start, end in _segments(data):
        if marker == 0xE1 and data[start + 4:start + 4 + len(XMP_HEADER)] == XMP_HEADER:
            return data
        if 0xE0 <= marker <= 0xEF:
            insert = end
    payload = XMP_HEADER + packet
    if len(payload) + 2 > 0xFFFF:
        raise ValueError("XMP too large")
    seg = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    return data[:insert] + seg + data[insert:]


def tag_file(path, pos, when=None):
    """Write the position to a saved picture. Returns the path written (the file or its sidecar) or None."""
    ext = os.path.splitext(path)[1].lower()
    packet = xmp_packet(pos, when)
    if ext in (".jpg", ".jpeg"):
        with open(path, "rb") as f:
            data = f.read()
        out = add_xmp_to_jpeg(data, packet)
        out = add_exif_gps(out, pos, when)
        if out is data:
            return None
        tmp = path + ".gps"
        with open(tmp, "wb") as f:
            f.write(out)
        os.replace(tmp, path)
        return path
    if ext in RAW_EXTS:
        side = os.path.splitext(path)[0] + ".xmp"
        if os.path.exists(side):
            return None  # never overwrite an editor's sidecar
        with open(side, "wb") as f:
            f.write(packet)
        return side
    return None


class Position:
    """Last position from the page; `fresh()` is None when tagging is off or the position is too old."""

    def __init__(self):
        self.enabled = False
        self.pos = None
        self.t = 0.0

    def update(self, lat, lon, alt=None, accuracy=None, now=None):
        self.pos = check_position(lat, lon, alt, accuracy)
        self.t = time.time() if now is None else now

    def fresh(self, now=None):
        now = time.time() if now is None else now
        if not self.enabled or self.pos is None or now - self.t > MAX_AGE:
            return None
        return self.pos

    def public(self, now=None):
        now = time.time() if now is None else now
        return {"enabled": self.enabled, "pos": self.pos,
                "age": None if self.pos is None else round(now - self.t), "fresh": self.fresh(now) is not None}



def _parse_dm(text):
    """"DDD,MM.mmmR" (XMP) -> signed degrees."""
    import re
    m = re.fullmatch(r"\s*(\d+),(\d+(?:\.\d+)?)([NSEW])\s*", text or "")
    if not m:
        raise ValueError("bad coordinate %r" % text)
    v = int(m.group(1)) + float(m.group(2)) / 60
    return -v if m.group(3) in "SW" else v


def _from_xmp(packet):
    import re
    text = packet.decode("utf-8", "replace")
    lat = re.search(r'exif:GPSLatitude="([^"]+)"', text)
    lon = re.search(r'exif:GPSLongitude="([^"]+)"', text)
    if not (lat and lon):
        return None
    out = {"lat": _parse_dm(lat.group(1)), "lon": _parse_dm(lon.group(1))}
    alt = re.search(r'exif:GPSAltitude="(\d+)/(\d+)"', text)
    if alt and int(alt.group(2)):
        ref = re.search(r'exif:GPSAltitudeRef="(\d)"', text)
        out["alt"] = int(alt.group(1)) / int(alt.group(2)) * (-1 if ref and ref.group(1) == "1" else 1)
    return out


def read_position(path):
    """GPS position of a saved picture from its XMP (inside a JPEG, or the NAME.xmp sidecar), else
    from the EXIF of a JPEG (a joined panorama has no XMP), else None."""
    ext = os.path.splitext(path)[1].lower()
    side = os.path.splitext(path)[0] + ".xmp"
    if ext in (".jpg", ".jpeg"):
        with open(path, "rb") as f:
            data = f.read(256 * 1024)  # the APP segments come first
        try:
            for marker, start, end in _segments(data):
                body = data[start + 4:end]
                if marker == 0xE1 and body.startswith(XMP_HEADER):
                    pos = _from_xmp(body[len(XMP_HEADER):])
                    if pos:
                        return pos
        except (ValueError, struct.error):
            pass
    if os.path.isfile(side):
        with open(side, "rb") as f:
            try:
                pos = _from_xmp(f.read(64 * 1024))
            except ValueError:  # damaged sidecar: the EXIF may still have it
                pos = None
            if pos:
                return pos
    return exif.gps_position(data) if ext in (".jpg", ".jpeg") else None


# --- EXIF GPS IFD (added beside the XMP; many photo apps read GPS only from EXIF) -------------------------------
EXIF_HEADER = b"Exif\x00\x00"
TAG_GPS = 0x8825
_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}


def _rationals(values, den=1000000):
    return [(int(round(v * den)), den) for v in values]


def _dms(value):
    value = abs(value)
    d = int(value)
    m = int((value - d) * 60)
    sec = (value - d - m / 60) * 3600
    return [(d, 1), (m, 1), (int(round(sec * 10000)), 10000)]


def _gps_entries(pos, when):
    t = time.gmtime(when)
    e = [(0x0000, 1, bytes([2, 3, 0, 0])),
         (0x0001, 2, (b"N" if pos["lat"] >= 0 else b"S") + b"\x00"),
         (0x0002, 5, _dms(pos["lat"])),
         (0x0003, 2, (b"E" if pos["lon"] >= 0 else b"W") + b"\x00"),
         (0x0004, 5, _dms(pos["lon"]))]
    if pos.get("alt") is not None:
        e += [(0x0005, 1, bytes([0 if pos["alt"] >= 0 else 1])),
              (0x0006, 5, [(int(round(abs(pos["alt"]) * 10)), 10)])]
    e += [(0x0007, 5, [(t.tm_hour, 1), (t.tm_min, 1), (t.tm_sec, 1)]),
          (0x0012, 2, b"WGS-84\x00"),
          (0x001D, 2, time.strftime("%Y:%m:%d", t).encode() + b"\x00")]
    return e


def _pack_ifd(entries, base, bo):
    """IFD at TIFF offset `base`: (bytes). entries: (tag, type, value) with value bytes or list of rationals."""
    n = len(entries)
    head = struct.pack(bo + "H", n)
    data_off = base + 2 + 12 * n + 4
    body, data = b"", b""
    for tag, typ, val in entries:
        raw = val if isinstance(val, bytes) else b"".join(struct.pack(bo + "II", a, b) for a, b in val)
        count = len(raw) // _TYPE_SIZE[typ]
        if len(raw) <= 4:
            body += struct.pack(bo + "HHI", tag, typ, count) + raw.ljust(4, b"\x00")
        else:
            if (data_off + len(data)) % 2:
                data += b"\x00"
            body += struct.pack(bo + "HHII", tag, typ, count, data_off + len(data))
            data += raw
    return head + body + struct.pack(bo + "I", 0) + data


def add_exif_gps(data, pos, when=None):
    """JPEG with a GPS IFD in its EXIF. Nothing in the EXIF block moves (the maker note stays valid): a copy of
    IFD0 with the GPS pointer and the GPS IFD are appended at the end of the block. Unchanged if the picture has
    no EXIF, already has a GPS position (an empty GPS IFD as the E-M1 writes it is replaced), or the block would grow past 64 KB."""
    when = time.time() if when is None else when
    for marker, start, end in _segments(data):
        if marker != 0xE1 or data[start + 4:start + 10] != EXIF_HEADER:
            continue
        tiff = data[start + 10:end]
        bo = {b"II": "<", b"MM": ">"}.get(tiff[:2])
        if bo is None:
            return data
        ifd0 = struct.unpack(bo + "I", tiff[4:8])[0]
        n = struct.unpack(bo + "H", tiff[ifd0:ifd0 + 2])[0]
        raw_entries = [tiff[ifd0 + 2 + 12 * i:ifd0 + 14 + 12 * i] for i in range(n)]
        tags = [struct.unpack(bo + "H", e[:2])[0] for e in raw_entries]
        next_ifd = tiff[ifd0 + 2 + 12 * n:ifd0 + 6 + 12 * n]
        if TAG_GPS in tags:
            # The E-M1 writes an empty GPS IFD (version only): treat it as missing and point to a new one.
            i = tags.index(TAG_GPS)
            at = struct.unpack(bo + "I", raw_entries[i][8:12])[0]
            try:
                cnt = struct.unpack(bo + "H", tiff[at:at + 2])[0]
                have = {struct.unpack(bo + "H", tiff[at + 2 + 12 * k:at + 4 + 12 * k])[0] for k in range(cnt)}
            except struct.error:
                have = set()
            if 0x0002 in have:
                return data
            del raw_entries[i], tags[i]
            n -= 1
        new0 = len(tiff) + (len(tiff) % 2)
        gps_at = new0 + 2 + 12 * (n + 1) + 4
        entry = struct.pack(bo + "HHII", TAG_GPS, 4, 1, gps_at)
        pos_in = sum(1 for t in tags if t < TAG_GPS)
        raw_entries.insert(pos_in, entry)
        block = struct.pack(bo + "H", n + 1) + b"".join(raw_entries) + next_ifd
        gps = _pack_ifd(_gps_entries(pos, when), gps_at, bo)
        new_tiff = tiff[:4] + struct.pack(bo + "I", new0) + tiff[8:] + b"\x00" * (new0 - len(tiff)) + block + gps
        payload = EXIF_HEADER + new_tiff
        if len(payload) + 2 > 0xFFFF:
            return data
        seg = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
        return data[:start] + seg + data[end:]
    return data
