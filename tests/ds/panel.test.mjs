// Unified Control Panel V1.1: pure placement and role logic (no DOM). Run: node --test tests/ds
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ValueState, stopsFor } from "../../omcap/web/ds/precision.js";
import { qcpSlots, valueRole, createAppTimer, driveGridFor, densityFor, DENSITIES } from "../../omcap/web/ds/panel.js";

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

test("app self-timer: Off -> 2 s -> 12 s -> Off, writes nothing to the drive", () => {
  const st = drive("normal");
  const t = createAppTimer(st, FX.drive.groups);
  assert.equal(t.seconds(), 0);
  assert.deepEqual([t.cycle(), t.cycle(), t.cycle()], [2, 12, 0]);
  assert.equal(st.shown, "normal");                       // the camera drive is untouched
  assert.equal(st.phase, "confirmed");
});

test("app self-timer is locked while the drive is a camera self-timer (no double delay)", () => {
  const st = drive("normal");
  const t = createAppTimer(st, FX.drive.groups);
  t.cycle();
  assert.equal(t.isOn(), true);
  for (const v of ["selftimer", "silent-customselftimer"]) {
    st.confirm(v);
    assert.equal(t.locked(), true);
    assert.equal(t.isOn(), false);
    assert.equal(t.cycle(), 2);                          // no change while locked
  }
  st.confirm("continuous-L");
  assert.equal(t.seconds(), 2);                           // the choice comes back with a non-timer drive
});

test("app self-timer countdown fires once; cancel stops it", async (tt) => {
  tt.mock.timers.enable({ apis: ["setInterval"] });
  const t = createAppTimer(drive("normal"), FX.drive.groups);
  let fired = 0;
  assert.equal(t.start(() => fired++), false);           // off: nothing to count
  t.cycle();
  assert.equal(t.start(() => fired++), true);
  assert.equal(t.running, true);
  tt.mock.timers.tick(1000);
  assert.equal(t.remaining, 1);
  tt.mock.timers.tick(1000);
  assert.equal(fired, 1);
  assert.equal(t.running, false);
  t.start(() => fired++);
  t.cancel();
  tt.mock.timers.tick(5000);
  assert.equal(fired, 1);
});

test("density follows the panel's width AND height, not the device type or the open instrument", () => {
  assert.deepEqual(DENSITIES, ["desktop", "portrait", "landscape", "watch"]);
  for (const [w, h] of [[364, 292], [700, 300], [364, 380]]) assert.notEqual(densityFor(w, h, "qcp"), "landscape"); // never guessed from size
  assert.equal(densityFor(182, 150, "qcp"), "watch");
  assert.equal(densityFor(240, null), "watch");
  assert.equal(densityFor(300, 900, "qcp"), "portrait");            // narrow desktop panel
  assert.equal(densityFor(364, null, "qcp"), "desktop");           // not height constrained (standalone panel)
  assert.equal(densityFor(364, 662, "qcp"), "desktop");            // desktop frame, QCP fits
  assert.equal(densityFor(364, 380, "qcp"), "portrait");            // phone portrait
  assert.equal(densityFor(364, 292, "qcp"), "portrait");            // a phone on its side looks the same from here: the frame names short landscape
  assert.equal(densityFor(520, 662, "scp"), "portrait");            // the SCP needs more height
  assert.equal(densityFor(520, 900, "scp"), "desktop");
  // hysteresis: back to desktop only with 16 px to spare
  assert.equal(densityFor(364, 565, "qcp", "portrait"), "portrait");
  assert.equal(densityFor(364, 580, "qcp", "portrait"), "desktop");
  assert.equal(densityFor(364, 559, "qcp", "desktop"), "portrait");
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

test("drive grid: Normal | Anti-Shock | Silent per row, the missing Anti-Shock Sequential H is an empty cell, no value invented", () => {
  const g = driveGridFor(FX.drive.groups);
  assert.deepEqual(g[1], ["continuous-H", null, "silent-continuous-H", "continuous-L", "lowvib-continuous-L", "silent-continuous-L"]);
  const all = FX.drive.groups.flatMap((x) => x.values.map((v) => v.value));
  assert.deepEqual(g.flat().filter(Boolean).sort(), [...all].sort());
  for (const row of g) assert.equal(row.length % 3, 0);
});

test("app timer: a countdown whose drive turned into a camera self-timer is cancelled, not fired", (tt) => {
  tt.mock.timers.enable({ apis: ["setInterval"] });
  const st = drive("normal");
  const t = createAppTimer(st, FX.drive.groups);
  t.cycle();
  let fired = 0;
  t.start(() => fired++);
  st.confirm("selftimer");
  tt.mock.timers.tick(3000);
  assert.equal(fired, 0);
  assert.equal(t.running, false);
});

test("record mode fixture: every group fits the 4-column grid (no silent cut)", () => {
  for (const g of FX.record.groups) assert.ok(g.values.length <= 4, g.key);
});

test("partial color fixture: the 18 camera steps step0-step17, one colour name each", () => {
  const st = FX.art.partcolor.steps;
  assert.equal(st.length, 18);
  assert.deepEqual(st.map((s) => s.value), Array.from({ length: 18 }, (_, i) => `step${i}`));
  assert.equal(new Set(st.map((s) => s.name)).size, 18);
});
