"""Offline tests for helper scripts in tools/ (usb_props.py and transport_bench.py)."""
import importlib.util
import os
import unittest

_TOOLS_DIR = os.path.join(os.path.dirname(__file__), "..", "tools")


def _load_tool(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_TOOLS_DIR, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


usb_props = _load_tool("usb_props")
bench = _load_tool("transport_bench")

SAMPLE_SUMMARY = """Properties des Geräts:
Batterie Ladezustand      (5001 ro u8 ): Range [1 - 100, step 1] value: 80% (80)
  Seriennummer: XYZ1234567
[Unknown Property]        (d00c rw u16): Enumeration [33024,33025,33027,33026] value: 33024
[Unknown Property]        (d405 ro [u8 ]): a[71680] 0,0,1,0
[Unknown Property]        (d406 rw str): 'Windows/6.0'
"""


class UsbPropsParse(unittest.TestCase):
    """USB value listener: read and compare the summary (no camera)."""

    def test_fields_and_no_serial(self):
        p = usb_props.parse_summary(SAMPLE_SUMMARY)
        self.assertEqual(set(p), {"5001", "d00c", "d405", "d406"})
        self.assertEqual(p["d00c"]["value"], "33024")
        self.assertEqual(p["d405"]["value"], "(array)")
        self.assertNotIn("XYZ1234567", str(p))

    def test_diff(self):
        a = usb_props.parse_summary(SAMPLE_SUMMARY)
        b = usb_props.parse_summary(SAMPLE_SUMMARY.replace("value: 33024", "value: 33025"))
        rows = usb_props.diff(a, b)
        self.assertEqual([(r[0], r[2], r[3]) for r in rows], [("d00c", "33024", "33025")])


JPEG = b"\xff\xd8" + b"x" * 2000 + b"\xff\xd9"


class FakeRoute(bench.Route):
    name = "fake"

    def __init__(self, frames=None, fail=None):
        self.frames, self.fail, self.calls = list(frames or []), fail, []

    def _do(self, what):
        self.calls.append(what)
        if self.fail == what:
            raise RuntimeError("boom " + what)

    def open(self):
        self._do("open")

    def device_info(self):
        self._do("device_info")
        return {"model": "E-M1", "version": "4.6"}

    def storage_ids(self):
        self._do("storage_ids")
        return [0x10001]

    def control_mode(self):
        self._do("control_mode")
        return 2

    def pc_control(self, on):
        self._do("pc_on" if on else "pc_off")
        return True

    def liveview_frame(self):
        self._do("frame")
        return self.frames.pop(0) if self.frames else JPEG

    def close(self):
        self._do("close")


class _Clock:
    """Each call advances 0.1 s: 10 frames per simulated second."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.1
        return self.t


class TransportBench(unittest.TestCase):
    """tools/transport_bench.py with a fake route: no camera, no USB."""

    def test_read_only_run_never_touches_pc_control_or_live_view(self):
        r = FakeRoute()
        rep = bench.run(r, liveview=False)
        self.assertEqual(r.calls, ["open", "device_info", "storage_ids", "control_mode", "close"])
        self.assertEqual((rep["model"], rep["firmware"], rep["control_mode_value"]), ("E-M1", "4.6", 2))
        self.assertNotIn("liveview", rep)

    def test_live_view_counts_frames_and_flags_incomplete_ones(self):
        r = FakeRoute(frames=[JPEG, b"\xff\xd8" + b"y" * 3000])  # second one is cut off
        rep = bench.run(r, liveview=True, seconds=1.0, clock=_Clock())
        lv = rep["liveview"]
        self.assertGreater(lv["frames"], 2)
        self.assertEqual(lv["incomplete"], 1)
        self.assertEqual(r.calls[-2:], ["pc_off", "close"])  # PC control is always given back

    def test_pc_control_is_released_when_live_view_fails(self):
        r = FakeRoute(fail="frame")
        rep = bench.run(r, liveview=True, seconds=1.0, clock=_Clock())
        self.assertGreater(rep["liveview"]["errors"], 0)
        self.assertIn("pc_off", r.calls)
        self.assertEqual(r.calls[-1], "close")

    def test_open_failure_is_reported_not_raised(self):
        rep = bench.run(FakeRoute(fail="open"))
        self.assertFalse(rep["open"]["ok"])
        self.assertIn("boom open", rep["open"]["error"])

    def test_report_has_no_serial_number_field(self):
        self.assertNotIn("serial", " ".join(bench.run(FakeRoute()).keys()).lower())

    def test_wpd_route_is_not_implemented_and_says_so(self):
        rep = bench.run(bench.WpdRoute())
        self.assertFalse(rep["open"]["ok"])
        self.assertIn("not written yet", rep["open"]["error"])


if __name__ == "__main__":
    unittest.main()
