// Quiet Precision precision instruments (E-M1 Capture 1.0 design system, REQ-D06).
// Precision Instrument Library V2.0 (Figma 45:1180): Scale, Selector, Wheel, Axis, Relative control.
// Isolated components: they never talk to the camera. They render supported values handed in by the
// caller (camera capability mapping) and report the user's wish through onRequest. The caller sends it to
// the camera and feeds the readback back in with confirm(). Every tick is one real camera value.

// All input runs through the Precision Detent Engine: one detent per valid value, no gliding values,
// no kinetic scrolling, one feedback pulse per detent passed.
import { createDetent } from "./detent.js";
import { crownTarget } from "./views.js";

// ---------------------------------------------------------------------------------------------
// Value model: requested -> pending -> confirmed (or failed). Pure, no DOM, testable in node.
// ---------------------------------------------------------------------------------------------

/** Normalise a list of camera stops: strings or {value,label,major,special}. Empty or duplicate lists are refused. */
export function normStops(stops) {
  if (!Array.isArray(stops) || stops.length === 0) throw new Error("stops: need at least one supported camera value");
  const out = stops.map((s) => (typeof s === "object" && s !== null
    ? { value: String(s.value), label: String(s.label ?? s.value), major: s.major ?? null, special: !!s.special }
    : { value: String(s), label: String(s), major: null, special: false }));
  const seen = new Set();
  for (const s of out) {
    if (seen.has(s.value)) throw new Error(`stops: duplicate value ${s.value}`);
    seen.add(s.value);
  }
  return out;
}

/** Index of a camera value in the stops, or -1 (an unknown readback is never snapped to a neighbour). */
export function indexOfValue(stops, value) {
  return stops.findIndex((s) => s.value === String(value));
}

/** Clamp an index into the stop range. */
export function clampIndex(stops, i) {
  return Math.max(0, Math.min(stops.length - 1, Math.round(i)));
}

/**
 * State of one camera value. The confirmed value (what the camera read back) is tracked apart from the visible
 * selection, so a choice shows at once and the camera's answer is reconciled later (Gallery 1.1, decision 01).
 *   confirmed:   last value the camera read back (null until the first readback)
 *   requested:   the user's newest choice, not yet sent
 *   pending:     sent to the camera, no readback yet
 *   error:       the camera refused; confirmed stays what the camera said and failedValue names the refused choice
 *   uncertain:   the outcome is unknown (no answer, disconnected): the camera must be read before another write
 *   delayed:     the command in flight has taken longer than the hint delay (set by the command gate)
 *   requestId:   id of the newest command sent for this value (set by the command gate)
 * One ValueState per camera value; QCP, SCP and any other view share the same object (one value source).
 */
export class ValueState {
  constructor(stops, confirmedValue = null) {
    this.stops = normStops(stops);
    this.confirmed = confirmedValue === null ? null : String(confirmedValue);
    this.requested = null;
    this.pending = null;
    this.error = null;
    this.failedValue = null;
    this.uncertain = false;
    this.delayed = false;
    this.requestId = 0;
  }

  /** Where the value is in its life: requested, pending, failed, unknown or confirmed (logic and tests). */
  get phase() {
    if (this.requested !== null) return "requested"; // newest local selection, not sent yet (an older one may be in flight)
    if (this.uncertain) return "unknown";
    if (this.error) return "failed";
    if (this.pending !== null) return "pending";
    return "confirmed";
  }

  /**
   * What the user is told: "confirmed" (nothing: a selection and a quick acknowledgement are silent), "pending" (the
   * camera takes longer than the hint delay), "failed" (refused) or "unknown" (check the camera).
   */
  get cue() {
    if (this.uncertain) return "unknown";
    if (this.pending !== null) return this.delayed ? "pending" : "confirmed";
    if (this.requested !== null) return "confirmed";
    return this.error ? "failed" : "confirmed";
  }

  /** The value to show: the newest local selection, else the one in flight, else the camera's value. */
  get shown() {
    return this.requested ?? this.pending ?? this.confirmed;
  }

  get shownIndex() {
    const v = this.shown;
    return v === null ? -1 : indexOfValue(this.stops, v);
  }

  /** User wish. Returns false (and changes nothing) for a value that is not a supported stop. */
  request(value) {
    const v = String(value);
    if (indexOfValue(this.stops, v) < 0) return false;
    this.error = null;
    this.failedValue = null;
    // Back to what the camera has (or to what is already on its way): nothing new to send.
    if ((this.pending === null && v === this.confirmed && !this.uncertain) || v === this.pending) { this.requested = null; return true; }
    this.requested = v;
    return true;
  }

  /** The caller hands the wish to the camera adapter. Returns the value sent, or null if nothing to send. */
  send() {
    if (this.requested === null) return null;
    this.pending = this.requested;
    this.requested = null;
    this.delayed = false;
    return this.pending;
  }

  /** Camera readback. The camera's value always wins; a different readback means the wish was not taken. */
  confirm(value) {
    const v = value === null || value === undefined ? null : String(value);
    const asked = this.pending;
    this.confirmed = v;
    this.pending = null;
    this.delayed = false;
    this.uncertain = false;
    const kept = asked !== null && v !== asked;
    this.error = kept ? `camera kept ${v}` : null;
    this.failedValue = kept ? asked : null;
    return this.error === null;
  }

  /** The camera refused. The confirmed value stays the camera's; the refused choice is kept for Retry. */
  fail(message) {
    this.failedValue = this.pending;
    this.pending = null;
    this.delayed = false;
    this.error = String(message || "not confirmed");
  }

  /** No answer or the connection is gone: the outcome is unknown until the camera is read again (confirm()). */
  lose(message) {
    this.pending = null;
    this.delayed = false;
    this.error = null;
    this.failedValue = null;
    this.uncertain = true;
    this.lostReason = String(message || "no answer");
  }

  /** Ask again for the refused choice (the user's Retry). False when there is none or it is no longer a valid stop. */
  retry() {
    const v = this.failedValue;
    if (v === null || this.pending !== null) return false;
    return this.request(v) && this.requested !== null;
  }

  /** Swap in a new list of supported stops (lens, mode or step-size change). Drops wishes that are no longer valid. */
  setStops(stops) {
    this.stops = normStops(stops);
    for (const k of ["requested", "pending", "failedValue"]) {
      if (this[k] !== null && indexOfValue(this.stops, this[k]) < 0) this[k] = null;
    }
  }
}

// ---------------------------------------------------------------------------------------------
// Adaptive Precision Scale V2.0: every tick has a purpose. Ticks, labels and snap positions come
// from the same capability list. Major = a relevant main value of that parameter, minor = a real
// intermediate stop; special values (AUTO, LOW, BULB, LIVE ...) are semantic, not numbers.
// ---------------------------------------------------------------------------------------------

const near = (x, tol) => Math.abs(x - Math.round(x)) < tol;

/** Special (non-numeric) camera values and their display label. Values are the camera's own strings. */
export const SPECIAL_LABELS = {
  auto: "AUTO", low: "LOW", livebulb: "BULB", bulb: "BULB", livetime: "LIVE TIME", livecomp: "LIVECOMP",
};

/** Shutter value string (Wi-Fi style: '250' = 1/250 s, '2"' = 2 s) in seconds, or null if special. */
export function shutterSeconds(v) {
  const s = String(v);
  if (s.endsWith('"')) return parseFloat(s);
  const n = parseFloat(s);
  return Number.isFinite(n) && n > 0 ? 1 / n : null;
}

/**
 * Is this camera value a main value of the parameter? Separate rules per kind, independent of the step
 * size the camera uses (1/3, 1/2 or 1 EV lists all mark the same full stops; ISO has its own steps).
 */
export function isMainValue(kind, value) {
  const s = String(value);
  if (SPECIAL_LABELS[s.toLowerCase()]) return false;
  const n = parseFloat(s);
  switch (kind) {
    case "aperture": return n > 0 && near(2 * Math.log2(n), 0.1);           // f/1, 1.4, 2, 2.8 ... 22
    case "shutter": { const t = shutterSeconds(s); return t !== null && near(Math.log2(t), 0.1); } // 1/250, 1/125 ... 1", 2" ...
    case "iso": return n > 0 && near(Math.log2(n / 100), 0.05);            // 200, 400, 800 ...
    case "ev": return Number.isFinite(n) && near(n, 0.01);                  // whole EV
    case "kelvin": return n % 1000 === 0;                                   // 2000, 3000 ... K
    case "axis": return n === 0;                                             // the neutral centre
    default: return true;
  }
}

/**
 * Build labelled stops for a parameter from the camera's own list. Nothing is added or interpolated:
 * the result has exactly one entry per camera value, in camera order.
 */
export function stopsFor(kind, values, labelFn) {
  return values.map((v) => {
    const s = String(v);
    const sp = SPECIAL_LABELS[s.toLowerCase()];
    return {
      value: s,
      label: sp || (labelFn ? labelFn(s) : s),
      special: !!sp,
      major: !sp && isMainValue(kind, s),
    };
  });
}

/** Major flag of stop i: from the stop itself, else every stop (short lists) is major. */
export function stopIsMajor(stops, i) {
  const s = stops[i];
  return s.major === null || s.major === undefined ? true : !!s.major;
}

/**
 * x position of every stop on the strip (one stop = one tick). A change between a special value and a
 * numeric value gets a gap of 3/4 step, so AUTO/LOW/BULB stand apart. No extra stops are created.
 */
export function scaleLayout(stops, step) {
  const xs = [];
  let x = 0;
  for (let i = 0; i < stops.length; i++) {
    if (i > 0) x += step + (stops[i].special !== stops[i - 1].special ? step * 0.75 : 0);
    xs.push(x);
  }
  return xs;
}

/** Index of the stop nearest to strip position x. */
export function nearestStop(xs, x) {
  let best = 0;
  for (let i = 1; i < xs.length; i++) if (Math.abs(xs[i] - x) < Math.abs(xs[best] - x)) best = i;
  return best;
}

/** Strip offset so that strip position x sits under the centre marker (Center Lock). */
export function centerLockOffset(x, width) {
  return width / 2 - x;
}

/** Strip position after a drag of dx pixels from startX. Center Lock moves the scale, Fixed Range the marker. */
export function dragToX(startX, dx, variant) {
  return variant === "fixed" ? startX + dx : startX - dx;
}

/** Fixed Range: map layout positions onto the available width with a side padding. */
export function fitLayout(xs, width, pad) {
  const span = xs[xs.length - 1] || 1;
  const k = xs.length > 1 ? (width - 2 * pad) / span : 0;
  return xs.map((x) => pad + x * k);
}

// ---------------------------------------------------------------------------------------------
// Value typography (Typography Refinement V1.1) and Precision Value Formatting V1.0 (2026-11-28), system wide:
// minus = reduction (real minus sign "−"), plus = increase, 0 = the neutral start value (no "±"), an em dash "—" =
// a value that is not known. Sign and digits share one weight; tabular figures (qp-num) keep changes calm.
// Hue indices and categorical colour filters keep their own semantics. The camera value itself never changes.
// ---------------------------------------------------------------------------------------------

const MINUS = "\u2212";
/** The one placeholder for an unknown (or not available) value. */
export const UNKNOWN = "\u2014";
/** Signed number by the formatting rule: −2, 0, +2 (digits = decimals, e.g. 1 for EV: −0.3, 0.0, +0.3). */
export function signed(n, digits = 0) {
  if (!Number.isFinite(n)) return UNKNOWN;
  const a = Math.abs(n).toFixed(digits);
  if (Number(a) === 0) return a;
  return n < 0 ? `${MINUS}${a}` : `+${a}`;
}

/** formatValue(kind, stop) -> {prefix, text, unit, word}; special values (AUTO, LOW, BULB ...) are words (word: true). */
export function formatValue(kind, stop) {
  const label = stop.label;
  if (stop.special) return { prefix: "", text: label, unit: "", word: true };
  switch (kind) {
    case "aperture": return { prefix: "ƒ", text: label, unit: "" };
    case "shutter": return /"$/.test(label) ? { prefix: "", text: label.slice(0, -1), unit: "s" } : { prefix: "", text: `1/${label}`, unit: "" };
    case "ev": {
      const n = parseFloat(stop.value);
      if (!Number.isFinite(n)) return { prefix: "", text: label, unit: "" };
      return { prefix: "", text: signed(n, 1), unit: "" };
    }
    case "kelvin": return { prefix: "", text: label, unit: "K" };
    default: return { prefix: "", text: label, unit: "" };
  }
}

/** Plain text of a formatted value (titles, aria, tests). */
export function valueText(f) {
  return `${f.prefix}${f.text}${f.unit ? ` ${f.unit}` : ""}`;
}

/** Write a formatted value into an element as prefix / digits / unit parts (no line break inside). */
export function setValue(target, f) {
  target.textContent = "";
  if (f.prefix) { const p = document.createElement("span"); p.className = "qp-prefix"; p.textContent = f.prefix; target.appendChild(p); }
  if (f.word) { const w = document.createElement("span"); w.className = "qp-word"; w.textContent = f.text; target.appendChild(w); }
  else target.appendChild(document.createTextNode(f.text));
  if (f.unit) { const u = document.createElement("span"); u.className = "qp-unit"; u.textContent = f.unit; target.appendChild(u); }
  target.setAttribute("aria-label", valueText(f));
}

// ---------------------------------------------------------------------------------------------
// DOM helpers
// ---------------------------------------------------------------------------------------------

const SVGNS = "http://www.w3.org/2000/svg";
let iconBase = "/ds/icons.svg";
/** Where the sprite lives (the gallery and the app both serve it from /ds/). */
export function setIconBase(url) { iconBase = url; }

export function icon(name, cls = "qp-icon") {
  const s = document.createElementNS(SVGNS, "svg");
  s.setAttribute("class", cls);
  s.setAttribute("aria-hidden", "true");
  const u = document.createElementNS(SVGNS, "use");
  u.setAttribute("href", `${iconBase}#i-${name}`);
  s.appendChild(u);
  return s;
}

export function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

export function stateClass(cue) {
  return `qp-state-${cue}`;
}

/**
 * What a value's hint line says (Gallery 1.1, decision 01). A selection and a quick acknowledgement say nothing.
 *   pending -> "Pending" (only after the hint delay), failed -> "<refused choice> failed" with Retry,
 *   unknown -> "Check camera" (the camera is read before another write).
 * labelOf(value) gives the readable name of a camera value. Returns null when there is nothing to say.
 */
export function hintFor(state, labelOf = (v) => v) {
  if (!state) return null;
  const cue = state.cue;
  if (cue === "pending") return { cue, text: "Pending", short: "Pending" };
  if (cue === "failed") {
    const v = state.failedValue;
    return { cue, text: v === null ? "Not confirmed" : `${labelOf(v)} failed`, short: "Failed", action: v === null ? null : "retry", actionLabel: "Retry" };
  }
  if (cue === "unknown") return { cue, text: "Check camera", short: "Check", action: "check", actionLabel: "Read again" };
  return null;
}

/** A hint line element: text plus, where the user can act, one small button. onAction(action) is the user's tap. */
export function mountHint(host, onAction) {
  const root = el("div", "qp-hint");
  const text = el("span", "qp-hint-text");
  const btn = el("button", "qp-hint-action");
  btn.type = "button";
  root.append(text, btn);
  host?.appendChild(root);
  let action = null;
  btn.addEventListener("click", (e) => { e.stopPropagation(); if (action) onAction?.(action); });
  return {
    el: root,
    set(h) {
      root.dataset.cue = h?.cue || "";
      text.textContent = h?.text || "";
      action = h?.action || null;
      btn.hidden = !action;
      btn.textContent = h?.actionLabel || "";
      if (action) btn.setAttribute("aria-label", `${h.actionLabel}: ${h.text}`);
    },
  };
}

// ---------------------------------------------------------------------------------------------
// Scale Layout V2.2 (Figma 57:1312): variant per parameter, labels by measured width, shutter modes apart
// ---------------------------------------------------------------------------------------------

/** Fixed Range only where the whole valid range can be shown sensibly; everything else is Center Lock. */
export const FIXED_RANGE_KINDS = new Set(["iso", "aperture", "ev"]);

/** Smallest tick distance (px) at which a Fixed Range scale still shows every camera value as its own tick. */
export const FIXED_MIN_STEP = 6;

/**
 * Can Fixed Range show the whole valid list sensibly at this width? Every tick must keep FIXED_MIN_STEP px
 * to the next one; otherwise the scale stays Center Lock (Precision Scale V2.2).
 */
export function fixedRangeFits(xs, width, pad) {
  if (xs.length < 2) return true;
  const span = xs[xs.length - 1] || 1;
  const k = (width - 2 * pad) / span;
  let min = Infinity;
  for (let i = 1; i < xs.length; i++) min = Math.min(min, (xs[i] - xs[i - 1]) * k);
  return min >= FIXED_MIN_STEP;
}

/** The variant a scale may use: Fixed Range only for ISO, aperture and EV (and correction axes). */
export function allowedVariant(kind, wanted) {
  return wanted === "fixed" && (FIXED_RANGE_KINDS.has(kind) || kind === "axis") ? "fixed" : "center";
}

/**
 * Split a camera list into numeric stops (on the scale) and categorical modes (own access in the same
 * instrument). Shutter: BULB, LIVE TIME, LIVECOMP are modes, not exposure times. Other kinds keep their
 * semantic stops on the scale (ISO AUTO/LOW are short and sit at the end with a gap).
 * Returns index lists into the full camera list; nothing is dropped.
 */
export function splitModes(kind, stops) {
  const numeric = [];
  const modes = [];
  stops.forEach((s, i) => ((kind === "shutter" && s.special) ? modes : numeric).push(i));
  return { numeric, modes };
}

/**
 * Which tick labels to show (Scale Layout V2.2). Every tick stays; only labels thin out.
 *   xs:     tick centre positions (px), widths: measured label widths (px)
 *   eligible(i): may this tick carry a label (main values, semantic words, the active value)
 *   active: index of the current value (always labelled), gap: minimum free space between labels
 * Priority: the active value, then the range limits, then the other eligible ticks by distance from the
 * active one. A label is shown only if it keeps `gap` px to every label already placed.
 */
export function pickLabels(xs, widths, eligible, active, gap = 8) {
  const n = xs.length;
  const order = [];
  if (active >= 0 && active < n) order.push(active);
  for (const e of [0, n - 1]) if (e !== active && e >= 0 && eligible(e)) order.push(e);
  const rest = [];
  for (let i = 0; i < n; i++) if (i !== active && i !== 0 && i !== n - 1 && eligible(i)) rest.push(i);
  rest.sort((a, b) => Math.abs(a - active) - Math.abs(b - active) || a - b);
  order.push(...rest);
  const placed = [];
  const shown = new Set();
  for (const i of order) {
    const l = xs[i] - widths[i] / 2;
    const r = xs[i] + widths[i] / 2;
    if (placed.every(([pl, pr]) => r + gap <= pl || l >= pr + gap)) { placed.push([l, r]); shown.add(i); }
  }
  return shown;
}

/**
 * Rendered widths (px) of scale labels, measured in the DOM with the label's own classes, so tabular figures,
 * tracking and the loaded font count exactly as drawn (a canvas measure misses font-variant-numeric).
 */
export function measureLabels(strip, items) {
  const box = document.createElement("div");
  box.style.cssText = "position:absolute;visibility:hidden;left:0;top:0;white-space:nowrap";
  strip.appendChild(box);
  const widths = items.map(({ text, special }) => {
    const t = document.createElement("span");
    t.className = special ? "qp-tick special" : "qp-tick";
    t.style.cssText = "position:static;display:inline-block;width:auto;height:auto;margin:0;transform:none";
    const l = document.createElement("span");
    l.className = "qp-tick-label qp-num";
    l.style.cssText = "position:static;width:auto;left:auto;top:auto;visibility:visible";
    l.textContent = text;
    t.appendChild(l);
    box.appendChild(t);
    return l.getBoundingClientRect().width;
  });
  box.remove();
  return widths;
}

// ---------------------------------------------------------------------------------------------
// Precision Scale (Center Lock default, Fixed Range alternative for ISO / aperture / EV)
// ---------------------------------------------------------------------------------------------

/**
 * mountScale(host, {state, kind, label, variant, format, ends, feedback, detent, onRequest})
 *   state:      ValueState; its stops carry major/special flags (see stopsFor)
 *   kind:       aperture | shutter | iso | ev | kelvin | axis; decides the allowed variant and the mode split
 *   variant:    "center" (Center Lock, standard) or "fixed" (Fixed Range, only ISO, aperture, EV)
 *   ends:       optional [left, right] end labels (Precision Axis)
 *   onRequest:  called with the requested camera value on every detent (tap, drag, wheel, key, crown) and on a
 *               mode choice; the caller sends it through a command gate. Choosing a mode never starts an exposure.
 * Direct operation only: drag, swipe, tap, wheel/trackpad, arrow keys and crown on the scale; no extra slider.
 * Detents only: the scale never rests between two values and does not coast after release.
 */
export function mountScale(host, opts) {
  const o = { variant: "center", format: (s) => s.label, label: "Value", kind: "value", ...opts };
  o.variant = allowedVariant(o.kind, o.variant);
  const wrap = el("div", "qp-scale-wrap");
  const root = el("div", "qp-scale");
  root.tabIndex = 0;
  root.setAttribute("role", "slider");
  root.setAttribute("aria-label", o.label);
  const strip = el("div", "qp-scale-strip");
  const marker = el("div", "qp-scale-marker");
  root.append(strip, marker);
  if (o.ends) {
    root.classList.add("qp-axis-scale");
    root.append(el("span", "qp-axis-end left", o.ends[0]), el("span", "qp-axis-end right", o.ends[1]));
  }
  const modeRow = el("div", "qp-scale-modes");
  modeRow.setAttribute("role", "radiogroup");
  modeRow.setAttribute("aria-label", `${o.label} modes`);
  wrap.append(root, modeRow);
  host.appendChild(wrap);

  let split = splitModes(o.kind, o.state.stops); // indices into the full camera list
  let xs = [];          // strip position of every numeric stop (px)
  let widths = [];      // measured label width of every numeric stop (px)
  let pointer = null;   // {x, startX, moved, target}

  const step = () => parseFloat(getComputedStyle(root).getPropertyValue("--qp-tick-step")) || 41;
  const view = () => split.numeric.map((i) => o.state.stops[i]);
  const fullIndex = () => o.state.shownIndex;
  const viewIndexOf = (fi) => split.numeric.indexOf(fi);

  // One detent per numeric camera value. A detent changes value display, scale position and marker together.
  const engine = createDetent({
    count: split.numeric.length,
    index: Math.max(0, viewIndexOf(fullIndex())),
    config: o.detent,
    onDetent: (vi, dir, source) => choose(split.numeric[vi], source),
  });

  function choose(fi, source) {
    o.feedback?.pulse(source);
    const s = o.state.stops[fi];
    o.state.request(s.value);
    render();
    o.onRequest?.(s.value, source);
  }

  // Variant in use: Fixed Range falls back to Center Lock while the whole list does not fit the width.
  let used = o.variant;

  // While a shutter mode is active, the first turn of the scale (key, wheel, drag, tap on the marked time) only
  // goes back to the last numeric time; the next turn steps on from there.
  function backToTime(source) {
    if (viewIndexOf(fullIndex()) >= 0) return false;
    choose(split.numeric[engine.index], source);
    return true;
  }

  function computeXs() {
    const base = scaleLayout(view(), step());
    const pad = o.ends ? 36 : 24;
    used = o.variant === "fixed" && (root.clientWidth === 0 || fixedRangeFits(base, root.clientWidth, pad)) ? "fixed" : "center";
    root.dataset.variant = used;
    xs = used === "fixed" ? fitLayout(base, root.clientWidth, pad) : base;
    widths = measureLabels(strip, view().map((s) => ({ text: s.special ? s.label : o.format(s), special: s.special })));
  }

  function build() {
    strip.textContent = "";
    view().forEach((s, vi) => {
      const t = el("button", "qp-tick");
      t.type = "button";
      t.tabIndex = -1;
      t.dataset.i = vi;
      t.dataset.value = s.value;
      t.setAttribute("aria-label", o.format(s));
      if (s.special) t.classList.add("special");
      else if (stopIsMajor(view(), vi)) t.classList.add("major");
      t.appendChild(el("span", "qp-tick-label qp-num", s.special ? s.label : o.format(s)));
      strip.appendChild(t);
    });
    modeRow.textContent = "";
    modeRow.hidden = split.modes.length === 0;
    for (const fi of split.modes) {
      const s = o.state.stops[fi];
      const b = el("button", "qp-mode", s.label);
      b.type = "button";
      b.dataset.fi = fi;
      b.dataset.value = s.value;
      b.setAttribute("role", "radio");
      modeRow.appendChild(b);
    }
    computeXs();
  }

  function layout(vi) {
    const w = root.clientWidth;
    const ticks = strip.children;
    const onScale = viewIndexOf(fullIndex()) >= 0;
    // A label is only offered while it lies completely inside the scale's visible window (Collision QA: no label cut by
    // the scale edge); in Center Lock the strip moves, so the window is judged at the current offset
    const x = xs[vi] ?? 0;
    const off = used === "fixed" ? 0 : centerLockOffset(x, w);
    const fits = (k) => { const half = (widths[k] || 0) / 2; return xs[k] + off - half >= 0 && xs[k] + off + half <= w; };
    const eligible = (k) => (ticks[k].classList.contains("major") || ticks[k].classList.contains("special")) && ((onScale && k === vi) || fits(k));
    const gap = parseFloat(getComputedStyle(root).getPropertyValue("--qp-label-gap")) || 8;
    const shown = pickLabels(xs, widths, eligible, onScale ? vi : -1, gap);
    for (let k = 0; k < ticks.length; k++) {
      ticks[k].style.transform = `translateX(${xs[k]}px)`;
      ticks[k].classList.toggle("active", onScale && k === vi);
      ticks[k].classList.toggle("labelled", shown.has(k));
    }
    marker.hidden = !onScale;
    if (used === "fixed") {
      strip.style.transform = "";
      marker.style.transform = `translateX(${x}px)`;
    } else {
      strip.style.transform = `translateX(${centerLockOffset(x, w)}px)`;
      marker.style.transform = `translateX(${w / 2}px)`;
    }
    const fi = fullIndex();
    for (const b of modeRow.children) {
      const on = +b.dataset.fi === fi;
      b.classList.toggle("active", on);
      b.setAttribute("aria-checked", on ? "true" : "false");
    }
  }

  function render() {
    const fi = fullIndex();
    const vi = viewIndexOf(fi);
    if (vi >= 0 && vi !== engine.index) engine.set(vi); // readback or list change: no pulse
    root.className = `qp-scale ${o.ends ? "qp-axis-scale " : ""}${stateClass(o.state.cue)}${pointer?.moved ? " dragging" : ""}`;
    root.dataset.phase = o.state.phase;
    root.setAttribute("aria-valuemin", 0);
    root.setAttribute("aria-valuemax", split.numeric.length - 1);
    root.setAttribute("aria-valuenow", Math.max(0, engine.index));
    const s = o.state.stops[fi];
    const cue = o.state.cue;
    root.setAttribute("aria-valuetext", s ? `${s.special ? s.label : o.format(s)}${cue === "confirmed" ? "" : `, ${cue}`}` : "unknown");
    root.setAttribute("aria-busy", cue === "pending" ? "true" : "false");
    layout(engine.index);
  }

  root.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    root.setPointerCapture(e.pointerId);
    pointer = { x: e.clientX, startX: xs[engine.index], moved: false, target: e.target };
  });
  root.addEventListener("pointermove", (e) => {
    if (!pointer) return;
    const dx = e.clientX - pointer.x;
    if (!pointer.moved && Math.abs(dx) <= 4) return;
    pointer.moved = true;
    const src = e.pointerType === "touch" ? "touch" : "drag";
    if (backToTime(src)) pointer = { ...pointer, x: e.clientX, startX: xs[engine.index] };
    // The finger position picks the nearest real stop; every stop in between is passed as a detent.
    engine.dragToIndex(nearestStop(xs, dragToX(pointer.startX, e.clientX - pointer.x, used)), src);
  });
  const end = () => {
    if (!pointer) return;
    const p = pointer;
    pointer = null;
    if (!p.moved) {
      const t = p.target.closest?.(".qp-tick"); // tap on a tick: one jump; elsewhere: nothing
      if (t) {
        const vi = +t.dataset.i;
        // From a mode back to the same numeric value: no detent travelled, but a new choice
        if (!(vi === engine.index && backToTime("tap"))) engine.jump(vi, "tap");
      }
    }
    render();
  };
  root.addEventListener("pointerup", end);
  root.addEventListener("pointercancel", end);
  root.addEventListener("wheel", (e) => {
    e.preventDefault();
    if (backToTime("wheel")) return;
    const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    engine.wheel(e.deltaMode === 1 ? d * 16 : d, "wheel");
  }, { passive: false });
  root.addEventListener("keydown", (e) => {
    const k = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key];
    const to = k ? null : { Home: 0, End: split.numeric.length - 1 }[e.key];
    if (!k && to === undefined) return;
    e.preventDefault();
    if (backToTime("key")) return;
    if (k) engine.step(k, "key");
    else engine.jump(to, "key");
  });
  // Mode access: a categorical choice inside the same instrument. It only sets the shutter mode; no exposure.
  modeRow.addEventListener("click", (e) => {
    const b = e.target.closest(".qp-mode");
    if (!b || +b.dataset.fi === fullIndex()) return;
    choose(+b.dataset.fi, "tap");
  });
  const ro = new ResizeObserver(() => { computeXs(); render(); });
  ro.observe(root);

  build();
  render();
  return {
    el: wrap,
    render,
    engine,
    /** Digital Crown or another rotary input; native=true when the platform already gives crown haptics. */
    crown(delta, native = false) { return engine.crown(delta, native ? "crown-native" : "crown"); },
    setStops(stops) {
      o.state.setStops(stops);
      split = splitModes(o.kind, o.state.stops);
      engine.setCount(split.numeric.length, Math.max(0, viewIndexOf(fullIndex())));
      build(); render();
    },
    setVariant(v) { o.variant = allowedVariant(o.kind, v); build(); render(); },
    /** The variant in use (Fixed Range may fall back to Center Lock on a narrow panel). */
    get variant() { return used; },
    destroy() { ro.disconnect(); wrap.remove(); },
  };
}

// ---------------------------------------------------------------------------------------------
// Precision Axis: one independent correction axis (e.g. WB A-B, G-M) on the same scale engine.
// Without a mapped value list it shows that the axis is not available instead of inventing a range.
// ---------------------------------------------------------------------------------------------

/** mountAxis(host, {state|null, label, ends:[left,right], reason, onRequest}) */
export function mountAxis(host, opts) {
  const root = el("div", "qp-axis");
  root.append(el("span", "qp-param-label", opts.label));
  host.appendChild(root);
  if (!opts.state) {
    const empty = el("div", "qp-axis-empty");
    empty.append(el("span", "qp-axis-end", opts.ends[0]), el("span", "qp-axis-note", opts.reason || "Not available"), el("span", "qp-axis-end", opts.ends[1]));
    root.appendChild(empty);
    return { el: root, render() {}, destroy() { root.remove(); } };
  }
  const scale = mountScale(root, { state: opts.state, label: opts.label, kind: "axis", variant: "fixed", ends: opts.ends,
    feedback: opts.feedback, detent: opts.detent, onRequest: opts.onRequest });
  return { el: root, render: scale.render, crown: scale.crown, destroy() { scale.destroy(); root.remove(); } };
}

// ---------------------------------------------------------------------------------------------
// Precision Selector: categorical choices (WB presets, AF modes, metering, picture modes).
// One stop per available mode, no interpolation; tap, swipe across the row, or arrow keys.
// ---------------------------------------------------------------------------------------------

/**
 * mountSelector(host, {state, options, label, display, onRequest})
 *   options: [{value, label, short?, icon?}] in camera order; state.stops must hold the same values
 *   display(option) -> {big, sub, cue?, icon?}: the large value (string, or {prefix, text, unit, word} parts),
 *               the name under it, optionally the cue of a value shown instead of the selector's own (CWB Kelvin),
 *               and icon:false where the large value already says what the glyph would (WB AUTO)
 *   groups:     optional [[value, ...], ...]: semantic groups shown as separate rows (WB presets / custom WB);
 *               the detent order stays the camera order
 *   onValueTap: called when the large value is tapped: the caller returns to the overview without a write. A tap, Enter
 *               or Space on the option that is already chosen does nothing: the selector stays open (Gallery 1.1, 02).
 *   captions:   true shows a short caption under every icon option (op.caption, else short or label); false shows the
 *               icons alone. The accessible names, the selected state and the 32 x 2 marker space stay either way.
 *   columns:    optional fixed column count for every group; groups are then laid out cell by cell and null in a
 *               group is an empty cell (drive: Normal | Anti-Shock | Silent, a missing variant stays a gap)
 *   centerLock: one horizontal row (no groups) whose chosen option sits in the middle with its neighbours visible, as on the
 *               Precision Scale: swipe, scroll or tap; the centred option is the choice (one request, after the swipe settles)
 * A categorical selector has no scale ticks: the active option is amber with a short underline.
 */
export function mountSelector(host, opts) {
  const o = { display: (op) => ({ big: op.short || op.label, sub: op.label }), ...opts };
  const byValue = new Map(o.options.map((op) => [String(op.value), op]));
  for (const s of o.state.stops) if (!byValue.has(s.value)) throw new Error(`selector: no option for camera value ${s.value}`);
  const root = el("div", "qp-selector");
  const head = el("div", "qp-selector-head");
  const lab = el("div", "qp-active-label", o.label);
  const ic = el("div", "qp-selector-icon");
  const big = el("output", "qp-selector-big qp-num"); // the radio group announces the choice
  const sub = el("div", "qp-selector-sub");
  head.append(lab, ic, big, sub);
  const row = el("div", o.groups ? "qp-selector-groups" : `qp-selector-row${o.centerLock ? " qp-selector-center" : ""}`);
  row.setAttribute("role", "radiogroup");
  row.setAttribute("aria-label", o.label);
  const groupRows = (o.groups || []).map((g) => {
    const r = el("div", "qp-selector-group");
    r.setAttribute("role", "group");
    if (o.columns) {
      r.dataset.cols = o.columns;
      g.forEach((v, k) => { if (v === null) { const gap = el("span", "qp-option-gap"); gap.style.order = k; gap.setAttribute("aria-hidden", "true"); r.appendChild(gap); } });
    } else r.dataset.count = g.length;
    row.appendChild(r);
    return { r, values: new Set(g.filter((v) => v !== null).map(String)), at: new Map(g.map((v, k) => [String(v), k])) };
  });
  root.append(head, row);
  host.appendChild(root);

  const btns = o.state.stops.map((s, i) => {
    const op = byValue.get(s.value);
    const b = el("button", "qp-option");
    b.type = "button";
    b.setAttribute("role", "radio");
    b.dataset.i = i;
    b.dataset.value = s.value;
    b.setAttribute("aria-label", op.label);
    b.title = op.title || op.label;
    if (op.icon) b.appendChild(icon(op.icon, "qp-icon qp-option-icon"));
    else b.appendChild(el("span", "qp-option-text", op.short || op.label));
    // The caption line exists for every option (an icon's short name; empty under a text option) so a row keeps one baseline
    b.appendChild(el("span", "qp-option-caption", op.icon ? (op.caption ?? op.short ?? op.label) : ""));
    b.appendChild(el("span", "qp-option-mark"));
    const gr = groupRows.find((g) => g.values.has(String(s.value)));
    if (gr && o.columns) b.style.order = gr.at.get(String(s.value));
    (gr?.r || groupRows[groupRows.length - 1]?.r || row).appendChild(b);
    return b;
  });

  function render() {
    const i = o.state.shownIndex;
    if (engine && i >= 0 && i !== engine.index) engine.set(i); // readback: no pulse
    const op = i >= 0 ? byValue.get(o.state.stops[i].value) : null;
    const d = op ? o.display(op) : { big: UNKNOWN, sub: "" };
    // A long word in the dominant slot takes the word size (never wider than the panel); numbers keep the full size
    if (typeof d.big === "object") setValue(big, { prefix: "", unit: "", ...d.big });
    else if (typeof d.big === "string" && d.big.length > 8) setValue(big, { prefix: "", text: d.big, unit: "", word: true });
    else big.textContent = d.big;
    big.hidden = !d.big;
    sub.textContent = d.sub || "";
    ic.textContent = "";
    if (op?.icon && d.icon !== false) ic.appendChild(icon(op.icon, "qp-icon qp-icon-primary"));
    ic.hidden = !ic.firstChild;
    root.className = `qp-selector ${stateClass(d.cue || o.state.cue)}`;
    root.dataset.captions = o.captions || o.centerLock ? "on" : "off"; // a Center Lock row always names its options
    btns.forEach((b, k) => {
      b.setAttribute("aria-checked", k === i ? "true" : "false");
      b.tabIndex = k === Math.max(0, i) ? 0 : -1;
      b.classList.toggle("active", k === i);
    });
    if (o.centerLock) centerActive(false);
  }

  // Center Lock: the chosen option sits in the middle of the row. Our own scrolling does not count as a swipe.
  let quiet = 0;
  function centerActive(smooth) {
    const b = btns[Math.max(0, o.state.shownIndex)];
    if (!b || !row.clientWidth) return;
    const left = b.offsetLeft + b.offsetWidth / 2 - row.clientWidth / 2;
    if (Math.abs(row.scrollLeft - left) < 1) return;
    quiet = Date.now() + (smooth ? 450 : 120);
    row.scrollTo({ left, behavior: smooth ? "smooth" : "auto" });
  }
  let settle = null;
  if (o.centerLock) {
    row.addEventListener("scroll", () => {
      if (Date.now() < quiet) return;
      clearTimeout(settle);
      settle = setTimeout(() => {
        const mid = row.scrollLeft + row.clientWidth / 2;
        let best = 0;
        btns.forEach((b, k) => { if (Math.abs(b.offsetLeft + b.offsetWidth / 2 - mid) < Math.abs(btns[best].offsetLeft + btns[best].offsetWidth / 2 - mid)) best = k; });
        if (best !== engine.index) engine.jump(best, "touch"); // one request for the option the swipe came to rest on
      }, 140);
    }, { passive: true });
  }

  const engine = createDetent({
    count: o.state.stops.length,
    index: Math.max(0, o.state.shownIndex),
    config: o.detent,
    onDetent: (i, dir, source) => {
      o.feedback?.pulse(source);
      const s = o.state.stops[i];
      o.state.request(s.value);
      render();
      if (o.centerLock) centerActive(true);
      o.onRequest?.(s.value, source);
    },
  });

  // A row wider than its box scrolls natively (tap to pick); a row that fits picks by dragging across it.
  const overflows = () => row.scrollWidth > row.clientWidth + 1;
  const fitMode = () => { row.style.touchAction = overflows() ? "pan-x pan-y" : "pan-y"; row.classList.toggle("scrolls", overflows()); };
  const ro = typeof ResizeObserver === "function" ? new ResizeObserver(() => { fitMode(); if (o.centerLock) centerActive(false); }) : null;
  ro?.observe(row);
  // Rows may wrap (White Balance): a hit needs both coordinates
  const hitIndex = (x, y) => btns.findIndex((b) => { const r = b.getBoundingClientRect(); return x >= r.left && x < r.right && y >= r.top && y < r.bottom; });

  let drag = null;
  row.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const scroll = overflows();
    if (!scroll) row.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, y: e.clientY, moved: false, scroll, target: e.target };
  });
  row.addEventListener("pointermove", (e) => {
    if (!drag) return;
    // Grouped rows (WB presets / custom) are also crossed vertically
    if (Math.hypot(e.clientX - drag.x, o.groups ? e.clientY - drag.y : 0) > 6) drag.moved = true;
    if (!drag.moved || drag.scroll) return;
    const hit = hitIndex(e.clientX, e.clientY);
    if (hit >= 0) engine.dragToIndex(hit, e.pointerType === "touch" ? "touch" : "drag"); // one detent per option passed
  });
  row.addEventListener("pointerup", () => {
    if (!drag) return;
    const d = drag;
    drag = null;
    if (d.moved) return;
    const b = d.target.closest?.(".qp-option");
    if (!b) return;
    engine.jump(+b.dataset.i, "tap"); // the option already chosen: no detent, no command, the selector stays open
  });
  row.addEventListener("pointercancel", () => { drag = null; });
  row.addEventListener("wheel", (e) => {
    if (overflows() && Math.abs(e.deltaX) > Math.abs(e.deltaY)) return; // horizontal trackpad scrolls the row
    e.preventDefault();
    engine.wheel(e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY, "wheel");
  }, { passive: false });
  row.addEventListener("keydown", (e) => {
    // Enter / Space on an option choose it; on the one already chosen nothing happens and the selector stays open
    if ((e.key === "Enter" || e.key === " ") && e.target.closest?.(".qp-option")) {
      e.preventDefault();
      engine.jump(+e.target.closest(".qp-option").dataset.i, "key");
      return;
    }
    // A fixed grid (columns): Up / Down go to the option above / below in the same column, gaps skipped
    if (o.columns && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      const c = btns[engine.index].getBoundingClientRect();
      const dir = e.key === "ArrowDown" ? 1 : -1;
      let best = -1, bd = Infinity;
      btns.forEach((b, i) => {
        const r = b.getBoundingClientRect();
        const dy = (r.top - c.top) * dir;
        if (dy <= 2) return;
        const d = dy * 4 + Math.abs(r.left - c.left);
        if (d < bd) { bd = d; best = i; }
      });
      if (best >= 0) engine.jump(best, "key");
      btns[engine.index].focus();
      return;
    }
    const k = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (!k) return;
    e.preventDefault();
    engine.step(k, "key");
    btns[engine.index].focus();
  });

  if (o.onValueTap) {
    big.classList.add("qp-value-return");
    big.addEventListener("click", () => o.onValueTap());
  }
  render();
  fitMode();
  return {
    el: root, render, engine,
    /** Captions under the icon options on or off; the selection does not change. */
    setCaptions(on) { o.captions = !!on; render(); },
    crown(delta, native = false) { return engine.crown(delta, native ? "crown-native" : "crown"); },
    destroy() { ro?.disconnect(); clearTimeout(settle); root.remove(); },
  };
}


// ---------------------------------------------------------------------------------------------
// White Balance Precision Selector (Figma 60:1324, Icon Audit V4.2): presets are chosen directly, with no
// numeric scale; only Custom WB (CWB) has a Center Lock Kelvin scale. The presets stay one tap away while
// CWB is active. Kelvin is shown only where it is known (manual preset value) or read from the camera.
// ---------------------------------------------------------------------------------------------

/** Is this WB option Custom WB (the only one with a Kelvin scale)? */
export const isCustomWb = (op) => op?.kelvin === "custom";

/**
 * Adaptive Value Display (WB Selector V2.0): what the WB head shows, without repeating what another element says.
 *   AUTO                  -> "AUTO" large, no icon above (the glyph would say AUTO a second time)
 *   preset                -> icon + the preset's name (Gallery 1.1, 11.14: the closed field and the head read the same
 *                            word); its Kelvin, where the manual gives one, stays in the option's title
 *   WB 1-4                -> "WB" + large slot number, no icon (the glyph reads "WB 1")
 *   CWB                   -> CWB icon + large Kelvin (+ Center Lock scale); without a Kelvin property (Wi-Fi) the
 *                            icon and the reason, never an invented number
 * The full name stays the accessible name of every option.
 */
export function wbDisplay(op, kelvin, kelvinNote, wbCue = "confirmed") {
  if (isCustomWb(op)) {
    const k = kelvin?.stops[kelvin.shownIndex];
    // An open WB mode request wins over the Kelvin value's own state
    if (k) return { icon: true, big: { text: k.label, unit: "K" }, sub: "", cue: wbCue !== "confirmed" ? wbCue : kelvin.cue };
    return { icon: true, big: "", sub: kelvinNote || "" };
  }
  const slot = /^WB\s*(\d)$/i.exec(op.short || "");
  if (slot) return { icon: false, big: { prefix: "WB", text: slot[1] }, sub: "" };
  if ((op.short || "").toUpperCase() === "AUTO") return { icon: false, big: "AUTO", sub: "" };
  return { icon: true, big: { text: op.label, word: op.label.length > 8 }, sub: "" };
}

/** Short text of a WB option for a compact place (QCP position, SCP tile): the name; Custom WB reads its Kelvin. */
export function wbShort(op, kelvin) {
  if (!op) return UNKNOWN;
  const d = wbDisplay(op, kelvin);
  if (isCustomWb(op)) return typeof d.big === "object" ? `${d.big.text} K` : "CWB";
  return op.short || op.label;
}

/**
 * mountWbSelector(host, {state, options, kelvin, kelvinNote, label, feedback, detent, onRequest})
 *   state:      ValueState of the WB mode (the camera's own preset list)
 *   options:    [{value, label, short?, icon, kelvin: number | "custom" | null}] in camera order
 *   kelvin:     ValueState of the body's Custom WB list, or null where the connection has no Kelvin property
 *   kelvinNote: short reason shown under CWB when kelvin is null (e.g. "Kelvin over USB only")
 *   onRequest(key, value, source): key "wb" for a preset, "kelvin" for a Custom WB value
 */
export function mountWbSelector(host, opts) {
  const o = { label: "WHITE BALANCE", ...opts };
  const root = el("div", "qp-wb-selector");
  host.appendChild(root);
  const byValue = new Map(o.options.map((op) => [String(op.value), op]));
  const current = () => byValue.get(String(o.state.shown));
  // Kelvin under every preset where it is known (manual p.58); CWB shows the body's current value (USB only);
  // the one-touch slots WB1-4 are measured by the body and report no Kelvin: nothing is invented.
  // CWB without a Kelvin property (Wi-Fi: the mode is selectable and readable, wbvalue 512, the Kelvin is not) stays
  // a normal option with no caption, like WB 1-4; no placeholder (Holm 2026-11-28). The head says why.
  const kelvinOf = (op) => (typeof op.kelvin === "number" ? `${op.kelvin} K`
    : isCustomWb(op) && o.kelvin ? `${o.kelvin.shown} K` : "");
  const caption = (op) => op.short || op.label;
  const title = (op) => (kelvinOf(op) ? `${op.label} \u00b7 ${kelvinOf(op)}` : op.label);
  // Two semantic groups: presets, then the custom ones (stored slots WB 1-4 and CWB), each its own row
  const custom = (op) => op.group === "custom" || isCustomWb(op);
  const groups = [o.options.filter((op) => !custom(op)), o.options.filter(custom)].filter((g) => g.length).map((g) => g.map((op) => op.value));
  const sel = mountSelector(root, {
    state: o.state, options: o.options.map((op) => ({ ...op, caption: caption(op), title: title(op) })), groups, label: o.label, feedback: o.feedback, detent: o.detent,
    captions: o.captions, display: (op) => wbDisplay(op, o.kelvin, o.kelvinNote, o.state.cue), onValueTap: o.onValueTap,
    onRequest: (v, src) => { o.onRequest?.("wb", v, src); sync(); },
  });
  // The Kelvin scale belongs to the value: directly under the large Kelvin figure, above the WB choices (same order
  // as an exposure value and its scale)
  const kBox = el("div", "qp-wb-kelvin");
  sel.el.querySelector(".qp-selector-head").after(kBox);
  let kScale = null;
  function sync() {
    for (const b of root.querySelectorAll(".qp-option")) b.title = title(byValue.get(b.dataset.value)); // CWB: the current Kelvin
    const want = isCustomWb(current()) && !!o.kelvin;
    if (want && !kScale) {
      kScale = mountScale(kBox, { state: o.kelvin, label: "Custom WB", kind: "kelvin", variant: "center",
        format: (s) => s.label, feedback: o.feedback, detent: o.detent,
        onRequest: (v, src) => { o.onRequest?.("kelvin", v, src); sel.render(); sync(); } });
    } else if (!want && kScale) { kScale.destroy(); kScale = null; }
    kBox.hidden = !want;
  }
  sync();
  return {
    el: root,
    render() { sel.render(); sync(); kScale?.render(); },
    get kelvinScale() { return kScale; },
    setCaptions(on) { sel.setCaptions(on); },
    /** Rotary input turns the Kelvin scale while CWB is active, otherwise it steps through the presets. */
    crown(delta, native = false) { return kScale ? kScale.crown(delta, native) : sel.crown(delta, native); },
    destroy() { kScale?.destroy(); sel.destroy(); root.remove(); },
  };
}

// ---------------------------------------------------------------------------------------------
// Relative control: focus (and lens zoom, if a body/lens ever offers it) by steps in a direction.
// No absolute position is shown or invented. Unavailable on a connection = disabled with the reason.
// ---------------------------------------------------------------------------------------------

/**
 * mountRelative(host, {label, steps:[1,2,3], directions:["near","far"], available, reason, onStep})
 *   onStep(direction, size) may return a promise; the buttons wait for it (pending) before the next step.
 */
export function mountRelative(host, opts) {
  const root = el("div", "qp-relative");
  root.append(el("span", "qp-param-label", opts.label));
  const row = el("div", "qp-relative-row");
  root.appendChild(row);
  host.appendChild(root);
  const [left, right] = opts.directions || ["near", "far"];
  const steps = opts.steps || [];
  const mk = (dir, size) => {
    const b = el("button", "qp-rel-btn");
    b.type = "button";
    b.dataset.dir = dir;
    b.dataset.size = size;
    b.textContent = (dir === left ? "‹" : "›").repeat(size);
    b.setAttribute("aria-label", `${dir} ${size}`);
    return b;
  };
  [...steps].reverse().forEach((s) => row.appendChild(mk(left, s)));
  row.appendChild(el("span", "qp-rel-name", `${left.toUpperCase()} · ${right.toUpperCase()}`));
  steps.forEach((s) => row.appendChild(mk(right, s)));
  const btns = [...row.querySelectorAll("button")];
  if (!opts.available) {
    btns.forEach((b) => { b.disabled = true; });
    root.classList.add("unavailable");
    root.appendChild(el("span", "qp-axis-note", opts.reason || "Not available on this connection"));
  }
  row.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b || b.disabled) return;
    btns.forEach((x) => { x.disabled = true; });
    root.setAttribute("aria-busy", "true");
    try { await opts.onStep?.(b.dataset.dir, +b.dataset.size); }
    finally { btns.forEach((x) => { x.disabled = false; }); root.setAttribute("aria-busy", "false"); }
  });
  return { el: root, destroy() { root.remove(); } };
}

// ---------------------------------------------------------------------------------------------
// Exposure parameters shared by every panel and the gallery (label, value kind, scale label format).
// The Unified Control Panel (panel.js) places them by the body's capabilities in the current mode.
// ---------------------------------------------------------------------------------------------

export const QCP_PARAMS = [
  { key: "aperture", label: "APERTURE", kind: "aperture", scaleFmt: (s) => s.label },
  { key: "shutter", label: "SHUTTER", kind: "shutter", scaleFmt: (s) => { const f = formatValue("shutter", s); return f.unit ? `${f.text} ${f.unit}` : s.label; } },
  { key: "iso", label: "ISO", kind: "iso", scaleFmt: (s) => s.label },
  { key: "ev", label: "EV", kind: "ev", scaleFmt: (s) => formatValue("ev", s).text },
].map((p) => ({ ...p, fmt: (s) => valueText(formatValue(p.kind, s)) }));

export function actionButton(action, iconName, label) {
  const b = el("button", "qp-icon-btn");
  b.type = "button";
  b.dataset.action = action;
  b.setAttribute("aria-label", label);
  b.appendChild(icon(iconName));
  return b;
}

export function connectionBadge(c) {
  const b = el("span", "qp-conn");
  if (!c) { b.textContent = "Not connected"; return b; }
  b.append(icon(c.kind === "usb" ? "usb" : "wifi", "qp-icon qp-icon-sm"), el("span", "", c.label || (c.kind === "usb" ? "USB" : "Wi-Fi")));
  b.classList.add("ok");
  return b;
}


// ---------------------------------------------------------------------------------------------
// Precision Wheel - Precision Color Controls V9.1: Color Profile, Color Creator, Monochrome Profile.
// One instrument family in all three themes: ring of segments, value and name in the centre, direct
// radial grip. Themes change only paint: Daylight darker segments and a dark grip contour; Astro Red
// red segments, identified by index / hue number / filter initial. Photographic values never change.
// ---------------------------------------------------------------------------------------------

/** Angle (deg, 0 = top, clockwise) of segment i of n. */
export function segmentAngle(i, n) {
  return (360 / n) * i;
}

/** Segment nearest to a pointer angle (deg, 0 = top, clockwise). */
export function angleToSegment(deg, n) {
  const a = ((deg % 360) + 360) % 360;
  return Math.round(a / (360 / n)) % n;
}

/** Map a radial distance (0 = centre, 1 = ring) to a value in [min, max], snapped to integers. */
export function radiusToValue(r, min, max, inner = 0.45, outer = 1) {
  const k = Math.max(0, Math.min(1, (r - inner) / (outer - inner)));
  return Math.round(min + k * (max - min));
}

export function valueToRadius(v, min, max, inner = 0.45, outer = 1) {
  return inner + ((v - min) / (max - min || 1)) * (outer - inner);
}

/**
 * Identifier labels around the ring (shown in Astro Red, where colour cannot identify a sector).
 *   profile: 01..12 for every sector; creator: every 5th hue number (01, 06, 11 ...) plus the active one;
 *   mono: filter initials.
 */
export function ringLabels(kind, segments, active) {
  return segments.map((s, i) => {
    if (kind === "mono") return s.short ?? s.name[0];
    const num = String(i + 1).padStart(2, "0");
    if (kind === "creator") return i % 5 === 0 || i === active ? num : "";
    return num;
  });
}

/**
 * mountColorRing(host, {kind, segments, values, active, min, max, noValue, axis, feedback, detent, onRequest})
 *   kind:     "profile" (polygon of per-segment values), "creator" (hue position + one value),
 *             "mono" (filter segments)
 *   segments: [{name, hue, short?}] from the capability mapping (hue in degrees for the swatch only)
 *   values:   per-segment integers (profile, mono) or {hue: index, value: int} (creator)
 *   onRequest({segment, value}): user wish; the caller validates against the camera or the processor
 */
export function mountColorRing(host, opts) {
  const o = { ...opts };
  const n = o.segments.length;
  const root = el("div", `qp-color qp-color-${o.kind}`);
  root.tabIndex = 0;
  root.setAttribute("role", "group");
  root.setAttribute("aria-label", o.label || { profile: "Color Profile (app, software)", creator: "Color Creator", mono: "Monotone B&W Filter" }[o.kind]);
  const svg = document.createElementNS(SVGNS, "svg");
  svg.setAttribute("viewBox", "-150 -150 300 300");
  svg.setAttribute("class", "qp-color-svg");
  const centre = el("div", "qp-color-centre");
  const val = el("output", "qp-color-value qp-num");
  const name = el("div", "qp-color-name");
  const axisCue = el("div", "qp-color-axis");
  centre.append(val, name, axisCue);
  root.append(svg, centre);
  host.appendChild(root);
  const R = 118;
  const polar = (deg, r) => [Math.sin((deg * Math.PI) / 180) * r, -Math.cos((deg * Math.PI) / 180) * r];
  const swatch = (s) => (s.hue === null || s.hue === undefined ? "var(--qp-muted)" : `hsl(${s.hue} var(--qp-seg-s) var(--qp-seg-l))`);

  const activeIndex = () => (o.kind === "creator" ? o.values.hue : o.active);
  const getVal = (i) => (o.kind === "creator" ? o.values.value : o.values[i]);

  function draw() {
    svg.textContent = "";
    const seg = 360 / n;
    const act = activeIndex();
    const labels = ringLabels(o.kind, o.segments, act);
    o.segments.forEach((s, i) => {
      const gap = o.kind === "creator" ? seg * 0.38 : seg * 0.22;
      const a0 = segmentAngle(i, n) - seg / 2 + gap / 2;
      const a1 = segmentAngle(i, n) + seg / 2 - gap / 2;
      const [x0, y0] = polar(a0, R);
      const [x1, y1] = polar(a1, R);
      const p = document.createElementNS(SVGNS, "path");
      p.setAttribute("d", o.kind === "creator" ? `M${x0} ${y0}A${R} ${R} 0 0 1 ${x1} ${y1}` : `M${x0} ${y0}L${x1} ${y1}`);
      p.setAttribute("class", `qp-color-seg${i === act ? " active" : ""}`);
      p.style.setProperty("--seg", swatch(s));
      p.dataset.i = i;
      svg.appendChild(p);
      if (labels[i]) {
        const [lx, ly] = polar(segmentAngle(i, n), R + 20);
        const t = document.createElementNS(SVGNS, "text");
        t.setAttribute("x", lx);
        t.setAttribute("y", ly);
        t.setAttribute("class", `qp-color-id${i === act ? " active" : ""}`);
        t.textContent = labels[i];
        svg.appendChild(t);
      }
    });
    if (o.kind !== "profile") {
      const inner = document.createElementNS(SVGNS, "circle");
      inner.setAttribute("r", 66);
      inner.setAttribute("class", "qp-color-inner");
      svg.appendChild(inner);
    }
    if (o.kind === "profile") {
      const pts = o.segments.map((_, i) => polar(segmentAngle(i, n), valueToRadius(getVal(i), o.min, o.max) * (R - 14)));
      const poly = document.createElementNS(SVGNS, "polygon");
      poly.setAttribute("points", pts.map((p) => p.join(",")).join(" "));
      poly.setAttribute("class", "qp-color-poly");
      svg.appendChild(poly);
    }
    // Grip at the active segment
    // Grip radius shows the level on the radial axis (Creator: saturation between 40 and R-10), never in between.
    const r = o.kind === "profile" ? valueToRadius(getVal(act), o.min, o.max) * (R - 14)
      : o.kind === "creator" ? 40 + ((getVal(act) - o.min) / (o.max - o.min || 1)) * (R - 50) : R - 28;
    const [gx, gy] = polar(segmentAngle(act, n), r);
    const g = document.createElementNS(SVGNS, "circle");
    g.setAttribute("cx", gx);
    g.setAttribute("cy", gy);
    g.setAttribute("r", 10);
    g.setAttribute("class", "qp-color-grip");
    g.style.setProperty("--seg", swatch(o.segments[act]));
    svg.appendChild(g);
    const v = getVal(act);
    // noValue: the camera has only the choice, no level (E-M1 B&W Filter); show the initial instead.
    val.textContent = o.noValue ? (o.segments[act].short ?? "") : o.kind === "creator" ? String(v).padStart(2, "0") : signed(v);
    name.textContent = o.kind === "creator" ? `HUE ${String(act + 1).padStart(2, "0")}` : o.segments[act].name.toUpperCase();
    axisCue.textContent = o.axis === "radial" ? (o.kind === "mono" ? "STRENGTH" : "SATURATION") : o.kind === "creator" ? "HUE" : o.kind === "mono" ? "FILTER" : "COLOUR";
    root.setAttribute("aria-valuetext", `${name.textContent} ${val.textContent}, ${axisCue.textContent.toLowerCase()} active`);
    root.className = `qp-color qp-color-${o.kind} ${stateClass(o.phase || "confirmed")} axis-${o.axis}`;
  }

  // Two detent axes per instrument (V2.1): the angle picks a sector / hue (runs round), the radius a level.
  //   profile: angle = colour sector, radius = saturation level of that sector
  //   creator: angle = hue, radius = saturation
  //   mono:    angle = filter; radius = filter strength only where the body has it (E-M1: none -> noValue)
  // Touch near the ring selects the angle axis, inside the ring the radial axis; wheel, keys and crown change
  // only the active axis. Each detent pulses once; values never fall between two valid steps.
  const hasRadial = !o.noValue;
  o.axis = o.axis || (o.kind === "creator" || !hasRadial ? "angle" : "radial");
  const levels = hasRadial ? o.max - o.min + 1 : 1;
  const angle = createDetent({
    count: n, index: activeIndex(), wrap: true, config: o.detent,
    onDetent: (i, dir, source) => {
      o.feedback?.pulse(source);
      if (o.kind === "creator") o.values = { hue: i, value: o.values.value };
      else o.active = i;
      radial.set(getVal(i) - o.min);
      changed(i, source);
    },
  });
  const radial = createDetent({
    count: levels, index: hasRadial ? getVal(activeIndex()) - o.min : 0, config: o.detent,
    onDetent: (k, dir, source) => {
      o.feedback?.pulse(source);
      const i = activeIndex();
      const v = o.min + k;
      if (o.kind === "creator") o.values = { hue: o.values.hue, value: v };
      else { o.values = o.values.slice(); o.values[i] = v; }
      changed(i, source);
    },
  });

  function changed(i, source) {
    o.phase = "requested";
    draw();
    o.onRequest?.({ segment: i, value: o.noValue ? 0 : getVal(i), axis: o.axis, source });
  }

  function setAxis(a) {
    if (a === "radial" && !hasRadial) a = "angle";
    if (o.axis !== a) { o.axis = a; draw(); }
  }

  let drag = null;
  const geom = (e) => {
    const b = svg.getBoundingClientRect();
    const x = ((e.clientX - b.left) / b.width) * 300 - 150;
    const y = ((e.clientY - b.top) / b.height) * 300 - 150;
    return { deg: (Math.atan2(x, -y) * 180) / Math.PI, r: Math.hypot(x, y) };
  };
  const radialIndex = (r) => {
    // profile: the polygon radius; creator: inner circle (66) to ring (R); both snap to whole levels
    const lo = o.kind === "profile" ? 0.45 * (R - 14) : 40;
    const hi = o.kind === "profile" ? R - 14 : R - 10;
    return Math.round(Math.max(0, Math.min(1, (r - lo) / (hi - lo))) * (levels - 1));
  };
  root.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    root.setPointerCapture(e.pointerId);
    const g = geom(e);
    // Near the ring: angle axis. Inside: radial axis (Profile: the polygon; Creator: inside the inner circle area).
    const onRing = g.r > R - 22;
    setAxis(onRing || !hasRadial ? "angle" : "radial");
    drag = { src: e.pointerType === "touch" ? "touch" : "drag" };
    move(e);
  });
  root.addEventListener("pointermove", (e) => { if (drag) move(e); });
  root.addEventListener("pointerup", () => { drag = null; });
  root.addEventListener("pointercancel", () => { drag = null; });
  function move(e) {
    const g = geom(e);
    if (o.axis === "angle") angle.dragToIndex(angleToSegment(g.deg, n), drag.src);
    else radial.dragToIndex(radialIndex(g.r), drag.src);
  }
  root.addEventListener("keydown", (e) => {
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") { setAxis("angle"); angle.step(e.key === "ArrowRight" ? 1 : -1, "key"); }
    else if ((e.key === "ArrowUp" || e.key === "ArrowDown") && hasRadial) { setAxis("radial"); radial.step(e.key === "ArrowUp" ? 1 : -1, "key"); }
    else return;
    e.preventDefault();
  });
  const activeEngine = () => (o.axis === "angle" ? angle : radial);
  root.addEventListener("wheel", (e) => {
    e.preventDefault();
    activeEngine().wheel(-(e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY), "wheel");
  }, { passive: false });

  draw();
  return {
    el: root,
    get axis() { return o.axis; },
    setAxis,
    /** Digital Crown: changes only the active axis (Profile: saturation, Creator: active axis, Mono: filter). */
    crown(delta, native = false) {
      // One routing rule for every surface (views.js crownTarget): Profile level, Creator active axis, Mono strength or filter.
      const t = crownTarget({ view: "panel" }, { screen: "instrument", instrument: { kind: o.kind, axis: o.axis, hasStrength: hasRadial } });
      const eng = t.axis === "radial" && hasRadial ? radial : angle;
      return eng.crown(delta, native ? "crown-native" : "crown");
    },
    confirm(values) { o.values = values; o.phase = "confirmed"; angle.set(activeIndex()); radial.set(hasRadial ? getVal(activeIndex()) - o.min : 0); draw(); },
    setPhase(p) { o.phase = p; draw(); },
    /** Readback of a choice-only ring (mono / noValue): the camera's segment wins, no pulse. */
    setActive(i) { if (i >= 0 && i < n && o.active !== i) { o.active = i; angle.set(i); draw(); } },
    destroy() { root.remove(); },
  };
}
