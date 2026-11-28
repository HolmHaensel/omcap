// Quiet Precision V4.0 view architecture (Adaptive View Architecture V1.0, Figma 34:967; REQ-D06).
// Pure state model plus a small DOM shell. View, image scaling (Fit/Fill), theme, device, display
// orientation and camera orientation are independent axes. No transition here ever produces a camera
// action: views only change layout. Camera state lives elsewhere and is passed through untouched.

import { icon } from "./precision.js";

export const VIEWS = ["full", "clean", "panel"];
export const SCALING = ["fit", "fill"];
export const THEMES = ["dark", "daylight", "astro"];
export const DEVICES = ["desktop", "mobile", "watch"];
export const DISPLAY = ["landscape", "portrait"];
export const CAMERA_ORIENTATION = [0, 90, 180, 270];

// Split between live view and instruments (desktop, Resizable Panel variant A).
// 65/35 is the approved starting proposal; the limits are a PROPOSAL (Figma: "exact constraints open").
// SPLIT_MIN 0.3 leaves room for the wide SCP (overview and instrument side by side) on a desktop window.
export const SPLIT_DEFAULT = 0.65;
export const SPLIT_MIN = 0.3;
export const SPLIT_MAX = 0.8;
export const PANELS = ["qcp", "scp"];

/**
 * Adaptive Panel Switching (Unified Control Panel V1.1), in panel pixels along the split axis. PROPOSAL values,
 * taken from the content, not from window percentages:
 *   qcp   one Center Lock scale + the four positions in one row + action bar (400 px; below about 380 px the
 *         positions fold to 2 x 2)
 *   scp   five exposure values + four tile columns of >= 88 px without label collisions (540 px)
 *   wide  SCP overview and one open instrument side by side (820 px; the panel itself switches at 760 px)
 *   enter / exit  QCP -> SCP at >= enter, SCP -> QCP below exit: 50 px hysteresis, no flicker at a border
 *   close  dragging the panel below this closes it to Full View (deliberate, released below the line)
 * Vertical (mobile portrait): the panel is pulled up from below; heights instead of widths.
 */
export const PANEL_SIZES = {
  horizontal: { qcp: 400, scp: 540, wide: 820, enter: 480, exit: 440, close: 220 },
  vertical: { qcp: 570, scp: 720, wide: 720, enter: 650, exit: 600, close: 220 },
};

/** Panel level for a panel size, with hysteresis around the switch line. */
export function panelModeFor(px, current, axis = "horizontal") {
  const z = PANEL_SIZES[axis];
  if (current === "scp") return px < z.exit ? "qcp" : "scp";
  return px >= z.enter ? "scp" : "qcp";
}

/** Snap a released panel size to the nearest content size within tol px; otherwise it stays where it was let go. */
export function snapPanel(px, axis = "horizontal", tol = 48) {
  const z = PANEL_SIZES[axis];
  let best = px;
  let d = tol + 1;
  for (const p of [z.qcp, z.scp, z.wide]) {
    const dd = Math.abs(px - p);
    if (dd <= tol && dd < d) { best = p; d = dd; }
  }
  return best;
}

/** Split (live share) that gives the panel `px` in a shell of `size` px, inside the split limits. */
export function splitForPanel(px, size) {
  return clampSplit(size > 0 ? 1 - px / size : SPLIT_DEFAULT);
}

/** Default view per device and display orientation (Figma "Device / default state"). */
export function defaultView(device, display) {
  if (device === "desktop") return "panel";
  if (device === "watch") return "full";
  return display === "portrait" ? "panel" : "full";
}

export function initialState(device = "desktop", display = "landscape") {
  return {
    device, display,
    view: defaultView(device, display),
    returnView: null,          // where Clean View goes back to (explicit return path)
    scaling: "fit",            // Fit is the default
    theme: "dark",             // Dark is primary
    split: SPLIT_DEFAULT,
    panel: "qcp",              // level of detail of the control panel (QCP / SCP); the watch has only reduced instruments
    cameraOrientation: 0,      // from the camera (level/orientation sensor), never from the display
  };
}

const oneOf = (list, v, what) => {
  if (!list.includes(v)) throw new Error(`${what}: ${v} is not one of ${list.join(", ")}`);
  return v;
};

/**
 * reduce(state, action) -> next state. Actions:
 *   {type:"view", view}  {type:"clean"} (toggle, remembers the way back)  {type:"scaling", scaling}
 *   {type:"theme", theme}  {type:"split", split}  {type:"display", display}
 *   {type:"device", device}  {type:"cameraOrientation", deg}  {type:"panel", panel, split?} (QCP/SCP, optional size)
 * The returned object is new; unknown actions throw (no silent no-ops).
 */
export function reduce(s, a) {
  switch (a.type) {
    case "view": {
      const view = oneOf(VIEWS, a.view, "view");
      return { ...s, view, returnView: view === "clean" ? (s.view === "clean" ? s.returnView : s.view) : null };
    }
    case "clean":
      return s.view === "clean"
        ? { ...s, view: s.returnView || "full", returnView: null }
        : { ...s, view: "clean", returnView: s.view };
    case "scaling":
      return { ...s, scaling: oneOf(SCALING, a.scaling, "scaling") };
    case "theme":
      return { ...s, theme: oneOf(THEMES, a.theme, "theme") };
    case "split":
      return { ...s, split: clampSplit(a.split) };
    case "display":
      // Turning the phone changes only the display axis; view, theme and camera orientation stay.
      return { ...s, display: oneOf(DISPLAY, a.display, "display") };
    case "device": {
      const device = oneOf(DEVICES, a.device, "device");
      return { ...s, device, panel: device === "watch" ? "qcp" : s.panel }; // no SCP miniature on the watch
    }
    case "panel": {
      const panel = oneOf(PANELS, a.panel, "panel");
      if (s.device === "watch" && panel === "scp") return s;
      return { ...s, panel, split: a.split === undefined ? s.split : clampSplit(a.split) };
    }
    case "cameraOrientation":
      return { ...s, cameraOrientation: oneOf(CAMERA_ORIENTATION, a.deg, "cameraOrientation") };
    default:
      throw new Error(`unknown view action ${a.type}`);
  }
}

export function clampSplit(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return SPLIT_DEFAULT;
  return Math.min(SPLIT_MAX, Math.max(SPLIT_MIN, n));
}

/** Overlays shown in a view: Full shows essential controls over the image, Clean none, Panel uses the side panel. */
export function overlaysFor(view) {
  return { full: "essential", clean: "none", panel: "none" }[view];
}

/** Watch has no side panel: Panel View there is a separate instrument screen instead of a split. */
export function layoutFor(s) {
  if (s.view !== "panel") return { kind: "viewport" };
  if (s.device === "watch") return { kind: "instrument-screen" };
  if (s.device === "desktop") return { kind: "split-horizontal", live: s.split };
  return s.display === "portrait" ? { kind: "split-vertical" } : { kind: "split-horizontal", live: s.split };
}

/**
 * Preview geometry of the incoming camera frame inside the viewport.
 *   fit:  the whole frame, bars where the aspect ratios differ (default)
 *   fill: covers the viewport; only the preview is cropped (the captured image is unchanged)
 * Camera orientation 90/270 swaps the frame's sides before fitting. Returns pixels and the crop share.
 */
export function previewGeometry(frameW, frameH, vpW, vpH, scaling, cameraOrientation = 0) {
  const turned = cameraOrientation === 90 || cameraOrientation === 270;
  const fw = turned ? frameH : frameW;
  const fh = turned ? frameW : frameH;
  const k = scaling === "fill" ? Math.max(vpW / fw, vpH / fh) : Math.min(vpW / fw, vpH / fh);
  const w = fw * k;
  const h = fh * k;
  const visible = Math.min(1, vpW / w) * Math.min(1, vpH / h);
  return { w, h, x: (vpW - w) / 2, y: (vpH - h) / 2, cropped: +(1 - visible).toFixed(4) };
}

// ---------------------------------------------------------------------------------------------
// Store with per-viewer persistence of view preferences only (never camera state)
// ---------------------------------------------------------------------------------------------

const PERSIST = ["view", "scaling", "theme", "split", "panel"];

export function createViewStore(init, key = "qp.view") {
  let s = init;
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (saved) for (const k of PERSIST) if (k in saved) s = reduce(s, k === "view" ? { type: "view", view: saved.view } : { type: k, [k]: saved[k] });
  } catch { /* storage blocked or bad data: start from defaults */ }
  const subs = new Set();
  return {
    get: () => s,
    dispatch(a) {
      s = reduce(s, a);
      try { localStorage.setItem(key, JSON.stringify(Object.fromEntries(PERSIST.map((k) => [k, s[k]])))); } catch { /* ignore */ }
      subs.forEach((f) => f(s, a));
      return s;
    },
    subscribe(f) { subs.add(f); return () => subs.delete(f); },
  };
}

// ---------------------------------------------------------------------------------------------
// DOM shell: live view area + instrument panel with a draggable divider (desktop variant A).
// ---------------------------------------------------------------------------------------------

/**
 * mountViewShell(host, {store, live, panel, frame:{w,h}})
 *   live:  element that shows the camera frame (img/canvas/video), sized by previewGeometry
 *   panel: element with the control panel (QCP / SCP)
 * The shell writes data attributes and sizes only. It never calls the camera.
 * Resizing the divider switches QCP <-> SCP with hysteresis (panelModeFor), snaps to content sizes on release
 * (snapPanel) and closes the panel to Full View when released below PANEL_SIZES.close. setPanel(p) (the tabs)
 * gives the panel its content size. Desktop and phone landscape split sideways, phone portrait pulls up from below.
 */
export function mountViewShell(host, { store, live, panel, frame, title = "OMCAP", status = null, nav = "bar" }) {
  // App frame: one header over live view and panel (brand left; connection status, a hairline and the Full View
  // toggle right), the shell below. The toggle is the explicit way between Panel View and Full View.
  const app = document.createElement("div");
  app.className = "qp-app";
  const head = document.createElement("header");
  head.className = "qp-apphead";
  const brand = document.createElement("span");
  brand.className = "qp-brand";
  brand.textContent = title;
  const right = document.createElement("div");
  right.className = "qp-apphead-right";
  if (status) right.appendChild(status);
  const rule = document.createElement("span");
  rule.className = "qp-apphead-rule";
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "qp-icon-btn qp-view-toggle";
  toggle.addEventListener("click", () => (store.get().view === "panel" ? enterFull() : leaveFull()));
  right.append(rule, toggle);
  head.append(brand, right);
  // Navigation variant B (Holm's sketch 2026-11-28): one bar under live view and panel, Full | QCP | SCP, the single
  // place for all three states; it stays in Full View as the way back. Variant A: header toggle + panel tabs.
  const navBar = document.createElement("nav");
  navBar.className = "qp-appnav";
  navBar.setAttribute("aria-label", "View");
  const navBtn = {};
  for (const [k, label] of [["full", "Full"], ["qcp", "QCP"], ["scp", "SCP"]]) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "qp-appnav-btn";
    b.textContent = label;
    b.dataset.v = k;
    b.addEventListener("click", () => (k === "full" ? enterFull() : api.setPanel(k)));
    navBar.appendChild(b);
    navBtn[k] = b;
  }
  const root = document.createElement("div");
  root.className = "qp-shell";
  const stage = document.createElement("div");
  stage.className = "qp-stage";
  const divider = document.createElement("div");
  divider.className = "qp-divider";
  divider.tabIndex = 0;
  divider.setAttribute("role", "separator");
  divider.setAttribute("aria-orientation", "vertical"); // updated per layout in apply()
  divider.setAttribute("aria-label", "Resize live view and instruments");
  const side = document.createElement("aside");
  side.className = "qp-side";
  stage.appendChild(live);
  side.appendChild(panel);
  root.append(stage, divider, side);
  app.append(head, root, navBar);
  // Full View is really full: no header, no bar; the app frame asks the browser for full screen (a user gesture,
  // refused silently where not allowed). One quiet glyph at the bottom right (inward corners) goes back to the
  // panel; leaving the browser's full screen (Esc) does the same. Layout only, never a camera action.
  const exit = document.createElement("button");
  exit.type = "button";
  exit.className = "qp-overlay qp-icon-btn qp-full-exit";
  exit.setAttribute("aria-label", "Show control panel");
  exit.title = "Show control panel";
  exit.appendChild(icon("fullscreen-exit"));
  exit.addEventListener("click", () => leaveFull());
  stage.appendChild(exit);
  let ownFullscreen = false;
  function enterFull() {
    store.dispatch({ type: "view", view: "full" });
    if (app.requestFullscreen && !document.fullscreenElement) {
      app.requestFullscreen().then(() => { ownFullscreen = true; }).catch(() => {});
    }
  }
  function leaveFull() {
    if (ownFullscreen && document.fullscreenElement === app) document.exitFullscreen?.().catch(() => {});
    ownFullscreen = false;
    store.dispatch({ type: "view", view: "panel" });
  }
  const onFs = () => {
    if (ownFullscreen && document.fullscreenElement !== app) { ownFullscreen = false; if (store.get().view === "full") store.dispatch({ type: "view", view: "panel" }); }
  };
  document.addEventListener("fullscreenchange", onFs);
  host.appendChild(app);
  let toggleIcon = "";
  let navMode = nav;

  function apply() {
    const s = store.get();
    const lay = layoutFor(s);
    root.dataset.view = s.view;
    app.dataset.view = s.view;
    app.dataset.nav = navMode;
    const on = s.view === "panel" ? s.panel : "full";
    for (const [k, b] of Object.entries(navBtn)) {
      b.setAttribute("aria-pressed", String(k === on));
      b.hidden = k === "scp" && s.device === "watch"; // no SCP miniature on the watch
    }
    const inPanel = s.view === "panel";
    if (toggleIcon !== String(inPanel)) {
      toggleIcon = String(inPanel);
      toggle.replaceChildren(icon(inPanel ? "fullscreen" : "fullscreen-exit"));
      toggle.setAttribute("aria-label", inPanel ? "Full View" : "Show control panel");
      toggle.title = toggle.getAttribute("aria-label");
    }
    root.dataset.layout = lay.kind;
    root.dataset.scaling = s.scaling;
    root.dataset.device = s.device;
    root.dataset.display = s.display;
    root.dataset.qpTheme = s.theme;
    root.dataset.overlays = overlaysFor(s.view);
    root.style.setProperty("--qp-split", `${s.split * 100}%`);
    root.dataset.panel = s.panel;
    divider.setAttribute("aria-orientation", lay.kind === "split-vertical" ? "horizontal" : "vertical");
    divider.setAttribute("aria-valuenow", Math.round(s.split * 100));
    divider.setAttribute("aria-valuemin", Math.round(SPLIT_MIN * 100));
    divider.setAttribute("aria-valuemax", Math.round(SPLIT_MAX * 100));
    const r = stage.getBoundingClientRect();
    if (r.width && frame?.w) {
      const g = previewGeometry(frame.w, frame.h, r.width, r.height, s.scaling, s.cameraOrientation);
      // A turned camera frame keeps its own sides and is rotated around the centre of its box.
      const turned = s.cameraOrientation === 90 || s.cameraOrientation === 270;
      const [ew, eh] = turned ? [g.h, g.w] : [g.w, g.h];
      Object.assign(live.style, { position: "absolute", left: `${g.x + (g.w - ew) / 2}px`, top: `${g.y + (g.h - eh) / 2}px`,
        width: `${ew}px`, height: `${eh}px` });
      live.style.transform = s.cameraOrientation ? `rotate(${s.cameraOrientation}deg)` : "";
      live.dataset.cropped = g.cropped;
    }
  }

  const axis = () => (layoutFor(store.get()).kind === "split-vertical" ? "vertical" : "horizontal");
  const size = () => { const r = root.getBoundingClientRect(); return axis() === "vertical" ? r.height : r.width; };
  const panelPx = () => (1 - store.get().split) * size();
  // One step: new size; the level follows with hysteresis. Layout only, nothing is sent to the camera.
  function resizeTo(px) {
    const s = store.get();
    const panel = s.device === "watch" ? "qcp" : panelModeFor(px, s.panel, axis());
    store.dispatch({ type: "panel", panel, split: splitForPanel(px, size()) });
  }
  let drag = null;
  divider.addEventListener("pointerdown", (e) => {
    drag = { rect: root.getBoundingClientRect() };
    divider.setPointerCapture(e.pointerId);
  });
  divider.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const r = drag.rect;
    const px = axis() === "vertical" ? r.bottom - e.clientY : r.right - e.clientX;
    drag.px = px;
    root.dataset.closing = String(px < PANEL_SIZES[axis()].close); // released here = Full View
    resizeTo(Math.max(px, PANEL_SIZES[axis()].close));
  });
  const release = () => {
    if (!drag) return;
    const px = drag.px ?? panelPx();
    drag = null;
    root.dataset.closing = "false";
    if (px < PANEL_SIZES[axis()].close) { store.dispatch({ type: "view", view: "full" }); return; }
    resizeTo(snapPanel(panelPx(), axis()));
  };
  divider.addEventListener("pointerup", release);
  divider.addEventListener("pointercancel", () => { drag = null; root.dataset.closing = "false"; });
  divider.addEventListener("keydown", (e) => {
    const d = { ArrowLeft: 40, ArrowRight: -40, ArrowUp: 40, ArrowDown: -40 }[e.key];
    if (!d) return;
    e.preventDefault();
    const px = panelPx() + d;
    // Keyboard has the same way out as the pointer: below the close line the panel closes to Full View
    if (px < PANEL_SIZES[axis()].close) store.dispatch({ type: "view", view: "full" }); else resizeTo(px);
  });
  const unsub = store.subscribe(apply);
  const ro = new ResizeObserver(apply);
  ro.observe(stage);
  apply();
  // Content first: on a small window the 65/35 start would squeeze the panel below its level's content size
  {
    const s = store.get();
    const want = PANEL_SIZES[axis()][s.panel];
    if (s.view === "panel" && layoutFor(s).kind.startsWith("split") && size() > 0 && panelPx() < want) {
      store.dispatch({ type: "panel", panel: s.panel, split: splitForPanel(want, size()) });
    }
  }
  const api = {
    el: app, shell: root, apply,
    /** Navigation variant: "bar" (B, Full | QCP | SCP under the views) or "toggle" (A, header toggle + panel tabs). */
    setNav(v) { navMode = v; apply(); },
    /** Tabs: give the panel its content size for the level (QCP compact, SCP larger); keeps Panel View. */
    setPanel(p) {
      if (store.get().view !== "panel") store.dispatch({ type: "view", view: "panel" });
      store.dispatch({ type: "panel", panel: p, split: splitForPanel(PANEL_SIZES[axis()][p], size()) });
    },
    destroy() { unsub(); ro.disconnect(); document.removeEventListener("fullscreenchange", onFs); app.remove(); },
  };
  return api;
}

// ---------------------------------------------------------------------------------------------
// Digital Crown routing (Precision Instrument Library V2.1): the crown changes exactly one parameter,
// chosen by context. Multi-axis instruments use the axis last selected by touch.
// ---------------------------------------------------------------------------------------------

/**
 * crownTarget(viewState, ctx) -> {target, axis?}
 *   ctx.screen: "live" | "instrument" | "timer" | "review"
 *   ctx.instrument: {kind: "scale"|"selector"|"axis"|"profile"|"creator"|"mono", axis?: "angle"|"radial", hasStrength?}
 *   ctx.reviewZoomed: boolean
 * Targets: "zoom" (live view or zoomed review), "value" (active scale/selector/axis), "saturation" (Color Profile:
 * level of the selected colour), "hue" / "saturation" (Color Creator: active axis), "strength" / "filter"
 * (Monochrome: strength where the body has it, else the filter), "timer" (next valid time step), "image" (review).
 */
export function crownTarget(s, ctx = {}) {
  const screen = ctx.screen || (s.view === "panel" ? "instrument" : "live");
  if (screen === "live") return { target: "zoom" };
  if (screen === "timer") return { target: "timer" };
  if (screen === "review") return { target: ctx.reviewZoomed ? "zoom" : "image" };
  const ins = ctx.instrument || { kind: "scale" };
  switch (ins.kind) {
    case "profile": return { target: "saturation", axis: "radial" };
    case "creator": return ins.axis === "radial" ? { target: "saturation", axis: "radial" } : { target: "hue", axis: "angle" };
    case "mono": return ins.hasStrength ? { target: "strength", axis: "radial" } : { target: "filter", axis: "angle" };
    default: return { target: "value" };
  }
}
