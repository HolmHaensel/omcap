// Unified Control Panel V1.1: pure placement and role logic (no DOM). Run: node --test tests/ds
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ValueState, stopsFor } from "../../omcap/web/ds/precision.js";
import { qcpSlots, valueRole, createDriveTimer, densityFor } from "../../omcap/web/ds/panel.js";

const FX = JSON.parse(readFileSync(new URL("../../omcap/web/ds/fixtures/em1-capabilities-sample.json", import.meta.url)));

test("mode-aware QCP positions come from the body's capabilities (E-M1 Mark I)", () => {
  assert.deepEqual(qcpSlots(FX.modes.P), ["ev", null, "iso", "wb"]);          // P: second position stays free
  assert.deepEqual(qcpSlots(FX.modes.A), ["aperture", "ev", "iso", "wb"]);
  assert.deepEqual(qcpSlots(FX.modes.S), ["shutter", "ev", "iso", "wb"]);
  assert.deepEqual(qcpSlots(FX.modes.M), ["aperture", "shutter", "iso", "wb"]);
});

test("QCP positions are not hard-coded per mode: another body's capabilities give its own layout", () => {
  // e.g. a body that allows EV in M with Auto ISO: aperture and shutter keep the front, EV stays in the SCP
  assert.deepEqual(qcpSlots(["aperture", "shutter", "iso", "ev", "wb"]), ["aperture", "shutter", "iso", "wb"]);
  assert.deepEqual(qcpSlots(["iso"]), [null, null, "iso", null]);             // nothing invented for free positions
  assert.deepEqual(qcpSlots([]), [null, null, null, null]);
});

test("SCP roles keep read only, unknown and unavailable apart", () => {
  const st = new ValueState(stopsFor("shutter", FX.props.shutspeedvalue.values), "250");
  assert.equal(valueRole("shutter", FX.modes.M, st), "settable");
  assert.equal(valueRole("shutter", FX.modes.A, st), "readonly");             // A: the body sets the time, still shown
  assert.equal(valueRole("shutter", FX.modes.A, null), "unavailable");        // no value on this connection
  const none = new ValueState(stopsFor("shutter", FX.props.shutspeedvalue.values), "nope");
  assert.equal(valueRole("shutter", FX.modes.M, none), none.shownIndex >= 0 ? "settable" : "unknown");
});

test("QCP contract of Figma 92:3832 for iAUTO, ART and Movie: only verified capabilities, ART slot reserved", () => {
  assert.deepEqual(qcpSlots(FX.modes.iAuto), [null, null, null, null]);
  assert.deepEqual(qcpSlots(FX.modes.ART), ["art", null, "iso", "wb"]);      // art = the unmapped ART filter slot (panel leaves it empty)
  assert.deepEqual(qcpSlots(FX.modes.movie), [null, null, null, "wb"]);
});

function drive(value) {
  const all = FX.drive.groups.flatMap((g) => g.values.map((v) => v.value));
  return new ValueState(all, value);
}

test("one drive parameter: the timer is a member of the drive list; Off restores the previous non-timer drive", () => {
  const st = drive("lowvib-normal");
  const t = createDriveTimer(st, FX.drive.groups, FX.drive.default);
  assert.equal(t.isOn(), false);
  const on = t.toggle();
  assert.equal(on, "lowvib-selftimer");                 // Anti-Shock keeps its kind
  st.confirm(on);
  assert.equal(t.isOn(), true);
  assert.equal(t.toggle(), "lowvib-normal");             // back to the previous valid drive
  st.confirm("silent-continuous-L");
  assert.equal(t.toggle(), "silent-selftimer");
  st.confirm("silent-selftimer");
  assert.equal(t.toggle(), "silent-continuous-L");
  // never a value the camera does not list
  const all = FX.drive.groups.flatMap((g) => g.values.map((v) => v.value));
  for (const v of ["normal", "continuous-H", "lowvib-normal"]) { st.confirm(v); assert.ok(all.includes(createDriveTimer(st, FX.drive.groups).toggle())); }
});

test("fresh drive state that starts on a timer falls back to the default single when switched off", () => {
  const st = drive("selftimer");
  const t = createDriveTimer(st, FX.drive.groups, FX.drive.default);
  assert.equal(t.isOn(), true);
  assert.equal(t.toggle(), "normal");
});

test("a camera list without any self-timer never produces a timer value; a gated timer is a flag, not a value", () => {
  const groups = [{ key: "single", values: [{ value: "normal" }, { value: "lowvib-normal" }] }];
  const st = new ValueState(["normal", "lowvib-normal"], "normal");
  const t = createDriveTimer(st, groups, "normal");
  assert.equal(t.available, false);
  assert.equal(t.toggle(), null);
  const real = createDriveTimer(drive("normal"), FX.drive.groups, FX.drive.default);
  assert.equal(real.available, true);
  assert.equal(real.gated, false);
});

test("density follows the panel's width AND height, not the device type or the open instrument", () => {
  assert.equal(densityFor(182, 150, "qcp"), "watch");
  assert.equal(densityFor(240, null), "watch");
  assert.equal(densityFor(300, 900, "qcp"), "compact");            // narrow desktop panel
  assert.equal(densityFor(364, null, "qcp"), "desktop");           // not height constrained (standalone panel)
  assert.equal(densityFor(364, 662, "qcp"), "desktop");            // desktop frame, QCP fits
  assert.equal(densityFor(364, 380, "qcp"), "compact");            // phone portrait
  assert.equal(densityFor(364, 292, "qcp"), "compact");            // phone landscape
  assert.equal(densityFor(520, 662, "scp"), "compact");            // the SCP needs more height
  assert.equal(densityFor(520, 900, "scp"), "desktop");
  // hysteresis: back to desktop only with 16 px to spare
  assert.equal(densityFor(364, 565, "qcp", "compact"), "compact");
  assert.equal(densityFor(364, 580, "qcp", "compact"), "desktop");
  assert.equal(densityFor(364, 559, "qcp", "desktop"), "compact");
});

test("shooting mode selector: a tap on the current mode sends nothing; send/confirm/fail like every value", () => {
  const modes = ["iAuto", "P", "A", "S", "M", "ART", "movie"];
  const s = new ValueState(modes, "M");
  // tap on the confirmed mode: the panel only writes when send() returns a value
  assert.equal(s.request("M"), true);
  assert.equal(s.send(), null);
  // a real change: requested -> pending -> confirmed
  s.request("A");
  assert.equal(s.phase, "requested");
  assert.equal(s.send(), "A");
  assert.equal(s.phase, "pending");
  assert.equal(s.confirm("A"), true);
  assert.equal(s.phase, "confirmed");
  // refused: the current mode stays
  s.request("S"); s.send(); s.fail("refused");
  assert.equal(s.shown, "A");
});
