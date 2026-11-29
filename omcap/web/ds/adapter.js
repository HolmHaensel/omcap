// Adapter between the server's /api/props answer and the design system's capability model (REQ-D06).
//
// Contract (one shape for both connections, as `cam.props()` already returns it):
//   props = { <key>: { value: string, writable: boolean, enum: string[], names?: { [value]: label } } }
//   Wi-Fi: no `names` (the page names values from its own tables), values are the camera's strings
//          ("lowvib-continuous-L", "silent-normal", "step9", ...).
//   USB:   numeric codes ("33", "34305", "290") plus `names` (the labels the app's own tables give them).
// The design never keys on the string form of a value: it keys on the LABEL and sends the raw code back.
//
// Visibility rules are ported from FEATURES in index.html (design principle 7: only what the manual allows in the
// current shooting mode, only what the connection offers). tests/ds/adapter.test.mjs evaluates the page's FEATURES
// and compares every rule here against it, so the two cannot drift apart.

export const DESIGN_KEY = { focalvalue: "aperture", shutspeedvalue: "shutter", expcomp: "ev", isospeedvalue: "iso", wbvalue: "wb", artfilter: "art" };

const val = (p, k) => p?.[k]?.value;
const mode = (p) => val(p, "takemode");
const inMode = (p, ...m) => m.includes(mode(p));
const inMovie = (p, ...m) => mode(p) === "movie" && m.includes(val(p, "exposemovie"));
const stacking = (p) => val(p, "focusstacking") === "1";
const PASM = ["P", "A", "S", "M"];
export const isPartColor = (v) => v === "partcolor" || v === "34318";
export const isColorCreator = (v) => v === "colorcreator" || v === "34049";

/** show rules, key = camera property. `o.noCard` (USB without a card) hides Focus Stacking as on the page. */
export const SHOW = {
  shutspeedvalue: (p) => inMode(p, "S", "M") || inMovie(p, "S", "M"),
  focalvalue: (p) => inMode(p, "A", "M") || inMovie(p, "A", "M"),
  expcomp: (p) => inMode(p, "P", "A", "S", "ART") || inMovie(p, "P", "A", "S"),
  isospeedvalue: (p) => inMode(p, "P", "A", "S", "M", "ART") || inMovie(p, "M"),
  wbvalue: (p) => inMode(p, "P", "A", "S", "M", "ART", "movie"),
  drivemode: (p) => inMode(p, "iAuto", "P", "A", "S", "M", "ART", "B") && !stacking(p),
  colortone: (p) => inMode(p, ...PASM),
  artfilter: (p) => inMode(p, "ART"),
  exposemovie: (p) => inMode(p, "movie"),
  focusmode: (p) => inMode(p, ...PASM),
  metering: (p) => inMode(p, ...PASM),
  flashmode: (p) => inMode(p, ...PASM) && !stacking(p),
  recordmode: (p) => inMode(p, ...PASM),
  aspect: (p) => inMode(p, ...PASM),
  stabilizer: (p) => inMode(p, ...PASM),
  facepriority: (p) => inMode(p, ...PASM),
  focusstacking: (p, o = {}) => inMode(p, ...PASM) && !o.noCard,
  lvboost: (p) => inMode(p, "P", "A", "S"),
  colorcreatorhue: (p) => PASM.includes(mode(p)) && isColorCreator(val(p, "colortone")),
  colorcreatorsat: (p) => PASM.includes(mode(p)) && isColorCreator(val(p, "colortone")),
  colorphase: (p) => (mode(p) === "ART" ? isPartColor(val(p, "artfilter")) : PASM.includes(mode(p)) && isPartColor(val(p, "colortone"))),
};

/** A property is shown when the camera reports it and its show rule (if any) allows it. */
export function visible(key, props, opts = {}) {
  if (!props?.[key]) return false;
  const rule = SHOW[key];
  return rule ? !!rule(props, opts) : true;
}

/** Long exposures (BULB, LIVE TIME, LIVECOMP) are offered in M only (page `skip`). */
export const isLongExposure = (v) => /^live/.test(v);
export function shutterStops(props) {
  const p = props?.shutspeedvalue;
  if (!p) return [];
  return p.enum.filter((v) => !(isLongExposure(v) && mode(props) !== "M"));
}

/** Design keys the user can change now: shown by the mode rules AND reported writable by the camera. */
export function settable(props, opts = {}) {
  const out = [];
  for (const [k, dk] of Object.entries(DESIGN_KEY)) {
    if (visible(k, props, opts) && props[k].writable !== false) out.push(dk);
  }
  return out;
}

// ---- names ---------------------------------------------------------------------------------------------------------
const ART_NAMES = { popart: "Pop Art", fantasic_focus: "Soft Focus", daydream: "Pale&Light Color", light_tone: "Light Tone", rough_monochrome: "Grainy Film",
  toy_photo: "Pin Hole", miniature: "Diorama", cross_process: "Cross Process", gentle_sepia: "Gentle Sepia", dramatic_tone: "Dramatic Tone",
  ligne_clair: "Key Line", pastel: "Watercolor", vintage: "Vintage", partcolor: "Partial Color" };
/** Wi-Fi value names (as FEATURES.names on the page); USB brings its own `names`. */
export const WIFI_NAMES = {
  drivemode: { normal: "Single", "lowvib-normal": "Anti-Shock Single", "silent-normal": "Silent Single", "continuous-H": "Sequential H",
    "silent-continuous-H": "Silent Sequential H", "continuous-L": "Sequential L", "lowvib-continuous-L": "Anti-Shock Sequential L",
    "silent-continuous-L": "Silent Sequential L", selftimer: "Self-timer", "lowvib-selftimer": "Anti-Shock Self-timer", "silent-selftimer": "Silent Self-timer",
    customselftimer: "Custom Self-timer", "lowvib-customselftimer": "Anti-Shock Custom Self-timer", "silent-customselftimer": "Silent Custom Self-timer" },
  colortone: { ifinish: "i-Enhance", vivid: "Vivid", natural: "Natural", flat: "Muted", portrait: "Portrait", monotone: "Monotone", custom: "Custom",
    eportrait: "e-Portrait", underwater: "Underwater", colorcreator: "Color Creator", ...ART_NAMES },
  artfilter: { ...ART_NAMES, program: "ART BKT" },
};
export const labelOf = (key, value, prop) => prop?.names?.[value] ?? WIFI_NAMES[key]?.[value] ?? String(value);

// ---- drive ---------------------------------------------------------------------------------------------------------
/** The camera's drive label -> {style, kind}. Works on Wi-Fi names and on the USB labels alike ("Silent Sequential H"). */
export function classifyDrive(label) {
  const m = /^(Anti-Shock |Silent )?(.*)$/.exec(label);
  const style = m[1] === "Anti-Shock " ? "as" : m[1] === "Silent " ? "silent" : "normal";
  const rest = m[2];
  let kind = null;
  if (rest === "Single") kind = "single";
  else if (rest === "Sequential H") kind = "seqH";
  else if (rest === "Sequential L") kind = "seqL";
  else if (rest === "Self-timer 12s") kind = "timer12";
  else if (rest === "Self-timer 2s") kind = "timer2";
  else if (rest === "Self-timer") kind = "timer";
  else if (rest === "Custom Self-timer") kind = "custom";
  return { style, kind };
}

const STYLE_COL = { normal: 0, as: 1, silent: 2 };
const STYLE_ICON = { normal: "", as: "as-", silent: "silent-" };
// "Self-timer 12s" / "Self-timer 2s" are the app's own labels for USB d009 kinds 4 and 5, assigned by order and NOT yet verified on the
// camera (HANDOVER d009 row; read-only check: read d009 while the body is set to 12 SEC, then 2 SEC). The aperture `skip` of the page (lens limits)
// is lens logic, not mode logic: it is not ported here and belongs to the wiring step.
const SHORT = {
  single: ["Single", "AS Single", "Silent Single"], seqH: ["Seq. H", "AS Seq. H", "Silent Seq. H"], seqL: ["Seq. L", "AS Seq. L", "Silent Seq. L"],
  timer: ["Timer", "AS Timer", "Silent Timer"], timer12: ["Timer 12s", "AS Timer 12s", "Silent Timer 12s"], timer2: ["Timer 2s", "AS Timer 2s", "Silent Timer 2s"],
  custom: ["Custom", "AS Custom", "Silent Cust."],
};
const KIND_ICON = { single: "single", seqH: "seq-h", seqL: "seq-l" };
function driveIcon(style, kind) {
  if (KIND_ICON[kind]) return `drive-${STYLE_ICON[style]}${KIND_ICON[kind]}`;
  if (kind === "custom") return style === "normal" ? "drive-timer-custom" : `drive-${STYLE_ICON[style]}custom`;
  return style === "normal" ? "self-timer" : `drive-${STYLE_ICON[style]}timer`; // timer, timer12, timer2
}
const GROUPS = [["single", "Single", ["single"]], ["sequential", "Sequential", ["seqH", "seqL"]], ["timer", "Self-timer", ["timer", "timer12", "timer2", "custom"]]];

/**
 * The drive selector model from the camera's own list: options (raw code, label, short, icon) and groups whose
 * `values` are cells of Normal | Anti-Shock | Silent, one row per kind, null where the camera lists no such variant.
 * Never invents a value; a kind the design does not know is left out.
 *   -> { options: [{value,label,short,icon,style,kind}], groups: [{key,label,values:[value|null...]}], timerValues: Set }
 */
export function driveModel(prop) {
  const opts = [];
  for (const v of prop?.enum ?? []) {
    const label = labelOf("drivemode", v, prop);
    const { style, kind } = classifyDrive(label);
    if (!kind) continue;
    opts.push({ value: v, label, short: SHORT[kind][STYLE_COL[style]], icon: driveIcon(style, kind), style, kind });
  }
  const groups = [];
  for (const [key, label, kinds] of GROUPS) {
    const values = [];
    for (const k of kinds) {
      const row = [0, 1, 2].map((c) => opts.find((o) => o.kind === k && STYLE_COL[o.style] === c)?.value ?? null);
      if (row.some((x) => x !== null)) values.push(...row);
    }
    if (values.length) groups.push({ key, label, values });
  }
  const timerValues = new Set(opts.filter((o) => GROUPS[2][2].includes(o.kind)).map((o) => o.value));
  return { options: opts, groups, timerValues };
}

// ---- picture mode ----------------------------------------------------------------------------------------------------
const PICTURE_ICON = { "i-Enhance": "pm-ienhance", Vivid: "pm-vivid", Natural: "pm-natural", Muted: "pm-muted", Portrait: "pm-portrait", Monotone: "monochrome",
  Custom: "pm-custom", "Color Creator": "color-creator" };
const ART_ICON = { "Pop Art": "art-popart", "Soft Focus": "art-fantasic-focus", "Pale&Light Color": "art-daydream", "Light Tone": "art-light-tone", "Grainy Film": "art-rough-monochrome",
  "Pin Hole": "art-toy-photo", Diorama: "art-miniature", "Cross Process": "art-cross-process", "Gentle Sepia": "art-gentle-sepia", "Dramatic Tone": "art-dramatic-tone",
  "Key Line": "art-ligne-clair", Watercolor: "art-pastel", Vintage: "art-vintage", "Partial Color": "art-partcolor", "ART BKT": "art-bkt" };
const isArtLabel = (l) => l in ART_ICON;

/** Picture Mode list (`colortone`, Wi-Fi strings or USB codes alike): picture modes first, then the art filters, camera order kept. */
export function pictureModel(prop) {
  const items = (prop?.enum ?? []).map((v) => {
    const label = labelOf("colortone", v, prop);
    const art = isArtLabel(label);
    return { value: v, label, short: label, art, icon: art ? ART_ICON[label] : PICTURE_ICON[label] };
  });
  return { options: items, groups: [{ key: "picture", values: items.filter((i) => !i.art).map((i) => i.value) }, { key: "art", values: items.filter((i) => i.art).map((i) => i.value) }] };
}

/** ART filter list (`artfilter`, ART mode, Wi-Fi in practice): the camera's own list with its labels and icons. */
export function artModel(prop) {
  return (prop?.enum ?? []).map((v, i) => {
    const label = labelOf("artfilter", v, prop);
    return { value: v, label, short: label === "ART BKT" ? label : `ART ${i + 1}`, icon: ART_ICON[label] };
  });
}
