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
const PRIMARY = ["aperture", "shutter", "ev"]; // order of the mode-dependent positions 1 and 2

/**
 * Mode-aware QCP positions from the body's capabilities in the current mode (never hard-coded per mode):
 * positions 1 and 2 take the first two settable of aperture, shutter, EV (in that order), position 3 ISO,
 * position 4 White Balance. A position with nothing settable stays free (null), it is never filled with a
 * function the body cannot set. E-M1 Mark I: P -> EV, free, ISO, WB; A -> aperture, EV; S -> shutter, EV;
 * M -> aperture, shutter. A body that also allows EV in M keeps aperture and shutter in front; EV stays in the SCP.
 */
export function qcpSlots(settable) {
  const can = new Set(settable);
  const front = PRIMARY.filter((k) => can.has(k)).slice(0, 2);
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
 *   onRequest(key, value, source), onAction("af"|"capture"|"review"), feedback, detent, footer {left, right}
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

  // Shared action bar, pinned to the panel's bottom edge, centred (Holm 2026-11-28)
  const bar = mountActionBar(null, { onAction: (a) => o.onAction?.(a) }).el;
  // Without write permission AF and Capture are disabled and say why. Review stays over USB (it only reads the card);
  // over Wi-Fi it needs the camera's play mode (a write), so it is off there too (qa-checker, index.html canWrite)
  const NO_WRITE = "Write is off. Start the app with --allow-write to use this.";
  const syncWrite = () => {
    const reviewOff = !o.writable && o.connection?.kind === "wifi";
    for (const b of bar.querySelectorAll("button[data-action]")) {
      const off = b.dataset.action === "review" ? reviewOff : !o.writable;
      b.disabled = off;
      if (off) b.title = NO_WRITE; else b.removeAttribute("title");
    }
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
  const slots = () => qcpSlots(o.settable);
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
    if (k === "mode") {
      const big = el("output", "qp-big qp-num", o.mode || UNKNOWN);
      instHost.append(el("div", "qp-active-label", "MODE"), big,
        el("p", "qp-ucp-note", o.modeNote || "Set on the camera's mode dial."));
      return { render() { big.textContent = o.mode || UNKNOWN; }, crown: () => 0, destroy() {} };
    }
    const t = tile(k);
    const ins = t?.instrument;
    if (ins?.kind === "selector" && t.available) {
      const sel = mountSelector(instHost, { state: ins.state, options: ins.options, label: t.label.toUpperCase(),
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
        v.textContent = wbShort(op, o.values.kelvin);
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
      if (k === "mode") { role = "readonly"; v.textContent = o.mode || UNKNOWN; v.className = "qp-scp-expo-value qp-num"; }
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
  const ro = typeof ResizeObserver === "function" ? new ResizeObserver(() => { root.dataset.wide = String(root.clientWidth >= WIDE); }) : null;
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
    setMode(mode, settable) {
      o.mode = mode;
      o.settable = settable;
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
 * Full View capture controls (Holm 2026-11-28, like the Apple Watch camera remote): self-timer left, capture in the
 * middle, live view zoom right, over the image at the bottom. Same command path as the panel: the timer and the zoom
 * are wishes through onRequest (one detent pulse per step), capture goes to onAction. Shown only in Full View (CSS).
 *   timer: ValueState of the self-timer ("off", "2", "12": E-M1 manual p.57; Custom stays on the body)
 *   zoom:  ValueState of the live view magnification ("1", "3", "5", "7", "10", "14": manual p.56, Zoom frame AF)
 */
export function mountFullControls(host, { timer, zoom, screenZoom, kind = "usb", feedback, onRequest, onAction }) {
  const root = el("div", "qp-overlay qp-fullctl");
  const tBtn = el("button", "qp-fullctl-btn qp-fullctl-timer");
  tBtn.type = "button";
  tBtn.append(icon("self-timer"), el("span", "qp-num"));
  const cap = el("button", "qp-capture");
  cap.type = "button";
  cap.setAttribute("aria-label", "Capture");
  const zBtn = el("button", "qp-fullctl-btn qp-fullctl-zoom qp-num");
  zBtn.type = "button";
  root.append(tBtn, cap, zBtn);
  host.appendChild(root);

  // Zoom (parity table): over USB the camera's Zoom frame AF magnification (x3-x14, a camera write, manual p.56);
  // over Wi-Fi there is no such command, only the app's own screen zoom (1x/2x/4x), a view that needs no write.
  let conn = kind;
  let writable = true;
  const zst = () => (conn === "usb" ? zoom : screenZoom);
  const zKey = () => (conn === "usb" ? "zoom" : "screenzoom");
  const label = { timer: (v) => (v === "off" ? "Off" : `${v} s`), zoom: (v) => `${v}\u00d7` };
  // One step through the list (wraps for the tap; the wheel stops at the ends)
  function step(key, st, dir, wrap, source) {
    if (!writable && key !== "screenzoom") return; // a disabled button still gets wheel events in some browsers
    const n = st.stops.length;
    let i = st.shownIndex + dir;
    if (wrap) i = (i + n) % n; else if (i < 0 || i >= n) return;
    feedback?.pulse(source);
    st.request(st.stops[i].value);
    render();
    onRequest?.(key, st.stops[i].value, source);
  }
  tBtn.addEventListener("click", () => step("timer", timer, 1, true, "tap"));
  zBtn.addEventListener("click", () => step(zKey(), zst(), 1, true, "tap"));
  zBtn.addEventListener("wheel", (e) => { e.preventDefault(); step(zKey(), zst(), e.deltaY < 0 ? 1 : -1, false, "wheel"); }, { passive: false });
  tBtn.addEventListener("keydown", (e) => {
    const d = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1 }[e.key];
    if (d) { e.preventDefault(); step("timer", timer, d, false, "key"); }
  });
  zBtn.addEventListener("keydown", (e) => {
    const d = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1 }[e.key];
    if (d) { e.preventDefault(); step(zKey(), zst(), d, false, "key"); }
  });
  cap.addEventListener("click", () => { if (writable) onAction?.("capture"); });

  function render() {
    const tv = timer.shown;
    tBtn.querySelector("span").textContent = label.timer(tv);
    tBtn.className = `qp-fullctl-btn qp-fullctl-timer ${stateClass(timer.phase)}${tv !== "off" ? " on" : ""}`;
    tBtn.setAttribute("aria-label", `Self-timer: ${label.timer(tv)}`);
    const z = zst();
    zBtn.textContent = label.zoom(z.shown);
    zBtn.className = `qp-fullctl-btn qp-fullctl-zoom qp-num ${stateClass(z.phase)}${z.shown !== "1" ? " on" : ""}`;
    const name = conn === "usb" ? "Zoom frame AF" : "Screen zoom";
    zBtn.setAttribute("aria-label", `${name}: ${label.zoom(z.shown)}`);
    zBtn.title = name;
    // Camera controls need write permission; the screen zoom is a view and stays usable
    const NO_WRITE = "Write is off. Start the app with --allow-write to use this.";
    for (const [b, camera] of [[tBtn, true], [cap, true], [zBtn, conn === "usb"]]) {
      b.disabled = camera && !writable;
      if (b.disabled) b.title = NO_WRITE; else if (b === tBtn || b === cap) b.removeAttribute("title");
    }
  }
  render();
  return {
    el: root, render,
    /** Without write permission timer, capture and the camera zoom are disabled (they would change the camera). */
    setWritable(on) { writable = !!on; render(); },
    /** The connection decides what zoom means (USB: camera magnification, Wi-Fi: screen zoom). */
    setConnection(k) { conn = k; render(); },
    destroy() { root.remove(); },
  };
}

/**
 * AF | Capture | Review, the one action bar (panel and app frame use the same builder). Camera actions only go to
 * onAction; the bar never triggers the camera itself.
 */
export function mountActionBar(host, { onAction } = {}) {
  const bar = el("div", "qp-capture-bar");
  const cap = el("button", "qp-capture");
  cap.type = "button";
  cap.setAttribute("aria-label", "Capture");
  cap.dataset.action = "capture";
  bar.append(actionButton("af", "s-af", "AF"), cap, actionButton("review", "review", "Review"));
  bar.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-action]");
    if (b && !b.disabled) onAction?.(b.dataset.action);
  });
  host?.appendChild(bar);
  return { el: bar, destroy() { bar.remove(); } };
}
