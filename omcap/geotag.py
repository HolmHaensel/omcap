"""GPS position into the copies saved on the computer (REQ-F67 variant B). Never writes to the camera.

The page sends the browser's position (/api/position); every picture saved while it is fresh gets it as XMP:
a JPEG gets an XMP APP1 segment (only if it has none yet), a raw file a sidecar NAME.xmp next to it.
Lightroom, darktable, digiKam and exiftool read the exif:GPS* tags of XMP.
"""
import os
import struct
import time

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
