#!/usr/bin/env python3
"""Measure one USB route to an Olympus E-M1 with the same steps, so routes can be compared (libusb now, WPD maybe).

Steps (stage 3 only with --liveview):
  1  open the route, GetDeviceInfo, GetStorageIDs        (reads; opens a PTP session)
  2  read the camera-control mode d052 (GetDevicePropValue)  (read)
  3  PC control on, live view for --seconds, count frames, check every frame is a complete JPEG,
     PC control off again                                  (CHANGES the camera state: PC control + live view;
                                                            no shutter, no setting is written except those two)

Never fires the shutter, never writes a picture setting. Stdlib only. Prints a report and, with --out,
saves the same as JSON. The report holds the model name, firmware version, OS and timings; it holds no serial
number and no path. Read this file before you run it.

Routes:
  libusb   the app's own PTP layer (omcap.ptp) over libusb. Run from the repository root:
           python tools/transport_bench.py --route libusb [--liveview] [--seconds 10] [--out result.json]
  wpd      Windows Portable Devices. NOT IMPLEMENTED YET: it needs development on a Windows PC with a camera.
           The Route interface below is what a WPD route has to provide.

On macOS the libusb route stops the system service ptpcamerad (as the app does). Close the Photos app first.
"""
import argparse
import json
import os
import platform
import sys
import time


class Route:
    """What a route has to offer. Every method may raise; run() records the error text instead of stopping."""
    name = "?"

    def open(self):
        raise NotImplementedError

    def device_info(self):
        """dict with at least "model" and "version"."""
        raise NotImplementedError

    def storage_ids(self):
        raise NotImplementedError

    def control_mode(self):
        """Value of d052 (1 = PC control, 2 = camera)."""
        raise NotImplementedError

    def pc_control(self, on):
        raise NotImplementedError

    def liveview_frame(self):
        """One live view JPEG as bytes (or None when the camera has none yet)."""
        raise NotImplementedError

    def close(self):
        raise NotImplementedError


class LibusbRoute(Route):
    name = "libusb"

    def __init__(self):
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from omcap import ptp  # the repository's own layer, imported only when this route is used
        self.ptp = ptp
        self.cam = None

    def open(self):
        self.cam = self.ptp.PtpCamera(self.ptp.UsbTransport())
        self.cam.open()

    def device_info(self):
        return self.cam.device_info()

    def storage_ids(self):
        return self.cam.storage_ids()

    def control_mode(self):
        return self.cam.prop_value(self.ptp.DPC_CONTROL_MODE, 4)

    def pc_control(self, on):
        return self.cam.pc_mode(on)

    def liveview_frame(self):
        return self.cam.liveview_frame()

    def close(self):
        if self.cam:
            self.cam.close()


class WpdRoute(Route):
    name = "wpd"

    def open(self):
        raise NotImplementedError("WPD route not written yet (needs a Windows PC with a camera to develop)")


ROUTES = {"libusb": LibusbRoute, "wpd": WpdRoute}


def _timed(report, key, fn):
    t0 = time.monotonic()
    try:
        value = fn()
        report[key] = {"ok": True, "s": round(time.monotonic() - t0, 3)}
        return value
    except Exception as e:  # noqa: BLE001 - the report must say what failed, whatever it was
        report[key] = {"ok": False, "s": round(time.monotonic() - t0, 3), "error": "%s: %s" % (type(e).__name__, e)}
        return None


def run(route, liveview=False, seconds=10.0, clock=time.monotonic):
    """Run the steps on `route` and return the report dict."""
    report = {"route": route.name, "os": platform.platform(), "python": platform.python_version(),
              "liveview_tested": bool(liveview)}
    if _timed(report, "open", route.open) is None and not report["open"]["ok"]:
        return report
    try:
        info = _timed(report, "device_info", route.device_info)
        if info:
            report["model"], report["firmware"] = info.get("model"), info.get("version")
        ids = _timed(report, "storage_ids", route.storage_ids)
        report["storage_count"] = None if ids is None else len(ids)
        mode = _timed(report, "control_mode", route.control_mode)
        report["control_mode_value"] = mode
        if liveview:
            if _timed(report, "pc_control_on", lambda: route.pc_control(True)):
                frames, bad, sizes, errors = 0, 0, [], 0
                t0 = clock()
                first = None
                try:
                    while clock() - t0 < seconds:
                        try:
                            data = route.liveview_frame()
                        except Exception:  # noqa: BLE001
                            errors += 1
                            if errors > 20:
                                break
                            continue
                        if not data:
                            continue
                        if first is None:
                            first = clock() - t0
                        frames += 1
                        sizes.append(len(data))
                        if data[:2] != b"\xff\xd8" or data[-2:] != b"\xff\xd9":
                            bad += 1
                finally:
                    elapsed = clock() - t0
                    _timed(report, "pc_control_off", lambda: route.pc_control(False))
                report["liveview"] = {"seconds": round(elapsed, 2), "frames": frames, "incomplete": bad,
                                      "errors": errors, "fps": round(frames / elapsed, 1) if elapsed else None,
                                      "first_frame_s": None if first is None else round(first, 3),
                                      "bytes_min": min(sizes) if sizes else None,
                                      "bytes_max": max(sizes) if sizes else None}
    finally:
        _timed(report, "close", route.close)
    return report


def text(report):
    lines = ["route %s on %s (Python %s)" % (report["route"], report["os"], report["python"])]
    for key in ("open", "device_info", "storage_ids", "control_mode", "pc_control_on", "pc_control_off", "close"):
        if key in report:
            r = report[key]
            lines.append("  %-14s %s  %.2f s%s" % (key, "ok  " if r["ok"] else "FAIL", r["s"],
                                                   "" if r["ok"] else "  " + r["error"]))
    if "model" in report:
        lines.append("  camera         %s, firmware %s" % (report["model"], report["firmware"]))
    if "liveview" in report:
        lv = report["liveview"]
        lines.append("  live view      %s frames in %s s = %s fps, %s incomplete, %s errors, first frame %s s, "
                     "%s-%s bytes" % (lv["frames"], lv["seconds"], lv["fps"], lv["incomplete"], lv["errors"],
                                      lv["first_frame_s"], lv["bytes_min"], lv["bytes_max"]))
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--route", choices=sorted(ROUTES), required=True)
    p.add_argument("--liveview", action="store_true",
                   help="also run stage 3 (PC control on, live view, PC control off again): changes the camera state")
    p.add_argument("--seconds", type=float, default=10.0, help="live view duration (default 10)")
    p.add_argument("--out", help="also save the report as JSON to this file")
    a = p.parse_args(argv)
    try:
        route = ROUTES[a.route]()
    except Exception as e:  # noqa: BLE001
        print("route %s not available: %s" % (a.route, e))
        return 2
    report = run(route, a.liveview, a.seconds)
    print(text(report))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
    return 0 if report.get("open", {}).get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
