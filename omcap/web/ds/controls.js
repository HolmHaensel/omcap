// Contextual Precision Controls (REQ-D06): which precision control a selection in the SCP/QCP opens.
// Pure (no DOM), so the mapping is tested without a browser. The panel (panel.js) is the one container that mounts
// what this module names; there is no second precision-control system.
//
// Principle: Select -> Reveal -> Adjust. A selection that has a wheel reveals it in the instrument area that the
// scales use; nothing is invented: a wheel exists only where the body (or the app, for software) reports the capability.

/** Wheel kinds of Precision Color Controls V9.1. */
export const WHEELS = {
  partcolor: { title: "PARTIAL COLOR", ring: "mono", axis: "angle" },       // ART 14: hue to keep, no saturation
  creator: { title: "COLOR CREATOR", ring: "creator" },                      // angle = hue, radius = saturation
  mono: { title: "B&W FILTER", ring: "mono" },                               // angle = B&W filter, radius = strength (only if reported)
  profile: { title: "COLOR PROFILE", ring: "profile" },                      // 12 colours, saturation per colour (app, software)
};

/** Picture Mode / ART filter label (the camera's own name through the adapter) -> wheel. Labels as adapter.js names them. */
export const WHEEL_FOR_LABEL = { "Partial Color": "partcolor", "Color Creator": "creator", Monotone: "mono" };
/** SCP tiles that are a wheel themselves (no Picture Mode selection in front of them). */
export const WHEEL_FOR_TILE = { colorprofile: "profile" };

/** What the user sees where no operable wheel can be offered (never a dead control). */
export const WHEEL_NOTE = {
  partcolor: "Partial Color hue is not settable over this connection",
  creator: "Set Color Creator on the camera: assign Fn2 to Color Creator first (p.23), then Fn2 in the viewfinder, front dial hue, rear dial saturation (E-M1 manual p.60)",
  mono: "B&W Filter is set on the camera (E-M1 manual p.80): the camera has no remote property for it",
  profile: "Color Profile is computed by the app on captured files and is not available here",
};

/** Wheel for a picture-mode / ART label, or null. */
export const wheelForLabel = (label) => WHEEL_FOR_LABEL[label] ?? null;

/**
 * Is the wheel operable? `wheels` is the capability set the host passes (absent entry = not supported):
 *   partcolor {state, segments}            camera `colorphase` (18 steps)
 *   creator   {hue: {state}, sat: {state}} camera hue and saturation (30 hues, -4..+3)
 *   mono      {filter: {state, segments}, strength?: {state}}  strength only where the body reports it
 *   profile   {segments, values, min, max} app software, per colour
 */
export function wheelAvailable(kind, wheels) {
  const w = wheels?.[kind];
  if (!w) return false;
  if (kind === "creator") return !!(w.hue?.state && w.sat?.state);
  if (kind === "mono") return !!w.filter?.state;
  if (kind === "profile") return Array.isArray(w.segments) && Array.isArray(w.values);
  return !!w.state;
}

/** Instrument views of a selection that can show a wheel: "choose" (the selector) or "adjust" (the wheel). */
/** Tapping the open item again: switch between its wheel and its selector. null = nothing to switch. */
export const toggledView = (wheelKind, view) => (wheelKind ? (view === "adjust" ? "choose" : "adjust") : null);

/**
 * Ring options for a wheel kind from its capability (the DOM mounting stays in panel.js).
 * Returns {kind, segments, active, values, min?, max?, noValue, axis} or null.
 * Values come from the camera's own states, nothing is interpolated.
 */
export function ringSpec(kind, wheels) {
  if (!wheelAvailable(kind, wheels)) return null;
  const w = wheels[kind];
  const num = (st) => st.stops.map((s) => Number(s.value));
  if (kind === "partcolor") {
    return { kind: "mono", segments: w.segments, active: Math.max(0, w.state.shownIndex), values: w.segments.map(() => 0), noValue: true, axis: "angle" };
  }
  if (kind === "creator") {
    const lv = num(w.sat.state);
    const sat = Number(w.sat.state.shown);
    return { kind: "creator", segments: w.hue.state.stops.map((s, i) => ({ name: `Hue ${i + 1}`, hue: (i * 360) / w.hue.state.stops.length })),
      values: { hue: Math.max(0, w.hue.state.shownIndex), value: Number.isFinite(sat) ? sat : 0 }, min: Math.min(...lv), max: Math.max(...lv), noValue: false, axis: "angle" };
  }
  if (kind === "mono") {
    const st = w.strength?.state;
    const lv = st ? num(st) : null;
    const level = st ? Number(st.shown) : 0;
    return { kind: "mono", segments: w.filter.segments, active: Math.max(0, w.filter.state.shownIndex), values: w.filter.segments.map(() => (Number.isFinite(level) ? level : 0)),
      min: lv ? Math.min(...lv) : 0, max: lv ? Math.max(...lv) : 0, noValue: !st, axis: "angle" };
  }
  return { kind: "profile", segments: w.segments, active: w.active ?? 0, values: w.values.slice(), min: w.min, max: w.max, noValue: false, axis: "radial" };
}

// Camera keys: `colorphase` is the Wi-Fi/USB property; `colorcreatorhue` / `colorcreatorsat` are gallery names for USB d0b4 / d0b5 (patched
// firmware) that the adapter maps; `monofilter` / `monostrength` exist only for the gallery's hypothetical body (E-M1: no property, no levels).
// Creator hues are drawn evenly (12 degrees apart) for the swatches only; the camera's real hue order is not validated.
/**
 * Camera wish for a ring turn: [camera key, value, ValueState to request on | null] or null (a wish no capability can take).
 * Only values of the camera's own stops are ever returned.
 */
export function wishFor(kind, wheels, { segment, value, axis }) {
  const w = wheels?.[kind];
  if (!w) return null;
  const level = (st, key) => (st.stops.some((s) => Number(s.value) === value) ? [key, String(value), st] : null);
  const pick = (st, key) => { const s = st.stops[segment]; return s ? [key, s.value, st] : null; };
  if (kind === "partcolor") return pick(w.state, "colorphase");
  if (kind === "creator") return axis === "radial" ? level(w.sat.state, "colorcreatorsat") : pick(w.hue.state, "colorcreatorhue");
  if (kind === "mono") return axis === "radial" && w.strength ? level(w.strength.state, "monostrength") : pick(w.filter.state, "monofilter");
  return ["colorprofile", { segment, value }, null];
}

/** Worst phase of the camera values behind a wheel ("failed" > "requested" > "pending" > "confirmed"). */
export function wheelPhase(kind, wheels) {
  const w = wheels?.[kind];
  const states = !w ? [] : kind === "creator" ? [w.hue?.state, w.sat?.state] : kind === "mono" ? [w.filter?.state, w.strength?.state] : kind === "profile" ? [] : [w.state];
  const ph = states.filter(Boolean).map((s) => s.phase);
  return ["failed", "requested", "pending"].find((p) => ph.includes(p)) ?? "confirmed";
}

/**
 * Which view an item shows: "adjust" (its wheel) or "choose" (its selector). `own` is the user's last switch (or undefined).
 * A wheel the body does not offer never replaces the selector; a wheel-only tile always shows its wheel.
 */
export function resolveView({ wheelKind, tile = false, available, own }) {
  if (!wheelKind) return "choose";
  if (tile) return "adjust";
  return available ? own ?? "adjust" : "choose";
}

/**
 * What happens to a pending reveal (a new mode was chosen and the wheel waits for the camera):
 * "wait" (still requested / pending), "drop" (refused, or the item is no longer open), "reveal" (confirmed and mapped), "stay" (confirmed, no wheel).
 */
export function revealOutcome({ open, phase, label }) {
  if (!open || phase === "failed") return "drop";
  if (phase !== "confirmed") return "wait";
  return wheelForLabel(label) ? "reveal" : "stay";
}
