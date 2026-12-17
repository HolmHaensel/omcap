// Compact histogram and clipping readings for the live image (Gallery 1.1, Figma 408:3080 "Conditional clipping").
// Computed in the browser from preview pixels before any overlay; never a camera command, never part of the picture.
// These are preview warnings: they cannot establish RAW clipping or a needed exposure correction.
// The pure functions are separate from the DOM so `node --test` can check them (tests/ds/histogram.test.mjs).

/** Proposed thresholds (pending validation): raw Y bins 0..LO count as shadows, HI..255 as highlights. */
export const CLIP_LO = 5;
export const CLIP_HI = 250;
export const HIST_MODES = ["off", "luma", "rgb"];

/** Rec.709 luminance, 256 bins, from RGBA bytes (same rule as the app's live histogram). */
export function lumaHistogram(data) {
  const h = new Uint32Array(256);
  for (let i = 0; i < data.length; i += 4) h[Math.min(255, Math.round(0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2]))]++;
  return h;
}

export function rgbHistogram(data) {
  const h = [new Uint32Array(256), new Uint32Array(256), new Uint32Array(256)];
  for (let i = 0; i < data.length; i += 4) { h[0][data[i]]++; h[1][data[i + 1]]++; h[2][data[i + 2]]++; }
  return h;
}

/**
 * Share of the valid samples in the clipped Luma bins. Returns null for an empty frame: a missing feed never reads 0 %.
 *   {shadows, highlights}: 0..1 each
 */
export function clipShare(h, lo = CLIP_LO, hi = CLIP_HI) {
  let n = 0, s = 0, l = 0;
  for (let i = 0; i < 256; i++) { n += h[i]; if (i <= lo) s += h[i]; else if (i >= hi) l += h[i]; }
  return n ? { shadows: s / n, highlights: l / n } : null;
}

/**
 * The app's independent clipping mask rule (aidClip): shadows where all channels <= lo, highlights where any channel
 * >= hi. A saturated colour (pure red, Y about 54) is a mask highlight without being a Luma highlight.
 */
export function clipMaskShare(data, lo = CLIP_LO, hi = CLIP_HI) {
  const n = data.length >> 2;
  if (!n) return null;
  let s = 0, l = 0;
  for (let i = 0; i < data.length; i += 4) {
    const r = data[i], g = data[i + 1], b = data[i + 2];
    if (r >= hi || g >= hi || b >= hi) l++; else if (r <= lo && g <= lo && b <= lo) s++;
  }
  return { shadows: s / n, highlights: l / n };
}

/**
 * A clipped share as text: "" for none (the reading is then not shown at all), "<0.1 %" for a tiny positive amount,
 * else one localised decimal; only a completely clipped frame reads 100 %.
 */
export function formatShare(share, locale) {
  if (!(share > 0)) return "";
  const nf = (v, d) => new Intl.NumberFormat(locale, { minimumFractionDigits: d, maximumFractionDigits: d }).format(v);
  if (share < 0.001) return `<${nf(0.1, 1)} %`;
  if (share >= 1) return `${nf(100, 0)} %`;
  return `${nf(Math.min(99.9, share * 100), 1)} %`;
}

/** Height of every bin, 0..1, scaled by the highest interior bin (the edge bins never set the scale; they are capped). */
export function curve(h) {
  let mx = 1;
  for (let i = 1; i < 255; i++) if (h[i] > mx) mx = h[i];
  const out = new Float32Array(256);
  for (let i = 0; i < 256; i++) out[i] = Math.min(1, h[i] / mx);
  return out;
}

/** What the strip shows for a frame: independent readings, each present only while it is active. */
export function readings(data, mode = "luma", locale) {
  if (mode !== "luma" || !data || !data.length) return { shadows: "", highlights: "" };
  const c = clipShare(lumaHistogram(data));
  return c ? { shadows: formatShare(c.shadows, locale), highlights: formatShare(c.highlights, locale) } : { shadows: "", highlights: "" };
}

/**
 * mountHistogram(host, {mode, locale}) -> {el, update(data | null), setMode(mode), destroy()}
 *   data: RGBA bytes of the preview frame (ImageData.data) or null when there is no fresh frame
 * Compact C: 136 px wide, 65 px plot, plus a 24 px strip only while a Luma reading is active. Colours come from the
 * --qp-hist-* and --qp-clip-* tokens of the theme in force (Astro Red stays monochrome).
 */
export function mountHistogram(host, opts = {}) {
  const o = { mode: "luma", locale: undefined, ...opts };
  const W = 136, H = 65;
  const root = document.createElement("div");
  root.className = "qp-hist";
  root.setAttribute("role", "img");
  const strip = document.createElement("div");
  strip.className = "qp-hist-strip qp-num";
  const mk = (cls, glyph) => {
    const s = document.createElement("span");
    s.className = cls;
    const g = document.createElement("span");
    g.setAttribute("aria-hidden", "true");
    g.textContent = glyph;
    const t = document.createElement("span");
    s.append(g, t);
    return [s, t];
  };
  const [sh, shText] = mk("qp-hist-shadows", "▼");
  const [hi, hiText] = mk("qp-hist-highlights", "▲");
  strip.append(sh, hi);
  const cv = document.createElement("canvas");
  cv.className = "qp-hist-plot";
  cv.style.width = `${W}px`;
  cv.style.height = `${H}px`;
  root.append(strip, cv);
  host.appendChild(root);
  let last = null;

  const token = (name) => getComputedStyle(root).getPropertyValue(name).trim();
  function path(g, c, closed) {
    g.beginPath();
    for (let i = 0; i < 256; i++) {
      const x = 0.75 + (i / 255) * (W - 1.5);
      const y = H - 1 - c[i] * (H - 4);
      if (i) g.lineTo(x, y); else g.moveTo(x, y);
    }
    if (closed) { g.lineTo(W - 0.75, H); g.lineTo(0.75, H); g.closePath(); }
  }
  function draw(data) {
    const dpr = Math.max(1, Math.min(3, window.devicePixelRatio || 1));
    if (cv.width !== W * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
    const g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    if (!data || !data.length || o.mode === "off") return;
    g.lineJoin = "round";
    const luma = curve(lumaHistogram(data));
    if (o.mode === "rgb") {
      const rgb = rgbHistogram(data).map(curve);
      const fills = ["--qp-hist-fill-r", "--qp-hist-fill-g", "--qp-hist-fill-b"].map(token);
      const lines = ["--qp-hist-r", "--qp-hist-g", "--qp-hist-b"].map(token);
      g.globalCompositeOperation = "screen";
      g.globalAlpha = 0.32;
      rgb.forEach((c, k) => { g.fillStyle = fills[k]; path(g, c, true); g.fill(); });
      g.globalCompositeOperation = "source-over";
      rgb.forEach((c, k) => {
        g.globalAlpha = 0.65; g.strokeStyle = token("--qp-hist-base"); g.lineWidth = 2.5; path(g, c, false); g.stroke(); // dark separation
        g.globalAlpha = 1; g.strokeStyle = lines[k]; g.lineWidth = 1.25; path(g, c, false); g.stroke();
      });
      g.globalAlpha = 1;
    } else {
      g.globalAlpha = 0.37;
      g.fillStyle = token("--qp-hist-luma");
      path(g, luma, true); g.fill();
      g.globalAlpha = 1;
    }
    g.strokeStyle = token("--qp-hist-luma");
    g.lineWidth = 1.5;
    path(g, luma, false); g.stroke(); // the light Luma line is a contour only: never a fill over the RGB traces
  }
  function update(data) {
    last = data && data.length ? data : null;
    root.hidden = o.mode === "off";
    root.dataset.mode = o.mode;
    root.dataset.feed = String(!!last);
    const r = readings(last, o.mode, o.locale);
    sh.hidden = !r.shadows;
    hi.hidden = !r.highlights;
    shText.textContent = r.shadows;
    hiText.textContent = r.highlights;
    strip.hidden = !r.shadows && !r.highlights; // no visible zero, no placeholder, no lone arrow
    const said = [r.shadows && `shadows clipped ${r.shadows}`, r.highlights && `highlights clipped ${r.highlights}`].filter(Boolean).join(", ");
    root.setAttribute("aria-label", !last ? "Histogram: no live image" : `${o.mode === "rgb" ? "RGB histogram" : "Luma histogram"}${said ? `, ${said}` : ""}`);
    draw(last);
  }
  update(null);
  return {
    el: root,
    update,
    setMode(m) { if (!HIST_MODES.includes(m)) throw new Error(`histogram mode: ${m}`); o.mode = m; update(last); },
    get mode() { return o.mode; },
    destroy() { root.remove(); },
  };
}
