// Review & Playback V0.3: design baseline (state study), not wired to a camera (REQ-D06).
// Decisions (Codex, approved by Holm 2026-11-29): Review is a global mode; UI terms Delete / Index; rating local only;
// Protect only as read-only status where readback is proven; no Delete over Wi-Fi; histogram labelled "From preview".
// Everything here is a view: grid cycle, INFO, Select and the sample states never send anything.

import { el, icon } from "./precision.js";

/** Grid cycle (Index Zoom & Grid Cycle V1.1): one tap goes to the next level; the icon shows the CURRENT level. */
export const GRID_CYCLE = ["calendar", 25, 9, 4];
export const nextGrid = (g) => GRID_CYCLE[(GRID_CYCLE.indexOf(g) + 1) % GRID_CYCLE.length];
const GRID_ICON = { calendar: "calendar", 25: "index-5", 9: "index-3", 4: "index-2" };
const GRID_LABEL = { calendar: "Calendar", 25: "Index 5 × 5", 9: "Index 3 × 3", 4: "Index 2 × 2" };

/**
 * Status of one shot as the design shows it. Every flag must come from a confirmed source; a missing source means
 * "not shown", never "off": protect === undefined (no reliable readback) shows nothing, never an unlocked symbol.
 *   {id, name, types: ["ORF","JPG"], rating 0-5 (local), protect: true|false|undefined, shareOrder, downloaded, aspect?, phase?}
 */
export function shotMarks(shot, { selecting = false, selected = false } = {}) {
  const marks = [];
  if (shot.protect === true) marks.push({ pos: "tl", icon: "protect", label: "Protected" });
  if (selecting) marks.push({ pos: "tr", icon: selected ? "selection-on" : "selection-off", label: selected ? "Selected" : "Not selected" });
  if (shot.rating > 0) marks.push({ pos: "br", icon: "rating-rated", label: `Rated ${shot.rating}`, text: String(shot.rating) });
  return marks;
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

const STATES = [
  ["status-pending", "Pending", "sent, waiting for the readback (never shown as confirmed)"],
  ["status-failed", "Failed", "not taken; the last confirmed value stays"],
  ["status-readonly", "Read-only", "reported, not changeable here"],
  ["status-unknown", "Unknown", "no value yet"],
  ["status-disabled", "Disabled", "not available on this connection or without write permission"],
  ["downloaded", "Downloaded", "a complete local copy is confirmed (not a Lightroom import)"],
];

/** mountReviewStudy(host, {shots, connection}) -> {render, destroy}. A study of the Review surface and its states. */
export function mountReviewStudy(host, { shots = [], connection = "usb" } = {}) {
  const st = { grid: 9, details: false, selecting: false, selected: new Set(), connection };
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
  filter.setAttribute("aria-label", "Filter");
  filter.appendChild(icon("filter"));
  const level = el("span", "qp-rv-level");
  bar.append(gridBtn, level, el("span", "qp-rv-spacer"), info, select, filter);
  const body = el("div", "qp-rv-body");
  const actions = el("div", "qp-rv-actions");
  const legend = el("div", "qp-rv-legend");
  root.append(bar, body, actions, legend);
  host.appendChild(root);

  gridBtn.addEventListener("click", () => { st.grid = nextGrid(st.grid); render(); });
  info.addEventListener("click", () => { st.details = !st.details; render(); });
  select.addEventListener("click", () => { st.selecting = !st.selecting; if (!st.selecting) st.selected.clear(); render(); });

  function tile(shot) {
    const t = el("button", "qp-rv-tile");
    t.type = "button";
    t.dataset.id = shot.id;
    const img = el("div", "qp-rv-img");
    img.style.setProperty("--qp-rv-tone", shot.tone ?? 40);
    t.appendChild(img);
    const sel = st.selected.has(shot.id);
    for (const m of shotMarks(shot, { selecting: st.selecting, selected: sel })) {
      const mk = el("span", `qp-rv-mark qp-rv-${m.pos}`);
      mk.appendChild(icon(m.icon));
      if (m.text) mk.appendChild(el("span", "qp-rv-mark-n qp-num", m.text));
      mk.setAttribute("aria-hidden", "true");
      t.appendChild(mk);
    }
    if (st.details && st.grid !== 25) {
      const cap = el("div", "qp-rv-cap");
      cap.append(el("span", "qp-rv-name", shot.name), el("span", "qp-rv-fmt", formatText(shot.types)));
      if (st.grid === 4 && shot.aspect && shot.aspect !== "4:3") cap.appendChild(el("span", "qp-rv-fmt", shot.aspect));
      t.appendChild(cap);
    }
    const parts = [shot.name, formatText(shot.types), shot.protect === true ? "protected" : "", shot.rating ? `rated ${shot.rating}` : "", st.selecting ? (sel ? "selected" : "not selected") : ""].filter(Boolean);
    t.setAttribute("aria-label", parts.join(", "));
    if (st.selecting) t.setAttribute("aria-pressed", String(sel));
    t.addEventListener("click", () => { if (!st.selecting) return; if (sel) st.selected.delete(shot.id); else st.selected.add(shot.id); render(); });
    return t;
  }

  function render() {
    gridBtn.replaceChildren(icon(GRID_ICON[st.grid]));
    gridBtn.setAttribute("aria-label", `${GRID_LABEL[st.grid]}: next level`);
    level.textContent = GRID_LABEL[st.grid];
    info.setAttribute("aria-pressed", String(st.details));
    info.classList.toggle("on", st.details);
    select.textContent = st.selecting ? "Done" : "Select";
    root.dataset.grid = st.grid;
    body.textContent = "";
    if (st.grid === "calendar") {
      const cal = el("div", "qp-rv-cal");
      for (let d = 1; d <= 28; d++) {
        const c = el("div", "qp-rv-day");
        const n = shots.filter((s) => s.day === d).length;
        c.append(el("span", "qp-rv-date qp-num", String(d)));
        if (n) { const p = el("div", "qp-rv-img"); p.style.setProperty("--qp-rv-tone", 30 + d); c.append(p, el("span", "qp-rv-count qp-num", String(n))); }
        cal.appendChild(c);
      }
      body.appendChild(cal);
    } else {
      const grid = el("div", "qp-rv-grid-cells");
      grid.style.setProperty("--qp-rv-cols", Math.sqrt(st.grid));
      for (const s of shots) grid.appendChild(tile(s));
      body.appendChild(grid);
    }
    // Common action bar: Share, Protect (status only), Rating, Delete, Download / Transfer; what the connection cannot do is hidden
    actions.textContent = "";
    const act = [["share", "Share"], ["rating-unrated", "Rating"], ["transfer", "Download"]];
    if (st.connection === "usb") act.splice(2, 0, ["delete", "Delete"]);   // no Delete over Wi-Fi (no command)
    for (const [ic, lab] of act) {
      const b = el("button", "qp-icon-btn qp-rv-act");
      b.type = "button";
      b.setAttribute("aria-label", lab);
      b.title = lab;
      b.disabled = !st.selecting || st.selected.size === 0;
      b.appendChild(icon(ic));
      actions.appendChild(b);
    }
    legend.textContent = "";
    for (const [ic, lab, note] of STATES) {
      const row = el("div", "qp-rv-state");
      row.append(icon(ic), el("span", "qp-rv-state-l", lab), el("span", "qp-rv-state-n", note));
      legend.appendChild(row);
    }
    const hist = el("div", "qp-rv-state");
    hist.append(icon("histogram"), el("span", "qp-rv-state-l", "From preview"), el("span", "qp-rv-state-n", "histogram label: computed from the preview, not the RAW"));
    legend.appendChild(hist);
  }
  render();
  return {
    el: root, render,
    setConnection(c) { st.connection = c; render(); },
    get state() { return { ...st, selected: new Set(st.selected) }; },
    destroy() { root.remove(); },
  };
}
