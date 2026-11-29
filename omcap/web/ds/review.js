// Review & Playback V0.3: design baseline (state study), not wired to a camera (REQ-D06).
// Decisions (Codex, approved by Holm 2026-11-29): Review is a global mode; UI terms Delete / Index; rating local only;
// Protect only as read-only status where readback is proven; no Delete over Wi-Fi; histogram labelled "From preview".
// Everything here is a view: grid cycle, INFO, Select and the sample states never send anything.

import { el, icon } from "./precision.js";

/** Grid cycle (Index Zoom & Grid Cycle V1.1): one tap goes to the next level; the icon shows the CURRENT level. */
export const GRID_CYCLE = ["calendar", 25, 9, 4];
export const nextGrid = (g) => GRID_CYCLE[(GRID_CYCLE.indexOf(g) + 1) % GRID_CYCLE.length];
/**
 * Pinch (from the 0.8.1 page, index.html ~2135): the level a finished pinch settles on. `scale` > 1 = spread (bigger images).
 * Calendar: spreading goes to 5×5. Index: the columns the fingers asked for, then the nearest of 5 / 3 / 2; pinching in beyond 5×5
 * opens the Calendar.
 */
export function pinchTarget(grid, scale) {
  if (grid === "calendar") return scale > 1.25 ? 25 : "calendar";
  const cols = Math.sqrt(grid);
  const want = cols / scale;
  if (grid === 25 && want > 6.2) return "calendar";
  return [25, 9, 4].reduce((a, b) => (Math.abs(Math.sqrt(b) - want) < Math.abs(Math.sqrt(a) - want) ? b : a));
}

const GRID_ICON = { calendar: "calendar", 25: "index-5", 9: "index-3", 4: "index-2" };
const GRID_LABEL = { calendar: "Calendar", 25: "Index 5 × 5", 9: "Index 3 × 3", 4: "Index 2 × 2" };

/**
 * Status of one shot as the design shows it. Every flag must come from a confirmed source; a missing source means
 * "not shown", never "off": protect === undefined (no reliable readback) shows nothing, never an unlocked symbol.
 * `protectReadback`: the connection has a proven Protect readback (none yet: USB ObjectInfo unverified, Wi-Fi has no CGI).
 *   {id, name, types: ["ORF","JPG"], rating 0-5 (local), protect: true|false|undefined, shareOrder, downloaded, aspect?, phase?}
 */
export function shotMarks(shot, { selecting = false, selected = false, protectReadback = false } = {}) {
  const marks = [];
  if (protectReadback && shot.protect === true) marks.push({ pos: "tl", icon: "protect", label: "Protected" });
  if (selecting) marks.push({ pos: "tr", icon: selected ? "selection-on" : "selection-off", label: selected ? "Selected" : "Not selected" });
  if (shot.rating > 0) marks.push({ pos: "br", icon: "rating-rated", label: `Rated ${shot.rating}`, text: String(shot.rating) });
  return marks;
}

/** Compact format for the 5×5 Index: R+J, RAW, JPG, MOV. */
export function formatShort(types = []) {
  const f = formatText(types);
  return { "RAW + JPEG": "R+J", JPEG: "JPG", Video: "MOV" }[f] ?? f;
}

/** File format text, one spelling everywhere: "RAW + JPEG", "RAW", "JPEG", "Video". */
export function formatText(types = []) {
  const raw = types.includes("ORF"), jpg = types.includes("JPG");
  if (raw && jpg) return "RAW + JPEG";
  if (raw) return "RAW";
  if (jpg) return "JPEG";
  if (types.some((t) => /MOV|AVI|MP4/.test(t))) return "Video";
  return types.join(" + ");
}

/**
 * Sweep / range selection (P0, Soll-Ist §6): the shots from `from` to `to` in Index order (either direction) all get the same
 * state, `add` = selected. `base` is the selection before the gesture, so sweeping back shrinks the range again. Returns a new Set.
 */
export function sweepRange(ids, base, from, to, add) {
  const out = new Set(base);
  let i = ids.indexOf(from), j = ids.indexOf(to);
  if (i < 0 || j < 0) return out;
  if (i > j) [i, j] = [j, i];
  for (let k = i; k <= j; k++) if (add) out.add(ids[k]); else out.delete(ids[k]);
  return out;
}

/**
 * Single Frame zoom (Close-up playback, E-M1 manual p.32 / p.63: 2× to 14×, the arrow pad scrolls). The app zooms continuously
 * from Fit (1) to 14×. A view {z, x, y}: scale z around the frame centre, then shift by x / y px. The zoomed image always covers
 * the frame (no empty border); at Fit or below there is no shift.
 */
export const ZOOM_MAX = 14;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
export function clampPan(z, x, y, w, h) {
  if (z <= 1) return { z, x: 0, y: 0 };
  const mx = ((z - 1) * w) / 2, my = ((z - 1) * h) / 2;
  return { z, x: clamp(x, -mx, mx), y: clamp(y, -my, my) };
}
/** Zoom view `v` by factor `f` around the point (px, py), relative to the frame centre; that image point stays under it. */
export function zoomAt(v, f, px, py, w, h, { min = 1 } = {}) {
  const z = clamp(v.z * f, min, ZOOM_MAX), k = z / v.z;
  return clampPan(z, px - (px - v.x) * k, py - (py - v.y) * k, w, h);
}

/**
 * Filter (Soll-Ist §6, P1; client side only, nothing is sent): which shots the Index, the Calendar and the Single Frame show.
 * formats: any of "RAW" / "JPEG" / "Video" (a RAW + JPEG shot matches both); rated: local rating above 0; notDownloaded: no
 * confirmed local copy; protectedOnly and shareOrder only where the connection can read them back (`caps`), otherwise they are
 * ignored (a shot is never filtered by a flag nobody can confirm).
 */
export const EMPTY_FILTER = Object.freeze({ formats: [], rated: false, notDownloaded: false, protectedOnly: false, shareOrder: false });
const FORMAT_OF = { RAW: (t) => t.includes("ORF"), JPEG: (t) => t.includes("JPG"), Video: (t) => formatText(t) === "Video" };
export function filterShots(list, f, { protectReadback = false, shareOrder = false } = {}) {
  return list.filter((s) => {
    const t = s.types ?? [];
    if (f.formats.length && !f.formats.some((k) => FORMAT_OF[k]?.(t))) return false;
    if (f.rated && !(s.rating > 0)) return false;
    if (f.notDownloaded && s.downloaded === true) return false;
    if (f.protectedOnly && protectReadback && s.protect !== true) return false;
    if (f.shareOrder && shareOrder && s.shareOrder !== true) return false;
    return true;
  });
}
/** How many criteria are active (what the Filter button shows); criteria the connection cannot use do not count. */
export function filterCount(f, { protectReadback = false, shareOrder = false } = {}) {
  return f.formats.length + (f.rated ? 1 : 0) + (f.notDownloaded ? 1 : 0) + (f.protectedOnly && protectReadback ? 1 : 0) + (f.shareOrder && shareOrder ? 1 : 0);
}

/** Keep selection, range anchor and the open Single Frame to the shots the filter shows (pure). */
export function pruneToVisible({ selected, lastSel, single }, ids) {
  const vis = new Set(ids);
  return { selected: new Set([...selected].filter((id) => vis.has(id))), lastSel: vis.has(lastSel) ? lastSel : null, single: vis.has(single) ? single : null };
}

const STATES = [
  ["status-pending", "Pending", "sent, waiting for the readback (never shown as confirmed)"],
  ["status-failed", "Failed", "not taken; the last confirmed value stays"],
  ["status-readonly", "Read-only", "reported, not changeable here"],
  ["status-unknown", "Unknown", "no value yet"],
  ["status-disabled", "Disabled", "not available on this connection or without write permission"],
  ["downloaded", "Downloaded", "a complete local copy is confirmed (not a Lightroom import)"],
];

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
export const monthLabel = (ym) => { const [y, m] = String(ym).split("-").map(Number); return MONTHS[m - 1] && y ? `${MONTHS[m - 1]} ${y}` : ""; };

/**
 * mountReviewStudy(host, {shots, connection, protectReadback}) -> {render, destroy}. A study of the Review surface and its states.
 * protectReadback: {usb, wifi} booleans, false by default (no proven readback on either connection).
 * shareOrder: {usb, wifi} booleans, false by default: whether the connection reports the Share Order flag per shot (filter only).
 */
export function mountReviewStudy(host, { shots: input = [], connection = "usb", protectReadback = {}, shareOrder = {} } = {}) {
  // Oldest first, so month headings and neighbours follow the date whatever order the source delivers
  const all = [...input].sort((a, b) => (a.date || "").localeCompare(b.date || ""));
  let shots = all;                       // what the filter lets through; everything below works on this list
  let ids = shots.map((s) => s.id);
  // Spoken marks follow the visible ones (Protect only with a proven readback on this connection)
  const marksLabel = (shot) => shotMarks(shot, { protectReadback: !!protectReadback[st.connection] }).map((m) => m.label.toLowerCase());
  const months = () => [...new Set(shots.map((s) => (s.date || "").slice(0, 7)).filter(Boolean))];
  const st = { grid: 9, details: false, selecting: false, selected: new Set(), connection, single: null, compact: false, lastSel: null, zoom: { z: 1, x: 0, y: 0 }, filter: EMPTY_FILTER, filterOpen: false };
  const root = el("div", "qp-rv");
  const bar = el("div", "qp-rv-bar");
  const gridBtn = el("button", "qp-icon-btn qp-rv-grid");
  gridBtn.type = "button";
  const info = el("button", "qp-rv-text", "INFO");
  info.type = "button";
  const select = el("button", "qp-rv-text", "Select");
  select.type = "button";
  const filter = el("button", "qp-icon-btn qp-rv-filter");
  filter.type = "button";
  filter.appendChild(icon("filter"));
  const filterN = el("span", "qp-rv-filter-n qp-num");
  filter.appendChild(filterN);
  const fpanel = el("div", "qp-rv-filters");
  fpanel.setAttribute("role", "group");
  fpanel.setAttribute("aria-label", "Filter");
  const level = el("span", "qp-rv-level");
  // Single Frame has no Index symbol: a typographic "Index" (and Esc, and pinching in) goes back
  const backBtn = el("button", "qp-rv-text", "Index");
  backBtn.type = "button";
  backBtn.addEventListener("click", () => closeSingle());
  bar.append(gridBtn, backBtn, level, el("span", "qp-rv-spacer"), info, select, filter);
  const body = el("div", "qp-rv-body");
  const actions = el("div", "qp-rv-actions");
  const legend = el("div", "qp-rv-legend");
  root.append(bar, fpanel, body, legend, actions);   // bar sticks to the top, the action bar to the bottom
  host.appendChild(root);
  // State legend: static, built once
  for (const [ic, lab, note] of STATES) {
    const row = el("div", "qp-rv-state");
    row.append(icon(ic), el("span", "qp-rv-state-l", lab), el("span", "qp-rv-state-n", note));
    legend.appendChild(row);
  }
  const hist = el("div", "qp-rv-state");
  hist.append(icon("histogram"), el("span", "qp-rv-state-l", "From preview"), el("span", "qp-rv-state-n", "histogram label: computed from the preview, not the RAW"));
  legend.appendChild(hist);

  // The grid icon cycles the level (hidden in Single Frame, where "Index" goes back)
  gridBtn.addEventListener("click", () => setGrid(nextGrid(st.grid)));
  // Keys in Single Frame: Esc leaves the zoom first, then the Single Frame; + / - zoom, 0 back to Fit; arrows scroll the zoomed
  // image (as the camera's arrow pad in close-up playback), at Fit left / right go to the neighbour
  const PAN = { ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] };
  root.addEventListener("keydown", (e) => {
    if (!st.single) return;
    const zoomed = st.zoom.z > 1, f = frameBox();
    if (e.key === "Escape") { e.preventDefault(); if (zoomed) setZoom(FIT); else closeSingle(); }
    else if (zooming() && f && (e.key === "+" || e.key === "=" || e.key === "-")) { e.preventDefault(); setZoom(zoomAt(st.zoom, e.key === "-" ? 1 / 1.5 : 1.5, 0, 0, f.width, f.height)); }
    else if (e.key === "0" && zoomed) { e.preventDefault(); setZoom(FIT); }
    else if (zoomed && PAN[e.key] && f) { e.preventDefault(); const [dx, dy] = PAN[e.key]; setZoom(clampPan(st.zoom.z, st.zoom.x + dx * f.width * 0.1, st.zoom.y + dy * f.height * 0.1, f.width, f.height)); }
    else if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); step(e.key === "ArrowRight" ? 1 : -1); }
  });
  const FIT = { z: 1, x: 0, y: 0 };
  const frameBox = () => root.querySelector(".qp-rv-single-frame")?.getBoundingClientRect() ?? null;
  /** Apply a zoom view to the current Single Frame without rebuilding it (gestures run at frame rate). */
  function setZoom(v) {
    st.zoom = v;
    const frame = root.querySelector(".qp-rv-single-frame");
    const img = frame?.querySelector(".qp-rv-single-img");
    if (img) img.style.transform = v.z === 1 ? "" : `translate(${v.x}px, ${v.y}px) scale(${v.z})`;
    frame?.toggleAttribute("data-zoomed", v.z > 1);
    level.textContent = levelText();
  }
  const levelText = () => {
    const pos = `${shots.findIndex((s) => s.id === st.single) + 1} / ${shots.length}`;
    return st.zoom.z > 1.01 ? `${pos} \u00b7 ${st.zoom.z.toFixed(1)}\u00d7` : pos;
  };
  function openSingle(id) { st.single = id; st.zoom = FIT; render(); root.querySelector(".qp-rv-single")?.focus(); }
  // The watch has no Index (Single Frame only): Esc, "Index" and pinching in keep the place there
  function closeSingle() { if (st.compact) return; const id = st.single; st.single = null; st.zoom = FIT; setGrid(st.grid, id); }
  /** Go to the neighbour; from a chevron the focus stays on that chevron (while it can still be used), else on the Single Frame. */
  function step(d, fromNav = false) {
    const i = shots.findIndex((s) => s.id === st.single);
    const n = shots[i + d];
    if (!n) return;
    st.single = n.id; st.zoom = FIT; render();
    const nav = fromNav && root.querySelector(`.qp-rv-nav-${d < 0 ? "prev" : "next"}`);
    (nav && !nav.disabled ? nav : root.querySelector(".qp-rv-single"))?.focus();
  }

  // Pinch on the grid, synchronous with the grid cycle: the content scales with the fingers (or the trackpad pinch) around
  // the point between them, settles on the nearest level on release and keeps the image under that point in view.
  // Touch events, not pointer events (iOS turns two-finger moves in a scroller into scrolling); one finger keeps scrolling.
  const calm = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
  let g = null;
  const setT = (sc) => { body.style.transform = sc === 1 ? "" : `scale(${sc})`; };
  // Single Frame (not the watch): the pinch zooms the image around the point between the fingers and pans with them;
  // pinching in at Fit (below 0.8) goes back to the Index, anything else below Fit springs back to Fit.
  // Close-up playback is for still images (E-M1 manual p.32 / p.63): a video shot has no zoom; the watch has none either
  const isStill = () => { const sh = shots.find((x) => x.id === st.single); return !!sh && formatText(sh.types) !== "Video"; };
  const zooming = () => !!st.single && !st.compact && isStill();
  function rel(x, y) { const f = frameBox(); return f ? { px: x - (f.left + f.width / 2), py: y - (f.top + f.height / 2), w: f.width, h: f.height } : null; }
  function begin(x, y) {
    if (zooming()) { const p = rel(x, y); g = { sc: 1, single: true, z0: { ...st.zoom }, m0: p }; return; }
    const r = body.getBoundingClientRect();
    body.style.transformOrigin = `${x - r.left}px ${y - r.top + body.scrollTop}px`;
    const hit = document.elementFromPoint?.(x, y)?.closest?.(".qp-rv-tile");
    g = { sc: 1, anchor: hit?.dataset.id ?? null };
  }
  function finish() {
    if (!g) return;
    const { sc, anchor } = g;
    g = null;
    if (zooming()) {   // (sc is the grid scale; the zoom view lives in st.zoom)
      if (st.zoom.z < 0.8) closeSingle();
      else if (st.zoom.z < 1) setZoom(FIT);
      return;
    }
    setT(1);
    if (st.single) { if (sc < 0.8) closeSingle(); return; }   // Single Frame: pinching in goes back to the Index (not on the watch)
    const target = pinchTarget(st.grid, sc);
    if (target !== st.grid) setGrid(target, anchor);
  }
  const dist = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
  body.addEventListener("touchstart", (e) => {
    if (e.touches.length !== 2) return;
    const t = e.touches;
    begin((t[0].clientX + t[1].clientX) / 2, (t[0].clientY + t[1].clientY) / 2);
    g.d0 = dist(t);
  }, { passive: true });
  function pinchSingle(f, m) {            // m: the pinch point relative to the frame centre, with the frame size
    if (!g.m0 || !m) return;
    const v = zoomAt(g.z0, f, g.m0.px, g.m0.py, m.w, m.h, { min: g.z0.z === 1 ? 0.6 : 1 });
    setZoom(clampPan(v.z, v.x + (m.px - g.m0.px), v.y + (m.py - g.m0.py), m.w, m.h));
  }
  body.addEventListener("touchmove", (e) => {
    if (!g || e.touches.length !== 2) return;
    e.preventDefault();
    if (g.single) { const t = e.touches; pinchSingle(dist(t) / g.d0, rel((t[0].clientX + t[1].clientX) / 2, (t[0].clientY + t[1].clientY) / 2)); return; }
    g.sc = Math.max(0.35, Math.min(2.8, dist(e.touches) / g.d0));
    if (!calm.matches) setT(g.sc);
  }, { passive: false });
  const touchEnd = (e) => { if (g && !(e.touches && e.touches.length >= 2)) finish(); };
  body.addEventListener("touchend", touchEnd);
  body.addEventListener("touchcancel", touchEnd);
  // Trackpad pinch arrives as wheel events with ctrlKey; the gesture ends after a short pause
  let wheelEnd = null;
  body.addEventListener("wheel", (e) => {
    if (!e.ctrlKey) {                                 // a plain wheel scrolls; on a zoomed Single Frame it pans the image
      const f = zooming() && st.zoom.z > 1 && frameBox();
      if (f) { e.preventDefault(); setZoom(clampPan(st.zoom.z, st.zoom.x - e.deltaX, st.zoom.y - e.deltaY, f.width, f.height)); }
      return;
    }
    e.preventDefault();
    if (st.compact) return;                           // the watch has no zoom and no grid
    if (!g) begin(e.clientX, e.clientY);
    if (g.single) {
      g.f = (g.f ?? 1) * Math.exp(-e.deltaY * 0.01);
      const fb = frameBox();                       // the wheel pinch has no pan: the point stays where it started
      if (fb && g.m0) pinchSingle(g.f, { px: g.m0.px, py: g.m0.py, w: fb.width, h: fb.height });
      clearTimeout(wheelEnd);
      wheelEnd = setTimeout(finish, 180);
      return;
    }
    g.sc = Math.max(0.35, Math.min(2.8, g.sc * Math.exp(-e.deltaY * 0.01)));
    if (!calm.matches) setT(g.sc);
    clearTimeout(wheelEnd);
    wheelEnd = setTimeout(finish, 180);
  }, { passive: false });

  /** Change the level, keeping the anchor image (or the first selected) in view; the selection stays. */
  function setGrid(next, anchor = null) {
    st.grid = next;
    render();
    const id = anchor ?? [...st.selected][0];
    const el2 = id && body.querySelector(`.qp-rv-tile[data-id="${CSS.escape(id)}"]`);
    el2?.scrollIntoView?.({ block: "center", behavior: calm.matches ? "auto" : "smooth" });
    if (!calm.matches && body.animate) body.animate([{ opacity: 0.4 }, { opacity: 1 }], { duration: 160, easing: "ease-out" });
  }
  info.addEventListener("click", () => { st.details = !st.details; render(); });
  select.addEventListener("click", () => { st.selecting = !st.selecting; if (!st.selecting) { st.selected.clear(); st.lastSel = null; } render(); });

  // Sweep selection (Select mode only, starting on a tile): drag across tiles selects the range from the first tile to the one under
  // the pointer, with the opposite of the first tile's state. Mouse / pen: starts after 6 px. Touch: only when the first move is
  // sideways (a vertical move scrolls; the body is `pan-y` while selecting). Near the top / bottom edge the surface scrolls along.
  // Pointer capture sits on the root, which survives the re-render of the tiles; hit-testing goes by data-id.
  let sweep = null, suppressClick = false, lastTap = null;
  const tileAt = (x, y) => document.elementFromPoint?.(x, y)?.closest?.(".qp-rv-tile")?.dataset.id ?? null;
  const scrollerOf = (n) => { for (; n && n !== document.body; n = n.parentElement) if (n.scrollHeight > n.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(n).overflowY)) return n; return null; };
  body.addEventListener("pointerdown", (e) => {
    if (!st.selecting || st.single || g || !e.isPrimary || e.button > 0) return;
    const id = e.target.closest?.(".qp-rv-tile")?.dataset.id;
    if (id) sweep = { id: e.pointerId, x: e.clientX, y: e.clientY, from: id, base: new Set(st.selected), add: !st.selected.has(id), on: false, touch: e.pointerType === "touch" };
  });
  root.addEventListener("pointermove", (e) => {
    if (!sweep || e.pointerId !== sweep.id) return;
    if (g) { endSweep(); return; }                                  // a second finger: the pinch wins
    const dx = e.clientX - sweep.x, dy = e.clientY - sweep.y;
    if (!sweep.on) {
      if (Math.hypot(dx, dy) < (sweep.touch ? 8 : 6)) return;
      if (sweep.touch && Math.abs(dy) > Math.abs(dx)) { sweep = null; return; }   // vertical: the finger scrolls
      sweep.on = true;
      sweep.scroller = scrollerOf(body);
      try { root.setPointerCapture(e.pointerId); } catch { /* pointer already gone */ }
    }
    e.preventDefault();
    sweep.px = e.clientX; sweep.py = e.clientY;
    apply();
    if (!sweep.raf) sweep.raf = requestAnimationFrame(edgeScroll);
  });
  function apply() {
    const to = tileAt(sweep.px, sweep.py);
    if (!to || to === sweep.to) return;
    sweep.to = to;
    st.selected = sweepRange(ids, sweep.base, sweep.from, to, sweep.add);
    st.lastSel = to;
    render();
  }
  function edgeScroll() {
    if (!sweep?.on) return;
    sweep.raf = 0;
    const sc = sweep.scroller;
    if (sc) {
      const r = sc.getBoundingClientRect(), edge = 48;
      const v = sweep.py < r.top + edge ? -(r.top + edge - sweep.py) : sweep.py > r.bottom - edge ? sweep.py - (r.bottom - edge) : 0;
      if (v) { sc.scrollTop += Math.max(-24, Math.min(24, v / 2)); apply(); sweep.raf = requestAnimationFrame(edgeScroll); }
    }
  }
  function endSweep() {
    if (!sweep) return;
    if (sweep.raf) cancelAnimationFrame(sweep.raf);
    if (sweep.on) { suppressClick = true; setTimeout(() => { suppressClick = false; }, 0); }   // the tile's click must not toggle again
    sweep = null;
  }
  root.addEventListener("pointerup", endSweep);
  root.addEventListener("pointercancel", endSweep);

  function tile(shot) {
    const t = el("button", "qp-rv-tile");
    t.type = "button";
    t.dataset.id = shot.id;
    const img = el("div", "qp-rv-img");
    img.style.setProperty("--qp-rv-tone", shot.tone ?? 40);
    t.appendChild(img);
    const sel = st.selected.has(shot.id);
    for (const m of shotMarks(shot, { selecting: st.selecting, selected: sel, protectReadback: !!protectReadback[st.connection] })) {
      const mk = el("span", `qp-rv-mark qp-rv-${m.pos}`);
      mk.appendChild(icon(m.icon));
      if (m.text) mk.appendChild(el("span", "qp-rv-mark-n qp-num", m.text));
      mk.setAttribute("aria-hidden", "true");
      t.appendChild(mk);
    }
    if (st.details && st.grid === 25) {
      // Index S / 5×5 Details (Adaptive Information Density V1.0): compact status only, shown where the cell is wide enough
      const cap = el("div", "qp-rv-cap qp-rv-cap-s");
      cap.append(el("span", "qp-rv-fmt", formatShort(shot.types)));
      t.appendChild(cap);
    } else if (st.details) {
      const cap = el("div", "qp-rv-cap");
      cap.append(el("span", "qp-rv-name", shot.name), el("span", "qp-rv-fmt", formatText(shot.types)));
      if (st.grid === 4 && shot.aspect && shot.aspect !== "4:3") cap.appendChild(el("span", "qp-rv-fmt", shot.aspect));
      t.appendChild(cap);
    }
    const parts = [shot.name, formatText(shot.types), ...marksLabel(shot), st.selecting ? (sel ? "selected" : "not selected") : ""].filter(Boolean);
    t.setAttribute("aria-label", parts.join(", "));
    if (st.selecting) t.setAttribute("aria-pressed", String(sel));
    // Not selecting: a tap opens the Single Frame; selecting: a tap toggles the selection
    // Desktop modifiers: Shift selects the range from the last touched tile, Cmd / Ctrl toggles one; either starts Select mode
    t.addEventListener("click", (e) => {
      if (suppressClick) return;
      const range = e.shiftKey, toggle = e.metaKey || e.ctrlKey;
      if (!st.selecting && !range && !toggle) { openSingle(shot.id); return; }
      st.selecting = true;
      if (range && st.lastSel) st.selected = sweepRange(ids, st.selected, st.lastSel, shot.id, true);
      else if (st.selected.has(shot.id)) st.selected.delete(shot.id);
      else st.selected.add(shot.id);
      st.lastSel = shot.id;
      render();
      body.querySelector(`.qp-rv-tile[data-id="${CSS.escape(shot.id)}"]`)?.focus({ preventScroll: true });
    });
    return t;
  }

  /** Single Frame: maximum image area, aspect kept, swipe / arrows to the neighbour; INFO adds shooting data and the histogram. */
  function single() {
    const i = shots.findIndex((s) => s.id === st.single);
    const shot = shots[i];
    const box = el("div", "qp-rv-single");
    box.tabIndex = 0;
    box.setAttribute("aria-label", [shot.name, formatText(shot.types), `${i + 1} of ${shots.length}`, ...marksLabel(shot)].join(", "));
    const img = el("div", "qp-rv-img qp-rv-single-img");
    img.style.setProperty("--qp-rv-tone", shot.tone ?? 40);
    if (shot.aspect && shot.aspect !== "4:3") img.style.aspectRatio = shot.aspect.replace(":", " / ");
    const frame = el("div", "qp-rv-single-frame");
    frame.appendChild(img);
    for (const m of shotMarks(shot, { protectReadback: !!protectReadback[st.connection] })) {
      const mk = el("span", `qp-rv-mark qp-rv-${m.pos}`);
      mk.appendChild(icon(m.icon));
      if (m.text) mk.appendChild(el("span", "qp-rv-mark-n qp-num", m.text));
      mk.setAttribute("aria-hidden", "true");
      frame.appendChild(mk);
    }
    // Chevrons at the sides go to the previous / next shot (the same as a swipe or the arrow keys); not on the watch (swipe only),
    // hidden while zoomed (one finger pans then), disabled at the first / last shot
    const stage = el("div", "qp-rv-single-stage");
    stage.appendChild(frame);
    if (!st.compact) {
      for (const [d, ic, lab] of [[-1, "chevron-left", "Previous shot"], [1, "chevron-right", "Next shot"]]) {
        const nb = el("button", `qp-icon-btn qp-rv-nav qp-rv-nav-${d < 0 ? "prev" : "next"}`);
        nb.type = "button";
        nb.setAttribute("aria-label", lab);
        nb.title = lab;
        nb.disabled = !shots[i + d];
        nb.appendChild(icon(ic));
        nb.addEventListener("click", () => step(d, true));
        stage.appendChild(nb);
      }
    }
    box.appendChild(stage);
    // One finger / mouse: at Fit a sideways swipe goes to the neighbour, zoomed it pans the image; a double tap toggles Fit <-> 2×
    // at that point (the camera's first close-up step). The primary pointer only, never during a pinch.
    // the frame size can change (INFO, resize): keep the zoomed image covering it
    if (st.zoom.z > 1) requestAnimationFrame(() => { const fb = frameBox(); if (fb && st.zoom.z > 1) setZoom(clampPan(st.zoom.z, st.zoom.x, st.zoom.y, fb.width, fb.height)); });
    if (st.zoom.z > 1) { img.style.transform = `translate(${st.zoom.x}px, ${st.zoom.y}px) scale(${st.zoom.z})`; frame.setAttribute("data-zoomed", ""); }
    let sw = null;
    frame.addEventListener("pointerdown", (e) => {
      sw = e.isPrimary && !g && e.button <= 0 ? { x: e.clientX, y: e.clientY, id: e.pointerId, pan: st.zoom.z > 1, v: { ...st.zoom } } : null;
      if (sw?.pan) try { frame.setPointerCapture(e.pointerId); } catch { /* pointer already gone */ }
    });
    frame.addEventListener("pointermove", (e) => {
      if (g) { sw = null; return; }                // a pinch took over: forget the swipe / pan
      if (!sw?.pan || e.pointerId !== sw.id) return;
      const f = frame.getBoundingClientRect();
      setZoom(clampPan(sw.v.z, sw.v.x + e.clientX - sw.x, sw.v.y + e.clientY - sw.y, f.width, f.height));
    });
    frame.addEventListener("pointerup", (e) => {
      if (!sw || e.pointerId !== sw.id || g) { sw = null; return; }   // (also after a pinch)
      const dx = e.clientX - sw.x, moved = Math.hypot(dx, e.clientY - sw.y);
      const pan = sw.pan;
      sw = null;
      if (!pan && Math.abs(dx) > 40) { step(dx < 0 ? 1 : -1); return; }
      if (moved < 10 && zooming()) {
        const now = e.timeStamp, last = lastTap;
        lastTap = { t: now, x: e.clientX, y: e.clientY };
        if (last && now - last.t < 320 && Math.hypot(e.clientX - last.x, e.clientY - last.y) < 24) {
          lastTap = null;
          const p = rel(e.clientX, e.clientY);
          if (p) setZoom(st.zoom.z > 1 ? FIT : zoomAt(FIT, 2, p.px, p.py, p.w, p.h));
        }
      }
    });
    frame.addEventListener("pointercancel", () => { sw = null; });
    if (st.compact) {
      // minimal details: position, format and the local rating; no INFO, no action bar on the watch
      const line = el("div", "qp-rv-min qp-num", `${i + 1} / ${shots.length} \u00b7 ${formatShort(shot.types)}`);
      box.appendChild(line);
    } else if (st.details) {
      const det = el("div", "qp-rv-details");
      // Only values the source reports; a missing value is left out, never filled in
      const rows = [["File", shot.name], ["Format", formatText(shot.types)], ["Mode", shot.mode], ["Shutter", shot.shutter],
        ["Aperture", shot.aperture], ["ISO", shot.iso], ["Aspect", shot.aspect]].filter(([, v]) => v != null && v !== "");
      const dl = el("dl", "qp-rv-exif");
      for (const [k, v] of rows) dl.append(el("dt", "", k), el("dd", "qp-num", v));
      const hist = el("div", "qp-rv-hist");
      for (let k = 0; k < 32; k++) { const b = el("i"); b.style.height = `${10 + Math.round(40 * Math.abs(Math.sin((k + (shot.tone ?? 0)) / 5)))}%`; hist.appendChild(b); }
      det.append(dl, el("div", "qp-rv-hist-wrap"));
      det.lastChild.append(hist, el("span", "qp-rv-hist-l", "Histogram \u00b7 From preview"));
      box.appendChild(det);
    }
    return box;
  }

  const caps = () => ({ protectReadback: !!protectReadback[st.connection], shareOrder: !!shareOrder[st.connection] });
  /** Recompute the visible shots; selection and neighbours only ever cover shots the filter shows. */
  function applyFilter() {
    shots = filterShots(all, st.filter, caps());
    ids = shots.map((s) => s.id);
    const keep = pruneToVisible(st, ids);
    if (st.single && !keep.single) st.zoom = FIT;
    Object.assign(st, keep);
  }
  function setFilter(patch) { st.filter = { ...st.filter, ...patch }; applyFilter(); render(); }
  filter.addEventListener("click", () => { st.filterOpen = !st.filterOpen; render(); });
  function chip(label, on, onClick, note) {
    const b = el("button", "qp-rv-chip", label);
    b.type = "button";
    b.setAttribute("aria-pressed", String(on));
    if (note) b.title = note;
    b.dataset.key = label;
    b.addEventListener("click", () => { onClick(); fpanel.querySelector(`[data-key="${CSS.escape(label)}"]`)?.focus(); });   // the panel is rebuilt: keep the focus
    return b;
  }
  function renderFilters() {
    const c = caps(), f = st.filter, n = filterCount(f, c);
    filterN.textContent = n ? String(n) : "";
    filter.classList.toggle("on", n > 0 || st.filterOpen);
    filter.setAttribute("aria-expanded", String(st.filterOpen));
    filter.setAttribute("aria-label", n ? `Filter, ${n} active` : "Filter");
    fpanel.hidden = !st.filterOpen || !!st.single;
    fpanel.textContent = "";
    if (fpanel.hidden) return;
    const row = (title, chips) => { const r = el("div", "qp-rv-frow"); r.append(el("span", "qp-rv-flabel", title), ...chips); fpanel.appendChild(r); };
    row("Format", ["RAW", "JPEG", "Video"].map((k) => chip(k, f.formats.includes(k), () => setFilter({ formats: f.formats.includes(k) ? f.formats.filter((x) => x !== k) : [...f.formats, k] }))));
    const status = [
      chip("Rated (local)", f.rated, () => setFilter({ rated: !f.rated }), "Rating is local to the app, not a camera setting"),
      chip("Not downloaded", f.notDownloaded, () => setFilter({ notDownloaded: !f.notDownloaded }), "No confirmed local copy (not a Lightroom import)"),
    ];
    if (c.protectReadback) status.push(chip("Protected", f.protectedOnly, () => setFilter({ protectedOnly: !f.protectedOnly })));
    if (c.shareOrder) status.push(chip("Share Order", f.shareOrder, () => setFilter({ shareOrder: !f.shareOrder })));
    row("Status", status);
    const foot = el("div", "qp-rv-frow");
    const clear = el("button", "qp-rv-text", "Clear");
    clear.type = "button";
    clear.disabled = n === 0;
    clear.addEventListener("click", () => setFilter(EMPTY_FILTER));
    foot.append(el("span", "qp-rv-flabel qp-num", `${shots.length} of ${all.length} shots`), clear);
    fpanel.appendChild(foot);
  }

  function render() {
    // Watch (Holm 2026-11-29): Review is the Single Frame only, starting at the newest shot, with minimal details
    if (st.compact && !st.single && shots.length) st.single = shots[shots.length - 1].id;
    root.classList.toggle("compact", st.compact);
    const back = !!st.single;
    gridBtn.hidden = back;
    backBtn.hidden = !back;
    gridBtn.replaceChildren(icon(GRID_ICON[st.grid]));
    gridBtn.setAttribute("aria-label", `${GRID_LABEL[st.grid]}: next level`);
    level.textContent = back ? levelText() : st.selecting ? `${st.selected.size} selected` : GRID_LABEL[st.grid];
    root.toggleAttribute("data-selecting", st.selecting);
    select.hidden = back;
    filter.hidden = back;
    renderFilters();
    info.setAttribute("aria-pressed", String(st.details));
    info.hidden = !back && st.grid === "calendar";     // Calendar is the same in Full and Details: no INFO there
    info.classList.toggle("on", st.details);
    select.textContent = st.selecting ? "Done" : "Select";
    root.dataset.grid = st.grid;
    body.textContent = "";
    if (!shots.length) body.appendChild(el("p", "qp-rv-empty", all.length ? "No shots match the filter." : "No shots."));
    else if (back) body.appendChild(single());
    else if (st.grid === "calendar") {
      // All months with shots, one below the other: scroll through the months (Monday first). A tap on the date opens that
      // day in the Index, a tap on its picture opens the Single Frame.
      for (const ym of months()) {
        body.appendChild(el("h3", "qp-rv-month", monthLabel(ym)));
        const cal = el("div", "qp-rv-cal");
        const [y, m] = ym.split("-").map(Number);
        const first = (new Date(y, m - 1, 1).getDay() + 6) % 7;
        for (let k = 0; k < first; k++) cal.appendChild(el("div", "qp-rv-day qp-rv-day-pad"));
        const days = new Date(y, m, 0).getDate();
        for (let d = 1; d <= days; d++) {
          const date = `${ym}-${String(d).padStart(2, "0")}`;
          const dayShots = shots.filter((s) => s.date === date);
          const c = el("div", `qp-rv-day${dayShots.length ? " has" : ""}`);
          const db = el("button", "qp-rv-date qp-num", String(d));
          db.type = "button";
          if (dayShots.length) {
            db.setAttribute("aria-label", `${d} ${monthLabel(ym)}, ${dayShots.length} shots: open the day`);
            db.addEventListener("click", () => setGrid(25, dayShots[0].id));
            const p = el("button", "qp-rv-img qp-rv-day-img");
            p.type = "button";
            p.style.setProperty("--qp-rv-tone", dayShots[0].tone ?? 40);
            p.setAttribute("aria-label", `Open ${dayShots[0].name}`);
            p.addEventListener("click", () => openSingle(dayShots[0].id));
            c.append(db, p, el("span", "qp-rv-count qp-num", String(dayShots.length)));
          } else { db.disabled = true; c.append(db); }
          cal.appendChild(c);
        }
        body.appendChild(cal);
      }
    } else {
      // Index grouped under month headings (shots sorted by date); scrolling runs through all months
      let lastMonth = null;
      let grid = null;
      for (const s of shots) {
        const ym = (s.date || "").slice(0, 7);
        if (ym !== lastMonth) {
          lastMonth = ym;
          if (monthLabel(ym)) body.appendChild(el("h3", "qp-rv-month", monthLabel(ym)));   // undated shots: no heading
          grid = el("div", "qp-rv-grid-cells");
          grid.style.setProperty("--qp-rv-cols", Math.sqrt(st.grid));
          body.appendChild(grid);
        }
        grid.appendChild(tile(s));
      }
    }
    // Common action bar: Share (system share sheet of the computer, app-side; not the camera's Share Order), Rating (local),
    // Delete (USB only; when built, through the same confirm bar with the file count as the Index), Download; no Protect action
    actions.textContent = "";
    const act = [["share", "Share"], ["rating-unrated", "Rating"], ["transfer", "Download"]];
    if (st.connection === "usb") act.splice(2, 0, ["delete", "Delete"]);   // no Delete over Wi-Fi (no command)
    for (const [ic, lab] of act) {
      const b = el("button", "qp-icon-btn qp-rv-act");
      b.type = "button";
      b.setAttribute("aria-label", lab);
      b.title = lab;
      b.disabled = back ? false : !st.selecting || st.selected.size === 0;   // Single Frame: the actions apply to this shot
      b.appendChild(icon(ic));
      actions.appendChild(b);
    }
  }
  render();
  return {
    el: root, render,
    setConnection(c) {
      st.connection = c;
      const k = caps();   // criteria this connection cannot confirm are dropped, not parked until it comes back
      st.filter = { ...st.filter, protectedOnly: st.filter.protectedOnly && k.protectReadback, shareOrder: st.filter.shareOrder && k.shareOrder };
      applyFilter(); render();
    },
    /** Watch: Single Frame only with minimal details; leaving it restores the Index. */
    setCompact(on) {
      st.compact = !!on; st.zoom = FIT;
      if (on) { st.filter = EMPTY_FILTER; st.filterOpen = false; applyFilter(); }   // the watch has no filter: never narrow it invisibly
      else st.single = null;
      render();
    },
    get state() { return { ...st, selected: new Set(st.selected) }; },
    destroy() { clearTimeout(wheelEnd); endSweep(); root.remove(); },
  };
}
