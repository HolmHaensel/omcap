"""E-M1 Mark II over Wi-Fi: the property table only answers in REC mode, and the card error sentinel.

Both were found on the body on 2026-11-24 (reported by PR #6, not tested by us); the camera answers 520/1001 for
`get_camprop` while it is in playback, and 0xFFFFFFFF for `get_unusedcapacity` before the card is mounted.
"""
import unittest
from unittest import mock

from omcap.camera import Camera, CameraError, parse_capacity

PROPS_XML = (b'<?xml version="1.0"?><desclist><desc><propname>takemode</propname>'
             b'<attribute>getset</attribute><value>P</value><enum>P A S M</enum></desc></desclist>')


def camera(allow_write):
    return Camera(host="127.0.0.1", timeout=0.1, allow_write=allow_write)


class PropsOnlyInRecMode(unittest.TestCase):
    def test_read_only_says_how_to_get_the_settings(self):
        cam = camera(False)
        with mock.patch.object(cam, "get", side_effect=CameraError("get_camprop.cgi: 520", 520)):
            with self.assertRaises(CameraError) as ctx:
                cam.props()
        self.assertIn("shooting mode", str(ctx.exception))
        self.assertEqual(ctx.exception.code, 520)

    def test_never_switches_the_mode_by_itself(self):
        """Mark I also answers 520 in mode "shutter" or while writing: a read must not change the mode."""
        for allow in (False, True):
            for stage in (0, 1):
                cam = camera(allow)
                cam.stage = stage
                with mock.patch.object(cam, "get", side_effect=CameraError("get_camprop.cgi: 520", 520)), \
                        mock.patch.object(cam, "set_mode") as set_mode:
                    with self.assertRaises(CameraError):
                        cam.props()
                set_mode.assert_not_called()

    def test_other_errors_are_not_retried(self):
        cam = camera(True)
        with mock.patch.object(cam, "get", side_effect=CameraError("get_camprop.cgi: 404", 404)), \
                mock.patch.object(cam, "set_mode") as set_mode:
            with self.assertRaises(CameraError):
                cam.props()
        set_mode.assert_not_called()


class CardCapacity(unittest.TestCase):
    def test_error_sentinel_is_not_a_capacity(self):
        self.assertIsNone(parse_capacity("<unusedcapacity>4294967295</unusedcapacity>"))
        self.assertIsNone(parse_capacity("18446744073709551615"))

    def test_real_values_still_work(self):
        self.assertEqual(parse_capacity("<unusedcapacity>7000</unusedcapacity>"), 7000)
        self.assertEqual(parse_capacity("0"), 0)  # a full card is an answer, not an error


class DetectNameProbe(unittest.TestCase):
    """The libusb fallback claims the camera; off Windows it must never run (macOS: kills ptpcamerad every poll)."""

    def test_probe_is_windows_only(self):
        from types import SimpleNamespace
        from omcap import usb_camera, ptp

        no_cam = SimpleNamespace(count=lambda: 0)
        fake_gp = SimpleNamespace(Camera=SimpleNamespace(autodetect=lambda: no_cam))
        with mock.patch.object(usb_camera, "_gp", return_value=fake_gp), \
                mock.patch.object(ptp, "usb_model_name", return_value="E-M1MarkII") as probe:
            with mock.patch.object(usb_camera.os, "name", "posix"):
                self.assertIsNone(usb_camera.detect_name())
            probe.assert_not_called()
            with mock.patch.object(usb_camera.os, "name", "nt"):
                self.assertEqual(usb_camera.detect_name(), "E-M1MarkII")
            probe.assert_called_once()


class PtpHelpers(unittest.TestCase):
    def test_trim_jpeg_keeps_bare_and_trims_short_tail_only(self):
        from omcap.ptp import trim_jpeg
        bare = b"\xff\xd8" + b"x" * 100 + b"\xff\xd9"
        self.assertEqual(trim_jpeg(bare), bare)  # Mark I: unchanged
        self.assertEqual(trim_jpeg(bare + b"\0" * 130), bare)  # Mark II: appended block dropped
        cut = b"\xff\xd8" + b"x" * 50 + b"\xff\xd9" + b"y" * 5000  # cut-off frame with an early EOI
        self.assertEqual(trim_jpeg(cut), cut)

    def test_known_pids_have_mark_i_first_and_no_mass_storage(self):
        from omcap.ptp import KNOWN_PIDS
        self.assertEqual(KNOWN_PIDS[0], 0x0130)
        self.assertNotIn(0x012E, KNOWN_PIDS)


if __name__ == "__main__":
    unittest.main()
