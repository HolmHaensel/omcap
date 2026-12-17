// Unified Control Panel V1.1 (OMCAP Application Map V1.0, Figma 74:1760; REQ-D06).
// QCP and SCP are two levels of detail of one photographic control panel: one header with typographic tabs,
// one instrument area, one action bar, the same ValueStates, the same precision instruments (scale, selector,
// WB selector) and the same command path. The panel never writes to the camera itself: every wish goes out
// through onRequest (the caller's command gate); switching QCP/SCP, opening or closing an instrument and any
// layout change send nothing.

import {
  el, icon, stateClass, hintFor, mountHint, setValue, formatValue, UNKNOWN, mountScale, mountSelector, mountWbSelector, wbShort, mountColorRing,
  connectionBadge, actionButton, QCP_PARAMS, ValueState,
} from "./precision.js";
import { WHEELS, WHEEL_FOR_TILE, WHEEL_NOTE, wheelForLabel, wheelAvailable, ringSpec, wishFor, wheelPhase } from "./controls.js";

const EXPO = Object.fromEntries(QCP_PARAMS.map((p) => [p.key, p]));

// ---------------------------------------------------------------------------------------------
// App self-timer (Holm 2026-11-29, as on main: index.html "Self-timer" Off | 2 s | 12 s): a countdown in the app, then
// the normal capture. It writes nothing to the camera and works the same over USB and Wi-Fi. The camera's own
// self-timers stay in the drive selector (Sequential shooting/Self-timer, manual p.57); while one of them is set the
// app timer is locked, so two delays never run one after the other.
// ---------------------------------------------------------------------------------------------

/**
 * Drive selector grid (Holm 2026-11-29): per group one row per base mode, columns Normal | Anti-Shock | Silent; a
 * variant the camera does not list (E-M1: Anti-Shock Sequential H) is null, an empty cell. Never invents a value.
 */
export function driveGridFor(groups) {
  const base = (v) => v.replace(/^(lowvib|silent)-/, "");
  const col = (v) => (v.startsWith("lowvib-") ? 1 : v.startsWith("silent-") ? 2 : 0);
  return groups.map((g) => {
    const vs = g.values.map((v) => String(v.value));
    return [...new Set(vs.map(base))].flatMap((b) => [0, 1, 2].map((c) => vs.find((v) => base(v) === b && col(v) === c) ?? null));
  });
}

export const APP_TIMER = ["0", "2", "12"];
/**
 * createAppTimer(driveState, groups): one app timer shared by the rail and the Full View controls.
 *   seconds()  0 (off), 2 or 12;  cycle()  Off -> 2 s -> 12 s -> Off
 *   locked()   the camera drive is one of its self-timers (group key "timer"): the app timer is off and disabled
 *   gated      the mode hides it (movie, as on main: no self-timer in Movie mode, manual p.42/57)
 *   start(fire) count down, then fire(); cancel() stops; remaining (s) while running; subscribe(fn) for redraws
 * The owner cancels it on teardown, disconnect and connection change; the views cancel it when write permission ends,
 * and a countdown whose drive turned into a camera self-timer is cancelled instead of firing (no double delay).
 */
export function createAppTimer(driveState, groups = []) {
  let camTimers = new Set(groups.filter((g) => g.key === "timer").flatMap((g) => g.values.map((v) => String(v.value))));
  let sec = 0;
  let id = null;
  let cancelledUntil = 0, cancelTo = null;
  const subs = new Set();
  const emit = () => subs.forEach((f) => f());
  const api = {
    gated: false,
    /** The camera's own self-timer values (they differ per connection: Wi-Fi strings, USB codes). */
    setTimerValues(vals) { camTimers = new Set([...vals].map(String)); emit(); },
    remaining: 0,
    get running() { return id !== null; },
    locked: () => !!driveState && camTimers.has(String(driveState.shown)),
    seconds: () => (api.locked() ? 0 : sec),
    isOn: () => api.seconds() > 0,
    cycle() { if (api.locked() || id !== null) return sec; sec = Number(APP_TIMER[(APP_TIMER.indexOf(String(sec)) + 1) % APP_TIMER.length]); emit(); return sec; },
    start(fire) {
      if (id !== null || !api.isOn()) return false;
      api.remaining = sec;
      id = setInterval(() => {
        api.remaining -= 1;
        if (api.remaining > 0) { emit(); return; }
        clearInterval(id); id = null; api.remaining = 0;
        const ok = !api.locked() && !api.gated;
        emit();
        if (ok) fire();
      }, 1000);
      emit();
      return true;
    },
    cancel() {
      if (id === null) return;
      clearInterval(id); id = null; api.remaining = 0;
      cancelledUntil = Date.now() + 2500; // "Timer cancelled, n s remains armed" for a moment (Figma 111:4578)
      clearTimeout(cancelTo); cancelTo = setTimeout(emit, 2600);
      emit();
    },
    /** True for a moment after a cancel: the set duration stays armed. */
    justCancelled: () => Date.now() < cancelledUntil,
    subscribe(fn) { subs.add(fn); return () => subs.delete(fn); },
  };
  return api;
}
/** Capture with the app timer: a running countdown is cancelled by the next tap; otherwise count down or shoot now. */
function captureTap(timer, onAction, writable = () => true) {
  if (timer?.running) { timer.cancel(); onAction?.("timer-cancel"); return; }
  if (timer && !timer.gated && timer.isOn()) { timer.start(() => { if (writable()) onAction?.("capture"); }); onAction?.("timer-start"); return; }
  onAction?.("capture");
}
const TIMER_LOCKED = "A camera self-timer is set in Sequential shooting/Self-timer";
/** Timer button text and state, shared by rail and Full View. */
function timerView(timer) {
  const s = timer?.seconds() ?? 0;
  return { on: s > 0, text: timer?.running ? `${timer.remaining} s` : s ? `${s} s` : "Timer",
    aria: timer?.locked() ? `Self-timer locked: ${TIMER_LOCKED.toLowerCase()}` : s ? `Self-timer ${s} seconds` : "Self-timer off" };
}

/**
 * Adaptive Component Sizing (Gallery 1.1, decisions 05 / 06): four density profiles, the modes of the shared role
 * table (density.json). A frame that knows its layout names the profile (opts.density / setDensity, see
 * views.js frameDensity): short landscape can only come from there, a panel's own size cannot tell a phone on its side
 * from a phone held upright. Without a frame the panel picks from its available width AND height (not the device type,
 * and not the open instrument: the density must not jump when another instrument opens, tall ones scroll in their area):
 *   watch      width <= 240 px (own minimal sizes)
 *   portrait   width <= 340 px, or a height-constrained panel lower than the level's desktop need
 *   desktop    otherwise (full instrument density)
 * `height` is the panel's allocated height (null for a panel that is not height constrained). The desktop need is the
 * measured natural height of the level at desktop density with its default instrument (QCP: dominant value, scale,
 * four positions, rail: 541 px; SCP overview with tiles: about 800 px). Leaving a smaller profile needs 16 px to spare.
 */
/** One-line labels of the closed overview's summary row (the tile keeps the manual's full name). */
const SUMMARY_LABEL = { afmode: "AF mode", drive: "Drive", aspect: "Aspect", record: "Record", metering: "Metering", is: "IS" };
export const DENSITY_NEED = { qcp: 560, scp: 800 };
export const DENSITIES = ["desktop", "portrait", "landscape", "watch"];
export function densityFor(width, height, level = "qcp", prev = null) {
  if (width <= 240) return "watch";
  if (width <= 340) return "portrait";
  if (height == null) return "desktop";
  return height >= (DENSITY_NEED[level] ?? DENSITY_NEED.qcp) + (prev === "portrait" ? 16 : 0) ? "desktop" : "portrait";
}

const PRIMARY = ["aperture", "shutter", "ev"]; // order of the mode-dependent positions 1 and 2
const NO_WRITE = "Write is off. Start the app with --allow-write to use this.";

/**
 * Mode-aware QCP positions from the body's capabilities in the current mode (never hard-coded per mode):
 * positions 1 and 2 take the first two settable of aperture, shutter, EV (in that order), position 3 ISO,
 * position 4 White Balance. A position with nothing settable stays free (null), it is never filled with a
 * function the body cannot set. E-M1 Mark I: P -> EV, free, ISO, WB; A -> aperture, EV; S -> shutter, EV;
 * M -> aperture, shutter. A body that also allows EV in M keeps aperture and shutter in front; EV stays in the SCP.
 */
export function qcpSlots(settable) {
  const can = new Set(settable);
  // Figma 92:3832 QCP contract: ART has the ART filter selector in position 1 (an unmapped slot stays empty), no EV
  const front = can.has("art") ? ["art"] : PRIMARY.filter((k) => can.has(k)).slice(0, 2);
  while (front.length < 2) front.push(null);
  return [...front, can.has("iso") ? "iso" : null, can.has("wb") ? "wb" : null];
}

/**
 * Role of a value in the SCP: "settable" (the user can change it now), "readonly" (the body reports it but sets
 * it itself in this mode), "unknown" (it should be there but no value has come yet), "unavailable" (no value
 * on this connection or in this mode). The three non-settable roles stay distinguishable.
 */
export function valueRole(key, settable, state) {
  const known = !!state && state.shownIndex >= 0;
  if (settable.includes(key)) return state ? (known ? "settable" : "unknown") : "unavailable";
  if (!state) return "unavailable";
  return known ? "readonly" : "unknown";
}

// Precision Value Formatting V1.0: an unknown or unavailable value is an em dash (UNKNOWN); the role says why (title, note)
const ROLE_NOTE = {
  readonly: "Set by the camera in this mode",
  unknown: "No value from the camera yet",
  unavailable: "Not available in this mode or on this connection",
};

/**
 * mountControlPanel(host, opts)
 *   title, connection {kind:"usb"|"wifi", label?}, mode ("P"|"A"|"S"|"M"|...), settable: keys settable now
 *   values:  {aperture, shutter, iso, ev, wb, kelvin}: ValueState or null (one set for QCP and SCP)
 *   wb:      {options, kelvinNote?}: WB options (with group "custom" for WB 1-4 / CWB); Kelvin from values.kelvin
 *   tiles:   SCP tiles [{key, icon, label, short?, redundant?, value? | state+fmt?, available, reason?,
 *            instrument?: {kind:"selector", state, options, note?} | {kind:"info", note}}]
 *   panel:   "qcp" | "scp" (start), tabs: show the QCP/SCP tabs (false on the watch), labels: SCP tile labels
 *   onPanel(panel): a tab was chosen (the view shell resizes and calls setPanel); without it the panel switches itself
 *   chrome:  true (default) shows brand and connection in the panel header; false inside the app frame, whose header
 *            already carries them (the panel header is then the tabs alone)
 *   art:     {state, options:[{value,label,short,icon}]}: the ART filter selector (QCP position 1 in ART; Wi-Fi artfilter)
 *   wheels:  capabilities of the Precision Color Controls (controls.js): {partcolor, creator, mono, profile}; an absent entry is
 *            a function this body or connection does not offer (the container shows a note, never a dead wheel)
 *   timer:   createAppTimer(...) shared with the Full View controls (app countdown, no camera write)
 *   modes:   [{value, label, short}] the camera's shooting modes (Shooting Mode Selector V1.0); onModeApply(value)
 *            over Wi-Fi after the user confirmed; USB: read only
 *   coach:   {available, reason?}: the Photo Coach service and its permission (never a camera write)
 *   captions: short captions under the icon options of the selectors (decision 07); icons alone when false
 *   summary: keys of the tiles named in the closed QCP overview (default AF mode, drive, aspect, quality)
 *   onRequest(key, value, source), onRetry(key), onCheck(key), onAction("capture"|"coach"), feedback, detent
 * Return to the overview (decision 02): the open field (its value becomes a downward chevron), a tap on the large
 * value, or Escape. None of them sends anything; a pending command keeps running and focus goes back to the field.
 */
export function mountControlPanel(host, opts) {
  const o = { title: "OMCAP", panel: "qcp", tabs: true, labels: false, captions: false, chrome: true, writable: true, settable: [], tiles: [], wheels: {},
    summary: ["af", "drive", "aspect", "quality"], ...opts };
  o.wb = { options: [], ...o.wb };
  const root = el("section", "qp-panel qp-ucp");
  root.setAttribute("aria-label", "Control panel");
  host.appendChild(root);

  // Header: brand, typographic tabs, connection
  const head = el("header", "qp-panel-head");
  const brand = el("span", "qp-brand", o.title);
  const tabs = el("div", "qp-tabs");
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", "Panel");
  const tabBtn = {};
  for (const [p, name, full] of [["qcp", "QCP", "Quick Control Panel"], ["scp", "SCP", "Super Control Panel"]]) {
    const b = el("button", "qp-tab", name);
    b.type = "button";
    b.setAttribute("role", "tab");
    b.title = full;
    b.dataset.panel = p;
    b.addEventListener("click", () => { if (o.panel !== p) (o.onPanel ? o.onPanel(p) : api.setPanel(p)); });
    tabs.appendChild(b);
    tabBtn[p] = b;
  }
  tabs.hidden = !o.tabs;
  let badge = connectionBadge(o.connection);
  // Theme State Masters V1.1 (Figma 85:2122): global row brand | connection (+ Full View), local row tabs | status
  // (the shooting mode, or READ ONLY without write permission)
  const headRight = el("div", "qp-panel-head-right");
  headRight.append(badge);
  if (o.onFullView) {
    const fs = actionButton("fullview", "fullscreen", "Full View");
    fs.addEventListener("click", () => o.onFullView());
    headRight.append(fs);
  }
  head.append(brand, headRight);
  head.hidden = !o.chrome;
  const sub = el("div", "qp-ucp-subhead");
  const statusEl = el("span", "qp-ucp-status");
  sub.append(tabs, statusEl);

  // Body: instrument area + overview (QCP positions or SCP overview)
  const body = el("div", "qp-ucp-body");
  const inst = el("div", "qp-ucp-instrument");
  // No separate way back: the SCP is always the overview; an open instrument sits above its row (QCP anatomy) and
  // closes by tapping its item again or with Escape.
  const instHost = el("div", "qp-ucp-insthost");
  inst.append(instHost);
  const over = el("div", "qp-ucp-overview");
  body.append(inst, over);

  // Capture Rail V1.4 (Figma 89:3539): Timer | Capture | Coach across the panel's full width at its bottom edge, outside the
  // scrolling instrument area; the capture button is centred in the panel and follows its width when it resizes.
  const rail = mountCaptureRail(null, { timer: o.timer, coach: o.coach, feedback: o.feedback, onAction: (a) => o.onAction?.(a) });
  const bar = rail.el;
  const syncWrite = () => {
    rail.setWritable(o.writable);
    root.dataset.writable = String(o.writable);
    statusEl.textContent = o.writable ? (o.mode || "") : "READ ONLY";
    // values stay visible and legible, nothing can be turned; focus moves out of the instrument before it goes inert
    if (!o.writable && !instHost.inert && instHost.contains(document.activeElement)) {
      (over.querySelector(".qp-param.selected, .qp-scp-expo-item.selected, .qp-scp-tile.selected") || tabs.querySelector(".qp-tab.selected"))?.focus();
    }
    instHost.inert = !o.writable;
  };
  // Footer: record mode left (a button that opens its selector when footer.record is given: USB, P/A/S/M), storable
  // pictures or recording time right
  const foot = el("footer", "qp-scp-foot");
  const recBtn = el("button", "qp-scp-foot-record");
  recBtn.type = "button";
  recBtn.dataset.key = "record";
  recBtn.addEventListener("click", () => { if (!o.footer?.record?.readonly) api.open("record"); });
  const footLeft = el("span");
  const footRight = el("span", "qp-num");
  foot.append(recBtn, footLeft, footRight);
  // One polite status region for the whole panel: a delayed or failed value is announced once, wherever it is shown
  const live = el("div", "qp-sr-only");
  live.setAttribute("role", "status");
  live.setAttribute("aria-live", "polite");
  root.append(head, sub, body, foot, bar, live); // the capture bar is the last visible part: same place on both levels

  let active = null;     // key of the open instrument (null = overview only)
  let shown = null;      // {key, readonly, api} of the mounted instrument
  let lastQcp = null;    // QCP position to return to
  let collapsed = false; // QCP: the user returned to the overview (no position open)

  // ---- per-value feedback: which state and readable name belong to a key ----
  const stateOf = (k) => (k === "art" ? o.art?.state : k === "mode" ? modeState : k in o.values ? o.values[k]
    : k === "record" ? o.footer?.record?.state : tile(k)?.state || tile(k)?.instrument?.state) || null;
  const nameOf = (k) => (k === "wb" ? "White balance" : k === "art" ? "ART filter" : k === "mode" ? "Shooting mode" : k === "kelvin" ? "Custom WB"
    : EXPO[k]?.label || tile(k)?.label || k);
  function labelOf(k, v) {
    if (k === "wb") return o.wb.options.find((x) => String(x.value) === String(v))?.label ?? v;
    if (k === "art") return o.art?.options.find((x) => String(x.value) === String(v))?.label ?? v;
    if (k === "mode") return o.modes?.find((x) => String(x.value) === String(v))?.label ?? v;
    const st = stateOf(k);
    const stop = st?.stops.find((x) => x.value === String(v));
    if (EXPO[k] && stop) { const f = formatValue(EXPO[k].kind, stop); return `${f.prefix}${f.text}${f.unit ? ` ${f.unit}` : ""}`; }
    const opts2 = tile(k)?.instrument?.options;
    return opts2?.find((x) => String(x.value) === String(v))?.label ?? stop?.label ?? v;
  }
  /** Hint of a key; White Balance also speaks for its Kelvin value (one field, two camera values). */
  function hintOf(k) {
    const h = hintFor(stateOf(k), (v) => labelOf(k, v));
    if (h || k !== "wb") return h ? { ...h, key: k } : null;
    const hk = hintFor(o.values.kelvin, (v) => `${v} K`);
    return hk ? { ...hk, key: "kelvin" } : null;
  }
  const said = new Map();
  function announce() {
    const keys = new Set([...Object.keys(o.values), "art", "mode", "record", ...o.tiles.map((t) => t.key)]);
    for (const k of keys) {
      const st = stateOf(k);
      if (!st) continue;
      const h = hintFor(st, (v) => labelOf(k, v));
      const sig = h ? `${h.cue}:${st.requestId}:${h.text}` : "";
      if (said.get(k) === sig) continue;
      said.set(k, sig);
      if (h) live.textContent = `${nameOf(k)}: ${h.text}`;
    }
  }
  const instHint = mountHint(null, (action) => {
    const k = instHint.key;
    if (!k || !o.writable) return;
    (action === "retry" ? o.onRetry : o.onCheck)?.(k);
    render();
  });

  const can = (k) => o.settable.includes(k);
  // An ART position without a validated mapping stays an empty slot (never guess values)
  const slots = () => qcpSlots(o.settable).map((k) => (k === "art" && !o.art ? null : k));
  const tile = (k) => (k === "record" && o.footer?.record) || o.tiles.find((t) => t.key === k);

  // ---- Contextual Precision Control Container: one instrument area for scales, selectors and wheels ----
  // Picture Mode and ART: a Center Lock selector with the wheel of the chosen mode directly under it (one connected area; the selector
  // stays, so the mode can change at any time). What opens comes from controls.js; a wheel the body does not offer shows a note.
  function choiceOf(k) {
    if (k === "art" && o.art) {
      const labelOf = (v) => o.art.options.find((x) => x.value === v)?.label;
      return { state: o.art.state, options: o.art.options.map((op) => ({ ...op, caption: op.label })), label: "ART FILTER", display: (op) => ({ big: op.label, sub: op.short, icon: false }), labelOf }; // no icon over the name: the centred option shows it
    }
    const t = tile(k);
    const ins = t?.instrument;
    if (k !== "picture" || ins?.kind !== "selector" || !t.available) return null;
    // Every option is an icon with its name above; Figma has no master for e-Portrait and Underwater: the generic Picture Mode glyph stands in (placeholder)
    return { state: ins.state, options: ins.options.map((op) => ({ ...op, icon: op.icon || "picture-mode", caption: op.short || op.label })), label: t.label.toUpperCase(),
      display: (op) => ({ ...(ins.display ? ins.display(op) : { big: op.short || op.label, sub: "" }), icon: false }), labelOf: (v) => ins.options.find((x) => String(x.value) === String(v))?.label };
  }
  /** Wheel of the mode the camera has confirmed (a wish in flight keeps the previous wheel until the camera answers). */
  const wheelOf = (k) => { const c = choiceOf(k); return c ? wheelForLabel(c.labelOf(c.state.confirmed)) : null; };

  function mountWheel(kind, host = instHost, titled = true) {
    const meta = WHEELS[kind];
    const wrap = el("div", "qp-wheel-wrap");
    host.appendChild(wrap);
    if (titled) wrap.append(el("div", "qp-active-label", meta.title));
    const spec = ringSpec(kind, o.wheels);
    if (!spec) { wrap.append(el("p", "qp-ucp-note", WHEEL_NOTE[kind])); return { render() {}, crown: () => 0, destroy() { wrap.remove(); } }; }
    const box = el("div", `qp-wheel qp-wheel-${kind}`);
    wrap.appendChild(box);
    let last = JSON.stringify([spec.active, spec.values]);
    const ring = mountColorRing(box, { ...spec, label: meta.title, phase: wheelPhase(kind, o.wheels), feedback: o.feedback, detent: o.detent,
      onRequest: (r) => {
        const w = wishFor(kind, o.wheels, r);
        if (!w) return;
        const [key, value, st] = w;
        if (st) st.request(value);
        else { o.wheels[kind].values[r.segment] = r.value; o.wheels[kind].active = r.segment; } // software wheel: the app keeps the values
        o.onRequest?.(key, value, r.source);
        render();
      } });
    return {
      render() {
        const s = ringSpec(kind, o.wheels);
        if (!s) return;
        const ph = wheelPhase(kind, o.wheels);
        const k = JSON.stringify([s.active, s.values]);
        // the camera's value wins once confirmed (readback, another client); a wish in flight is not overwritten
        if ((ph === "confirmed" || ph === "failed") && k !== last) { // after a refusal the camera's value is shown again
          last = k;
          if (s.kind !== "creator" && s.kind !== "profile") ring.setActive(s.active);
          if (s.kind !== "mono" || !s.noValue) ring.confirm(s.values);
          if (s.kind === "profile") ring.setActive(s.active);
        }
        ring.setPhase(ph);
      },
      crown: (d, n) => ring.crown(d, n), destroy() { ring.destroy(); wrap.remove(); },
    };
  }

  // ---- instruments (the existing ones; nothing is rebuilt per panel) ----
  function mountInstrument(k) {
    instHost.textContent = "";
    const readonly = (k in EXPO || k === "wb") && !can(k);
    const req = (key) => (v, src) => { o.onRequest?.(key, v, src); render(); };
    if (k in EXPO) {
      const p = EXPO[k];
      const st = o.values[k];
      const lab = el("div", "qp-active-label", p.label);
      const big = el("output", "qp-big qp-num qp-value-return");
      big.addEventListener("click", () => api.close()); // a tap on the large value returns; the scale never does
      instHost.append(lab, big);
      let scale = null;
      if (!readonly && st) {
        scale = mountScale(instHost, { state: st, label: p.label, kind: p.kind, variant: o.variant || "center", format: p.scaleFmt,
          feedback: o.feedback, detent: o.detent, onRequest: req(k) });
      } else instHost.appendChild(el("p", "qp-ucp-note", ROLE_NOTE[valueRole(k, o.settable, st)]));
      const draw = () => {
        const s = st?.stops[st.shownIndex];
        if (s) setValue(big, formatValue(p.kind, s)); else big.textContent = UNKNOWN;
        big.className = `qp-big qp-num qp-value-return ${st ? stateClass(st.cue) : ""}`;
      };
      draw();
      return { render() { draw(); scale?.render(); }, crown: (d, n) => scale?.crown(d, n) ?? 0, destroy() { scale?.destroy(); } };
    }
    if (k === "wb") {
      if (readonly || !o.values.wb) {
        instHost.append(el("div", "qp-active-label", "WHITE BALANCE"), el("p", "qp-ucp-note", ROLE_NOTE[valueRole("wb", o.settable, o.values.wb)]));
        return { render() {}, crown: () => 0, destroy() {} };
      }
      return mountWbSelector(instHost, { state: o.values.wb, options: o.wb.options, kelvin: o.values.kelvin || null,
        kelvinNote: o.wb.kelvinNote, label: "WHITE BALANCE", feedback: o.feedback, detent: o.detent, captions: o.captions, onValueTap: () => api.close(),
        onRequest: (key, v, src) => { o.onRequest?.(key, v, src); render(); } });
    }
    if (k === "mode") return mountModeInstrument();
    // ART filter (QCP position 1 in ART) and Picture Mode (SCP): one selector that can reveal a wheel (Select -> Reveal -> Adjust)
    if (k === "art" && o.art && !can("art")) {
      instHost.append(el("div", "qp-active-label", "ART FILTER"), el("p", "qp-ucp-note", ROLE_NOTE[valueRole("art", o.settable, o.art.state)]));
      return { render() {}, crown: () => 0, destroy() {} };
    }
    if (k in WHEEL_FOR_TILE) return mountWheel(WHEEL_FOR_TILE[k]);
    const ch = choiceOf(k);
    if (ch) {
      const sel = mountSelector(instHost, { state: ch.state, options: ch.options, label: ch.label, feedback: o.feedback, detent: o.detent, display: ch.display,
        centerLock: true, captions: o.captions, onValueTap: () => api.close(), onRequest: (v, src) => { o.onRequest?.(k, v, src); render(); } });
      const slot = el("div", "qp-wheel-slot");
      instHost.appendChild(slot);
      let cur = null;
      const sync = () => {
        const kind = wheelOf(k);
        if (cur?.kind !== kind) {
          cur?.api.destroy();
          cur = kind ? { kind, api: mountWheel(kind, slot, false) } : null;
          if (cur) requestAnimationFrame(() => slot.scrollIntoView({ block: "nearest", behavior: "smooth" })); // a small panel scrolls to the new wheel
        }
        else cur?.api.render();
      };
      sync();
      return { render() { sel.render(); sync(); }, crown: (d, n) => (cur ? cur.api.crown(d, n) : sel.crown(d, n)), destroy() { cur?.api.destroy(); sel.destroy(); } };
    }
    const t = tile(k);
    const ins = t?.instrument;
    if (ins?.kind === "selector" && t.available) {
      const sel = mountSelector(instHost, { state: ins.state, options: ins.options, groups: ins.groups, columns: ins.columns, label: t.label.toUpperCase(), captions: o.captions, onValueTap: () => api.close(),
        feedback: o.feedback, detent: o.detent, display: ins.display || ((op) => ({ big: op.short || op.label, sub: "" })),
        onRequest: req(k) });
      if (ins.note) instHost.appendChild(el("p", "qp-ucp-note", ins.note));
      return sel;
    }
    instHost.append(el("div", "qp-active-label", (t?.label || k).toUpperCase()),
      el("p", "qp-ucp-note", t && !t.available ? (t.reason || ROLE_NOTE.unavailable)
        : ins?.note || "No camera value list for this function here: nothing to choose."));
    return { render() {}, crown: () => 0, destroy() {} };
  }

  // Shooting mode (Figma 92:3832, reduced by Holm 2026-11-29): the same Precision Selector as Aspect Ratio. Over Wi-Fi a tap
  // on a mode switches (requested / pending / confirmed like every value, no Apply step); where it cannot be set (USB: the
  // physical dial decides; no write permission) the instrument is the mode and one note line, like the USB connection note.
  let modeState = null;
  const curMode = () => o.modes?.find((m) => m.label === o.mode)?.value;
  // One source for the mode note (instrument line and the MODE item's tooltip)
  function modeNote() {
    if (o.connection?.kind === "wifi") return o.writable && o.modes?.length ? "" : NO_WRITE;
    return o.mode === "P" ? "Set on the camera mode dial \u00b7 iAUTO / ART / SCN / PHOTO STORY may read as P" : "Set on the camera mode dial";
  }
  function mountModeInstrument() {
    const wifi = o.connection?.kind === "wifi";
    if (wifi && o.writable && o.modes?.length) {
      if (!modeState) modeState = new ValueState(o.modes.map((m) => m.value), curMode());
      return mountSelector(instHost, { state: modeState, options: o.modes.map((m) => ({ value: m.value, label: m.label, short: m.label })),
        groups: [o.modes.map((m) => m.value)], label: "SHOOTING MODE", feedback: o.feedback, detent: o.detent,
        captions: o.captions, onValueTap: () => api.close(),
        display: (op) => ({ big: op.label, sub: "" }), onRequest: (v) => { if (modeState.send() !== null) o.onModeApply?.(v); render(); } }); // one tap applies; the selector stays open
    }
    const big = el("output", "qp-big qp-num qp-readonly", o.mode || UNKNOWN);
    instHost.append(el("div", "qp-active-label", "SHOOTING MODE"), big,
      el("p", "qp-ucp-note", modeNote()));
    return { render() { big.textContent = o.mode || UNKNOWN; }, crown: () => 0, destroy() {} };
  }

  function showInstrument() {
    const want = active ? `${active}:${(active in EXPO || active === "wb" || active === "art") && !can(active)}:${o.panel}` : "";
    if (shown?.id === want) { shown.api.render(); return; }
    const hadFocus = instHost.contains(document.activeElement);
    shown?.api.destroy();
    shown = null;
    instHost.textContent = "";
    if (active) shown = { id: want, api: mountInstrument(active) };
    if (hadFocus) instHost.querySelector(".qp-color, .qp-option[aria-checked=true], .qp-option")?.focus(); // keep the keyboard where it was
    // The hint line sits directly under the large value (or the instrument's title where there is none)
    if (active) (instHost.querySelector(".qp-selector-head, .qp-big") || instHost.firstElementChild)?.after(instHint.el);
  }
  function drawHint() {
    const h = active ? hintOf(active) : null;
    instHint.key = h?.key || null;
    instHint.set(h);
  }

  // ---- overview: QCP positions ----
  /** A parameter field: label (with the collapse chevron while open), value, hint, selection bar. One button. */
  function field(cls, k, label, valueCls) {
    const b = el("button", cls);
    b.type = "button";
    b.dataset.key = k;
    const lab = el("span", "qp-param-label", label);
    const chev = icon("chevron-down", "qp-icon qp-param-chevron");
    b.append(lab, chev, el("span", valueCls), el("span", "qp-param-hint"), el("span", "qp-param-bar"));
    b.addEventListener("click", () => api.open(k));
    return b;
  }
  /** Open state, accessible name and small hint of a field. `name` is the parameter, `text` its value. */
  function syncField(b, k, name, text, extra = "") {
    const open = k === active;
    b.classList.toggle("selected", open);
    b.setAttribute("aria-expanded", String(open));
    const h = hintOf(k);
    const hint = b.querySelector(".qp-param-hint");
    if (hint) { hint.textContent = h && !open ? h.short : ""; hint.dataset.cue = h?.cue || ""; }
    b.setAttribute("aria-label", open ? `Collapse ${name}` : `${name}: ${text}${h ? `, ${h.text.toLowerCase()}` : ""}${extra}`);
  }

  function drawQcp() {
    over.textContent = "";
    const row = el("div", "qp-params");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", "Exposure and white balance");
    for (const k of slots()) {
      if (!k) { const free = el("div", "qp-param qp-param-free"); free.setAttribute("aria-hidden", "true"); row.appendChild(free); continue; }
      row.appendChild(field("qp-param", k, k === "wb" ? "WB" : k === "art" ? "ART" : EXPO[k].label, "qp-param-value qp-num"));
    }
    // Closed overview: the settings beside the exposure, read only here (they are set in the SCP)
    const sum = el("dl", "qp-summary");
    for (const k of o.summary) {
      const t = tile(k);
      if (!t || t.unsupported || (!t.state && t.value == null)) continue; // nothing reported: no label without a value
      const item = el("div", "qp-summary-item");
      item.dataset.key = k;
      const dt = el("dt", "qp-param-label", (SUMMARY_LABEL[k] || t.short || t.label).toUpperCase());
      dt.title = t.label; // the manual's full name; the overview row has room for one short word
      item.append(dt, el("dd", "qp-summary-value"));
      sum.appendChild(item);
    }
    over.append(sum, row);
  }
  function tileText(t) {
    if (!t.available) return UNKNOWN; // disabled: a non-informative placeholder, never a stale value
    if (t.key === "wb" && o.values.wb) return wbShort(o.wb.options.find((x) => String(x.value) === String(o.values.wb.shown)), o.values.kelvin);
    if (t.key === "art" && o.art) return o.art.options.find((x) => x.value === o.art.state.shown)?.label ?? UNKNOWN;
    if (t.state) { const s = t.state.stops[t.state.shownIndex]; return s ? (t.fmt ? t.fmt(s) : s.label) : UNKNOWN; }
    return t.value ?? UNKNOWN;
  }

  // ---- overview: SCP ----
  function drawScp() {
    over.textContent = "";
    const expo = el("div", "qp-scp-expo");
    for (const [k, label] of [["mode", "MODE"], ["shutter", "SHUTTER"], ["aperture", "APERTURE"], ["iso", "ISO"], ["ev", "EV"]]) {
      expo.appendChild(field("qp-scp-expo-item", k, label, "qp-scp-expo-value qp-num"));
    }
    const grid = el("div", "qp-scp-grid");
    for (const t of o.tiles.filter((x) => !x.unsupported)) { // unsupported on this body/connection: not shown
      const b = el("button", "qp-scp-tile");
      b.type = "button";
      b.dataset.key = t.key;
      b.append(icon(t.icon), el("span", "qp-scp-tile-value"));
      // Labels are strictly on or off (Holm 2026-11-29): no tile shows one when SCP labels are off
      if (o.labels && !t.redundant) b.append(el("span", "qp-scp-tile-label", t.short || t.label));
      b.addEventListener("click", () => { if (b.getAttribute("aria-disabled") !== "true") api.open(t.key); });
      grid.appendChild(b);
    }
    over.append(expo, grid);
  }

  let drawn = "";
  function render() {
    const key = JSON.stringify([o.panel, o.labels, slots(), o.summary, o.tiles.map((t) => [t.key, t.icon, t.label, t.short, !!t.redundant, !!t.unsupported])]);
    if (key !== drawn) {
      // Redrawing the overview keeps keyboard focus on the same position or tile
      const had = over.contains(document.activeElement) ? document.activeElement.dataset.key : null;
      drawn = key;
      (o.panel === "qcp" ? drawQcp : drawScp)();
      if (had) over.querySelector(`[data-key="${had}"]`)?.focus();
    }
    if (active === "record" && !o.footer?.record) active = null;   // record mode left (Wi-Fi, iAUTO/ART/movie)
    root.dataset.panel = o.panel;
    for (const [p, b] of Object.entries(tabBtn)) { b.classList.toggle("selected", p === o.panel); b.setAttribute("aria-selected", String(p === o.panel)); }
    syncWrite();
    root.dataset.instrument = active ? "open" : "closed";
    root.dataset.captions = o.captions ? "on" : "off";
    root.dataset.tileOpen = String(o.panel === "scp" && !!active && o.tiles.some((t) => t.key === active));
    showInstrument();
    drawHint();
    announce();
    // QCP positions
    for (const b of over.querySelectorAll(".qp-param[data-key]")) {
      const k = b.dataset.key;
      const st = k === "art" ? o.art?.state : o.values[k];
      const v = b.querySelector(".qp-param-value");
      if (k === "art") {
        const op = o.art.options.find((x) => x.value === st?.shown);
        setValue(v, { prefix: "", text: op?.label ?? UNKNOWN, unit: "", word: (op?.label ?? "").length > 6 });
      } else if (k === "wb") {
        const op = o.wb.options.find((x) => String(x.value) === String(st?.shown));
        const t = wbShort(op, o.values.kelvin);
        if (t.length > 8) setValue(v, { prefix: "", text: t, unit: "", word: true }); // a long camera word (Underwater) in the word size
        else v.textContent = t;
      } else {
        const s = st?.stops[st.shownIndex];
        if (s) setValue(v, formatValue(EXPO[k].kind, s)); else v.textContent = UNKNOWN;
      }
      v.className = `qp-param-value qp-num ${st ? stateClass(hintOf(k)?.cue || st.cue) : ""}`;
      syncField(b, k, nameOf(k), v.textContent);
    }
    for (const item of over.querySelectorAll(".qp-summary-item")) item.querySelector(".qp-summary-value").textContent = tileText(tile(item.dataset.key));
    const sumEl = over.querySelector(".qp-summary");
    if (sumEl) sumEl.hidden = !!active || !sumEl.children.length;
    // SCP exposure row with roles
    for (const b of over.querySelectorAll(".qp-scp-expo-item")) {
      const k = b.dataset.key;
      const v = b.querySelector(".qp-scp-expo-value");
      let role;
      if (k === "mode") { role = o.connection?.kind === "wifi" && o.writable && o.modes?.length ? "settable" : "readonly"; v.textContent = o.mode || UNKNOWN; v.className = "qp-scp-expo-value qp-num"; }
      else {
        const st = o.values[k];
        role = valueRole(k, o.settable, st);
        const s = st?.stops[st.shownIndex];
        if (s) setValue(v, formatValue(EXPO[k].kind, s)); else v.textContent = UNKNOWN;
        v.className = `qp-scp-expo-value qp-num ${st ? stateClass(st.cue) : ""}`;
      }
      b.dataset.role = role;
      b.disabled = role === "unavailable";
      b.title = role === "settable" ? "" : (k === "mode" ? modeNote() : ROLE_NOTE[role]);
      if (k === "mode" && role === "settable") b.title = "Choose and apply a shooting mode";
      syncField(b, k, k === "mode" ? "Mode" : EXPO[k].label, v.textContent, role === "settable" ? "" : ` (${b.title.toLowerCase()})`);
    }
    // SCP tiles
    for (const b of over.querySelectorAll(".qp-scp-tile")) {
      const t = tile(b.dataset.key);
      const text = tileText(t);
      const st = t.key === "wb" ? o.values.wb : t.key === "art" ? o.art?.state : t.state;
      const h = t.available ? hintOf(t.key) : null;
      if (t.key === "art" && o.art) {
        const op = o.art.options.find((x) => x.value === o.art.state.shown);
        const u = b.querySelector(".qp-icon use");
        if (op?.icon && u && !u.getAttribute("href").endsWith(`#i-${op.icon}`)) u.setAttribute("href", u.getAttribute("href").replace(/#i-.*$/, `#i-${op.icon}`));
      }
      const v = b.querySelector(".qp-scp-tile-value");
      v.textContent = h && h.cue !== "pending" ? h.short : text; // a refused or unknown value says so in words
      v.className = `qp-scp-tile-value ${stateClass(h?.cue || st?.cue || "confirmed")}`;
      b.classList.toggle("unavailable", !t.available);
      b.classList.toggle("selected", t.key === active);
      if (t.available) { b.removeAttribute("aria-disabled"); b.title = t.label; }
      else { b.setAttribute("aria-disabled", "true"); b.title = `${t.label}: ${t.reason || "Not available"}`; }
      b.setAttribute("aria-expanded", String(t.key === active));
      b.setAttribute("aria-label", t.key === active ? `Collapse ${t.label}` : `${t.label}: ${text}${h ? `, ${h.text.toLowerCase()}` : ""}${t.available ? "" : " (not available)"}`);
    }
    foot.hidden = o.panel !== "scp";
    const rec = o.footer?.record;
    footLeft.hidden = !!rec;
    footLeft.textContent = rec ? "" : o.footer?.left ?? "";
    footRight.textContent = o.footer?.right ?? "";
    recBtn.hidden = !rec;
    if (rec) {
      const text = rec.readonly ? "\u2014" : rec.fmt ? rec.fmt(rec.state) : rec.state?.shown ?? UNKNOWN;
      recBtn.disabled = !!rec.readonly;
      recBtn.textContent = text;
      recBtn.className = `qp-scp-foot-record qp-num ${rec.state ? stateClass(rec.state.cue) : ""}${active === "record" ? " selected" : ""}${rec.readonly ? " readonly" : ""}`;
      recBtn.setAttribute("aria-label", `${rec.label}: ${text}`);
      recBtn.title = rec.readonly ? `${rec.label}: not reported over Wi-Fi` : rec.label;
      recBtn.setAttribute("aria-pressed", String(active === "record"));
    }
    syncDensity();
  }

  // In the QCP one position is open until the user returns to the overview; it follows the mode (a position that left
  // the QCP falls back).
  function qcpActive() {
    if (collapsed) return null;
    const s = slots().filter(Boolean);
    if (active && s.includes(active)) return active;
    if (lastQcp && s.includes(lastQcp)) return lastQcp;
    return s[0] || null;
  }

  // Wide SCP: six tile columns instead of four; the instrument stays on top (Holm 2026-11-29)
  const WIDE = 760;
  // Density follows the panel's own size (width and allocated height), never the open instrument
  function syncDensity() {
    const w = root.clientWidth;
    if (!w) return;
    // Coupling: a panel inside the app frame's side area (.qp-side, views.js) has a given height; elsewhere it grows
    const constrained = !!root.closest(".qp-side");
    const d = o.density || densityFor(w, constrained ? root.clientHeight : null, o.panel, root.dataset.density);
    if (root.dataset.density !== d) root.dataset.density = d;
  }
  const ro = typeof ResizeObserver === "function" ? new ResizeObserver(() => { root.dataset.wide = String(root.clientWidth >= WIDE); syncDensity(); }) : null;
  ro?.observe(root);

  const api = {
    el: root,
    render,
    get panel() { return o.panel; },
    get active() { return active; },
    /** Switch level of detail. The open instrument stays open if it exists on the other level. Nothing is sent. */
    setPanel(p) {
      if (p !== "qcp" && p !== "scp") throw new Error(`panel: ${p}`);
      o.panel = p;
      if (p === "qcp") active = qcpActive();
      render();
    },
    /** Open the instrument of a position or tile (same instrument on both levels). A tap on the open field returns to
     *  the overview; another field switches directly. Nothing is sent either way. */
    open(k) {
      if (o.panel === "qcp" && !slots().includes(k)) return;
      if (active === k) { api.close(); return; }
      if (o.panel === "qcp") { lastQcp = k; collapsed = false; }
      active = k;
      render();
    },
    /** New capability set of the colour wheels (body, connection or mode changed). */
    setWheels(w) { o.wheels = w; shown?.api.destroy(); shown = null; render(); },
    /** The open instrument is rebuilt (its value list changed, e.g. the shutter list after a mode change). */
    refreshInstrument() { shown?.api.destroy(); shown = null; render(); },
    /** Return to the overview: the instrument closes, nothing is sent, a pending command keeps running and keyboard
     *  focus goes back to the field that opened it. */
    close() {
      const k = active;
      if (!k) return;
      if (o.panel === "qcp") collapsed = true;
      active = null;
      render();
      (over.querySelector(`[data-key="${k}"]`) || (k === "record" ? recBtn : null))?.focus();
    },
    /** Captions under the icon options (decision 07). The selection and the open instrument stay. */
    setCaptions(on) { o.captions = !!on; shown?.api.setCaptions?.(o.captions); render(); },
    /** A fixed density profile (gallery specimens); null follows the panel's own size again. */
    setDensity(d) { o.density = d || null; syncDensity(); },
    /** Photo Coach availability (its service and permission; never a camera write). */
    setCoach(c) { o.coach = c; rail.setCoach(c); },
    /** New shooting mode / capabilities (the body's mode dial changed, or another connection). */
    setMode(mode, settable, tiles) {
      o.mode = mode;
      modeState?.confirm(curMode());
      o.settable = settable;
      if (tiles) o.tiles = tiles;
      if (o.panel === "qcp") active = qcpActive();
      render();
    },
    setConnection(c, extra = {}) {
      o.connection = c;
      modeState = null;
      Object.assign(o, extra);
      const nb = connectionBadge(c);
      badge.replaceWith(nb);
      badge = nb;
      shown?.api.destroy();
      shown = null;
      render();
    },
    setLabels(on) { o.labels = !!on; render(); },
    /** Footer: record mode left (USB, P/A/S/M only), storable pictures or recording time right. */
    setFooter(f) { o.footer = f; render(); },
    /** The camera did not take the requested mode: the instrument shows the current mode again. */
    modeFailed() { modeState?.fail("refused"); render(); },
    /** Write permission (server started with --allow-write): without it values are read only, AF and Capture off. */
    setWritable(on) { o.writable = !!on; render(); },
    /** Watch: no SCP miniature, so no tabs (the reduced instruments only). */
    setTabs(on) {
      o.tabs = !!on;
      tabs.hidden = !o.tabs;
      if (!o.tabs && o.panel === "scp") api.setPanel("qcp");
    },
    setVariant(v) { o.variant = v; shown?.api.destroy(); shown = null; render(); },
    /** Rotary input acts on the open instrument only. */
    crown(delta, native = false) { return o.writable ? (shown?.api.crown?.(delta, native) ?? 0) : 0; }, // read only: no wish
    destroy() { ro?.disconnect(); shown?.api.destroy(); root.remove(); },
  };

  root.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && active) { e.preventDefault(); api.close(); } // QCP and SCP alike; no write
  });

  if (o.panel === "qcp") active = qcpActive();
  render();
  return api;
}

/**
 * Capture Rail (Figma 89:3539, Gallery 1.1 decision 04): Timer | centred shutter | Coach on every layout. Camera actions
 * only go to onAction("capture" | "timer-start" | "timer-cancel"); "coach" opens the Photo Coach, which has its own
 * approval contract and never grants a camera write. The timer is the app countdown (createAppTimer).
 *   coach: {available, reason?}: the Coach follows its own service and permission, not the camera's write permission
 */
export const COACH_LABEL = "Coach";
export function mountCaptureRail(host, { timer, coach = { available: true }, feedback, onAction } = {}) {
  const bar = el("div", "qp-rail");
  const mk = (cls, ic, text) => {
    const b = el("button", `qp-rail-btn ${cls}`);
    b.type = "button";
    b.append(icon(ic), el("span", "qp-rail-label", text));
    return b;
  };
  const tBtn = mk("qp-rail-timer", "self-timer", "Timer");
  const tSec = el("span", "qp-rail-timer-s qp-num"); // "2s" / "12s" in place of the glyph while set (as on the watch)
  tBtn.insertBefore(tSec, tBtn.querySelector(".qp-rail-label"));
  const cap = el("button", "qp-capture");
  cap.type = "button";
  cap.setAttribute("aria-label", "Capture");
  cap.dataset.action = "capture";
  const vBtn = mk("qp-rail-coach", "voice", COACH_LABEL);
  vBtn.dataset.action = "coach";
  // Timer feedback under the shutter (Figma 111:4578): Tap shutter to start / to cancel, cancelled with the duration still armed,
  // App timer locked by a camera timer; empty when the timer is off. Announced politely.
  const capCol = el("div", "qp-rail-cap");
  const capStatus = el("span", "qp-rail-label qp-capture-status");
  capStatus.setAttribute("role", "status");
  capStatus.setAttribute("aria-live", "polite");
  capCol.append(cap, capStatus);
  bar.append(tBtn, capCol, vBtn);
  host?.appendChild(bar);
  let writable = true;
  let coachState = coach || { available: true };
  tBtn.addEventListener("click", () => { if (writable && timer) { feedback?.pulse("tap"); timer.cycle(); } });
  cap.addEventListener("click", () => { if (writable) captureTap(timer, onAction, () => writable); });
  const unsub = timer?.subscribe(() => render());
  vBtn.addEventListener("click", () => { if (coachState.available) onAction?.("coach"); }); // not a camera write
  function render() {
    const tv = timerView(timer);
    tBtn.className = `qp-rail-btn qp-rail-timer${tv.on ? " on" : ""}`;
    tBtn.setAttribute("aria-pressed", String(tv.on));
    tBtn.setAttribute("aria-label", tv.aria);
    tSec.textContent = tv.on || timer?.running ? tv.text.replace(" s", "s") : "";
    cap.classList.toggle("counting", !!timer?.running);
    cap.dataset.count = timer?.running ? timer.remaining : "";
    cap.dataset.set = !timer?.running && timer?.isOn() ? timer.seconds() : ""; // the chosen duration rests in the shutter
    cap.setAttribute("aria-label", timer?.running ? `Cancel self-timer (${timer.remaining} s)` : "Capture");
    capStatus.textContent = !timer || timer.gated || !writable ? "" : timer.locked() ? "App timer locked"
      : timer.running ? "Tap shutter to cancel" : timer.justCancelled() ? `Cancelled \u00b7 ${timer.seconds()} s armed` : timer.isOn() ? "Tap shutter to start" : "";
    for (const b of [tBtn, cap]) { b.disabled = !writable; if (!writable) b.title = NO_WRITE; else b.removeAttribute("title"); }
    if (writable && timer?.locked()) { tBtn.disabled = true; tBtn.title = TIMER_LOCKED; }
    if (writable && timer?.running) tBtn.disabled = true;
    tBtn.style.visibility = timer?.gated ? "hidden" : ""; // hidden, not removed: the capture button stays centred
    coachView(vBtn, coachState);
  }
  render();
  return {
    el: bar, render,
    /** Without write permission the timer and capture are disabled; the Coach stays (it is not a camera write). */
    setWritable(on) { writable = !!on; if (!writable) timer?.cancel(); render(); },
    setCoach(c) { coachState = c || { available: true }; render(); },
    destroy() { unsub?.(); bar.remove(); },
  };
}

/** The Coach button's state: same accessible name with or without a visible label; unavailable says why. */
function coachView(btn, c) {
  btn.disabled = !c.available;
  btn.setAttribute("aria-label", c.available ? COACH_LABEL : `${COACH_LABEL} (${(c.reason || "not available").toLowerCase()})`);
  if (c.available) btn.removeAttribute("title"); else btn.title = c.reason || "Coach is not available";
}

/**
 * Full View V1.5 (Figma 89:3539, "Live View is King"): exactly five permanent controls over the image: the mode
 * indicator top left, the Full View toggle top right (the shell's), and Self-timer | Shutter | Coach as single round
 * overlays at the bottom centre. No rail, header, connection or transport display, no zoom display, no labels.
 * Zoom works by gesture (wheel, pinch) and shows its value only while interacting.
 *   mode:   {label, short, state: "settable" | "readonly"}; tapping it (Wi-Fi + write) calls onModePick()
 *   zoom:   ValueState of the camera zoom (USB: Zoom frame AF x3-x14, manual p.56, a camera write)
 *   screenZoom: ValueState of the app's own screen zoom (Wi-Fi: 1x/2x/4x, a view, no write)
 */
export function mountFullControls(host, { timer, mode, zoom, screenZoom, kind = "usb", coach = { available: true }, feedback, onRequest, onAction, onModePick }) {
  const root = el("div", "qp-overlay qp-fullctl");
  const mBtn = el("button", "qp-round qp-fullctl-mode qp-num");
  mBtn.type = "button";
  const row = el("div", "qp-fullctl-row");
  const tBtn = el("button", "qp-round qp-fullctl-timer");
  tBtn.type = "button";
  tBtn.appendChild(icon("self-timer"));
  const cap = el("button", "qp-capture");
  cap.type = "button";
  cap.setAttribute("aria-label", "Shutter");
  const vBtn = el("button", "qp-round qp-fullctl-coach");
  vBtn.type = "button";
  vBtn.dataset.action = "coach";
  vBtn.appendChild(icon("voice"));
  let coachState = coach || { available: true };
  row.append(tBtn, cap, vBtn);
  const chip = el("div", "qp-fullctl-zoomchip qp-num");
  chip.setAttribute("role", "status");
  chip.hidden = true;
  root.append(mBtn, row, chip);
  host.appendChild(root);

  let conn = kind;
  let writable = true;
  let modeInfo = mode;
  const zst = () => (conn === "usb" ? zoom : screenZoom);
  const zKey = () => (conn === "usb" ? "zoom" : "screenzoom");
  function stepZoom(dir, source) {
    if (!(conn !== "usb" || writable)) return;               // the camera zoom is a write; the screen zoom is a view
    const st = zst();
    const i = st.shownIndex + dir;
    if (i < 0 || i >= st.stops.length) return;
    feedback?.pulse(source);
    st.request(st.stops[i].value);
    onRequest?.(zKey(), st.stops[i].value, source);
    showChip();
    render();
  }
  let chipTimer = null;
  function showChip() {
    const st = zst();
    chip.textContent = `${conn === "usb" ? "AF zoom" : "Preview zoom"} \u00b7 ${st.shown}\u00d7`;
    chip.hidden = false;
    clearTimeout(chipTimer);
    chipTimer = setTimeout(() => { chip.hidden = true; }, 1400);
  }
  // Gestures on the image: wheel (trackpad, mouse) and two-finger pinch, one step per notch / per 25 % change
  const inFull = () => host.closest(".qp-shell")?.dataset.view === "full";
  const ac = new AbortController();
  const sig = { signal: ac.signal };
  host.addEventListener("wheel", (e) => { if (!inFull()) return; e.preventDefault(); stepZoom(e.deltaY < 0 ? 1 : -1, "wheel"); }, { passive: false, signal: ac.signal });
  // Pinch: pointers are captured on the stage, so a finger that ends outside it still ends; leaving Full View clears all
  const pts = new Map();
  let base = 0;
  const dist = () => { const [a, b] = [...pts.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  const clear = () => { pts.clear(); base = 0; };
  host.addEventListener("pointerdown", (e) => {
    if (!inFull()) { clear(); return; }
    if (e.target.closest?.(".qp-fullctl-row, .qp-round")) return;   // taps on the controls are not gestures
    try { host.setPointerCapture(e.pointerId); } catch { /* synthetic pointer */ }
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.size === 2) base = dist();
  }, sig);
  host.addEventListener("pointermove", (e) => {
    if (!inFull()) { clear(); return; }
    if (!pts.has(e.pointerId)) return;
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.size !== 2 || !base) return;
    const r = dist() / base;
    if (r > 1.25) { stepZoom(1, "touch"); base = dist(); } else if (r < 0.8) { stepZoom(-1, "touch"); base = dist(); }
  }, sig);
  const up = (e) => { pts.delete(e.pointerId); base = 0; };
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) host.addEventListener(ev, up, sig);

  tBtn.addEventListener("click", () => { if (writable && timer) { feedback?.pulse("tap"); timer.cycle(); } });
  cap.addEventListener("click", () => { if (writable) captureTap(timer, onAction, () => writable); });
  const unsub = timer?.subscribe(() => render());
  const tNum = el("span", "qp-fullctl-timer-s qp-num");
  tBtn.appendChild(tNum);
  vBtn.addEventListener("click", () => { if (coachState.available) onAction?.("coach"); });
  mBtn.addEventListener("click", () => { if (modeInfo?.state === "settable" && writable) onModePick?.(); });

  function render() {
    const tv = timerView(timer);
    tBtn.className = `qp-round qp-fullctl-timer${tv.on ? " on" : ""}`;
    tBtn.setAttribute("aria-label", tv.aria);
    tBtn.setAttribute("aria-pressed", String(tv.on));
    tNum.textContent = tv.on || timer?.running ? tv.text.replace(" s", "s") : "";
    cap.classList.toggle("counting", !!timer?.running);
    cap.dataset.count = timer?.running ? timer.remaining : "";
    cap.dataset.set = !timer?.running && timer?.isOn() ? timer.seconds() : ""; // the chosen duration rests in the shutter
    cap.setAttribute("aria-label", timer?.running ? `Cancel self-timer (${timer.remaining} s)` : "Shutter");
    for (const b of [tBtn, cap]) { b.disabled = !writable; if (!writable) b.title = NO_WRITE; else b.removeAttribute("title"); }
    if (writable && timer?.locked()) { tBtn.disabled = true; tBtn.title = TIMER_LOCKED; }
    if (writable && timer?.running) tBtn.disabled = true;
    tBtn.style.visibility = timer?.gated ? "hidden" : "";
    const settable = modeInfo?.state === "settable" && writable;
    coachView(vBtn, coachState);
    const short = modeInfo?.short ?? modeInfo?.label ?? "";
    mBtn.textContent = "";
    mBtn.appendChild(el("span", "qp-fullctl-mode-text", short)); // its own box: the glyph is centred in the circle (Figma 356:20709)
    mBtn.dataset.len = String(short.length);
    mBtn.disabled = !settable;
    mBtn.classList.toggle("readonly", !settable);
    mBtn.setAttribute("aria-label", settable ? `Shooting mode ${modeInfo.label}: choose` : `Shooting mode ${modeInfo?.label ?? ""} (read only)`);
    mBtn.title = settable ? "Choose a shooting mode" : (conn === "usb" ? "Set on the camera mode dial" : NO_WRITE);
  }
  render();
  return {
    el: root, render,
    setWritable(on) { writable = !!on; if (!writable) timer?.cancel(); render(); },
    setConnection(k) { conn = k; render(); },
    setMode(m) { modeInfo = m; render(); },
    setCoach(c) { coachState = c || { available: true }; render(); },
    destroy() { clearTimeout(chipTimer); unsub?.(); ac.abort(); root.remove(); },
  };
}
