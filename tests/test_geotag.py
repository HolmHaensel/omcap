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
