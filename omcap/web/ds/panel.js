// Unified Control Panel V1.1 (OMCAP Application Map V1.0, Figma 74:1760; REQ-D06).
// QCP and SCP are two levels of detail of one photographic control panel: one header with typographic tabs,
// one instrument area, one action bar, the same ValueStates, the same precision instruments (scale, selector,
// WB selector) and the same command path. The panel never writes to the camera itself: every wish goes out
// through onRequest (the caller's command gate); switching QCP/SCP, opening or closing an instrument and any
// layout change send nothing.

import {
  el, icon, stateClass, setValue, formatValue, UNKNOWN, mountScale, mountSelector, mountWbSelector, wbShort, mountColorRing,
  connectionBadge, actionButton, QCP_PARAMS, ValueState,
} from "./precision.js";
import { WHEELS, WHEEL_FOR_TILE, WHEEL_NOTE, wheelForLabel, wheelAvailable, toggledView, ringSpec, wishFor, wheelPhase } from "./controls.js";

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
 * Adaptive Component Sizing V1.0: density from the panel's available width AND height (not the device type, and not
 * the open instrument: the density must not jump when another instrument opens, tall ones scroll in their area).
 *   watch    width <= 240 px (own minimal sizes)
 *   compact  width <= 340 px, or a height-constrained panel lower than the level's desktop need
 *   desktop  otherwise (full instrument density)
 * `height` is the panel's allocated height (null for a panel that is not height constrained). The desktop need is the
 * measured natural height of the level at desktop density with its default instrument (QCP: dominant value, scale,
 * four positions, rail: 541 px; SCP overview with tiles: about 800 px). Return to desktop needs 16 px to spare.
 */
export const DENSITY_NEED = { qcp: 560, scp: 800 };
export function densityFor(width, height, level = "qcp", prev = null) {
  if (width <= 240) return "watch";
  if (width <= 340) return "compact";
  if (height == null) return "desktop";
  return height >= (DENSITY_NEED[level] ?? DENSITY_NEED.qcp) + (prev === "compact" ? 16 : 0) ? "desktop" : "compact";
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
 *   voiceLabel ("Voice" | "Coach"), onRequest(key, value, source), onAction("capture"|"voice"), feedback, detent
 */
export function mountControlPanel(host, opts) {
  const o = { title: "OMCAP", panel: "qcp", tabs: true, labels: false, chrome: true, writable: true, settable: [], tiles: [], wheels: {}, ...opts };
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

  // Capture Rail V1.4 (Figma 89:3539): Timer | Capture | Voice across the panel's full width at its bottom edge, outside the
  // scrolling instrument area; the capture button is centred in the panel and follows its width when it resizes.
  const rail = mountCaptureRail(null, { timer: o.timer, voiceLabel: o.voiceLabel, feedback: o.feedback, onAction: (a) => o.onAction?.(a) });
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
  root.append(head, sub, body, foot, bar); // the capture bar is always last: same place on both levels

  let active = null;     // key of the open instrument (QCP: always one; SCP: null = overview only)
  let shown = null;      // {key, readonly, api} of the mounted instrument
  let lastQcp = null;    // QCP position to return to

  const can = (k) => o.settable.includes(k);
  // An ART position without a validated mapping stays an empty slot (never guess values)
  const slots = () => qcpSlots(o.settable).map((k) => (k === "art" && !o.art ? null : k));
  const tile = (k) => (k === "record" && o.footer?.record) || o.tiles.find((t) => t.key === k);

  // ---- Contextual Precision Control Container: one instrument area for scales, selectors and wheels ----
  // Selections that can show a wheel: the ART filter and the Picture Mode. What they open comes from controls.js.
  const viewOf = {};       // key -> "choose" | "adjust" (the selector or the wheel of the chosen mode)
  const reveal = new Set(); // keys whose newly chosen mode shows its wheel as soon as the camera confirmed it
  function choiceOf(k) {
    if (k === "art" && o.art) {
      const labelOf = (v) => o.art.options.find((x) => x.value === v)?.label;
      return { state: o.art.state, options: o.art.options.map((op) => ({ ...op, caption: op.label })), groups: [o.art.options.map((op) => op.value)], columns: 5,
        label: "ART FILTER", display: (op) => ({ big: op.label, sub: op.short }), labelOf };
    }
    const t = tile(k);
    const ins = t?.instrument;
    if (k !== "picture" || ins?.kind !== "selector" || !t.available) return null;
    return { state: ins.state, options: ins.options, groups: ins.groups, columns: ins.columns, label: t.label.toUpperCase(),
      display: ins.display || ((op) => ({ big: op.short || op.label, sub: "" })), labelOf: (v) => ins.options.find((x) => String(x.value) === String(v))?.label };
  }
  /** Wheel kind the selection shows (the tile itself, or the label of the chosen mode), or null. */
  const wheelOf = (k) => WHEEL_FOR_TILE[k] ?? (choiceOf(k) ? wheelForLabel(choiceOf(k).labelOf(choiceOf(k).state.shown)) : null);
  // A wheel the body does not offer never replaces the selector (the note sits under it)
  const viewFor = (k) => (!wheelOf(k) ? "choose" : k in WHEEL_FOR_TILE ? "adjust" : !wheelAvailable(wheelOf(k), o.wheels) ? "choose" : viewOf[k] ?? "adjust");

  function mountWheel(kind) {
    const meta = WHEELS[kind];
    instHost.append(el("div", "qp-active-label", meta.title));
    const spec = ringSpec(kind, o.wheels);
    if (!spec) { instHost.append(el("p", "qp-ucp-note", WHEEL_NOTE[kind])); return { render() {}, crown: () => 0, destroy() {} }; }
    const box = el("div", `qp-wheel qp-wheel-${kind}`);
    instHost.appendChild(box);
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
      crown: (d, n) => ring.crown(d, n), destroy() { ring.destroy(); },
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
      const big = el("output", "qp-big qp-num");
      instHost.append(lab, big);
      let scale = null;
      if (!readonly && st) {
        scale = mountScale(instHost, { state: st, label: p.label, kind: p.kind, variant: o.variant || "center", format: p.scaleFmt,
          feedback: o.feedback, detent: o.detent, onRequest: req(k) });
      } else instHost.appendChild(el("p", "qp-ucp-note", ROLE_NOTE[valueRole(k, o.settable, st)]));
      const draw = () => {
        const s = st?.stops[st.shownIndex];
        if (s) setValue(big, formatValue(p.kind, s)); else big.textContent = UNKNOWN;
        big.className = `qp-big qp-num ${st ? stateClass(st.phase) : ""}`;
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
        kelvinNote: o.wb.kelvinNote, label: "WHITE BALANCE", feedback: o.feedback, detent: o.detent, onActiveTap: () => api.close(),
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
      const wk = wheelOf(k);
      if (wk && viewFor(k) === "adjust") return mountWheel(wk);
      const sel = mountSelector(instHost, { state: ch.state, options: ch.options, groups: ch.groups, columns: ch.columns, label: ch.label, feedback: o.feedback,
        detent: o.detent, display: ch.display,
        // Re-selecting the active mode opens its wheel again; a mode without one closes as before
        onActiveTap: () => { if (wk) { viewOf[k] = "adjust"; render(); } else api.close(); },
        // A choice that has a wheel reveals it once the camera confirmed it (the wheel acts on the camera's real mode)
        onRequest: (v, src) => { /* the selector stays until the camera confirmed */ if (wheelForLabel(ch.labelOf(ch.state.shown))) reveal.add(k); else reveal.delete(k); viewOf[k] = "choose"; o.onRequest?.(k, v, src); render(); } });
      if (wk && !wheelAvailable(wk, o.wheels)) instHost.appendChild(el("p", "qp-ucp-note", WHEEL_NOTE[wk]));
      return sel;
    }
    const t = tile(k);
    const ins = t?.instrument;
    if (ins?.kind === "selector" && t.available) {
      const sel = mountSelector(instHost, { state: ins.state, options: ins.options, groups: ins.groups, columns: ins.columns, label: t.label.toUpperCase(), onActiveTap: () => api.close(),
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
        display: (op) => ({ big: op.label, sub: "" }), onRequest: (v) => { if (modeState.send() !== null) o.onModeApply?.(v); render(); api.close(); } }); // one tap applies and closes
    }
    const big = el("output", "qp-big qp-num qp-readonly", o.mode || UNKNOWN);
    instHost.append(el("div", "qp-active-label", "SHOOTING MODE"), big,
      el("p", "qp-ucp-note", modeNote()));
    return { render() { big.textContent = o.mode || UNKNOWN; }, crown: () => 0, destroy() {} };
  }

  function showInstrument() {
    const want = active ? `${active}:${(active in EXPO || active === "wb" || active === "art") && !can(active)}:${o.panel}:${viewFor(active)}:${wheelOf(active) ?? ""}` : "";
    if (shown?.id === want) { shown.api.render(); return; }
    const hadFocus = instHost.contains(document.activeElement);
    shown?.api.destroy();
    shown = null;
    instHost.textContent = "";
    if (active) shown = { id: want, api: mountInstrument(active) };
    if (hadFocus) instHost.querySelector(".qp-color, .qp-option[aria-checked=true], .qp-option")?.focus(); // keep the keyboard where it was
    // SCP: a visible Back (Codex decision 1, also Esc); the QCP has no back, one position is always open
    if (active && o.panel === "scp" && root.dataset.density !== "watch") {
      const back = el("button", "qp-ucp-back", "\u00d7");
      back.type = "button";
      back.setAttribute("aria-label", "Back to the overview");
      back.addEventListener("click", () => api.close());
      instHost.prepend(back);
    }
  }

  // ---- overview: QCP positions ----
  function drawQcp() {
    over.textContent = "";
    const row = el("div", "qp-params");
    row.setAttribute("role", "tablist");
    row.setAttribute("aria-label", "Exposure and white balance");
    for (const k of slots()) {
      if (!k) { const free = el("div", "qp-param qp-param-free"); free.setAttribute("aria-hidden", "true"); row.appendChild(free); continue; }
      const b = el("button", "qp-param");
      b.type = "button";
      b.setAttribute("role", "tab");
      b.dataset.key = k;
      b.append(el("span", "qp-param-label", k === "wb" ? "WB" : k === "art" ? "ART" : EXPO[k].label), el("span", "qp-param-value qp-num"), el("span", "qp-param-bar"));
      b.addEventListener("click", () => api.open(k));
      row.appendChild(b);
    }
    over.appendChild(row);
  }

  // ---- overview: SCP ----
  function drawScp() {
    over.textContent = "";
    const expo = el("div", "qp-scp-expo");
    for (const [k, label] of [["mode", "MODE"], ["shutter", "SHUTTER"], ["aperture", "APERTURE"], ["iso", "ISO"], ["ev", "EV"]]) {
      const b = el("button", "qp-scp-expo-item");
      b.type = "button";
      b.dataset.key = k;
      b.append(el("span", "qp-param-label", label), el("span", "qp-scp-expo-value qp-num"), el("span", "qp-param-bar"));
      b.addEventListener("click", () => api.open(k));
      expo.appendChild(b);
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
    const key = JSON.stringify([o.panel, o.labels, slots(), o.tiles.map((t) => [t.key, t.icon, t.label, t.short, !!t.redundant, !!t.unsupported])]);
    if (key !== drawn) {
      // Redrawing the overview keeps keyboard focus on the same position or tile
      const had = over.contains(document.activeElement) ? document.activeElement.dataset.key : null;
      drawn = key;
      (o.panel === "qcp" ? drawQcp : drawScp)();
      if (had) over.querySelector(`[data-key="${had}"]`)?.focus();
    }
    if (active === "record" && !o.footer?.record) active = null;   // record mode left (Wi-Fi, iAUTO/ART/movie)
    root.dataset.panel = o.panel;
    syncWrite();
    root.dataset.instrument = active ? "open" : "closed";
    for (const k of [...reveal]) {
      const ch = k === active ? choiceOf(k) : null;
      if (!ch || ch.state.phase === "failed") { reveal.delete(k); continue; }
      if (ch.state.phase !== "confirmed") continue;
      reveal.delete(k);
      if (wheelForLabel(ch.labelOf(ch.state.shown))) viewOf[k] = "adjust";
    }
    for (const [p, b] of Object.entries(tabBtn)) {
      b.setAttribute("aria-selected", String(p === o.panel));
      b.classList.toggle("selected", p === o.panel);
      b.tabIndex = p === o.panel ? 0 : -1;
    }
    showInstrument();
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
        if (t.length > 6) setValue(v, { prefix: "", text: t, unit: "", word: true }); // a long camera word (Underwater) in the word size
        else v.textContent = t;
      } else {
        const s = st?.stops[st.shownIndex];
        if (s) setValue(v, formatValue(EXPO[k].kind, s)); else v.textContent = UNKNOWN;
      }
      v.className = `qp-param-value qp-num ${st ? stateClass(st.phase) : ""}`;
      b.classList.toggle("selected", k === active);
      b.setAttribute("aria-selected", String(k === active));
    }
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
        v.className = `qp-scp-expo-value qp-num ${st ? stateClass(st.phase) : ""}`;
      }
      b.dataset.role = role;
      b.disabled = role === "unavailable";
      b.title = role === "settable" ? "" : (k === "mode" ? modeNote() : ROLE_NOTE[role]);
      if (k === "mode" && role === "settable") b.title = "Choose and apply a shooting mode";
      b.setAttribute("aria-label", `${k === "mode" ? "Mode" : EXPO[k].label}: ${v.textContent}${role === "settable" ? "" : ` (${b.title.toLowerCase()})`}`);
      b.classList.toggle("selected", k === active);
    }
    // SCP tiles
    for (const b of over.querySelectorAll(".qp-scp-tile")) {
      const t = tile(b.dataset.key);
      let text = t.value ?? UNKNOWN;
      let phase = "confirmed";
      if (t.key === "wb" && o.values.wb) {
        const op = o.wb.options.find((x) => String(x.value) === String(o.values.wb.shown));
        text = wbShort(op, o.values.kelvin);
        phase = o.values.wb.phase;
      } else if (t.key === "art" && o.art) {
        const op = o.art.options.find((x) => x.value === o.art.state.shown);
        text = op?.label ?? UNKNOWN;
        phase = o.art.state.phase;
        const u = b.querySelector(".qp-icon use");
        if (op?.icon && u && !u.getAttribute("href").endsWith(`#i-${op.icon}`)) u.setAttribute("href", u.getAttribute("href").replace(/#i-.*$/, `#i-${op.icon}`));
      } else if (t.state) {
        const s = t.state.stops[t.state.shownIndex];
        text = s ? (t.fmt ? t.fmt(s) : s.label) : UNKNOWN;
        phase = t.state.phase;
      }
      if (!t.available) text = UNKNOWN; // disabled: a non-informative placeholder, never a stale value
      const v = b.querySelector(".qp-scp-tile-value");
      v.textContent = text;
      v.className = `qp-scp-tile-value ${stateClass(phase)}`;
      b.classList.toggle("unavailable", !t.available);
      b.classList.toggle("selected", t.key === active);
      if (t.available) { b.removeAttribute("aria-disabled"); b.title = t.label; }
      else { b.setAttribute("aria-disabled", "true"); b.title = `${t.label}: ${t.reason || "Not available"}`; }
      b.setAttribute("aria-label", `${t.label}: ${text}${t.available ? "" : " (not available)"}`);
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
      recBtn.className = `qp-scp-foot-record qp-num ${rec.state ? stateClass(rec.state.phase) : ""}${active === "record" ? " selected" : ""}${rec.readonly ? " readonly" : ""}`;
      recBtn.setAttribute("aria-label", `${rec.label}: ${text}`);
      recBtn.title = rec.readonly ? `${rec.label}: not reported over Wi-Fi` : rec.label;
      recBtn.setAttribute("aria-pressed", String(active === "record"));
    }
    syncDensity();
  }

  // In the QCP one position is always open; it follows the mode (a position that left the QCP falls back).
  function qcpActive() {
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
    const d = densityFor(w, constrained ? root.clientHeight : null, o.panel, root.dataset.density);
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
    /** Open the instrument of a position or tile (same instrument on both levels). In the SCP a second tap on the
     *  open item closes it again (the overview stays). */
    open(k) {
      if (o.panel === "qcp") { if (!slots().includes(k)) return; lastQcp = k; }
      if (active === k) {
        // The open item again: a selection with a wheel switches between its wheel and its selector
        const wk = wheelOf(k);
        const next = toggledView(k in WHEEL_FOR_TILE || !wheelAvailable(wk, o.wheels) ? null : wk, viewFor(k));
        if (next) { viewOf[k] = next; render(); return; }
        if (o.panel === "scp") { api.close(); return; }
      } else delete viewOf[k];            // a freshly opened selection shows the control of its current mode
      active = k;
      render();
    },
    /** New capability set of the colour wheels (body, connection or mode changed). */
    setWheels(w) { o.wheels = w; shown?.api.destroy(); shown = null; render(); },
    /** The open instrument is rebuilt (its value list changed, e.g. the shutter list after a mode change). */
    refreshInstrument() { shown?.api.destroy(); shown = null; render(); },
    /** SCP: close the instrument, the overview stays. QCP: nothing to close (one position is always open). */
    close() {
      if (o.panel === "qcp") return;
      const k = active;
      active = null;
      render();
      over.querySelector(`[data-key="${k}"]`)?.focus();
    },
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
    /** Rail label of the Voice button ("Voice", "Coach" in portrait). */
    setVoiceLabel(t) { o.voiceLabel = t; rail.setVoiceLabel(t); },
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
    if (e.key === "Escape" && o.panel === "scp" && active) { e.preventDefault(); api.close(); }
  });

  if (o.panel === "qcp") active = qcpActive();
  render();
  return api;
}

/**
 * Capture Rail (Figma 89:3539, V1.4): Timer | Capture | Voice (labelled "Coach" in portrait). Camera actions only go to
 * onAction("capture" | "voice" | "timer-start" | "timer-cancel"); the timer is the app countdown (createAppTimer).
 */
export function mountCaptureRail(host, { timer, voiceLabel = "Voice", feedback, onAction } = {}) {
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
  const vBtn = mk("qp-rail-voice", "voice", voiceLabel);
  vBtn.dataset.action = "voice";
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
  tBtn.addEventListener("click", () => { if (writable && timer) { feedback?.pulse("tap"); timer.cycle(); } });
  cap.addEventListener("click", () => { if (writable) captureTap(timer, onAction, () => writable); });
  const unsub = timer?.subscribe(() => render());
  vBtn.addEventListener("click", () => onAction?.("voice")); // Photo Coach has its own approval contract; not a camera write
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
  }
  render();
  return {
    el: bar, render,
    /** Without write permission the timer and capture are disabled; Voice stays (it is not a camera write). */
    setWritable(on) { writable = !!on; if (!writable) timer?.cancel(); render(); },
    setVoiceLabel(t) { vBtn.querySelector(".qp-rail-label").textContent = t; },
    destroy() { unsub?.(); bar.remove(); },
  };
}

/**
 * Full View V1.5 (Figma 89:3539, "Live View is King"): exactly five permanent controls over the image: the mode
 * indicator top left, the Full View toggle top right (the shell's), and Self-timer | Shutter | Voice as single round
 * overlays at the bottom centre. No rail, header, connection or transport display, no zoom display, no labels.
 * Zoom works by gesture (wheel, pinch) and shows its value only while interacting.
 *   mode:   {label, short, state: "settable" | "readonly"}; tapping it (Wi-Fi + write) calls onModePick()
 *   zoom:   ValueState of the camera zoom (USB: Zoom frame AF x3-x14, manual p.56, a camera write)
 *   screenZoom: ValueState of the app's own screen zoom (Wi-Fi: 1x/2x/4x, a view, no write)
 */
export function mountFullControls(host, { timer, mode, zoom, screenZoom, kind = "usb", feedback, onRequest, onAction, onModePick }) {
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
  const vBtn = el("button", "qp-round qp-fullctl-voice");
  vBtn.type = "button";
  vBtn.setAttribute("aria-label", "Voice");
  vBtn.appendChild(icon("voice"));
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
  vBtn.addEventListener("click", () => onAction?.("voice"));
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
    mBtn.textContent = modeInfo?.short ?? modeInfo?.label ?? "";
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
    destroy() { clearTimeout(chipTimer); unsub?.(); ac.abort(); root.remove(); },
  };
}
