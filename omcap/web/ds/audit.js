// Layout and collision audit for the design system (Adaptive Layout & Collision QA). Pure DOM geometry: bounding
// rects, computed styles and hit tests; no camera, no network. Used by the gallery ("Run layout audit") and by tests
// that drive the gallery in a browser. Returns findings {kind, where, detail}; an empty list means clean.

const MIN_TOUCH = 44;
const MIN_FONT = 11;

const visible = (e) => {
  if (!e.isConnected) return false;
  const cs = getComputedStyle(e);
  if (cs.display === "none" || cs.visibility === "hidden" || +cs.opacity === 0) return false;
  const r = e.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
};
const rectOf = (e) => e.getBoundingClientRect();
const inter = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
const name = (e) => `${e.tagName.toLowerCase()}${e.className && typeof e.className === "string" ? "." + e.className.trim().split(/\s+/)[0] : ""}${e.dataset?.key ? `[${e.dataset.key}]` : ""}${e.textContent && e.children.length === 0 ? ` "${e.textContent.trim().slice(0, 18)}"` : ""}`;

/** Text boxes: the tight rect of the text itself (Range), not the element box. */
function textBoxes(root) {
  const out = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (!n.nodeValue.trim()) continue;
    const el = n.parentElement;
    if (!el || !visible(el)) continue;
    const rg = document.createRange();
    rg.selectNodeContents(n);
    let r = rg.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    // A Range box is the font's content area, taller than the line box for tight line heights (large display values):
    // judge collisions on the line box, the space the layout actually gave the text
    const cs = getComputedStyle(el);
    const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.2;
    if (rg.getClientRects().length === 1 && r.height > lh + 1) { const d = (r.height - lh) / 2; r = { left: r.left, right: r.right, top: r.top + d, bottom: r.bottom - d, width: r.width, height: lh }; }
    out.push({ el, r, text: n.nodeValue.trim(), lines: rg.getClientRects().length });
  }
  return out;
}

/**
 * The part of a text rect that is actually shown: intersected with every clipping ancestor (overflow hidden / clip /
 * auto / scroll). Fully clipped text (scrolled out of a scroller, off the strip of a Center Lock scale) is not on
 * screen and is skipped. `cut` is set when a non-scrolling clipper hides part of the text (a real clip).
 */
function shownRect(el, r, root) {
  let cur = { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
  let cut = null;
  for (let p = el; p && p !== root.parentElement; p = p.parentElement) {
    const cs = getComputedStyle(p);
    if (!/(hidden|auto|scroll|clip)/.test(cs.overflowX + cs.overflowY) || p === root) continue;
    const pr = p.getBoundingClientRect();
    const next = { left: Math.max(cur.left, pr.left), top: Math.max(cur.top, pr.top), right: Math.min(cur.right, pr.right), bottom: Math.min(cur.bottom, pr.bottom) };
    if (next.right <= next.left || next.bottom <= next.top) return { rect: null, cut: null };
    const hid = (cur.right - cur.left) * (cur.bottom - cur.top) - (next.right - next.left) * (next.bottom - next.top);
    if (hid > 2 && !/(auto|scroll)/.test(cs.overflowX + cs.overflowY)) cut = { by: p, hidden: Math.round(hid) };
    cur = next;
  }
  return { rect: cur, cut };
}

/**
 * auditLayout(root, opts)
 *   overlap     two different text boxes overlap by more than 2 px^2 (scale labels, values, tile labels ...)
 *   clipped     part of a text hidden by a non-scrolling clipping ancestor (text cut off)
 *   touch       interactive control smaller than 44 px in its smaller side (scale ticks are exempt: a stop is not a button)
 *   font        text below 11 px
 *   covered     a control whose centre is hit by another element (hit test), e.g. capture under an overlay
 *   wrapped     a short label that must stay on one line (connection, brand, tabs, rail labels, parameter labels and
 *               values) breaks into several lines
 *   outside     shown text outside the frame (opts.frame)
 * Text that is fully clipped (scrolled out of the instrument area, outside a scale's strip) is not on screen and is
 * not judged.
 */
export function auditLayout(root, opts = {}) {
  const f = [];
  const frame = opts.frame || root;
  const fr = rectOf(frame);
  const boxes = [];
  for (const t of textBoxes(root)) {
    const { rect, cut } = shownRect(t.el, t.r, root);
    if (!rect) continue;
    boxes.push({ ...t, r: rect, full: t.r });
    if (cut) f.push({ kind: "clipped", where: `${name(t.el)} in ${name(cut.by)}`, detail: `${cut.hidden} px2 of the text hidden` });
  }

  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], b = boxes[j];
      if (a.el === b.el) continue;
      if (inter(a.r, b.r) > 2) f.push({ kind: "overlap", where: `${name(a.el)} / ${name(b.el)}`, detail: `${Math.round(inter(a.r, b.r))} px2` });
    }
  }

  for (const t of boxes) {
    if (t.lines > 1 && t.el.closest(".qp-conn, .qp-brand, .qp-tab, .qp-rail-label, .qp-param-label, .qp-param-value, .qp-scp-expo-value, .qp-ucp-status")) {
      f.push({ kind: "wrapped", where: name(t.el), detail: `${t.lines} lines` });
    }
    const fs = parseFloat(getComputedStyle(t.el).fontSize);
    if (fs < MIN_FONT) f.push({ kind: "font", where: name(t.el), detail: `${fs}px` });
    if (t.r.right > fr.right + 1 || t.r.left < fr.left - 1 || t.r.bottom > fr.bottom + 1 || t.r.top < fr.top - 1) {
      f.push({ kind: "outside", where: name(t.el), detail: `text at ${Math.round(t.r.left)},${Math.round(t.r.top)} frame ${Math.round(fr.left)}-${Math.round(fr.right)} x ${Math.round(fr.top)}-${Math.round(fr.bottom)}` });
    }
  }

  const controls = [...root.querySelectorAll("button, [role=radio], [role=tab], [role=slider], a[href]")].filter(visible);
  for (const c of controls) {
    if (c.classList.contains("qp-tick")) continue;
    const r = rectOf(c);
    if (c.closest("[inert]")) continue;
    // fully scrolled out of its scroller: not on screen
    // (in the QCP the instrument area scrolls on its own above the parameter row, else the panel body does)
    const sc = [c.closest(".qp-ucp-instrument"), c.closest(".qp-ucp-body")].find((e) => e && /(auto|scroll)/.test(getComputedStyle(e).overflowY)) || c.closest(".qp-ucp-body");
    if (sc) { const sr = rectOf(sc); if (r.bottom <= sr.top || r.top >= sr.bottom) continue; }
    if (Math.min(r.width, r.height) < MIN_TOUCH - 0.5) f.push({ kind: "touch", where: name(c), detail: `${Math.round(r.width)}x${Math.round(r.height)}` });
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (cx < 0 || cy < 0 || cx > innerWidth || cy > innerHeight) continue;
    if (sc) { const sr = rectOf(sc); if (cy < sr.top + 2 || cy > sr.bottom - 2) continue; } // centre on the scroller's edge: judged by the next scroll position
    const hit = document.elementFromPoint(cx, cy);
    if (hit && hit !== c && !c.contains(hit) && !hit.contains(c)) f.push({ kind: "covered", where: name(c), detail: `hit ${name(hit)}` });
  }
  return f;
}

/** Group findings by kind and where, for a compact log. */
export function summarize(findings) {
  const m = new Map();
  for (const x of findings) { const k = `${x.kind}: ${x.where}`; if (!m.has(k)) m.set(k, x); }
  return [...m.values()];
}
