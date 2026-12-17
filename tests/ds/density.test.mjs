// Density profiles (Gallery 1.1, decisions 05 / 06): tokens.css must carry exactly the shared role table. Run: node --test tests/ds
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DENSITIES } from "../../omcap/web/ds/panel.js";
import { frameDensity, liveInfoText } from "../../omcap/web/ds/views.js";

const DS = new URL("../../omcap/web/ds/", import.meta.url);
const spec = JSON.parse(readFileSync(new URL("density.json", DS), "utf8"));
const css = readFileSync(new URL("tokens.css", DS), "utf8");
const comp = readFileSync(new URL("components.css", DS), "utf8");

/** The declarations of one density block: `:root, [data-density="desktop"]` or `[data-density="<mode>"]`. */
function block(mode) {
  const m = new RegExp(`(?:^|\\n)\\s*(?::root,\\s*)?\\[data-density="${mode}"\\]\\s*\\{([^}]*)\\}`).exec(css);
  assert.ok(m, `density block ${mode}`);
  return Object.fromEntries([...m[1].matchAll(/(--qp-[\w-]+):\s*([^;]+);/g)].map((x) => [x[1], x[2].trim()]));
}

test("17 roles in four modes, each named once for the web and for the native side", () => {
  assert.deepEqual(spec.modes, ["desktop", "portrait", "landscape", "watch"]);
  assert.deepEqual(DENSITIES, spec.modes);
  assert.equal(spec.roles.length, 17);
  for (const k of ["web", "ios", "name"]) assert.equal(new Set(spec.roles.map((r) => r[k])).size, 17, k);
  for (const r of spec.roles) for (const m of spec.modes) assert.equal(typeof r.values[m], "number", `${r.name} ${m}`);
});

test("tokens.css declares every role in every mode with the table's value", () => {
  for (const m of spec.modes) {
    const b = block(m);
    for (const r of spec.roles) assert.equal(b[r.web], `${r.values[m]}px`, `${r.web} in ${m}`);
  }
});

test("the capture control keeps its proportions in every mode: target, ring and disc from the table, 44 px touch floor", () => {
  const role = (web) => spec.roles.find((r) => r.web === web).values;
  for (const m of spec.modes) {
    assert.ok(role("--qp-capture-ring-d")[m] > role("--qp-capture-disk-d")[m], m);
    assert.ok(role("--qp-capture-target-h")[m] >= role("--qp-capture-ring-d")[m], m);
    assert.ok(role("--qp-touch-min")[m] >= 44, m);
  }
});

test("legacy migration list: 14 entries, 10 of them never declared, none used by the components any more", () => {
  assert.equal(spec.legacy.length, 14);
  const undeclared = spec.legacy.filter((l) => !l.declared);
  assert.equal(undeclared.length, 10);
  for (const l of undeclared) {
    assert.ok(!new RegExp(`${l.web}\\s*:`).test(css), `${l.web} must stay undeclared`);
    assert.ok(!comp.includes(`var(${l.web})`) && !comp.includes(`var(${l.web},`), `${l.web} still used in components.css`);
  }
});

test("the frame names the profile; short landscape is its own, not portrait", () => {
  assert.equal(frameDensity({ device: "watch", display: "portrait" }), "watch");
  assert.equal(frameDensity({ device: "desktop", display: "landscape" }), "desktop");
  assert.equal(frameDensity({ device: "mobile", display: "portrait" }), "portrait");
  assert.equal(frameDensity({ device: "mobile", display: "landscape" }), "landscape");
});

test("display range: SDR is the default; simulations divide the proposed peaks by 1.2; Astro Red gets no gain", () => {
  assert.match(spec.displayRange.status, /proposed|pending/i);
  assert.match(css, /\[data-qp-range="hdr-sim"\]/);
  assert.match(css, /--qp-peak-div:\s*1\.2/);
  const root = /:root\s*\{[^}]*--qp-peak-warning:\s*([\d.]+)/.exec(css);
  assert.equal(root?.[1], "1");                                              // true SDR: no gain anywhere
});

test("Live View info: missing values drop out with their separator; no feed shows nothing stale", () => {
  assert.deepEqual(liveInfoText({ left: ["M", "S-AF"], right: ["4:3", "RAW + JPEG"] }), { left: "M \u00b7 S-AF", right: "4:3\u2002\u2002RAW + JPEG", note: "" });
  assert.deepEqual(liveInfoText({ left: ["M", null], right: ["", "\u2014"] }), { left: "M", right: "", note: "" });
  assert.deepEqual(liveInfoText({ show: false, left: ["M"], right: ["4:3"] }), { left: "", right: "", note: "" });
  assert.deepEqual(liveInfoText({ feed: false, left: ["M"], right: ["4:3"] }), { left: "", right: "", note: "Waiting for live view" });
});
