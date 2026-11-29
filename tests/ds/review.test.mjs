// Review state study (Review & Playback V0.3): marks, grid cycle and format text (REQ-D06)
import test from "node:test";
import assert from "node:assert/strict";
import { GRID_CYCLE, nextGrid, shotMarks, formatText, formatShort, pinchTarget, monthLabel, sweepRange, clampPan, zoomAt, ZOOM_MAX, EMPTY_FILTER, filterShots, filterCount, pruneToVisible } from "../../omcap/web/ds/review.js";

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
  assert.deepEqual(shotMarks({ protect: true, rating: 0 }), []);               // no proven readback on the connection: nothing
  const m = shotMarks({ protect: true, rating: 3 }, { selecting: true, selected: true, protectReadback: true });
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

test("pinch extremes (the gesture clamps the scale to 0.35-2.8)", () => {
  assert.equal(pinchTarget(4, 2.8), 4);           // spreading at 2x2 stays at the biggest level
  assert.equal(pinchTarget(25, 0.35), "calendar");
  assert.equal(pinchTarget(9, 0.35), 25);         // from 3x3 a strong pinch in goes one level at a time, not to the Calendar
  assert.equal(pinchTarget("calendar", 0.35), "calendar");
});

test("month label: readable, empty for missing or bad input (no empty heading)", () => {
  assert.equal(monthLabel("2026-11"), "November 2026");
  assert.equal(monthLabel(""), "");
  assert.equal(monthLabel("2026"), "");
  assert.equal(monthLabel("2026-13"), "");
});

test("sweep / range selection: the range in Index order gets one state, sweeping back shrinks it again", () => {
  const ids = ["a", "b", "c", "d", "e"];
  const base = new Set(["e"]);
  assert.deepEqual([...sweepRange(ids, base, "b", "d", true)].sort(), ["b", "c", "d", "e"]);
  assert.deepEqual([...sweepRange(ids, base, "d", "b", true)].sort(), ["b", "c", "d", "e"]);   // either direction
  assert.deepEqual([...sweepRange(ids, base, "b", "b", true)].sort(), ["b", "e"]);             // back to the start: one tile
  assert.deepEqual([...sweepRange(ids, new Set(ids), "b", "c", false)].sort(), ["a", "d", "e"]); // started on a selected tile: deselect
  assert.equal(base.size, 1);                                                                    // base untouched
  assert.deepEqual([...sweepRange(ids, base, "x", "c", true)], ["e"]);                          // unknown id: no change
});

test("single frame zoom: 14x limit, the image always covers the frame, the pinch point stays put", () => {
  const W = 400, H = 300;
  assert.deepEqual(clampPan(1, 50, 50, W, H), { z: 1, x: 0, y: 0 });                 // at Fit there is no shift
  assert.deepEqual(clampPan(2, 999, -999, W, H), { z: 2, x: 200, y: -150 });          // edge of the image = edge of the frame
  const a = zoomAt({ z: 1, x: 0, y: 0 }, 3, 0, 0, W, H);
  assert.equal(a.z, 3);
  assert.equal(zoomAt(a, 100, 0, 0, W, H).z, ZOOM_MAX);
  assert.equal(zoomAt({ z: 1, x: 0, y: 0 }, 0.5, 0, 0, W, H).z, 1);                  // no zoom out below Fit by default
  assert.equal(zoomAt({ z: 1, x: 0, y: 0 }, 0.5, 0, 0, W, H, { min: 0.6 }).z, 0.6);  // the pinch-in gesture may dip below Fit
  // the image point under the fingers stays under them: point at frame x=100 (from centre) before and after
  const v = zoomAt({ z: 1, x: 0, y: 0 }, 2, 100, 0, W, H);
  assert.equal(v.x, -100);                                                           // image shifted left so that point stays at 100
  assert.equal(v.x + 100 * 2 - 100 * 2 + 100, 0 + 0);                                  // (100 - x) / z = 100: image coordinate unchanged
});

test("filter: formats OR, status criteria AND, flags nobody can confirm are ignored", () => {
  const list = [
    { id: "a", types: ["ORF", "JPG"], rating: 3, downloaded: true, protect: true },
    { id: "b", types: ["JPG"], rating: 0, downloaded: false, shareOrder: true },
    { id: "c", types: ["MOV"], rating: 0 },
    { id: "d", types: ["ORF"], rating: 5, protect: false },
  ];
  const f = (o) => ({ ...EMPTY_FILTER, formats: [], ...o });
  const ids = (l) => l.map((s) => s.id);
  assert.deepEqual(ids(filterShots(list, EMPTY_FILTER)), ["a", "b", "c", "d"]);
  assert.deepEqual(ids(filterShots(list, f({ formats: ["RAW"] }))), ["a", "d"]);          // RAW + JPEG matches RAW and JPEG
  assert.deepEqual(ids(filterShots(list, f({ formats: ["JPEG", "Video"] }))), ["a", "b", "c"]);
  assert.deepEqual(ids(filterShots(list, f({ rated: true }))), ["a", "d"]);
  assert.deepEqual(ids(filterShots(list, f({ notDownloaded: true }))), ["b", "c", "d"]);    // unknown = not confirmed = still to download
  assert.deepEqual(ids(filterShots(list, f({ formats: ["RAW"], rated: true, notDownloaded: true }))), ["d"]);
  assert.deepEqual(ids(filterShots(list, f({ protectedOnly: true }))), ["a", "b", "c", "d"]);   // no readback: ignored
  assert.deepEqual(ids(filterShots(list, f({ protectedOnly: true }), { protectReadback: true })), ["a"]);
  assert.deepEqual(ids(filterShots(list, f({ shareOrder: true }))), ["a", "b", "c", "d"]);      // not reported: ignored
  assert.deepEqual(ids(filterShots(list, f({ shareOrder: true }), { shareOrder: true })), ["b"]);
  assert.equal(filterCount(f({ formats: ["RAW", "JPEG"], rated: true, protectedOnly: true })), 3);   // protectedOnly does not count without readback
  assert.equal(filterCount(f({ protectedOnly: true }), { protectReadback: true }), 1);
});

test("filter pruning: selection, range anchor and the open Single Frame only keep visible shots", () => {
  const st = { selected: new Set(["a", "b", "c"]), lastSel: "c", single: "b" };
  const k = pruneToVisible(st, ["a", "b"]);
  assert.deepEqual([...k.selected].sort(), ["a", "b"]);
  assert.equal(k.lastSel, null);
  assert.equal(k.single, "b");
  assert.equal(pruneToVisible(st, ["a"]).single, null);                 // the filter hides the open shot: back to the Index
  assert.deepEqual([...pruneToVisible({ selected: new Set(), lastSel: null, single: null }, []).selected], []);
  assert.equal(st.selected.size, 3);                                    // input untouched
});
