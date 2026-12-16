"""Offline tests for USB d0de battery voltage & percent model (REQ-F19)."""
import json
import os
import re
import shutil
import subprocess
import types
import unittest
from pathlib import Path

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

    def test_guard_armed_at_usb_connect_without_device_poll(self):
        # Simulates UsbCamera._open() -> _probe_vbat_d0de() on a patched body before any /api/device poll
        reads = iter([3185, 3186])
        u = self._bare_usb(patched=False)
        u._c = types.SimpleNamespace(get_prop_value=lambda code: next(reads) if code == 0xD0DE else 0)
        u._probe_vbat_d0de()
        self.assertTrue(u._vbat_d0de_active)
        # Immediate shot right after connect ignores d0de drift, still accepts c004
        u._on_event(u.gp.GP_EVENT_UNKNOWN, "PTP Property d0de changed", shot=True)
        self.assertFalse(u._direct_hit)
        u._on_event(u.gp.GP_EVENT_UNKNOWN, "PTP Event c004, Param1 00000001", shot=True)
        self.assertTrue(u._direct_hit)

    def test_connect_probe_on_stock_leaves_guard_off_after_one_read(self):
        calls = []
        u = self._bare_usb(patched=False)
        u._c = types.SimpleNamespace(get_prop_value=lambda code: (calls.append(code), 0)[1])
        u._probe_vbat_d0de()
        self.assertFalse(u._vbat_d0de_active)
        self.assertEqual(calls, [0xD0DE])


class BatteryUiView(unittest.TestCase):
    def test_thresholds_stock_states_and_no_rough_text(self):
        html = Path(__file__).resolve().parent.parent.joinpath("omcap/web/index.html").read_text(encoding="utf-8")
        self.assertNotIn("Battery: high (rough)", html)
        self.assertNotIn("Battery: half or less (rough)", html)
        node = shutil.which("node") or ("/opt/homebrew/bin/node" if os.path.exists("/opt/homebrew/bin/node") else None)
        if not node:
            self.skipTest("node not installed")
        # Extract I18N.en battery keys and batteryView() directly from index.html
        m_fn = re.search(r"function batteryView\(b,bf\)\{.*?\n\}", html, re.S)
        self.assertIsNotNone(m_fn)
        m_i18n = {k: v for k, v in re.findall(r'"(status\.battery[^"]+)":\s*"([^"]+)"', html)}
        self.assertIn("status.batteryPct", m_i18n)
        self.assertIn("status.batteryFineTitle", m_i18n)
        js = (
            f"const T = {json.dumps(m_i18n)};\n"
            "function tr(k, p) { let s = T[k] || k; if (p) for (const [a,v] of Object.entries(p)) s = s.replace('{'+a+'}', v); return s; }\n"
            + m_fn.group(0) + "\n"
            "console.log(JSON.stringify({\n"
            "  fine47: batteryView(100, {pct: 47, volts: 7.74}),\n"
            "  fine20: batteryView(100, {pct: 20, volts: 7.52}),\n"
            "  fine19: batteryView(50, {pct: 19, volts: 7.50}),\n"
            "  fine10: batteryView(50, {pct: 10, volts: 7.40}),\n"
            "  fine9:  batteryView(50, {pct: 9, volts: 7.35}),\n"
            "  stockFull: batteryView(100, null),\n"
            "  stockHalf: batteryView(50, null),\n"
            "  stockLow:  batteryView(1, null),\n"
            "  wifiNone:  batteryView(null, null),\n"
            "}));\n"
        )
        r = subprocess.run([node, "-e", js], capture_output=True, text=True, check=True)
        out = json.loads(r.stdout)
        # Fine: >=20 neutral, 10..19 orange (warn), <10 red (low); volts only in tooltip
        self.assertEqual(out["fine47"]["tone"], "ok")
        self.assertEqual(out["fine47"]["label"], "47 %")
        self.assertNotIn("V", out["fine47"]["label"])
        self.assertIn("7.74 V", out["fine47"]["title"])
        self.assertIn("grip first", out["fine47"]["title"])
        self.assertEqual(out["fine20"]["tone"], "ok")
        self.assertEqual(out["fine19"]["tone"], "warn")
        self.assertEqual(out["fine10"]["tone"], "warn")
        self.assertEqual(out["fine9"]["tone"], "low")
        # Stock: full / half / low icon, no percent
        self.assertEqual((out["stockFull"]["fill"], out["stockFull"]["tone"], out["stockFull"]["label"]), (1, "ok", ""))
        self.assertEqual((out["stockHalf"]["fill"], out["stockHalf"]["tone"], out["stockHalf"]["label"]), (0.5, "ok", ""))
        self.assertEqual((out["stockLow"]["fill"], out["stockLow"]["tone"], out["stockLow"]["label"]), (0.15, "low", ""))
        self.assertIsNone(out["wifiNone"])


if __name__ == "__main__":
    unittest.main()
