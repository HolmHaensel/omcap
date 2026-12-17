// Live View histogram and clipping readings (Gallery 1.1). No DOM. Run: node --test tests/ds
import test from "node:test";
import assert from "node:assert/strict";
import { CLIP_LO, CLIP_HI, HIST_MODES, lumaHistogram, rgbHistogram, clipShare, clipMaskShare, formatShare, readings } from "../../omcap/web/ds/histogram.js";

const px = (list) => { const d = new Uint8ClampedArray(list.length * 4); list.forEach(([r, g, b], i) => d.set([r, g, b, 255], i * 4)); return d; };
const grey = (...v) => px(v.map((x) => [x, x, x]));

test("provisional thresholds: Luma bins 0 to 5 are shadows, 250 to 255 highlights, both ends inclusive", () => {
  assert.deepEqual([CLIP_LO, CLIP_HI, HIST_MODES], [5, 250, ["off", "luma", "rgb"]]);
  const h = lumaHistogram(grey(5, 6, 249, 250));
  assert.equal(h.reduce((a, b) => a + b, 0), 4);
  assert.deepEqual(clipShare(h), { shadows: 0.25, highlights: 0.25 });      // 5 and 250 clip, 6 and 249 do not
  assert.deepEqual(clipShare(lumaHistogram(grey(6, 100, 249))), { shadows: 0, highlights: 0 });
  assert.equal(clipShare(lumaHistogram(new Uint8ClampedArray(0))), null);    // no pixels: no reading, never 0 %
});

test("pure red: no false Luma alarm, yet the highlight mask counts it", () => {
  const red = px([[255, 0, 0], [255, 0, 0]]);
  assert.deepEqual(clipShare(lumaHistogram(red)), { shadows: 0, highlights: 0 });
  assert.ok(clipMaskShare(red).highlights > 0);                               // any channel at or above 250
  assert.equal(clipMaskShare(red).shadows, 0);                                // shadows need all three channels at or below 5
  assert.equal(clipMaskShare(px([[0, 0, 0], [3, 5, 2], [0, 0, 9]])).shadows, 2 / 3);
});

test("RGB histogram keeps the channels apart", () => {
  const [r, g, b] = rgbHistogram(px([[10, 20, 30]]));
  assert.deepEqual([r[10], g[20], b[30], r[20]], [1, 1, 1, 0]);
});

test("percentages: zero says nothing, traces read <0.1 %, decimals follow the locale", () => {
  assert.equal(formatShare(0, "en"), "");
  assert.equal(formatShare(0.0004, "en"), "<0.1\u00a0%");
  assert.equal(formatShare(0.0004, "de"), "<0,1\u00a0%");
  assert.equal(formatShare(0.008, "en"), "0.8\u00a0%");
  assert.equal(formatShare(0.018, "de"), "1,8\u00a0%");
  assert.equal(formatShare(0.25, "en"), "25.0\u00a0%");
});

test("readings: only for an active Luma reading; RGB and Off show no percentages; no image, no numbers", () => {
  const both = grey(0, 0, 255, 100, 100, 100, 100, 100);
  assert.deepEqual(readings(both, "luma", "en"), { shadows: "25.0\u00a0%", highlights: "12.5\u00a0%" });
  assert.deepEqual(readings(grey(0, 100), "luma", "en"), { shadows: "50.0\u00a0%", highlights: "" });   // each side on its own
  assert.deepEqual(readings(grey(100, 120), "luma", "en"), { shadows: "", highlights: "" });
  assert.deepEqual(readings(both, "rgb", "en"), { shadows: "", highlights: "" });
  assert.deepEqual(readings(both, "off", "en"), { shadows: "", highlights: "" });
  assert.deepEqual(readings(null, "luma", "en"), { shadows: "", highlights: "" });
  assert.equal(formatShare(1, "en"), "100\u00a0%");                          // only a fully clipped frame reads 100 %
  assert.equal(formatShare(0.9996, "en"), "99.9\u00a0%");
});
