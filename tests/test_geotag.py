"""GPS position into saved copies (REQ-F67 variant B): XMP in JPEG, sidecar for ORF, never the camera."""
import os
import tempfile
import unittest

from omcap import geotag

FRAME = os.path.join(os.path.dirname(__file__), "..", "omcap", "data", "sim_frame.jpg")
POS = {"lat": 52.516275, "lon": -13.377704, "alt": 34.5, "accuracy": 8.0}


class Geotag(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def _jpg(self):
        p = os.path.join(self.dir, "P1010001.JPG")
        with open(FRAME, "rb") as f, open(p, "wb") as g:
            g.write(f.read())
        return p

    def test_coordinates_in_xmp_format(self):
        pkt = geotag.xmp_packet(POS, when=0).decode()
        self.assertIn('exif:GPSLatitude="52,30.976500N"', pkt)
        self.assertIn('exif:GPSLongitude="13,22.662240W"', pkt)
        self.assertIn('exif:GPSAltitude="345/10"', pkt)
        self.assertIn('exif:GPSTimeStamp="1970-01-01T00:00:00Z"', pkt)

    def test_jpeg_gets_one_xmp_segment_and_stays_a_jpeg(self):
        p = self._jpg()
        size = os.path.getsize(p)
        self.assertEqual(geotag.tag_file(p, POS), p)
        with open(p, "rb") as f:
            data = f.read()
        self.assertEqual(data[:2], b"\xff\xd8")
        self.assertEqual(data.count(geotag.XMP_HEADER), 1)
        self.assertTrue(data.endswith(b"\xff\xd9"))
        self.assertGreater(len(data), size)
        segs = [m for m, _, _ in geotag._segments(data)]
        self.assertIn(0xE1, segs)
        self.assertIsNone(geotag.tag_file(p, POS))  # second time: unchanged
        with open(p, "rb") as f:
            self.assertEqual(f.read(), data)

    def test_raw_gets_sidecar_and_never_overwrites_one(self):
        p = os.path.join(self.dir, "P1010001.ORF")
        open(p, "wb").close()
        side = geotag.tag_file(p, POS)
        self.assertEqual(side, os.path.join(self.dir, "P1010001.xmp"))
        with open(side, "rb") as f:
            self.assertIn(b"GPSLatitude", f.read())
        with open(side, "w") as f:
            f.write("mine")
        self.assertIsNone(geotag.tag_file(p, POS))
        with open(side) as f:
            self.assertEqual(f.read(), "mine")

    def test_position_only_when_enabled_and_fresh(self):
        pos = geotag.Position()
        pos.update(1, 2, now=1000)
        self.assertIsNone(pos.fresh(now=1001))  # off
        pos.enabled = True
        self.assertEqual(pos.fresh(now=1001)["lat"], 1.0)
        self.assertIsNone(pos.fresh(now=1000 + geotag.MAX_AGE + 1))
        with self.assertRaises(ValueError):
            pos.update(91, 0)


if __name__ == "__main__":
    unittest.main()


def _exif_jpeg(bo="<"):
    """Tiny JPEG with an EXIF block: IFD0 (Make, ExifIFD pointer) and an Exif IFD whose data sits behind IFD0."""
    import struct
    make = b"OLYMPUS\x00"
    ifd0 = 8
    exif_ifd = ifd0 + 2 + 12 * 2 + 4
    make_at = exif_ifd + 2 + 12 + 4
    tiff = (b"II*\x00" if bo == "<" else b"MM\x00*") + struct.pack(bo + "I", ifd0)
    tiff += struct.pack(bo + "H", 2) + struct.pack(bo + "HHII", 0x010F, 2, len(make), make_at)
    tiff += struct.pack(bo + "HHII", 0x8769, 4, 1, exif_ifd) + struct.pack(bo + "I", 0)
    tiff += struct.pack(bo + "H", 1) + struct.pack(bo + "HHI", 0x927C, 7, 4) + b"MNOT" + struct.pack(bo + "I", 0)
    tiff += make
    payload = b"Exif\x00\x00" + tiff
    app1 = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    return b"\xff\xd8" + app1 + b"\xff\xda\x00\x02" + b"\x00" * 10 + b"\xff\xd9", tiff


class ExifGps(unittest.TestCase):
    def _read(self, data):
        import struct
        for marker, start, end in geotag._segments(data):
            if marker == 0xE1 and data[start + 4:start + 10] == geotag.EXIF_HEADER:
                t = data[start + 10:end]
                bo = "<" if t[:2] == b"II" else ">"
                off = struct.unpack(bo + "I", t[4:8])[0]
                n = struct.unpack(bo + "H", t[off:off + 2])[0]
                ents = {}
                for i in range(n):
                    tag, typ, cnt, val = struct.unpack(bo + "HHII", t[off + 2 + 12 * i:off + 14 + 12 * i])
                    ents[tag] = val
                return t, bo, ents

    def test_gps_ifd_added_without_moving_old_data(self):
        import struct
        for bo in ("<", ">"):
            data, tiff = _exif_jpeg(bo)
            out = geotag.add_exif_gps(data, POS, when=0)
            t, bo2, ents = self._read(out)
            self.assertEqual(sorted(ents), [0x010F, 0x8769, 0x8825])
            self.assertEqual(t[8:len(tiff)], tiff[8:])  # old IFD0, Exif IFD, maker note untouched
            g = ents[0x8825]
            n = struct.unpack(bo + "H", t[g:g + 2])[0]
            tags = [struct.unpack(bo + "H", t[g + 2 + 12 * i:g + 4 + 12 * i])[0] for i in range(n)]
            self.assertEqual(tags, [0, 1, 2, 3, 4, 5, 6, 7, 0x12, 0x1D])
            lat_off = struct.unpack(bo + "I", t[g + 2 + 12 * 2 + 8:g + 2 + 12 * 2 + 12])[0]
            d, dd, m, md, s, sd = struct.unpack(bo + "6I", t[lat_off:lat_off + 24])
            self.assertAlmostEqual(d / dd + m / md / 60 + s / sd / 3600, POS["lat"], places=5)
            self.assertIs(geotag.add_exif_gps(out, POS), out)  # GPS already there

    def test_empty_camera_gps_ifd_is_replaced(self):
        """The E-M1 writes a GPS IFD with only GPSVersionID: it gets a real one, old data stays in place."""
        import struct
        for bo in ("<", ">"):
            make = b"OLYMPUS\x00"
            ifd0 = 8
            gps0 = ifd0 + 2 + 12 * 2 + 4
            make_at = gps0 + 2 + 12 + 4
            tiff = (b"II*\x00" if bo == "<" else b"MM\x00*") + struct.pack(bo + "I", ifd0)
            tiff += struct.pack(bo + "H", 2) + struct.pack(bo + "HHII", 0x010F, 2, len(make), make_at)
            tiff += struct.pack(bo + "HHII", 0x8825, 4, 1, gps0) + struct.pack(bo + "I", 0)
            tiff += struct.pack(bo + "H", 1) + struct.pack(bo + "HHI", 0, 1, 4) + bytes([2, 3, 0, 0])
            tiff += struct.pack(bo + "I", 0) + make
            payload = b"Exif\x00\x00" + tiff
            data = b"\xff\xd8\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload + b"\xff\xd9"
            out = geotag.add_exif_gps(data, POS, when=0)
            t, _, ents = self._read(out)
            self.assertEqual(sorted(ents), [0x010F, 0x8825])
            self.assertEqual(t[8:len(tiff)], tiff[8:])
            g = ents[0x8825]
            self.assertNotEqual(g, gps0)
            n = struct.unpack(bo + "H", t[g:g + 2])[0]
            self.assertGreater(n, 5)
            self.assertIs(geotag.add_exif_gps(out, POS), out)

    def test_no_exif_unchanged(self):
        with open(FRAME, "rb") as f:
            data = f.read()
        self.assertIs(geotag.add_exif_gps(data, POS), data)

    def test_read_position_from_exif_only(self):  # a joined panorama has the EXIF of its first picture, no XMP
        p = os.path.join(tempfile.mkdtemp(), "PANO.jpg")
        for pos in (POS, {"lat": -33.5, "lon": -70.25, "alt": -12.0}):
            data = geotag.add_exif_gps(_exif_jpeg()[0], pos)
            self.assertNotIn(geotag.XMP_HEADER, data)
            with open(p, "wb") as f:
                f.write(data)
            got = geotag.read_position(p)
            self.assertAlmostEqual(got["lat"], pos["lat"], places=5)
            self.assertAlmostEqual(got["lon"], pos["lon"], places=5)
            if pos.get("alt") is not None:
                self.assertAlmostEqual(got["alt"], pos["alt"], places=1)

    def test_read_position_back(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "P1.JPG")
        data, _ = _exif_jpeg()
        with open(p, "wb") as f:
            f.write(data)
        geotag.tag_file(p, POS)
        got = geotag.read_position(p)
        self.assertAlmostEqual(got["lat"], POS["lat"], places=5)
        self.assertAlmostEqual(got["lon"], POS["lon"], places=5)
