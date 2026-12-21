"""REQ-F33: reading the camera clock over USB, the base of the page's sync suggestion."""
import time
import unittest

from omcap import usb_camera


def cam(backend):
    c = object.__new__(usb_camera.UsbCamera)
    c._c = backend
    c._call = lambda f: f()
    return c


class Native:
    def get_prop_value(self, code):
        assert code == 0x5011
        return "20261221T222308"


class Widget:
    def get_value(self):
        return 1797888192


class Gphoto:
    def get_single_config(self, name):
        assert name == "datetime"
        return Widget()


class GetClock(unittest.TestCase):
    def test_native_string_is_local_time(self):
        self.assertEqual(cam(Native()).get_clock(), time.mktime((2026, 12, 21, 22, 23, 8, 0, 0, -1)))

    def test_libgphoto2_value_is_unix_time(self):
        self.assertEqual(cam(Gphoto()).get_clock(), 1797888192.0)


if __name__ == "__main__":
    unittest.main()
