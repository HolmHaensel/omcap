// View state model (no DOM). Run: node --test tests/ds
import test from "node:test";
import assert from "node:assert/strict";
import { initialState, reduce, defaultView, layoutFor, previewGeometry, clampSplit, overlaysFor,
  SPLIT_MIN, SPLIT_MAX, PANEL_SIZES, panelModeFor, snapPanel, splitForPanel } from "../../omcap/web/ds/views.js";

test("default view per device (Figma: desktop panel, phone landscape full, portrait panel, watch full)", () => {
  assert.equal(defaultView("desktop", "landscape"), "panel");
  assert.equal(defaultView("mobile", "landscape"), "full");
  assert.equal(defaultView("mobile", "portrait"), "panel");
  assert.equal(defaultView("watch", "portrait"), "full");
  assert.equal(initialState().scaling, "fit");
  assert.equal(initialState().theme, "dark");
});

test("Clean View keeps an explicit way back", () => {
  let s = initialState("desktop");
  s = reduce(s, { type: "clean" });
  assert.equal(s.view, "clean");
  assert.equal(overlaysFor(s.view), "none");
  s = reduce(s, { type: "clean" });
  assert.equal(s.view, "panel");
  s = reduce(reduce(s, { type: "view", view: "full" }), { type: "view", view: "clean" });
  assert.equal(reduce(s, { type: "clean" }).view, "full");
});

test("axes are independent: turning the display or changing theme keeps view and scaling", () => {
  let s = reduce(initialState("mobile", "landscape"), { type: "scaling", scaling: "fill" });
  s = reduce(s, { type: "display", display: "portrait" });
  s = reduce(s, { type: "theme", theme: "astro" });
  s = reduce(s, { type: "cameraOrientation", deg: 90 });
  assert.equal(s.view, "full");
  assert.equal(s.scaling, "fill");
  assert.equal(s.cameraOrientation, 90);
  assert.equal(s.display, "portrait");
});

test("view actions carry no camera state and never return one", () => {
  const s = initialState();
  const keys = Object.keys(s).sort();
  for (const a of [{ type: "view", view: "full" }, { type: "clean" }, { type: "scaling", scaling: "fill" },
    { type: "split", split: 0.5 }, { type: "theme", theme: "daylight" }, { type: "display", display: "portrait" }]) {
    assert.deepEqual(Object.keys(reduce(s, a)).sort(), keys);
  }
  assert.throws(() => reduce(s, { type: "capture" }));
  assert.throws(() => reduce(s, { type: "view", view: "shutter" }));
});

test("split clamps to the proposal limits", () => {
  assert.equal(clampSplit(0.1), SPLIT_MIN);
  assert.equal(clampSplit(0.99), SPLIT_MAX);
  assert.equal(clampSplit("x"), 0.65);
  assert.deepEqual(layoutFor(initialState("desktop")), { kind: "split-horizontal", live: 0.65 });
  assert.deepEqual(layoutFor(initialState("watch")), { kind: "viewport" });
  assert.deepEqual(layoutFor(reduce(initialState("watch"), { type: "view", view: "panel" })), { kind: "instrument-screen" });
  assert.deepEqual(layoutFor(initialState("mobile", "portrait")), { kind: "split-vertical" });
});

test("Fit shows the whole frame, Fill crops the preview only", () => {
  const fit = previewGeometry(4, 3, 1600, 900, "fit");
  assert.equal(fit.h, 900);
  assert.equal(fit.w, 1200);
  assert.equal(fit.cropped, 0);
  const fill = previewGeometry(4, 3, 1600, 900, "fill");
  assert.equal(fill.w, 1600);
  assert.ok(fill.cropped > 0.24 && fill.cropped < 0.26);
  const turned = previewGeometry(4, 3, 900, 1600, "fit", 90);
  assert.equal(turned.w, 900);
  assert.equal(turned.h, 1200);
});

test("panel level follows the size with hysteresis: no flicker around the switch line", () => {
  const z = PANEL_SIZES.horizontal;
  assert.equal(panelModeFor(z.enter - 1, "qcp"), "qcp");
  assert.equal(panelModeFor(z.enter, "qcp"), "scp");
  assert.equal(panelModeFor(z.enter - 20, "scp"), "scp");                     // inside the band: stays SCP
  assert.equal(panelModeFor(z.exit - 1, "scp"), "qcp");
  assert.ok(z.enter - z.exit >= 40);
  for (const axis of ["horizontal", "vertical"]) {
    const v = PANEL_SIZES[axis];
    assert.ok(v.close < v.qcp && v.qcp < v.exit && v.exit < v.enter && v.enter <= v.scp, axis);
  }
});

test("released sizes snap to content sizes nearby, elsewhere they stay", () => {
  const z = PANEL_SIZES.horizontal;
  assert.equal(snapPanel(z.qcp + 30), z.qcp);
  assert.equal(snapPanel(z.scp - 40), z.scp);
  assert.equal(snapPanel(700), 700);                                         // far from every snap point
  assert.equal(snapPanel(z.qcp + 30, "horizontal", 0), z.qcp + 30);          // keyboard steps: no snap
  assert.ok(Math.abs(splitForPanel(420, 1200) - 0.65) < 1e-9);
  assert.equal(splitForPanel(2000, 1200), SPLIT_MIN);                        // inside the limits
  assert.equal(splitForPanel(10, 1200), SPLIT_MAX);
  assert.equal(splitForPanel(300, 0), 0.65);                                  // no size yet: the 65/35 start
});

test("panel level is a view preference: tabs and resize change layout only; the watch keeps the QCP", () => {
  let s = reduce(initialState("desktop"), { type: "panel", panel: "scp", split: 0.5 });
  assert.equal(s.panel, "scp");
  assert.equal(s.split, 0.5);
  assert.deepEqual(Object.keys(s).sort(), Object.keys(initialState("desktop")).sort()); // no camera state added
  s = reduce(s, { type: "device", device: "watch" });
  assert.equal(s.panel, "qcp");                                               // no SCP miniature on the watch
  assert.equal(reduce(s, { type: "panel", panel: "scp" }).panel, "qcp");
  assert.throws(() => reduce(s, { type: "panel", panel: "big" }));
});

import { swipeView } from "../../omcap/web/ds/views.js";
test("watch pager: a horizontal swipe picks the page, a tap or vertical move picks none", () => {
  assert.equal(swipeView(-60, 4), "panel");
  assert.equal(swipeView(60, -4), "full");
  assert.equal(swipeView(10, 0), null);
  assert.equal(swipeView(-40, 70), null);
});

import { APP_MODES } from "../../omcap/web/ds/views.js";
test("global mode: capture <-> review is a view state, unknown modes throw", () => {
  let s = initialState();
  assert.equal(s.mode, "capture");
  s = reduce(s, { type: "mode", mode: "review" });
  assert.equal(s.mode, "review");
  assert.deepEqual(APP_MODES, ["capture", "review"]);
  assert.throws(() => reduce(s, { type: "mode", mode: "play" }));
});
