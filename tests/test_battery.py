"""Offline tests for USB d0de battery voltage & percent model (REQ-F19)."""
import types
import unittest

from omcap import battery, camera, server, usb_camera


class BatteryCurveAndModel(unittest.TestCase):
    def test_counts_range_and_stock_rejection(self):
        self.assertIsNone(battery.counts_from_d0de(None))
        self.assertIsNone(battery.counts_from_d0de(0))       # stock firmware
        self.assertIsNone(battery.counts_from_d0de(2399))
        self.assertIsNone(battery.counts_from_d0de(3801))
        self.assertIsNone(battery.counts_from_d0de(True))
        self.assertIsNone(battery.counts_from_d0de("bad"))
        self.assertEqual(battery.counts_from_d0de(2400), 2400)
        self.assertEqual(battery.counts_from_d0de(3510), 3510)
        self.assertEqual(battery.counts_from_d0de(3800), 3800)

    def test_calibration_and_piecewise_2s_curve(self):
        # Observed body-2 calibration points (2026-12-16): V ~= d0de * 0.002445
        self.assertAlmostEqual(battery.volts_from_counts(3590), 8.77755, places=3)
        self.assertAlmostEqual(battery.volts_from_counts(2860), 6.9927, places=3)
        self.assertEqual(battery.soc_permille(7000), 0)
        self.assertEqual(battery.soc_permille(6500), 0)
        self.assertEqual(battery.soc_permille(8700), 1000)
        self.assertEqual(battery.soc_permille(9000), 1000)
        # Piecewise (non-linear): midpoint 7850 mV is above linear 50 % because of Li-ion plateau
        mid = battery.soc_permille(7850)
        self.assertGreater(mid, 500)
        self.assertLess(mid, 600)
        # Monotonically non-decreasing across the full pack range
        vals = [battery.soc_permille(mv) for mv in range(6900, 8801, 50)]
        self.assertEqual(vals, sorted(vals))

    def test_stability_gate_and_stock_fallback(self):
        m = battery.BatteryModel(min_stable=2)
        self.assertIsNone(m.add(0))           # stock firmware
        self.assertFalse(m.confirmed)
        self.assertIsNone(m.add(3510))        # 1st plausible read: not yet confirmed
        self.assertFalse(m.confirmed)
        self.assertIsNone(m.add(3200))        # jump > MAX_STEP (310 > 120): unstable, resets streak
        self.assertFalse(m.confirmed)
        res = m.add(3210)                     # 2nd consecutive stable read (jump 10 <= 120): confirmed
        self.assertTrue(m.confirmed)
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["volts"], round(3210 * 0.002445, 2), places=2)
        self.assertGreaterEqual(res["pct"], 0)
        self.assertLessEqual(res["pct"], 100)
        # Out-of-range reading returns None cleanly
        self.assertIsNone(m.add(0))

    def test_median_spike_rejection_and_hysteresis(self):
        m = battery.BatteryModel(min_stable=1)
        first = m.add(3256)  # ~7.96 V
        for _ in range(4):
            m.add(3256)
        # Single transient spike (e.g. non-atomic read or brief sag) is rejected by median-of-5
        after_spike = m.add(2500)
        self.assertEqual(after_spike["pct"], first["pct"])
        # Tiny +-1 count oscillation does not jitter the displayed integer (1 % hysteresis)
        p0 = m.add(3256)["pct"]
        for raw in (3257, 3255, 3257, 3255, 3256):
            self.assertEqual(m.add(raw)["pct"], p0)


class PublicEntryAndFallback(unittest.TestCase):
    def setUp(self):
        self._orig_cam = server.cam
        self._orig_dev = dict(server.device)
        server.batt_model.reset()
        server.device.update(at=0.0, card=None, battery=None, battery_fine=None)

    def tearDown(self):
        server.cam = self._orig_cam
        server.device.clear()
        server.device.update(self._orig_dev)
        server.batt_model.reset()

    def _fake_usb_cam(self, raw_seq, coarse=100):
        it = iter(raw_seq)
        c = types.SimpleNamespace(
            stage=0,
            _vbat_d0de_active=False,
            free_bytes=lambda: 8_000_000_000,
            battery=lambda: coarse,
            battery_raw=lambda: next(it, None),
        )
        return c

    def test_device_status_patched_usb_returns_fine_and_sets_flag(self):
        cam = self._fake_usb_cam([3510, 3512, 3511], coarse=100)
        server.cam = cam
        out = server.device_status(force=True)
        self.assertEqual(out["battery"], 100)
        self.assertIsNotNone(out["battery_fine"])
        self.assertGreaterEqual(out["battery_fine"]["pct"], 90)
        self.assertAlmostEqual(out["battery_fine"]["volts"], 8.58, delta=0.05)
        self.assertTrue(cam._vbat_d0de_active)

    def test_device_status_stock_usb_fallback(self):
        cam = self._fake_usb_cam([None, None], coarse=100)
        server.cam = cam
        out = server.device_status(force=True)
        self.assertEqual(out["battery"], 100)
        self.assertIsNone(out["battery_fine"])
        self.assertFalse(cam._vbat_d0de_active)

    def test_wifi_camera_has_no_d0de_counterpart(self):
        wifi = camera.Camera.__new__(camera.Camera)
        self.assertIsNone(wifi.battery())
        self.assertIsNone(wifi.battery_raw())


class DirectEventGuard(unittest.TestCase):
    def _bare_usb(self, patched):
        u = usb_camera.UsbCamera.__new__(usb_camera.UsbCamera)
        u.gp = types.SimpleNamespace(GP_EVENT_FILE_ADDED=1, GP_EVENT_UNKNOWN=2)
        u._event_log = []
        u._new_files = []
        u._pending = []
        u._direct_hit = False
        u._vbat_d0de_active = patched
        return u

    def test_d0de_drift_does_not_trigger_direct_store_when_patched(self):
        u = self._bare_usb(patched=True)
        u._on_event(u.gp.GP_EVENT_UNKNOWN, "PTP Property d0de changed", shot=True)
        self.assertFalse(u._direct_hit)
        self.assertIsNone(u._direct_event_re().search("PTP Property d0de changed"))
        # Real direct-store event 0xC004 still triggers normally
        u._on_event(u.gp.GP_EVENT_UNKNOWN, "PTP Event c004, Param1 00000001", shot=True)
        self.assertTrue(u._direct_hit)

    def test_d0de_still_triggers_direct_store_on_stock(self):
        u = self._bare_usb(patched=False)
        u._on_event(u.gp.GP_EVENT_UNKNOWN, "PTP Property d0de changed", shot=True)
        self.assertTrue(u._direct_hit)


if __name__ == "__main__":
    unittest.main()
