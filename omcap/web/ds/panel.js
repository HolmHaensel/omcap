// Unified Control Panel V1.1 (OMCAP Application Map V1.0, Figma 74:1760; REQ-D06).
// QCP and SCP are two levels of detail of one photographic control panel: one header with typographic tabs,
// one instrument area, one action bar, the same ValueStates, the same precision instruments (scale, selector,
// WB selector) and the same command path. The panel never writes to the camera itself: every wish goes out
// through onRequest (the caller's command gate); switching QCP/SCP, opening or closing an instrument and any
// layout change send nothing.

import {
  el, icon, stateClass, setValue, formatValue, UNKNOWN, mountScale, mountSelector, mountWbSelector, wbShort,
  connectionBadge, actionButton, QCP_PARAMS,
} from "./precision.js";

const EXPO = Object.fromEntries(QCP_PARAMS.map((p) => [p.key, p]));

// ---------------------------------------------------------------------------------------------
// One drive parameter (Selector Interaction Contract V1.0): single, sequential and self-timer are members of ONE
// camera setting, only one is active. The rail's timer and the drive selector share one ValueState; switching the
// timer off restores the previous valid non-timer drive. Only values the camera reports are used (no invented steps).
// ---------------------------------------------------------------------------------------------

/**
 * createDriveTimer(state, groups): the timer view of the drive ValueState.
 *   isOn()    the current drive is a self-timer
 *   toggle()  value to request: off -> the previous non-timer drive (default: the first single); on -> the nearest
 *             timer variant of the current drive (Anti-Shock / Silent keep their kind), else plain "selftimer"
 *   note()    remember the current drive when it is not a timer (call after every readback)
 */
export function createDriveTimer(state, groups, fallback = "normal") {
  const all = groups.flatMap((g) => g.values.map((v) => String(v.value)));
  const timers = new Set(groups.filter((g) => g.key === "timer").flatMap((g) => g.values.map((v) => String(v.value))));
  let last = null;
  const cur = () => state.shown;
  const api = {
    state, groups,
    isOn: () => timers.has(String(cur())),
    /** The camera lists a self-timer at all (otherwise the timer control stays disabled). */
    available: timers.size > 0,
    /** The mode hides the drive setting (movie; Focus Stacking): the timer controls are not shown (kept in place). */
    gated: false,
    note() { if (cur() !== undefined && cur() !== null && !timers.has(String(cur())) && all.includes(String(cur()))) last = String(cur()); },
    toggle() {
      if (!timers.size) return null;                  // no self-timer in the camera's list: nothing to request
      api.note();
      if (api.isOn()) return last ?? (all.includes(fallback) ? fallback : all.find((v) => !timers.has(v)) ?? null);
      const c = String(cur());
      const kind = c.startsWith("lowvib") ? "lowvib-" : c.startsWith("silent") ? "silent-" : "";
      const want = `${kind}selftimer`;
      return timers.has(want) ? want : timers.has("selftimer") ? "selftimer" : [...timers][0];
    },
  };
  api.note();
  return api;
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
/** One timer tap: the drive's next value as a wish (pulse, request on the shared ValueState, then the caller sends it). */
function sendTimer(timer, feedback, send) {
  const v = timer?.toggle();
  if (v === null || v === undefined) return false;
  feedback?.pulse("tap");
  timer.state.request(v);
  send(v, "tap");
  return true;
}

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
 *   title, connection {kind:"usb"|"wifi", label?}, mode ("P"|"A"|"S"|"M"|...), modeNote (how the mode is changed on
 *   this connection), settable: keys settable now
 *   values:  {aperture, shutter, iso, ev, wb, kelvin}: ValueState or null (one set for QCP and SCP)
 *   wb:      {options, kelvinNote?}: WB options (with group "custom" for WB 1-4 / CWB); Kelvin from values.kelvin
 *   tiles:   SCP tiles [{key, icon, label, short?, redundant?, value? | state+fmt?, available, reason?,
 *            instrument?: {kind:"selector", state, options, note?} | {kind:"info", note}}]
 *   panel:   "qcp" | "scp" (start), tabs: show the QCP/SCP tabs (false on the watch), labels: SCP tile labels
 *   onPanel(panel): a tab was chosen (the view shell resizes and calls setPanel); without it the panel switches itself
 *   chrome:  true (default) shows brand and connection in the panel header; false inside the app frame, whose header
 *            already carries them (the panel header is then the tabs alone)
 *   timer:   createDriveTimer(...) shared with the Full View controls and the drive selector (one ValueState)
 *   modes:   [{value, label, short}] the camera's shooting modes (Shooting Mode Selector V1.0); onModeApply(value)
 *            over Wi-Fi after the user confirmed; USB: read only
 *   voiceLabel ("Voice" | "Coach"), onRequest(key, value, source), onAction("capture"|"voice"), feedback, detent
 */
export function mountControlPanel(host, opts) {
  const o = { title: "OMCAP", panel: "qcp", tabs: true, labels: false, chrome: true, writable: true, settable: [], tiles: [], ...opts };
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
  const rail = mountCaptureRail(null, { timer: o.timer, voiceLabel: o.voiceLabel, feedback: o.feedback,
    onTimer: (v, src) => { o.onRequest?.("drive", v, src); render(); }, onAction: (a) => o.onAction?.(a) });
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
  const foot = el("footer", "qp-scp-foot");
  foot.append(el("span"), el("span", "qp-num"));
  root.append(head, sub, body, foot, bar); // the capture bar is always last: same place on both levels

  let active = null;     // key of the open instrument (QCP: always one; SCP: null = overview only)
  let shown = null;      // {key, readonly, api} of the mounted instrument
  let lastQcp = null;    // QCP position to return to

  const can = (k) => o.settable.includes(k);
  // An ART position without a validated mapping stays an empty slot (never guess values)
  const slots = () => qcpSlots(o.settable).map((k) => (k === "art" && !o.art ? null : k));
  const tile = (k) => o.tiles.find((t) => t.key === k);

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
        kelvinNote: o.wb.kelvinNote, label: "WHITE BALANCE", feedback: o.feedback, detent: o.detent,
        onRequest: (key, v, src) => { o.onRequest?.(key, v, src); render(); } });
    }
    if (k === "mode") return mountModeInstrument();
    const t = tile(k);
    const ins = t?.instrument;
    if (ins?.kind === "selector" && t.available) {
      const sel = mountSelector(instHost, { state: ins.state, options: ins.options, groups: ins.groups, label: t.label.toUpperCase(),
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

  // Shooting Mode Selector V1.0 (Figma 92:3832): the current mode and the candidate are separate. Over Wi-Fi the user
  // picks a candidate and applies it (it changes several settings and capabilities; the dial may then show another
  // mode); over USB the mode is read only (physical dial; iAUTO / ART / SCN / PHOTO STORY are reported as P).
  function mountModeInstrument() {
    let candidate = null;
    let applying = null;   // the mode whose Apply is on its way (no second Apply before the readback)
    const lab = el("div", "qp-active-label", "SHOOTING MODE");
    const big = el("output", "qp-big qp-num");
    const sub = el("div", "qp-selector-sub");
    instHost.append(lab, big, sub);
    const body = el("div", "qp-mode-body");
    instHost.appendChild(body);
    const cur = () => o.modes?.find((m) => m.label === o.mode)?.value;
    function draw() {
      const wifi = o.connection?.kind === "wifi";
      const operable = wifi && o.writable && !!o.modes?.length;     // recomputed on every draw (write permission can change)
      if (applying && o.modes.find((m) => m.value === applying)?.label === o.mode) applying = null;
      big.textContent = o.mode || UNKNOWN;
      big.className = `qp-big qp-num${operable ? "" : " qp-readonly"}`;
      sub.textContent = wifi ? "Current mode \u00b7 Wi-Fi" : (o.mode === "P" ? "Reported by USB \u00b7 physical mode may differ" : "Set on camera mode dial");
      body.textContent = "";
      if (!operable) {
        body.append(el("div", "qp-ucp-readonly", "READ ONLY"));
        body.append(el("p", "qp-ucp-note", wifi ? NO_WRITE : "No remote selector over USB."));
        if (!wifi && o.mode === "P") body.append(el("p", "qp-ucp-note", "iAUTO / ART / SCN / PHOTO STORY may be reported as P. Do not infer the physical dial position."));
        return;
      }
      const row = el("div", "qp-mode-row");
      row.setAttribute("role", "radiogroup");
      row.setAttribute("aria-label", "Shooting mode");
      for (const m of o.modes) {
        const b = el("button", "qp-mode-opt", m.label);
        b.type = "button";
        b.setAttribute("role", "radio");
        const on = (candidate ?? cur()) === m.value;
        b.setAttribute("aria-checked", String(on));
        b.classList.toggle("active", on);
        b.addEventListener("click", () => { candidate = m.value === cur() ? null : m.value; draw(); });
        row.appendChild(b);
      }
      body.appendChild(row);
      if (candidate) {
        const name = o.modes.find((m) => m.value === candidate).label;
        body.append(el("div", "qp-mode-pending", `Selected: ${name} \u00b7 not applied`),
          el("p", "qp-ucp-note", "The camera dial may show a different mode."));
        const act = el("div", "qp-mode-actions");
        const cancel = el("button", "qp-mode-btn", "Cancel");
        cancel.type = "button";
        cancel.addEventListener("click", () => { candidate = null; draw(); });
        const apply = el("button", "qp-mode-btn accent", applying ? `Applying ${o.modes.find((m) => m.value === applying).label}` : `Apply ${name}`);
        apply.type = "button";
        apply.disabled = !!applying;
        apply.addEventListener("click", () => { if (applying) return; applying = candidate; candidate = null; o.onModeApply?.(applying); draw(); });
        act.append(cancel, apply);
        body.appendChild(act);
      }
    }
    draw();
    return { render: draw, crown: () => 0, destroy() {} };
  }

  function showInstrument() {
    const want = active ? `${active}:${(active in EXPO || active === "wb") && !can(active)}` : "";
    if (shown?.id === want) { shown.api.render(); return; }
    shown?.api.destroy();
    shown = null;
    instHost.textContent = "";
    if (active) shown = { id: want, api: mountInstrument(active) };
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
      b.append(el("span", "qp-param-label", k === "wb" ? "WB" : EXPO[k].label), el("span", "qp-param-value qp-num"), el("span", "qp-param-bar"));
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
      // Label where the value alone is ambiguous ("Single", "Off": informative) or when all labels are asked for
      if ((o.labels || t.informative) && !t.redundant) b.append(el("span", "qp-scp-tile-label", t.short || t.label));
      b.addEventListener("click", () => { if (b.getAttribute("aria-disabled") !== "true") api.open(t.key); });
      grid.appendChild(b);
    }
    over.append(expo, grid);
  }

  let drawn = "";
  function render() {
    const key = JSON.stringify([o.panel, o.labels, slots(), o.tiles.map((t) => [t.key, t.icon, t.label, t.short, !!t.redundant, !!t.informative, !!t.unsupported])]);
    if (key !== drawn) {
      // Redrawing the overview keeps keyboard focus on the same position or tile
      const had = over.contains(document.activeElement) ? document.activeElement.dataset.key : null;
      drawn = key;
      (o.panel === "qcp" ? drawQcp : drawScp)();
      if (had) over.querySelector(`[data-key="${had}"]`)?.focus();
    }
    root.dataset.panel = o.panel;
    syncWrite();
    root.dataset.instrument = active ? "open" : "closed";
    for (const [p, b] of Object.entries(tabBtn)) {
      b.setAttribute("aria-selected", String(p === o.panel));
      b.classList.toggle("selected", p === o.panel);
      b.tabIndex = p === o.panel ? 0 : -1;
    }
    showInstrument();
    // QCP positions
    for (const b of over.querySelectorAll(".qp-param[data-key]")) {
      const k = b.dataset.key;
      const st = o.values[k];
      const v = b.querySelector(".qp-param-value");
      if (k === "wb") {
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
      b.title = role === "settable" ? "" : (k === "mode" ? (o.modeNote || "Set on the camera's mode dial") : ROLE_NOTE[role]);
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
    foot.children[0].textContent = o.footer?.left ?? "";
    foot.children[1].textContent = o.footer?.right ?? "";
    syncDensity();
  }

  // In the QCP one position is always open; it follows the mode (a position that left the QCP falls back).
  function qcpActive() {
    const s = slots().filter(Boolean);
    if (active && s.includes(active)) return active;
    if (lastQcp && s.includes(lastQcp)) return lastQcp;
    return s[0] || null;
  }

  // Wide SCP: overview and instrument side by side (container width, content-based: 4 tile columns + one scale)
  const WIDE = 760;
  // Density follows the panel's own size (width and allocated height), never the open instrument
  function syncDensity() {
    const w = root.clientWidth;
    if (!w) return;
    const constrained = !!root.closest(".qp-side");           // a panel in the app frame has a given height
    const d = densityFor(w, constrained ? root.clientHeight : null, o.panel, root.dataset.density);
    if (root.dataset.density !== d) root.dataset.density = d;
  }
  const ro = typeof ResizeObserver === "function" ? new ResizeObserver(() => { root.dataset.wide = String(root.clientWidth >= WIDE); syncDensity(); }) : null;
  ro?.observe(root);
  const ro2 = typeof ResizeObserver === "function" ? new ResizeObserver(syncDensity) : null;
  ro2?.observe(body);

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
      else if (active === k) { api.close(); return; }
      active = k;
      render();
    },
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
      o.settable = settable;
      if (tiles) o.tiles = tiles;
      if (o.panel === "qcp") active = qcpActive();
      render();
    },
    setConnection(c, extra = {}) {
      o.connection = c;
      Object.assign(o, extra);
      const nb = connectionBadge(c);
      badge.replaceWith(nb);
      badge = nb;
      shown?.api.destroy();
      shown = null;
      render();
    },
    setLabels(on) { o.labels = !!on; render(); },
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
    destroy() { ro?.disconnect(); ro2?.disconnect(); shown?.api.destroy(); root.remove(); },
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
 * onAction("capture" | "voice"); the timer is the drive setting's self-timer member and goes through onTimer(value).
 */
export function mountCaptureRail(host, { timer, voiceLabel = "Voice", feedback, onTimer, onAction } = {}) {
  const bar = el("div", "qp-rail");
  const mk = (cls, ic, text) => {
    const b = el("button", `qp-rail-btn ${cls}`);
    b.type = "button";
    b.append(icon(ic), el("span", "qp-rail-label", text));
    return b;
  };
  const tBtn = mk("qp-rail-timer", "self-timer", "Timer");
  const cap = el("button", "qp-capture");
  cap.type = "button";
  cap.setAttribute("aria-label", "Capture");
  cap.dataset.action = "capture";
  const vBtn = mk("qp-rail-voice", "voice", voiceLabel);
  vBtn.dataset.action = "voice";
  bar.append(tBtn, cap, vBtn);
  host?.appendChild(bar);
  let writable = true;
  tBtn.addEventListener("click", () => { if (writable) sendTimer(timer, feedback, (v, src) => onTimer?.(v, src)); });
  cap.addEventListener("click", () => { if (writable) onAction?.("capture"); });
  vBtn.addEventListener("click", () => onAction?.("voice")); // Photo Coach has its own approval contract; not a camera write
  function render() {
    timer?.note();
    const on = !!timer?.isOn();
    tBtn.classList.toggle("on", on);
    tBtn.setAttribute("aria-pressed", String(on));
    tBtn.setAttribute("aria-label", on ? "Self-timer on" : "Self-timer off");
    tBtn.className = `qp-rail-btn qp-rail-timer${on ? " on" : ""}${timer ? ` ${stateClass(timer.state.phase)}` : ""}`;
    for (const b of [tBtn, cap]) { b.disabled = !writable; if (!writable) b.title = NO_WRITE; else b.removeAttribute("title"); }
    if (timer && !timer.available) { tBtn.disabled = true; tBtn.title = "The camera lists no self-timer"; } // never an invented value
    tBtn.style.visibility = timer?.gated ? "hidden" : ""; // hidden, not removed: the capture button stays centred
  }
  render();
  return {
    el: bar, render,
    /** Without write permission the timer and capture are disabled; Voice stays (it is not a camera write). */
    setWritable(on) { writable = !!on; render(); },
    setVoiceLabel(t) { vBtn.querySelector(".qp-rail-label").textContent = t; },
    destroy() { bar.remove(); },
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

  tBtn.addEventListener("click", () => {
    if (writable && sendTimer(timer, feedback, (v, src) => onRequest?.("drive", v, src))) render();
  });
  cap.addEventListener("click", () => { if (writable) onAction?.("capture"); });
  vBtn.addEventListener("click", () => onAction?.("voice"));
  mBtn.addEventListener("click", () => { if (modeInfo?.state === "settable" && writable) onModePick?.(); });

  function render() {
    timer?.note();
    const on = !!timer?.isOn();
    tBtn.className = `qp-round qp-fullctl-timer ${timer ? stateClass(timer.state.phase) : ""}${on ? " on" : ""}`;
    tBtn.setAttribute("aria-label", on ? "Self-timer on" : "Self-timer off");
    tBtn.setAttribute("aria-pressed", String(on));
    for (const b of [tBtn, cap]) { b.disabled = !writable; if (!writable) b.title = NO_WRITE; else b.removeAttribute("title"); }
    if (!timer?.available) { tBtn.disabled = true; tBtn.title = "The camera lists no self-timer"; }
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
    setWritable(on) { writable = !!on; render(); },
    setConnection(k) { conn = k; render(); },
    setMode(m) { modeInfo = m; render(); },
    destroy() { clearTimeout(chipTimer); ac.abort(); root.remove(); },
  };
}
