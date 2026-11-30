// Contextual Precision Controls (REQ-D06): mapping, capability gating, view switching and wishes. No DOM. Run: node --test tests/ds
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ValueState } from "../../omcap/web/ds/precision.js";
import { WHEEL_FOR_LABEL, WHEEL_FOR_TILE, wheelForLabel, wheelAvailable, toggledView, resolveView, revealOutcome, ringSpec, wishFor, wheelPhase }
  from "../../omcap/web/ds/controls.js";
import { pictureModel } from "../../omcap/web/ds/adapter.js";

const FX = JSON.parse(readFileSync(new URL("../../omcap/web/ds/fixtures/em1-capabilities-sample.json", import.meta.url)));
const PROPS = {
  wifi: JSON.parse(readFileSync(new URL("../../omcap/web/ds/fixtures/props-wifi.json", import.meta.url))).props,
  usb: JSON.parse(readFileSync(new URL("../../omcap/web/ds/fixtures/props-usb.json", import.meta.url))).props,
};
const range = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => String(a + i));
const steps = FX.art.partcolor.steps;
const wheels = () => ({
  partcolor: { state: new ValueState(steps.map((s) => s.value), "step9"), segments: steps.map((s) => ({ name: s.name, hue: s.hue })) },
  creator: { hue: { state: new ValueState(range(0, 29), "5") }, sat: { state: new ValueState(range(-4, 3), "0") } },
  mono: { filter: { state: new ValueState(["neutral", "yellow", "orange", "red", "green"], "yellow"), segments: FX.color.mono.filters.map((n, i) => ({ name: n, short: FX.color.mono.filters_short[i] })) } },
  profile: { segments: Array.from({ length: 12 }, (_, i) => ({ name: `${i * 30}`, hue: i * 30 })), values: Array(12).fill(0), min: -5, max: 5, active: 0 },
});

test("the mapping names exactly the wheels of the brief: Partial Color, Color Creator, Monochrome, Color Profile", () => {
  assert.deepEqual(WHEEL_FOR_LABEL, { "Partial Color": "partcolor", "Color Creator": "creator", Monotone: "mono" });
  assert.deepEqual(WHEEL_FOR_TILE, { colorprofile: "profile" });
  assert.equal(wheelForLabel("Natural"), null);          // every other picture mode and ART filter has no wheel
  assert.equal(wheelForLabel("Pop Art"), null);
});

test("every mapped label exists in the camera's own picture mode list (names as the adapter gives them)", () => {
  for (const c of ["wifi", "usb"]) {
    const labels = pictureModel(PROPS[c].colortone).options.map((o) => o.label);
    for (const l of ["Partial Color", "Color Creator", "Monotone"]) assert.ok(labels.includes(l), `${c}: ${l}`);
  }
});

test("a wheel exists only where the capability is reported (nothing invented)", () => {
  const w = wheels();
  for (const k of ["partcolor", "creator", "mono", "profile"]) assert.equal(wheelAvailable(k, w), true, k);
  assert.equal(wheelAvailable("creator", { creator: { hue: { state: w.creator.hue.state } } }), false); // saturation missing
  assert.equal(wheelAvailable("mono", {}), false);
  assert.equal(wheelAvailable("partcolor", undefined), false);
  assert.equal(ringSpec("creator", {}), null);
});

test("view switching: re-tapping the open item toggles wheel and selector; no wheel, nothing to switch", () => {
  assert.equal(toggledView("creator", "adjust"), "choose");
  assert.equal(toggledView("creator", "choose"), "adjust");
  assert.equal(toggledView(null, "choose"), null);
});

test("Partial Color: angular only, no saturation, the camera's 18 steps", () => {
  const s = ringSpec("partcolor", wheels());
  assert.equal(s.noValue, true);
  assert.equal(s.axis, "angle");
  assert.equal(s.segments.length, 18);
  assert.equal(s.active, 9);
  assert.deepEqual(wishFor("partcolor", wheels(), { segment: 3, value: 0, axis: "angle" }).slice(0, 2), ["colorphase", "step3"]);
  assert.equal(wishFor("partcolor", wheels(), { segment: 18, value: 0, axis: "angle" }), null);   // no step 18
});

test("Color Creator: angle = hue (30), radius = saturation (-4..+3), values from the camera states", () => {
  const w = wheels();
  const s = ringSpec("creator", w);
  assert.equal(s.segments.length, 30);
  assert.deepEqual([s.min, s.max], [-4, 3]);
  assert.deepEqual(s.values, { hue: 5, value: 0 });
  assert.deepEqual(wishFor("creator", w, { segment: 7, value: 0, axis: "angle" }).slice(0, 2), ["colorcreatorhue", "7"]);
  assert.deepEqual(wishFor("creator", w, { segment: 7, value: 2, axis: "radial" }).slice(0, 2), ["colorcreatorsat", "2"]);
  assert.equal(wishFor("creator", w, { segment: 7, value: 4, axis: "radial" }), null);          // +4 is not a camera stop
});

test("Color Creator takes up the camera's value when it opens and after a readback", () => {
  const w = wheels();
  w.creator.hue.state.confirm("20");
  w.creator.sat.state.confirm("-3");
  assert.deepEqual(ringSpec("creator", w).values, { hue: 20, value: -3 });
});

test("Monochrome: filter only unless the body reports a strength (simple vs extended Monochrome Profile Control)", () => {
  const w = wheels();
  const simple = ringSpec("mono", w);
  assert.equal(simple.noValue, true);
  assert.deepEqual(simple.segments.map((s) => s.short), ["N", "Y", "O", "R", "G"]);
  assert.equal(simple.active, 1);
  assert.equal(wishFor("mono", w, { segment: 3, value: 1, axis: "radial" }).slice(0, 2).join(), "monofilter,red"); // radial without strength = filter
  w.mono.strength = { state: new ValueState(range(-2, 2), "0") };
  const ext = ringSpec("mono", w);
  assert.equal(ext.noValue, false);
  assert.deepEqual([ext.min, ext.max], [-2, 2]);
  assert.deepEqual(wishFor("mono", w, { segment: 1, value: 1, axis: "radial" }).slice(0, 2), ["monostrength", "1"]);
});

test("Color Profile: software wheel, 12 colours, no camera state; Partial Color and Monochrome never mix with it", () => {
  const w = wheels();
  const s = ringSpec("profile", w);
  assert.equal(s.segments.length, 12);
  assert.deepEqual([s.min, s.max], [-5, 5]);
  const [key, val, st] = wishFor("profile", w, { segment: 4, value: 2, axis: "radial" });
  assert.equal(key, "colorprofile");
  assert.deepEqual(val, { segment: 4, value: 2 });
  assert.equal(st, null);                                   // nothing is requested from a camera value
  assert.equal(wheelPhase("profile", w), "confirmed");
});

test("the wheel shows the worst phase of the camera values behind it", () => {
  const w = wheels();
  assert.equal(wheelPhase("creator", w), "confirmed");
  w.creator.sat.state.request("2");
  assert.equal(wheelPhase("creator", w), "requested");
  w.creator.sat.state.send();
  assert.equal(wheelPhase("creator", w), "pending");
  w.creator.hue.state.request("9");
  w.creator.hue.state.send();
  w.creator.hue.state.fail("refused");
  assert.equal(wheelPhase("creator", w), "failed");
});

test("E-M1 fixtures: Color Creator and the B&W filter have no remote property, Partial Color has `colorphase` over Wi-Fi", () => {
  assert.ok(PROPS.wifi.colorphase);
  assert.equal(PROPS.usb.colorphase, undefined);             // USB only with the patched firmware (d0b3)
  for (const c of ["wifi", "usb"]) for (const k of ["colorcreatorhue", "colorcreatorsat", "monofilter"]) assert.equal(PROPS[c][k], undefined, `${c}.${k}`);
});

test("view resolution: unavailable wheel keeps the selector, a wheel-only tile always shows its wheel, the user's switch wins", () => {
  assert.equal(resolveView({ wheelKind: null, available: false }), "choose");
  assert.equal(resolveView({ wheelKind: "creator", available: false }), "choose");        // note under the selector, no dead wheel
  assert.equal(resolveView({ wheelKind: "creator", available: true }), "adjust");         // fresh open shows the mode's wheel
  assert.equal(resolveView({ wheelKind: "creator", available: true, own: "choose" }), "choose");
  assert.equal(resolveView({ wheelKind: "profile", tile: true, available: true, own: "choose" }), "adjust");
});

test("pending reveal: waits for the camera, drops on refusal or when the item closed, reveals only mapped modes", () => {
  assert.equal(revealOutcome({ open: true, phase: "requested", label: "Color Creator" }), "wait");
  assert.equal(revealOutcome({ open: true, phase: "pending", label: "Color Creator" }), "wait");
  assert.equal(revealOutcome({ open: true, phase: "confirmed", label: "Color Creator" }), "reveal");
  assert.equal(revealOutcome({ open: true, phase: "confirmed", label: "Natural" }), "stay");
  assert.equal(revealOutcome({ open: true, phase: "failed", label: "Color Creator" }), "drop");
  assert.equal(revealOutcome({ open: false, phase: "confirmed", label: "Color Creator" }), "drop");
});
