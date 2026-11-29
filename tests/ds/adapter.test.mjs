// The adapter between /api/props and the design (REQ-D06): visibility parity with the page, drive / picture models for
// Wi-Fi strings and USB codes, shutter gating, settable keys.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { SHOW, WIFI_NAMES, visible, settable, shutterStops, classifyDrive, driveModel, pictureModel, artModel, labelOf, DESIGN_KEY } from "../../omcap/web/ds/adapter.js";
import { driveGridFor } from "../../omcap/web/ds/panel.js";

const rd = (p) => JSON.parse(readFileSync(new URL(p, import.meta.url)));
const WIFI = rd("../../omcap/web/ds/fixtures/props-wifi.json").props;
const USB = rd("../../omcap/web/ds/fixtures/props-usb.json").props;
const FX = rd("../../omcap/web/ds/fixtures/em1-capabilities-sample.json");
const withMode = (props, m, extra = {}) => ({ ...props, takemode: { value: m, writable: false, enum: [] }, ...extra });

// ---- parity with FEATURES in index.html: evaluate the page's own rules and compare, so the two cannot drift ----------
function pageFeatures() {
  const html = readFileSync(new URL("../../omcap/web/index.html", import.meta.url), "utf8");
  const a = html.indexOf("const inMode=");
  const b = html.indexOf("let lastProps=null");
  assert.ok(a > 0 && b > a, "FEATURES block found in index.html");
  return new Function("trNoCard", "lens", "APERTURE_MIN", `${html.slice(a, b)}\nreturn FEATURES;`);
}

test("visibility rules equal the page's FEATURES.show for every mode, movie sub-mode, Focus Stacking, picture mode and card state", () => {
  const make = pageFeatures();
  const probe = make(false, null, 22);
  // Colour-ring rules came to `main` after this branch was cut (the page here has none or an older one): not compared until the
  // branch is rebased on main
  const NEWER = ["colorcreatorhue", "colorcreatorsat", "colorphase"];
  const keys = Object.keys(SHOW).filter((k) => !NEWER.includes(k));
  for (const k of keys) assert.ok(probe[k] && typeof probe[k].show === "function", `page has a show rule for ${k}`);
  assert.ok(keys.length >= 15);
  // A key that gets a show rule on the page but is missing here must fail this test (no silent drift)
  const ONLY_ON_PAGE = [];
  const missing = Object.keys(probe).filter((k) => typeof probe[k]?.show === "function" && !(k in SHOW) && !ONLY_ON_PAGE.includes(k));
  assert.deepEqual(missing, [], `page FEATURES with a show rule the adapter does not have: ${missing.join(", ")}`);
  let n = 0;
  for (const mode of ["iAuto", "P", "A", "S", "M", "ART", "movie", "B"]) {
    for (const em of ["P", "A", "S", "M"]) for (const fs of ["1", "2"]) for (const ct of ["natural", "colorcreator", "partcolor", "34318", "34049"]) for (const af of ["popart", "partcolor", "34318"]) for (const noCard of [false, true]) {
      const p = {};
      for (const k of keys) p[k] = { value: "x", writable: true, enum: [] };
      Object.assign(p, { takemode: { value: mode }, exposemovie: { value: em }, focusstacking: { value: fs }, colortone: { value: ct }, artfilter: { value: af } });
      const page = make(noCard, null, 22);
      for (const k of keys) {
        assert.equal(!!page[k].show(p), visible(k, p, { noCard }), `${k} in ${mode}/${em}/fs${fs}/${ct}/${af}/noCard=${noCard}`);
        n++;
      }
    }
  }
  assert.ok(n > 10000);
});

test("the page's shutter skip rule is the adapter's: long exposures only in M", () => {
  const page = pageFeatures()(false, null, 22);
  for (const mode of ["P", "A", "S", "M", "movie"]) {
    for (const v of ["livebulb", "livetime", "livecomp", "60", "250"]) {
      assert.equal(!!page.shutspeedvalue.skip(v, { takemode: { value: mode } }), !shutterStops(withMode(WIFI, mode)).includes(v) && WIFI.shutspeedvalue.enum.includes(v), `${v} in ${mode}`);
    }
  }
});

// ---- shutter and settable ---------------------------------------------------------------------------------------------
test("shutter: BULB, LIVE TIME and LIVECOMP only in M", () => {
  for (const props of [WIFI, USB]) {
    const long = (m) => shutterStops(withMode(props, m)).filter((v) => /^live/.test(v)).length;
    assert.equal(long("M"), 3);
    for (const m of ["P", "A", "S", "movie"]) assert.equal(long(m), 0, m);
  }
  assert.equal(shutterStops(withMode(WIFI, "M")).length, 61);
  assert.equal(shutterStops(withMode(WIFI, "S")).length, 58);
});

test("settable keys per mode (explicit): the mode rules and the camera's writable flag", () => {
  const want = { iAuto: [], P: ["ev", "iso", "wb"], A: ["aperture", "ev", "iso", "wb"], S: ["shutter", "ev", "iso", "wb"], M: ["aperture", "shutter", "iso", "wb"], ART: ["ev", "iso", "wb", "art"] };
  for (const [m, keys] of Object.entries(want)) assert.deepEqual(settable(withMode(WIFI, m)).sort(), [...keys].sort(), m);
  const ro = { ...WIFI, isospeedvalue: { ...WIFI.isospeedvalue, writable: false } };
  assert.ok(!settable(withMode(ro, "P")).includes("iso"));
  assert.ok(Object.values(DESIGN_KEY).includes("shutter"));
});

test("name tables equal the page's FEATURES.names for drive, picture mode and art filter (ART BKT only on the art filter)", () => {
  const page = pageFeatures()(false, null, 22);
  assert.deepEqual(WIFI_NAMES.drivemode, page.drivemode.names);
  assert.deepEqual(WIFI_NAMES.colortone, page.colortone.names);
  assert.deepEqual(WIFI_NAMES.artfilter, page.artfilter.names);
});

// ---- drive -------------------------------------------------------------------------------------------------------------
test("classifyDrive reads Wi-Fi names and USB labels alike", () => {
  assert.deepEqual(classifyDrive("Silent Sequential H"), { style: "silent", kind: "seqH" });
  assert.deepEqual(classifyDrive("Anti-Shock Single"), { style: "as", kind: "single" });
  assert.deepEqual(classifyDrive("Self-timer 12s"), { style: "normal", kind: "timer12" });
  assert.deepEqual(classifyDrive("Custom Self-timer"), { style: "normal", kind: "custom" });
  assert.equal(classifyDrive("Something new").kind, null);
});

test("drive model from the Wi-Fi list is the fixture grid", () => {
  const m = driveModel(WIFI.drivemode);
  assert.deepEqual(m.groups.map((g) => g.values), driveGridFor(FX.drive.groups));
  assert.equal(m.options.length, 14);
});

test("drive model from the USB codes: every camera value once, columns Normal | Anti-Shock | Silent, a gap where the camera has none", () => {
  const m = driveModel(USB.drivemode);
  assert.equal(m.options.length, 17);
  const cells = m.groups.flatMap((g) => g.values);
  assert.deepEqual(cells.filter(Boolean).sort(), [...USB.drivemode.enum].sort());
  for (const g of m.groups) assert.equal(g.values.length % 3, 0);
  const seq = m.groups.find((g) => g.key === "sequential").values;
  assert.deepEqual(seq.slice(0, 3), ["3", null, "35"]);            // Sequential H: no Anti-Shock variant
  assert.deepEqual(m.groups.find((g) => g.key === "single").values, ["1", "17", "33"]);
  assert.equal(m.options.find((o) => o.value === "33").short, "Silent Single");
  assert.equal(m.options.find((o) => o.value === "4").short, "Timer 12s");
  assert.ok(m.timerValues.has("4") && m.timerValues.has("38") && !m.timerValues.has("1"));
});

// ---- picture mode and art -----------------------------------------------------------------------------------------------
test("picture model: 10 picture modes then 14 art filters, same labels over Wi-Fi strings and USB codes", () => {
  const w = pictureModel(WIFI.colortone), u = pictureModel(USB.colortone);
  for (const m of [w, u]) {
    assert.equal(m.groups[0].values.length, 10);
    assert.equal(m.groups[1].values.length, 14);
  }
  assert.deepEqual(w.options.map((o) => o.label), u.options.map((o) => o.label));
  assert.equal(u.options.find((o) => o.value === "2").label, "Natural");
  assert.equal(u.options.find((o) => o.label === "Vivid").icon, "pm-vivid");
  assert.equal(u.options.find((o) => o.label === "e-Portrait").icon, undefined);   // no master yet
});

test("art model: the camera's own list, ART 1-14 and ART BKT", () => {
  const a = artModel(WIFI.artfilter);
  assert.equal(a.length, 15);
  assert.equal(a[0].short, "ART 1");
  assert.equal(a.at(-1).label, "ART BKT");
  assert.equal(labelOf("artfilter", "popart", WIFI.artfilter), "Pop Art");
});

test("a USB drive list that holds only some of the 17 values (the camera once listed 9, no sequential) leaves no invented cells", () => {
  const nine = { ...USB.drivemode, enum: ["1", "17", "33", "4", "20", "36", "5", "21", "37"] };
  const m = driveModel(nine);
  assert.equal(m.options.length, 9);
  assert.deepEqual(m.groups.map((g) => g.key), ["single", "timer"]);          // no sequential group at all
  assert.deepEqual(m.groups.flatMap((g) => g.values).filter(Boolean).sort(), [...nine.enum].sort());
});

test("picture and art lists follow the camera's enum (Focus Stacking On offers only 9 picture modes, no art filters)", () => {
  const stackOn = { ...USB.colortone, enum: USB.colortone.enum.slice(0, 9) };
  const m = pictureModel(stackOn);
  assert.equal(m.groups[0].values.length, 9);
  assert.equal(m.groups[1].values.length, 0);
});
