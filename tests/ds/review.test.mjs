// Review state study (Review & Playback V0.3): marks, grid cycle and format text (REQ-D06)
import test from "node:test";
import assert from "node:assert/strict";
import { GRID_CYCLE, nextGrid, shotMarks, formatText, formatShort, pinchTarget } from "../../omcap/web/ds/review.js";

test("grid cycle: Calendar -> 5x5 -> 3x3 -> 2x2 -> Calendar", () => {
  assert.deepEqual(GRID_CYCLE, ["calendar", 25, 9, 4]);
  let g = "calendar";
  const seen = [];
  for (let i = 0; i < 4; i++) { g = nextGrid(g); seen.push(g); }
  assert.deepEqual(seen, [25, 9, 4, "calendar"]);
});

test("marks: Protect top left only when confirmed, Selection top right only while selecting, Rating bottom right only when rated", () => {
  assert.deepEqual(shotMarks({ rating: 0 }), []);
  assert.deepEqual(shotMarks({ protect: undefined, rating: 0 }), []);          // no readback: nothing, never "unlocked"
  assert.deepEqual(shotMarks({ protect: false, rating: 0 }), []);
  const m = shotMarks({ protect: true, rating: 3 }, { selecting: true, selected: true });
  assert.deepEqual(m.map((x) => [x.pos, x.icon]), [["tl", "protect"], ["tr", "selection-on"], ["br", "rating-rated"]]);
  assert.equal(m[2].text, "3");
  assert.equal(shotMarks({ rating: 0 }, { selecting: true }).find((x) => x.pos === "tr").icon, "selection-off");
});

test("format text: one spelling RAW + JPEG", () => {
  assert.equal(formatText(["ORF", "JPG"]), "RAW + JPEG");
  assert.equal(formatText(["JPG", "ORF"]), "RAW + JPEG");
  assert.equal(formatText(["ORF"]), "RAW");
  assert.equal(formatText(["JPG"]), "JPEG");
  assert.equal(formatText(["MOV"]), "Video");
});

test("pinch settles like the 0.8.1 page: spread = bigger images, pinch in beyond 5x5 = Calendar, small moves stay", () => {
  assert.equal(pinchTarget(9, 1.0), 9);
  assert.equal(pinchTarget(9, 1.1), 9);
  assert.equal(pinchTarget(9, 1.5), 4);          // 3 / 1.5 = 2 columns
  assert.equal(pinchTarget(9, 0.6), 25);         // 3 / 0.6 = 5 columns
  assert.equal(pinchTarget(25, 0.7), "calendar"); // 5 / 0.7 = 7.1 > 6.2
  assert.equal(pinchTarget(25, 0.9), 25);
  assert.equal(pinchTarget(4, 0.4), 25);          // a strong pinch in from 2x2 lands on 5x5
  assert.equal(pinchTarget("calendar", 1.4), 25);
  assert.equal(pinchTarget("calendar", 1.1), "calendar");
});

test("compact format for the 5x5 Index", () => {
  assert.equal(formatShort(["ORF", "JPG"]), "R+J");
  assert.equal(formatShort(["JPG"]), "JPG");
  assert.equal(formatShort(["ORF"]), "RAW");
});
