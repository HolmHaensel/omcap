"""USB white balance and flash settings that depend on the WB preset or flash mode (no camera)."""
import unittest

from omcap import mcp_server, usb_camera
from tests.test_usb_movie_settings import _make_usb_cam

SHIFT = [str(n) for n in range(-7, 8)]
COMP = ["-700", "-300", "0", "300", "700"]
POWER = ["-1", "655373", "65538", "65539", "65600"]


def _cam(wb="2", flash="3", allow_write=True):
    """d01e as over USB: 1 AUTO, 2 5300K, 3 7500K, 4 6000K, 13 CWB."""
    widgets = {
        "whitebalance": (wb, ["1", "2", "3", "4", "13"], False),
        "d01e": (wb, ["1", "2", "3", "4", "13"], False),
        "d005": (flash, ["1", "2", "3", "32784", "40960"], False),
        "d00e": ("5400", ["2000", "5400", "14000"], False),
        "d00f": ("-700", COMP, False),
        "d01f": ("1", ["1", "2"], False),
        "d031": ("0", SHIFT, False),
        "d032": ("0", SHIFT, False),
        "d033": ("-3", SHIFT, False),
        "d034": ("2", SHIFT, False),
        "d037": ("0", SHIFT, False),
        "d038": ("0", SHIFT, False),
        "d04c": ("65538", POWER, False),
    }
    return _make_usb_cam(widgets, allow_write=allow_write)


class DependentProps(unittest.TestCase):
    def test_5300k_fill_in(self):
        p = _cam().props()
        self.assertEqual(p["wbshiftab"]["value"], "-3")
        self.assertEqual(p["wbshiftab"]["names"]["-3"], "-3")
        self.assertEqual(p["wbshiftgm"]["names"]["2"], "+2")
        self.assertEqual(p["flashcomp"]["names"]["-700"], "-0.7")
        for absent in ("wbkelvin", "wbkeepwarm", "flashpower"):
            self.assertNotIn(absent, p)

    def test_auto_has_keep_warm(self):
        p = _cam(wb="1").props()
        self.assertEqual(p["wbkeepwarm"]["names"], {"1": "On", "2": "Off"})
        self.assertNotIn("wbkelvin", p)

    def test_cwb_has_kelvin_and_no_compensation(self):
        p = _cam(wb="13").props()
        self.assertEqual(p["wbkelvin"]["names"]["5400"], "5400K")
        self.assertNotIn("wbshiftab", p)
        self.assertNotIn("wbkeepwarm", p)

    def test_manual_flash_has_power_instead_of_intensity(self):
        p = _cam(flash="40960").props()
        self.assertNotIn("flashcomp", p)
        self.assertEqual(p["flashpower"]["names"], {"-1": "Full", "655373": "1/1.3", "65538": "1/2",
                                                    "65539": "1/3", "65600": "1/64"})
        self.assertEqual(p["flashpower"]["value"], "65538")
        self.assertEqual(p["flashmode"]["names"]["40960"], "Manual")
        self.assertEqual(p["flashmode"]["names"]["32784"], "Red-eye reduction")

    def test_flash_off_hides_both(self):
        p = _cam(flash="2").props()
        self.assertNotIn("flashcomp", p)
        self.assertNotIn("flashpower", p)

    def test_body_without_the_codes_keeps_the_panel(self):
        p = _make_usb_cam().props()
        for prop in usb_camera.DEPENDENT_PROPS:
            self.assertNotIn(prop, p)
        self.assertIn("flashmode", p)

    def test_unconfirmed_preset_is_read_only(self):
        cam = _cam(wb="4")
        self.assertFalse(cam.props()["wbshiftab"]["writable"])
        with self.assertRaises(usb_camera.CameraError):
            cam.set_prop("wbshiftab", "1")
        self.assertEqual(cam._c.writes, [])

    def test_codes_of_the_confirmed_presets(self):
        self.assertEqual([usb_camera.WB_SHIFT_CODES[n] for n in ("1", "2", "3", "8", "12")],
                         ["d031", "d033", "d035", "d03f", "d047"])

    def test_narrowed_descriptor_still_offers_the_full_compensation_range(self):
        cam = _cam()
        cam._c.widgets["d033"]._choices = ["0"]
        cam.set_prop("wbshiftab", "4")
        self.assertEqual(cam._c.writes, [("d033", "4")])

    def test_write_goes_to_the_code_of_the_current_preset(self):
        cam = _cam()
        cam.set_prop("wbshiftgm", "5")
        cam.set_prop("flashcomp", "300")
        self.assertEqual(cam._c.writes, [("d034", "5"), ("d00f", "300")])

    def test_write_refused_outside_its_mode_or_list(self):
        cam = _cam()
        for prop, value in (("wbkelvin", "5400"), ("flashpower", "65538"), ("wbshiftab", "9")):
            with self.assertRaises(usb_camera.CameraError):
                cam.set_prop(prop, value)
        self.assertEqual(cam._c.writes, [])

    def test_write_needs_allow_write(self):
        cam = _cam(allow_write=False)
        with self.assertRaises(usb_camera.WriteBlocked):
            cam.set_prop("wbshiftab", "1")
        self.assertEqual(cam._c.writes, [])


class McpPlan(unittest.TestCase):
    PROPS = {
        "takemode": {"value": "M", "writable": False, "enum": []},
        "wbvalue": {"value": "18", "writable": True, "enum": ["0", "18", "512"], "names": {"0": "AUTO"}},
        "wbshiftab": {"value": "-3", "writable": True, "enum": ["-3", "0", "3"], "names": {}},
    }

    def _plan(self, wanted):
        return mcp_server._plan_settings({"type": "usb"}, self.PROPS, wanted)

    def test_dependents_wait_for_the_new_preset(self):
        for wanted in ({"wbvalue": "AUTO", "wbshiftab": "0"}, {"wbvalue": "512", "wbkelvin": "5400"}):
            changes, unchanged, _, invalid, pending = self._plan(wanted)
            self.assertEqual([c["prop"] for c in changes], ["wbvalue"])
            self.assertEqual((unchanged, invalid), ([], []))
            self.assertEqual(len(pending), 1)

    def test_unchanged_parent_plans_the_dependent_at_once(self):
        changes, _, _, invalid, pending = self._plan({"wbvalue": "18", "wbshiftab": "3"})
        self.assertEqual([c["prop"] for c in changes], ["wbshiftab"])
        self.assertEqual((invalid, pending), ([], []))


if __name__ == "__main__":
    unittest.main()
