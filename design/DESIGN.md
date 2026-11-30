# E-M1 Capture – design

Design canvas (private to the maintainer, ask for access): Live View, 2026-11-11; design system board
"Quiet Precision" v0.2, 2026-11-26.
Tokens: one source, [`omcap/web/ds/tokens.css`](../omcap/web/ds/tokens.css) (V4.0, Theme V1.0, Typography V1.1,
Instrument Library V2.2, Color Controls V9.1, Detent V2.1). The 0.x page `index.html` still carries its own inline
dark tokens from 0.4.0 until it migrates; `design/tokens.css` (the 0.4.0 copy) was removed on 2026-11-28 to avoid a
second, older source.

## Design system 1.0: Quiet Precision (v0.2, confirmed direction 2026-11-26)

**Timeless hardware. Evolving intelligence.** Camera Control keeps the camera's own language and direct
operation. Computational Extension uses available sensor data within the limits of optics, signal, exposure and
the body. Intelligent Assistance (MCP) helps the photographer understand and apply supported choices. People
who know the E-M1 take a first shot without onboarding; task shortcuts (e.g. preparing a macro series) shorten
repeated work while each camera control stays within reach.

Authority: the maintainer confirms design decisions. The E-M1 manual defines terms and intended operations; the
USB/Wi-Fi parity table and tests on the real camera decide what a body, firmware, connection and mode actually
support. This section records decisions only. Nothing in the page changes until a migration step is agreed.

### Status of each decision

| Status | Covers |
|---|---|
| **Confirmed** | Master Reference 01 (composition), Dark palette and roles, Inter hierarchy, Aperture scale correction, Center Lock as preferred scale model (Fixed Range as alternative), Precision Color Control V9, Snap to Reality, iconography direction, Control View / Fullscreen with Fit and Fill, MCP approval flow |
| Studies | Scale model per parameter, V9 reconstructions, device layouts (60/40 landscape split, richer Watch controls) |
| To validate | Long value lists and their ends, colour capability per body, Color All and Monochrome semantics, keyboard and touch, native reach, Watch sizing, Daylight and Astro Red themes, contrast over real live view, orientation and AF mapping |
| **Open (not built)** | The individual photographic glyphs of the icon family (see Iconography). Not implemented until the maintainer confirms them. |

### Master Reference 01

The control view shows live view, the shutter and the current working context together. The active
photographic value gets the most weight: a large light numeral for the value being adjusted (e.g. the aperture),
legible smaller secondary values, fine visible ticks, a restrained status line and **one bright shutter**. Space
groups controls; borders and icons are there only where they do a job. The active AF area stays usable.

### Foundations (Dark is primary)

| Role | Value | Use |
|---|---|---|
| Canvas | `#141414` | main work area |
| Surface | `#282828` | control surfaces |
| Warm White | `#F1EFE8` | primary text and the primary action, including the bright shutter |
| Muted Silver | `#BDBDB7` | readable secondary values and labels |
| Amber | `#D4AA62` | active selection, adjustment, scale indicator |
| Focus Green | `#7EB89A` | confirmed focus or connection, always with a second cue |
| Signal Red | `#D65C5C` | recording and critical states, always with a second cue |

Contrast on Surface: Warm White 12.81:1, Muted Silver 7.81:1, Amber 6.83:1, Focus Green 6.47:1, Signal Red
3.89:1, so red never carries text alone (light label next to a red indicator); normal text needs at least 4.5:1.
Daylight and Astro Red are field-validation candidates.

**Change against the production tokens:** today `--accent` (amber) marks both the shutter and the selection.
In 1.0 the shutter is Warm White and amber marks selection and adjustment only. Map the roles before any
migration and reuse existing token names where the role still matches.

Type: Inter, tabular numerals for changing camera values (IBM Plex Mono stays optional for technical
measurements). Medium with slight tracking for small labels, light weights only at large sizes, no regular use
of 11 px. The hierarchy is confirmed; the numbers are working tokens until checked on devices.

| Style | Size | Weight | Tracking |
|---|---:|---:|---:|
| Display XL / L / M | 80 / 64 / 48 px | 300 | −0.04 / −0.04 / −0.025 em |
| Value L / M / S / XS | 32 / 28 / 24 / 22 px | 400 | −0.01 em / 0 / 0 / 0 |
| Section | 18 px | 500 | 0 |
| Body | 16 px | 400 | 0 |
| Navigation | 15 px | 500 | 0 |
| Label L / M / S | 14 / 13 / 12 px | 500 | +0.07 / +0.06 / +0.05 em |
| Status | 13 px | 400 | 0 |

Kept: spacing 4/8/12/16/20/32 px, 44 px web hit area, preferred 56 × 56 px mobile target, 64 px shutter
height, motion 120/200 ms with reduced-motion support. Native and Watch sizes are validated separately.

### Precision Scale

Center Lock (indicator fixed in the centre, scale moves beneath) is the preferred default; Fixed Range (scale
fixed, indicator moves) stays the alternative. Both use the same tokens, only real camera stops and the same
state rules. Aperture correction: labels closer to the marks, 12 px Medium labels, 1.25 px Muted Silver minor
ticks, 2 px Amber active tick; other scales keep their current treatment. To test: long ISO, white balance and
shutter-speed lists, ends of the list, one-step changes, tap vs. drag vs. keyboard vs. wheel, and the return to
the confirmed value after a rejected write. Digital Crown and haptics are platform hypotheses.

### Precision Color Control V9

Preferred direction for the colour tools: one instrument; the active colour, its name and the requested value
grouped in the centre; directly draggable handles; detailed measurement on the active axis; Color All inside
the ring, no second slider or duplicate readout.

| Variant | Behaviour |
|---|---|
| Color Profile Control | twelve hue regions with a connected contour; radial drag changes the selected hue's saturation in discrete steps; Color All inside the ring |
| Color Creator | one handle: angle = hue, radius = saturation |
| Monochrome Profile Control | pick a filter, set its strength radially in the same family |

The PEN-F manual (p.39) gives 12 hue regions at −5…+5 (Color Profile) and 30 hue × 8 saturation positions
(Color Creator) for that body. Monochrome steps, Color All semantics and availability per body, firmware, USB
and Wi-Fi are still to verify on the E-M1. Camera Picture Modes stay distinct from software preview looks.

### Snap to Reality

Selectable values come from the current camera mapping; a tap or drag lands on a real stop; intermediate
values only where the camera supports them. The page distinguishes requested/preview, pending,
camera-confirmed and error. After a rejection or an unclear result it re-reads the camera where it can and says
what is known. Capabilities are recomputed when body, lens, connection, mode or prerequisites change. This
matches principles 6 and 7 below (hide what the connection or mode cannot do; disabled with a reason only for
missing write permission); after a context change the page says why an action disappeared and the next step.

### Control View, Fullscreen, Fit and Fill

Control View keeps live view and the shutter available. Fullscreen is a deliberate composition view with an
obvious way back to Control View. Desktop: large preview, separate controls. Phone portrait: thumb reach;
landscape: the picture and clearance for the hot-shoe mount. Watch: reduced companion. Fit shows the whole
frame (padding if needed) and is the default; Fill is a deliberate crop of the preview only. Capture geometry
is independent; focus taps map through the displayed transform, taps in the padding are ignored. After a lost
connection the last picture is marked as stale.

### MCP approval

The Intelligent Camera Operator, Personal Photo Coach and Computational Assistant are offered on demand. Before
a write the page shows current and proposed state, target camera, exact scope and consequences; explicit
approval and active write permission are required, a changed scope or target needs a fresh approval. Outcomes
are read back as done, failed, partial or uncertain. The photographer keeps the creative decision.

### Iconography (direction confirmed, glyphs open)

Fine, legible photographic symbols with clean geometry, optical weight matched to Inter. Normal icons Warm
White or Muted Silver; Amber only for an active state together with a second cue. Photo Coach: a sparkle symbol
with a clear label. Sizes 16 (status), 24 (standard), 28–32 px (primary); stroke 1.5 px at 24 px with optical
correction; optical size separate from the hit area; 8–12 px between targets; labels 12–14 px Medium at
+0.03…+0.05 em.

**Open, not to be built yet:** the individual glyphs (AF, Star AF, Focus Stacking, Live Composite, Live Time,
bracketing, Super Control Panel, the exact Photo Coach glyph). They are designed and confirmed with the
maintainer first; until then the page keeps its current icons.

### Evidence to keep

The decisions from real use stay valid: the comparison overlay removal, the calendar hierarchy, capture and
focus feedback, the hold-angle level, the USB Zoom AF (REQ-F54) vs. Wi-Fi view zoom (REQ-F55) distinction with
pointer-centred zoom, overview map and keyboard arrows (sections below). Keep the stock camera paths and test
the first unassisted shot; compare the existing path with each task shortcut for time, steps, errors and
comprehension.

## Design system V4.0 in code (branch `claude/design-system-v4`, 2026-11-27)

Built from the Figma file "OMCAP Design System" read on 2026-11-27. Isolated: the page `index.html` is **not** migrated; nothing here
talks to the camera. Gallery for design QA: `http://127.0.0.1:<port>/ds/gallery.html` (served by the app).

| File (`omcap/web/ds/`) | Content | Figma source |
|---|---|---|
| `tokens.css` | `--qp-*` semantic colours for Dark, Daylight, Astro Red (one component set, `data-qp-theme`), type scale, spacing, optical spacing, hit areas, scale and capture geometry, value states | Theme System V1.0 (32:482), Foundations (2:19), Typography (8:16), SCP & QCP (31:438) |
| `icons.svg` | 66 symbols: 43 core V4.0 glyphs, 4 V3.2 extensions the SCP uses (stabilizer, tone, aspect, face AF), 13 V3.4 white balance glyphs, ESP metering (22:8), 5 Aspect Ratio variants (24:260–280); V4.2 masters for aspect and CWB; `currentColor` | Iconography Library (13:2, 18:x, 24:x) |
| `precision.js` | value model (requested, pending, confirmed, failed), Precision Scale (Center Lock, Fixed Range), Precision Selector, WB selector, Color Profile, Color Creator, Monochrome | SCP & QCP, Control Panel Components, Precision Color Controls V9 (12:2) |
| `panel.js` | Unified Control Panel V1.1: one panel for QCP and SCP (tabs, shared instruments, mode-aware positions, value roles) | Application Map V1.0 (74:1760) |
| `views.js` | view state model (Full, Clean, Panel; Fit, Fill; split; device, display and camera orientation as independent axes) and the resizable shell | Adaptive View Architecture V1.0 (34:967) |
| `components.css`, `gallery.html`, `fixtures/` | component styles (tokens only), gallery, the camera's own Wi-Fi value lists from `camera/desclist.xml` | – |

Contracts kept: snap only to stops handed in by the capability mapping; the camera readback always wins over the
wish; no view change produces a camera action (tested); capture and voice only report `onAction`.

**Deviations from Figma and implementation choices (need a design decision):**

1. Value-state cues are a proposal: requested = muted dashed underline, pending = accent dotted underline (marker
   at 55 % on the scale), failed = red wavy underline with the camera value shown. Figma names the states only.
2. Split limits 40-80 % are a proposal (Figma: 65/35 start, exact constraints open). Phone portrait Panel View
   stacks live view over the panel (45 %), no divider.
3. Swipe momentum (release speed x 120 ms) and the 160 ms snap animation are implementation values.
4. Fixed Range spreads all stops over the width; with long lists (shutter: 61 values including the Live modes) ticks
   get dense. Center Lock stays the default.
5. Colour-ring hue names: Figma shows "BLUE"; the code shows degrees until names are decided. Color Creator
   shows hue 01-30 and saturation; Monochrome on the E-M1 has the B&W filter N/Ye/Or/R/G without strength
   (manual p.80), so the ring is selection-only.
6. Astro Red: colour swatches in the rings turn muted red (red-only rule); the brightness token dims instruments
   only, not the live view. The optional image filter is not built.
7. Only 4 of the V3.2-V3.4 family glyphs are exported (export limit 48 KB per call; families are still studies).
8. Narrow panels (container width up to 460 px) step the exposure values from Value L to Value S and the large
   value from Display XL to Display L so five values fit at 375 px.

**Precision Instrument Library V2.0 and Color Controls V9.1 (change request 2026-11-27, Figma 45:1180, 46:1125):**

- Adaptive Precision Scale: every tick is one value of the camera's list (`stopsFor`), in camera order, nothing added at
  the ends. Main values per parameter, independent of the 1/3, 1/2 or 1 EV step: full aperture stops, full shutter
  stops, ISO doublings from 200, whole EV, every 1000 K. Minor ticks carry no label. AUTO, LOW, BULB, LIVE TIME and
  LIVECOMP are semantic stops (dot, word label) set apart by a 3/4-step gap. Center Lock stays the default.
- Five instrument types in `precision.js`: Scale (`mountScale`), Selector (`mountSelector`), Wheel (`mountColorRing`),
  Axis (`mountAxis`), Relative (`mountRelative`). QCP and SCP read the same `ValueState` objects.
- White balance from the body's own data: 13 presets (manual p.58; Wi-Fi `wbvalue` codes and USB `d01e` 1-13),
  Custom WB from the USB `d00e` list (56 values, 2000-14000 K in 50/100/200/400/1000 K steps; the body has no 8000 K).
  Wi-Fi has no Kelvin property. WB correction A-B / G-M: the range is not in the E-M1 manual text and no USB or Wi-Fi
  property is known, so the axes render "not mapped" instead of a range.
- Relative focus: USB MF drive steps 1-3 near/far (tested 2026-11-13); Wi-Fi shows the control disabled with the reason.
  No absolute focus position. No lens zoom control exists for this body.
- V9.1 themes: swatch lightness per theme (`--qp-seg-l`); the active sector is thicker in every theme; Astro Red paints
  sectors in red, shows indices 01-12 (Color Profile), every fifth hue number plus the active one (Color Creator) and
  filter initials (Monochrome), and an outlined grip. A theme switch writes nothing (tested in the gallery).

**More decisions needed:** QCP WB entry placement (provisional: a WB chip under the four positions); 13 presets do not
fit 375 px at 44 px targets, so the row scrolls natively and is picked by tap (swipe-pick only when the row fits);
Monochrome initials Y/O follow Figma, the E-M1 manual writes Ye/Or; Color Creator numbers hues 01-30 (Figma "HUE 06");
Color All has no visual reference in the frames read and is not built.

**Precision Detent Feedback (Instrument Library V2.1, 2026-11-28):** `detent.js` is the one interaction core for Scale,
Selector, colour instruments and the crown. Every valid value is one detent; drag, wheel/trackpad, keyboard, touch and
crown move detent by detent (no gliding values, no coasting, no overshoot); value, scale position and marker change
together. One pulse per detent passed, none at the limits; a camera readback never pulses. Rings wrap round and take
the short way. Colour instruments have two detent axes: angle (sector, hue, filter) and radius (level, saturation;
Monochrome strength only where the body has it, the E-M1 has none). Touch near the ring picks the angle axis, inside the
radial axis; arrows left/right = angle, up/down = radial.

- Feedback (`createFeedback`): sound, haptic and motion switch independently (saved per viewer); defaults by platform
  (fine pointer: click sound; touch with `navigator.vibrate`: haptic); Reduced Motion sets the detent motion to 0;
  silent shooting mutes sound only. The click is synthesised with WebAudio (no file); without support the visual
  detent stays. iOS Safari has no web vibration API, so web haptics work on Android only; native apps use their APIs.
- Command gate (`createCommandGate`): one camera command in flight per value; newer detents replace the waiting
  wish; turning back to the value on its way sends nothing. State shows the newest local selection (requested) even
  while an older value is in flight; pending, confirmed and failed stay distinct.
- Digital Crown (`crownTarget` in `views.js`): live view = zoom; instrument = active parameter; Color Profile = level of
  the selected colour; Color Creator = active axis; Monochrome = strength where available, else filter; timer = next
  valid step; review = image or zoom. watchOS: SwiftUI `digitalCrownRotation(_:from:through:by:sensitivity:isContinuous:
  isHapticFeedbackEnabled:)` bound to the index of the capability list (`from: 0, through: count - 1, by: 1`,
  `isContinuous` only for rings) gives native detent haptics; the app then reports the source `crown-native` and adds
  no haptic of its own (tested in the engine). Per developer forum, the `by` stride needs a watch with haptic crown
  (Series 4 and later); to be checked in Xcode when the watch app starts.
- Tunable (Motion & Feedback design decides): `--qp-detent-ms` (70 ms proposal), `DETENT_DEFAULTS` (wheel 40 px,
  drag = tick spacing, crown 1 unit per detent, at most 12 detents per event), click volume 0.18 and timbre, haptic 8 ms.

**Typography Refinement V1.1 (variant C, Optical Spacing; Figma Typography Audit 52:1312, 2026-11-28):** Inter kept;
Display Light 300 (80/64/48 px), Values Regular 400 (32/28/24/22 px), Labels Medium 500; Color Controls value 70 px Light.
Tracking tokens: display digits −1 %, compact values 0 %, aperture sign +5 % (its own span), Label L/M/S +7/+6/+5 %,
numeric scale labels neutral. One formatter (`formatValue`) for QCP, SCP, scales and selectors: ƒ prefix, `1/8000` and
`60"`, real minus and one EV sign rule (+0.3, 0.0, −0.3), Kelvin unit at 0.6 em, camera words (AUTO, LOW, BULB,
LIVE TIME, LIVECOMP) as words at 0.6 em (0.5 em in compact slots) in the weight of their slot. Values never wrap.

- Fixed on the way: tabular figures were not active anywhere (a later `font:` shorthand reset `.qp-num`); now a
  doubled-class rule keeps them (checked: equal widths for 1/1000 and 1/8000, 1.2 and 8.0, 1250 and 8000).
- Deviation: compact values scale with the panel width (`clamp(15px, 4.9cqi, 32px)` SCP, `clamp(15px, 5.6cqi, 24px)`
  QCP), because 1/8000 in Value L 32 px is wider than an SCP column even at the Figma width of 600 px. Panels under
  300 px use 3 (SCP) / 2×2 (QCP) columns, under 220 px 2 SCP columns; the large value steps to Display M under 260 px.
  Never below 15 px.
- EV zero is written 0.0 everywhere (Precision Value Formatting V1.0 replaced the earlier ±0.0).
- Inter 4.1 variable is bundled (`omcap/web/ds/fonts/InterVariable.woff2`, 352 KB, from the official rsms/inter v4.1
  release, SIL OFL 1.1 in `fonts/Inter-OFL.txt`) and loaded by `tokens.css` via `@font-face`; the server serves
  `.woff2` and `.txt` under `/ds/` only. The page `index.html` still names Inter without the file until it migrates.
- QA (browser, no camera; Dark, Daylight, Astro Red): no layout shift in QCP and SCP over 4 value sets (250/8000/60"/
  LIVECOMP, 400/25600/AUTO/LOW, 0.0/−4.7/+5.0/−0.3, ƒ2.8-ƒ22) at 600, 343 and 168 px panels; nothing clipped; smallest
  digits 15 px; stress table of 13 audit cases in 7 sizes without wrapping. Not on real devices yet.

**Wiring requirements for the page migration (merge-gate QA 2026-11-28):** the components hold no mode map; the page
supplies it from the existing `FEATURES` / `inMode(...)` sets (one source, no copy): shutter only in S and M (movie S/M),
aperture only in A and M, EV not in iAUTO, M or SCN (p.51), ISO as `FEATURES`; BULB, LIVE TIME and LIVECOMP only in M
(p.41), so the shutter list is re-stopped (`setStops`) without them outside M. A mode change sets unavailable values to
`null` (QCP) / `available: false` (SCP) and re-renders. Over USB iAUTO, ART, SCN and PHOTO STORY read as P. Tiles that
only one connection can set (AF mode, metering, stabilizer: USB only) are hidden on the other connection; the relative
focus control is hidden on Wi-Fi on the real page (the gallery shows it disabled for review only).

**Scale Layout V2.2 and one token source (Instrument Library V2.2, Figma 57:1312, 2026-11-28):**

- Fixed Range only for ISO, aperture and EV (`allowedVariant`); shutter and Custom WB are always Center Lock.
- Labels by rendered width (`pickLabels`, `measureLabels` in the DOM, so tabular figures and tracking count): at least
  `--qp-label-gap` (8 px) between labels; when space runs out fewer stops are labelled, the font size stays; every
  tick and detent stays; the active value and the range limits come first. Kelvin unit only in the large value.
- Shutter modes: BULB, LIVE TIME and LIVECOMP leave the numeric scale (`splitModes`) and get their own access under
  it inside the same instrument (placement provisional). Choosing a mode only requests the mode; it never starts an
  exposure. While a mode is active the scale marker is hidden; turning the scale goes back to the last numeric time.
- Long exposures read "30 s" (number and unit, as Figma V2.2); the E-M1 manual writes 30". Open design decision.
- Tokens: `omcap/web/ds/tokens.css` is the single source for components and themes; `design/tokens.css` (0.4.0) was
  removed. Older candidates in the local, untracked `out/` folder (`out/quiet-precision-v0.2/tokens.css`,
  `out/design-phase-1/tokens.css`) are superseded and not used by anything.
- QA (browser, no camera; Dark, Daylight, Astro Red; Center Lock and Fixed Range; 600/343/200 px): label gaps at least
  8.0 px over every value of all five scales (198 key steps per theme and variant), active value always labelled,
  display and detent in sync, one pulse per detent and none at the limits, no layout shift or clipping for shutter
  values incl. modes, theme switches 0 camera commands.

**Quiet Precision V4.2 (design release 2026-11-28; branch `claude/ds-v4-2` on top of V2.2):** design OK only, not
a hardware or release OK. Sources: Icon Audit V4.2 (Figma 66:1611, V4.1 dropped), Icon Library (13:2), Adaptive SCP
(61:1366), CWB Precision Selector (60:1324), Scale Layout V2.2 (57:1312); Notion design strategy and engineering handover.

- Icons (`icons.svg`, 61 symbols, ids kept): `i-aspect` = Figma 18:31, two outlines 3:2 (3,6,18×12) and 2:3
  (6,3,12×18), rx 0.75, stroke 1.5. `i-wb-kelvin` = CWB, one outlined line (Inter Medium 12, master 24:62; the hidden
  "WB" line is not exported). WB AUTO stays two lines; stored slots WB1–4 stay their own glyphs. New `i-metering-esp`
  (22:8) for the ESP tile, inner grid 1 px; Group AF keeps 1.2 px (optical exceptions, no blanket normalising).
  The 40×44 ART (14) and HDR (3) masters and the five single aspect glyphs (24:260–280) are Figma families not in code
  yet; nothing used them, so nothing was changed. Export when a screen needs them (V3.4 family question, item 6).
- White Balance Precision Selector (`mountWbSelector`, `wbDisplay`): presets are picked directly (tap, drag across
  the row, arrows); no numeric scale for presets. Only CWB adds a Center Lock Kelvin scale with the body's 56 USB
  values (d00e). Presets stay in the row while CWB is active. Active WB glyph (40 px master size) above the large
  value; "K" at 0.6 em in the muted colour. Kelvin is shown only where known: manual p.58 preset values (Sunny 5300,
  Shade 7500, Cloudy 6000, Tungsten 3000, Fluorescent 4000, Flash 5500) and the camera's CWB value; Auto, Underwater
  and WB1–4 show their word. Wi-Fi has no Kelvin property: CWB shows "CWB · Kelvin over USB only", no scale. A word
  value is not repeated as sub-label ("AUTO" without "Auto"). No −100/+100 buttons. The QCP WB chip shows the glyph
  plus a known Kelvin value only. `onRequest(key, value)`: `wb` for a preset, `kelvin` for a CWB value; the CWB value
  keeps its own requested / pending / confirmed state.
- Precision Scale V2.2 completed: Fixed Range falls back to Center Lock while the whole valid list does not fit
  (`fixedRangeFits`, every tick at least `FIXED_MIN_STEP` = 6 px apart; proposal, tunable). `variant` reports the
  variant in use. Shutter and CWB: Center Lock only (unchanged).
- Adaptive SCP tiles (`labels`, since V1.1 in `mountControlPanel`): compact by default = icon + value; `labels: true` adds the parameter
  name except where it repeats the glyph (`redundant: true`, the WB tile). Full name always in `aria-label` and the
  tooltip. Height follows the content with 12 px free above and below; grid rows stretch, so a row shares one height;
  icons stay 24 px (`flex: none`); long values wrap instead of shrinking. Frameless as before (the dashed outline
  marks only unavailable tiles).
- Fixed in passing: the QCP's large exposure value stayed visible behind the WB selector (`.qp-big` display beat
  `hidden`); SCP exposure labels on narrow panels (APERTURE 68 px in a 61 px column at 343 px) ran into their
  neighbour: columns now size to content below 460 px (min gap 16 px with 1/8000 and 25600), no smaller type.
- Review (peer-reviewer, qa-checker 2026-11-28): open WB mode request now wins over the Kelvin state in head and
  chip; the gallery QCP sample is Wi-Fi, so its CWB shows no Kelvin scale; dead variant writes and a dead CSS rule
  removed. qa-checker term notes (DRIVE MODE, AF TARGET, ASPECT RATIO vs the terms table) left for the Application
  Map; WB codes `wbvalue` 256-259/512 to be confirmed read-only on the body. impeccable-finish-reviewer asked for full
  page captures (`.impeccable/review/`, local) and has not reviewed yet.
- Holm's review 2026-11-28: the WB preset row wraps instead of scrolling (CWB was hidden past the right edge);
  every preset shows its Kelvin under the glyph where known (manual p.58), CWB its current value over USB, the
  one-touch slots WB1-4 none (measured by the body, no Kelvin reported); the gallery QCP sample is now USB, so CWB
  takes its Kelvin in the QCP (Wi-Fi case: SCP · WHITE BALANCE · WI-FI). Drive tile: manual term "Sequential
  shooting/Self-timer" (p.57), shown short as SEQ./SELF-TIMER; AF TARGET and ASPECT RATIO kept; WB tile without
  label. EV in the QCP stays off in the M sample (p.51). Fixed Range limit (6 px) to be tested on devices.
- QCP WB entry (Holm 2026-11-28): WB is a mode of the panel, not a fifth exposure parameter. While it is open the
  WB selector (presets, CWB Kelvin scale) replaces the exposure row; the WB chip or Escape goes back to the exposure
  parameter that was active before.
- Gallery sample mode P/A/S/M (gallery only, never sent; the body's mode dial decides): settable per manual p.51
  (aperture A/M, shutter S/M, EV P/A/S, ISO all). QCP marks the others "–" (`setValues`); the SCP shows them muted
  and not operable. Tapping an SCP position opens its precision instrument beside the panel on the same value object
  (exposure scale, WB selector); tiles without a camera list in the sample say so. Wiring provisional (Application Map).
- QA 2026-11-28 (gallery, browser, no camera): Dark, Daylight, Astro Red; widths 1280, 375 (mobile preset) and 200 px;
  QCP: WB → CWB → Kelvin arrow key → Sunny gave exactly the 3 simulated camera commands (wb, kelvin, wb); 3 theme
  switches 0 commands; SCP rows equal height (compact 56–76 px, labelled 72/85 px), 12 px padding, icons 24 px;
  Fixed Range at 168 px: aperture (19 values) fixed with 6.7 px ticks, ISO (24) and the 138 px QCP fall back to
  Center Lock; no horizontal scroll. 680 unit tests OK (43 node). Not done: real camera, the live page `index.html`
  (not migrated), a count of the "33 text levels at 11 px" (the DS CSS has 2 rules at 11 px; the 33 come from the
  Figma audit), device feel on phone and watch.

**Unified Control Panel V1.1 (design handover 2026-11-28; branch `claude/ds-ucp-1-1` on top of V4.2):** design
OK only, gallery only (`/ds/gallery.html`, section "Unified Control Panel V1.1"); `index.html` not migrated. Sources:
Application Map V1.0 (Figma 74:1760), Adaptive View Architecture (34:967), Instrument Library (45:1180), Scale Layout
V2.2 (57:1312), Adaptive SCP (61:1366), Icon Audit V4.2 (66:1611); Notion design strategy and design evolution.
Replaces the V4.2 notes above where they differ (WB chip, WB selector look, separate QCP/SCP components).

- One control panel (`panel.js`, `mountControlPanel`): QCP and SCP are two levels of detail with one header
  (brand, typographic tabs QCP/SCP with an amber underline, connection), one instrument area, the QCP positions or the
  SCP overview, one Timer | Capture | Voice rail. Same ValueStates, instruments, formatting, detents and command path on both
  levels; `mountQCP`/`mountSCP` were removed. Switching level keeps the open instrument where it exists on the other
  level (QCP: one position is always open; SCP: overview alone is allowed).
- Mode-aware QCP (`qcpSlots`): positions 1–2 are the first two settable of aperture, shutter, EV; 3 ISO; 4 WB. Derived
  from capabilities (fixture `modes`, from `FEATURES`/`inMode` and manual p.51), not hard-coded per mode. E-M1:
  P = EV · free · ISO · WB; A = aperture · EV · ISO · WB; S = shutter · EV · ISO · WB; M = aperture · shutter · ISO · WB.
  The free position in P stays empty. WB sits in the row; the WB chip is gone.
- SCP roles (`valueRole`): settable, read only (value reported, set by the body in this mode: muted, opens a note),
  unknown ("?"), unavailable ("–", not operable). MODE is read only: over USB it follows the dial (`d006`); Wi-Fi can
  change it (`takemode`, tested) but the panel does not offer it yet (open question). Tapping a value or tile opens the shared instrument: exposure scales, the WB
  selector, a categorical selector (Aspect Ratio), or a note where no camera list exists (nothing invented). Same anatomy
  as the QCP (Holm 2026-11-28): the open instrument sits on top, the row under it; QCP → SCP turns the four positions
  into the five exposure values plus the tiles, the SCP overview shows at once, no "Overview" button. A second tap on
  the open item or Escape closes the instrument (focus stays on the item). Wide panel (≥ 760 px): the instrument
  stays on top, the tiles take six columns instead of four (Holm 2026-11-29: no instrument beside the overview, it
  left an empty area under it).
- WB Selector V2.0: two groups, presets (8) and custom (WB 1–4, CWB; fixture `group: "custom"`); presets 8 in a row
  while they fit, else a 4 × 2 grid; custom 5 in a row, 3 + 2 below 260 px. No ticks on categorical choices: amber
  plus a 16 px underline; no frames, no pills. Adaptive value display (`wbDisplay`): AUTO large without the AUTO glyph;
  known Kelvin = glyph + large Kelvin; unknown Kelvin (Underwater) = glyph + name; WB 1–4 = "WB" + large number; CWB =
  glyph + large Kelvin + Center Lock scale (USB), glyph + "Kelvin over USB only" on Wi-Fi. Over Wi-Fi the CWB mode
  itself is readable and settable (`wbvalue` 512 in the camera's own list, getset; not yet read back on the body), the
  Kelvin is not: CWB stays a normal, selectable option without a caption, like WB 1–4 (no placeholder;
  Holm 2026-11-28, replaces the faded "– K" tried before). The Kelvin scale sits directly under the large Kelvin
  value, above the WB choices (same order as an exposure value and its scale; Holm 2026-11-28). Kelvin captions under the
  presets where known. `wbShort` for compact places (QCP position, SCP tile).
- Aspect Ratio: categorical selector with the five original variants (Figma 24:260–280, now in `icons.svg`, 66 symbols),
  values from manual p.71 (4:3, 16:9, 3:2, 1:1, 3:4); settable over USB (REQ-F10, tested), not over Wi-Fi. USB-only
  tiles on Wi-Fi (AF mode, metering, flash, aspect, stabilizer, face priority, Focus Stacking) are not shown
  (unsupported, Theme QA V1.1).
- Adaptive Panel Switching (`views.js`): state `panel` (persisted with the view preferences, never camera state).
  Divider drag: QCP → SCP at ≥ 480 px, back below 440 px (hysteresis); release snaps to 400 / 540 / 820 px within
  48 px (QCP 400 px keeps the four positions in one row); released below 220 px, or stepped below it with the
  arrow keys, the panel closes to Full View (dimmed while dragging). Tabs size the panel to its level (`setPanel`). Phone portrait: the panel is
  pulled up from below (570 / 720 px, switch 650 / 600). Phone landscape: side split. Watch: QCP instruments only, no
  tabs, no SCP. At mount a too-small start split grows to the level's content size. All values are PROPOSALS from the
  content (open question 1).
- Global header and local panel header (Theme QA V1.1, Figma 85:2546 / masters 85:2122, 2026-11-28; replaces the
  navigation variants tried the same day, the Full | QCP | SCP bar is gone): the app frame (`mountViewShell`) has one
  global header, brand left, camera and connection ("E-M1 · USB", focus token) and the Full View toggle permanently
  top right (Fullscreen glyph 13:252; in Full View the same glyph with inward corners, `i-fullscreen-exit`, PROPOSAL,
  no Figma master). The panel's local header: QCP / SCP tabs left (amber underline), status right (the shooting mode,
  or READ ONLY without write permission). A panel outside the frame (`chrome: true`, the reference states) shows the
  global row itself. Full View: the panel steps aside, the global header stays, the browser is asked for full screen
  (Esc returns); returning restores the panel's size, level and open instrument (checked: split, SCP, ISO open, value
  unchanged, 0 commands). Full View is redefined by V1.5 (section "Capture Rail V1.4, Full View V1.5" below): header and panel step aside, five controls over the image. Clean View hides the header and keeps its return chip.
- The capture button never moves up or down (Holm 2026-11-28): the capture rail (`mountCaptureRail`, section below) is pinned to the panel's bottom edge, centred in the panel; only the content above it scrolls (checked: centred in QCP, SCP and SCP with an open instrument, desktop and phone portrait).
- Theme QA V1.1 states (Figma 83:2123): tokens `--qp-readonly` (Dark #969696, Daylight #606060, Astro #D25252,
  >= 4.5:1 on ground and surface, tested), `--qp-disabled` (#858585 / #707070 / #B84A4A: placeholders and controls
  without write permission only), `--qp-capture-disabled-fill` (Figma Capture/Disabled Fill: disabled colour, Astro
  surface). Available = text; selected = accent + underline; read only = its own token, no opacity; disabled =
  placeholder "—" (e.g. Tone); unsupported on this connection = not shown (USB-only tiles on Wi-Fi). Without write
  permission (`writable: false`, the server without `--allow-write`): READ ONLY in the local header, every value in
  the read-only token, no selection accent, instruments visible but inert, AF and Capture disabled (Full View: timer,
  capture, zoom too), Review stays. Drive selector grid (Holm 2026-11-29): every group in three columns Normal | Anti-Shock | Silent, one row per base mode (Single; Seq. H, Seq. L; Timer, Custom); Anti-Shock Sequential H does not exist on the E-M1 and stays an empty cell (`mountSelector` option `columns`, null = gap). SCP tile labels are strictly on or off (Holm 2026-11-29; was: labels only where
  the value alone is ambiguous). Open: Flash / Face Priority / Focus Stacking / S-IS all read "Off" and rely on the icon
  when labels are off (qa-checker); test the icons-only reading before 1.0. Astro Red audit in the browser: every computed colour of the frame,
  the panel and the reference states is red-dominant or black (the live image is not tinted). The twelve reference
  states (3 themes x QCP/SCP x write/read only) are in the gallery, "Theme QA V1.1", on their own sample values.
  Review-agent decisions (2026-11-29): Full View zoom depends on the connection (USB: Zoom frame AF x3-x14, a camera
  write; Wi-Fi: no such command, only the app's own screen zoom 1x/2x/4x, a view that stays usable read only); AF area
  tile is USB only; without write permission Review is off over Wi-Fi (it needs the camera's play mode) and stays on over
  USB; disabled controls carry the reason "Write is off. Start the app with --allow-write to use this."; the rotary
  crown and the wheel cannot request values without write permission. Self-timer: see "App self-timer" below (since
  2026-11-29 an app countdown, not the drive setting). `onFullView` stays a reference-only
  option (Theme QA panels outside the frame).
  Deviations: drive label stays the manual term SEQ./SELF-TIMER (Holm) where Figma writes DRIVE MODE; face and
  stacking keep FACE PRIORITY / FOCUS STACKING (manual); EV in M shows read only (E-M1, p.51) where Figma shows +0.3.
- QA 2026-11-28 (gallery, browser, no camera): P/A/S/M positions as listed; SCP roles in S (aperture read only);
  WB AUTO / Sunny / WB 2 / CWB displays; Wi-Fi CWB without Kelvin; USB-only tiles marked on Wi-Fi (qa-checker: list
  completed, aspect ratio is USB, mode note per connection); tab and resize
  switching (QCP 388 px → SCP 611 px → wide 848 px with side instrument), Full-View close, phone portrait (panel fits
  548 px without scrolling), landscape, watch; Dark and Astro Red; 0 camera commands from tabs, resizing, themes,
  device, mode and connection switches. Reviews: peer-reviewer ready after fixes (focus kept on redraw, keyboard close,
  vertical drag in grouped rows, dead CSS removed); qa-checker fixes applied. Screenshots (local):
  `out/ds-review-ucp-1-1-2026-11-28/`. Tests: 49 node, Python suite OK.
- Open for design review: exact breakpoints and snap sizes; the free QCP position in P; device layouts (portrait
  pull-up height, landscape split, watch instruments); placement of complex instruments (colour wheels, WB axes) in
  compact panels; offering the Wi-Fi mode change (`takemode`) in the panel. Merge note: `SPLIT_MIN` 0.4 → 0.3 and the
  phone-portrait rows follow `--qp-split`; shell work on other branches must take this.

**Capture Rail V1.4, Full View V1.5, Precision Selector Interaction Contract V1.0 (design handovers 2026-11-29; Figma
89:3539, 92:3832):**

- Capture Rail (`mountCaptureRail`): in QCP and SCP the rail is Timer | Capture | Voice (labelled "Coach" in portrait)
  across the panel's full width at its bottom edge, outside the scrolling instrument area, the capture button centred in
  the panel; it follows the panel width when the panel resizes. AF and Review are no longer in the rail (not in the Figma
  V1.5 rails): open question for Codex where they live. Without write permission Timer and Capture are disabled (reason
  Functions that lose their entry (HANDOVER parity table): AF halfway / take-from-halfway and click-focus, Review / playback entry, last-picture view and fast picture after a shot, erase, Save-to and in-app HSL (all reached through Review / playback). Before the design branch is wired to the page these need a home; Playback must stay reachable.
  title), Voice stays (it is not a camera write). The live view uses the full height beside the panel; phone portrait:
  the rail sits at the bottom of the instrument panel; the watch is unchanged.
- Full View V1.5 (`mountFullControls`): exactly five permanent controls: mode indicator top left (read only over USB,
  tapping it over Wi-Fi with write permission opens the Shooting Mode Selector in the SCP), the Full View toggle top
  right (exit glyph), Self-timer | Shutter | Voice as single round overlays at the bottom centre. No rail, header,
  connection or transport display, no zoom display, no labels, no panel navigation. Zoom by gesture (wheel, pinch) and its
  value only while interacting ("AF zoom · 3×" over USB, a camera write; "Preview zoom · 2×" over Wi-Fi, the app's screen
  zoom, a view).
- One drive parameter: single, sequential and self-timer are members of the camera's `drivemode` list (grouped
  Single / Sequential / Self-timer; fixture `drive`, equal to the body's own list, tested). The camera self-timers
  stay in the drive selector. **App self-timer (Holm 2026-11-29, replaces the shared drive timer):** the rail and Full
  View Timer is the app countdown of `main` (Off -> 2 s -> 12 s -> Off, `createAppTimer`): a tap on Capture counts
  down (seconds in the capture disk), then shoots; the next tap cancels. It writes nothing to the camera, works the
  same over USB and Wi-Fi, is hidden in movie and locked (disabled with the reason) while the drive is a camera
  self-timer, so two delays never run one after the other. **Record mode (Holm 2026-11-29):** the footer's left text is
  a button over USB in P/A/S/M (as on main) that opens a selector grid JPEG / JPEG + RAW / RAW x LF | LN | MN | SN
  with the camera codes (USB `d00d`, p.72; fixture `record`); in iAUTO / ART / movie it is
  not shown. The manual lists Self-timer 12 SEC, 2 SEC and Custom (p.57); over USB (d009, kind bits 4 = 12 s, 5 = 2 s, 6 = Custom, rw per the control matrix, no recorded write test) the groups must be built from the camera's own enum, over Wi-Fi the list has only selftimer and customselftimer (no 2 s; the delay of plain selftimer is not read, camera test open). The Wi-Fi list in the fixture is not the USB list. No steps are invented. Rule for the wiring: under Focus Stacking and in movie the drive setting is hidden on the real page; the app timer is hidden in movie (as on main) and stays usable under Focus Stacking (it does not touch the drive); the real page keeps main's status texts (`timer.running`, `timer.cancelled`) and cancels a countdown on disconnect; in BULB / LIVE TIME / LIVECOMP the manual limits sequential and self-timer: not handled yet.
- Codex review decisions 2026-11-29 (`codex-ds-rail-review-decisions-2026-11-29.md`), built: (1) discrete option selectors: a
  different option applies and the selector stays open; a tap (or Enter / Space) on the confirmed active option closes
  without another write, not while a wish is pending; scales and wheels stay open; Esc or the Back x (SCP, top left of the
  instrument) returns without undo; the shooting mode selector applies and closes on one tap. (2) Watch: swipe in the top
  strip between Full and Instrument, two dots, x back to Full, crown by `crownTarget`. (3) Anti-Shock / Silent Timer and
  Custom icons are Figma masters 111:4758-111:4791. (4) App timer states: the chosen duration breathes in the shutter
  (steady under Reduce Motion), Off shows the plain shutter, running shows the countdown, a tap cancels and keeps the
  duration, a camera self-timer in the drive locks it. (6) Partial Color: under the ART filter list an angular ring of
  the camera's 18 steps (`colorphase` step0-17, names from main), choice only, name in the centre. (7) Record mode:
  USB editable selector, Wi-Fi a muted read-only "\u2014" (a deliberate exception to "hide what the connection cannot do": the camera reports no record mode over Wi-Fi). Partial Color ring: ART + Partial Color over Wi-Fi only here; the ring for Picture Mode Partial Color in P/A/S/M (main shows it there) and the USB ring (modified firmware, `d0b3`) are not designed yet; a tap on the confirmed Partial Color keeps the instrument open so the ring stays reachable. The crown goes to the Partial Color ring while that filter is the confirmed one. Timer display: see Timer feedback. Off labels decided (Codex review 06, Holm confirmed 2026-11-29): labels On shows the captions, Off hides them and keeps icon and current value; "Off" as a value means the function is off, with captions on or off; disabled and read-only stay separate; the full accessible name stays (aria-label "Parameter: value"); toggling labels changes no camera value. This is what the gallery already does.
- Timer feedback (Figma 111:4578 "Timer feedback and lock", Codex; Holm 2026-11-29): the Timer stays a toggle beside the
  shutter (Off -> 2 s -> 12 s -> Off) and the shutter controls it. Everywhere as on the watch: the Timer button shows the
  stopwatch glyph when Off and "2s" / "12s" in its place when set; the shutter shows nothing when Off, "2" / "12" when set
  (breathing, steady under Reduce Motion) and the countdown while running. One status line under the shutter in the rail's
  label row: "Tap shutter to start", "Tap shutter to cancel", "Cancelled · 12 s armed" (2.5 s), "App timer locked"
  (a camera self-timer is the drive; the shutter stays available); empty when Off, hidden on the watch.
- Watch (Holm 2026-11-29): the setting screen is frameless and full screen (no app header, no panel frame or side padding), so the value and its scale show at once and the positions row is the only part that scrolls; no Full View toggle (header and Full View); the watch changes its states by its own gesture
  (open, Codex): until it exists the watch cannot leave Full View or reach mode, ISO and WB from the UI (the gallery's view buttons and the audit enter the panel screen through the store); not final for main without it. Rail and Full View: Timer | Capture | Voice grouped at the centre without labels; a set timer shows
  its seconds ("2 s", "12 s", the countdown) in place of the glyph, left of the shutter.
- **Adapter (wiring steps 1-2, Holm 2026-11-29; `ds/adapter.js`, tests `tests/ds/adapter.test.mjs`):** the design reads
  capabilities from the server's `/api/props` shape (`key -> {value, writable, enum, names?}`, same on both connections)
  instead of hand-written lists. USB values are numeric codes with `names`, Wi-Fi values are strings without: the design
  keys on the LABEL ("Silent Sequential H"), sends the raw code back. `driveModel` builds the Normal | Anti-Shock | Silent
  grid and the camera timer set from the connection's own drive list (USB sample: the pattern-derived 17 values, not read
  from a camera), `pictureModel` / `artModel` likewise, `settable(props)` gives the design keys the mode rules and the
  camera's `writable` flag allow, `shutterStops` drops BULB / LIVE TIME / LIVECOMP outside M (principle 7). `SHOW` is the
  page's `FEATURES.show` ported; a test evaluates the page's own FEATURES over every mode, movie sub-mode, Focus Stacking,
  picture mode and card state (about 34,000 comparisons) so the two cannot drift. Colour-ring rules are not compared until the
  branch is rebased on `main`. Over USB iAUTO and ART read as P (`d006`), so the gallery's USB + iAUTO / ART states follow P.
  Fixtures: `ds/fixtures/props-wifi.json` (from `camera/desclist.xml`), `props-usb.json` (shape from `usb_camera.py`).
- Picture Mode (Holm 2026-11-29): the SCP Picture Mode tile (P/A/S/M, hidden in iAUTO / movie, replaced by the ART filter in ART)
  opens a selector with the camera's `colortone` list: i-Enhance, Vivid, Natural, Muted, Portrait, Monotone, Custom,
  e-Portrait, Underwater, Color Creator, then the 14 art filters (ART 1-14, as on main; grid 5 columns, 3 when narrow). Icons:
  Figma masters 24:120-24:139 (the list position as a glyph), Monotone and Color Creator existing, art filters 24:156-24:208;
  **no master for e-Portrait and Underwater** (text only, asked of Codex; Underwater is camera-listed but not in the manual's Picture Mode table, p.70). The lists follow the camera's live enum (with Focus Stacking On it shrinks to 9 picture modes, no art filters); the gallery sample does not show that; read-only camera check: `colortone` desc (Wi-Fi) / `d010` enum (USB) with Focus Stacking Off and On. Wi-Fi and USB (`d010`) both; with Focus Stacking On
  the camera offers only 9 picture modes (no art filters), not modelled. Partial Color as a picture mode shows a colour ring
  on main: not designed. The sub-settings of a picture mode (Contrast, Sharpness, Color Creator ring, Monotone filter) are not
  part of this selector.
- ART filter (Holm 2026-11-29): in ART the QCP position 1 is the ART filter selector (Figma QCP contract, position 2
  free, then ISO and WB) and the SCP Picture Mode tile becomes ART FILTER with the chosen filter's icon. 15 options from
  the camera's Wi-Fi `artfilter` list (ART 1-14 and ART BKT, names as on main), icons Figma 24:156-24:208 and 24:108
  ("ART" + the camera's number), grid 5 x 3 (3 columns when narrow), the filter name under each icon and as the big
  value. Over USB the art filters sit in `d010`, but the camera reports ART as P over USB (`d006`), so the ART filter is Wi-Fi only in practice (read only on USB in the gallery). Open (qa-checker): the Partial Color colour ring (`colorphase`, main shows it for ART + Partial Color, manual p.45/p.70) has no design yet; EV is settable in ART on main and stays reachable in the SCP only (Figma QCP contract).
- Shooting Mode Selector V1.0 (Figma 92:3832): reduced to the Aspect Ratio pattern (Holm 2026-11-29): the same Precision
  Selector (big mode, seven text options in one row, 4 + 3 when narrow), a tap switches over Wi-Fi (no candidate, no
  Apply / Cancel, no extra note), requested / pending / confirmed like every value; a refused request returns to the
  current mode. Where it cannot be set (USB: physical dial; no write permission) the instrument is the mode and one note
  line, like the USB connection note ("Set on the camera mode dial", over USB in P: "... iAUTO / ART / SCN / PHOTO STORY
  may read as P"). The wish is a camera write; positions and tiles are recomputed from the new mode. A tap on the current mode sends nothing.
  QCP contract (capability-gated, derived from `FEATURES`): P: EV · — · ISO · WB; A: aperture · EV · ISO · WB; S:
  shutter · EV · ISO · WB; M: aperture · shutter · ISO · WB; iAUTO: none; ART: ART filter slot (empty until the
  mapping is validated) · — · ISO · WB (EV is settable in ART per `FEATURES` and stays in the SCP); Movie: WB only (ISO in movie M not verified).
- Selector contract: categorical parameters open the one shared Precision Selector (no dropdowns, no ticks, direct
  selection, amber + underline, grouped grid or scroll, 44 px targets); tiles with a mapped camera list use it (drive,
  metering ESP / Center / Spot / Spot HI, image stabilizer Off / S-IS1-3 / AUTO, aspect ratio, white balance); tiles
  without a verified list (AF mode, AF target, flash, picture mode, face priority, Focus Stacking) say so instead of
  guessing values. Opening, switching, resizing or theming sends no command.

**Adaptive Component Sizing V1.0 and Layout & Collision QA (design handovers 2026-11-29; Figma 106:4424):**

- Density from the panel's available width AND height, not the device type (`densityFor`, `syncDensity` in `panel.js`):
  `watch` at width <= 240 px; `compact` at width <= 340 px or when a height-constrained panel is lower than the level's
  desktop need (QCP 560 px, SCP 800 px; measured natural heights with the default instrument: QCP 541 px); `desktop`
  otherwise; 16 px hysteresis. The density never depends on the open instrument (a tall instrument such as White Balance
  scrolls in its area): earlier it did and the whole panel jumped between 80 and 48 px when another instrument opened
  (Holm's review). One dominant-value role for every instrument (scale value, selector value, mode): Display XL. The panel root carries
  `data-density`; no global scale transform; hit areas never below 44 px (scale ticks are stops, not buttons, and are excluded from that check; the scale itself is the 50 to 88 px high drag target).
- Semantic size tokens per density (`tokens.css`, remapping the existing type roles): dominant value 80 / 48 / 32 px
  (Display XL role -> Display M role), compact values 32 -> 24, parameter value 24, selector glyph frame 40 / 32 / 24
  (`--qp-selector-icon`), scale 88 / 56 / 50 px high with major tick 22 -> 16 / 12 (`--qp-scale-h`, `--qp-tick-*`,
  `--qp-label-top`), capture button 76 / 60 / 52, rail 88 / 64 / 56 (`--qp-rail-h`), instrument spacing 12 / 8 / 6
  (`--qp-gap-i`), panel padding 22 x 24 -> 10 x 14. In compact the QCP's instrument label (it repeats the selected
  position) is dropped: spacing and redundant labels give way before anything else.
- Portrait sizes follow the compact content: QCP 380 px (was 570), SCP 600 px (was 720), switch 490 / 440. At a 390 x 800
  phone frame the image keeps about 48 % of the frame without scrolling the QCP; Figma's 55 % working target needs the
  instrument area to scroll (allowed) or a smaller QCP: open question for Codex. The panel never gets narrower or lower
  than the close line (220 px) whatever the split and the frame size are (the layout clamps; the store's split and the
  divider's aria value keep the unclamped value).
- Layout & Collision QA (`ds/audit.js`, gallery "Run layout audit", `window.__runMatrix`, `window.__sweep`): DOM geometry
  of everything shown: text overlap (line boxes), text cut by a non-scrolling clipper, touch targets under 44 px, text
  under 11 px, controls whose centre is hit by another element, short labels that wrap, text outside the frame. Text
  scrolled out of the instrument area or off a Center Lock strip is not on screen and not judged. Runs: 3 themes x
  desktop / phone portrait / phone landscape / watch x USB and Wi-Fi x modes (M, ART, movie, iAUTO, P) x every QCP position
  and every SCP value and tile (about 550 contexts per run) plus the twelve reference states, the colour wheels, the
  relative control and the WB axes, plus continuous resize sweeps of the split (0.8 to 0.3 in 0.02 steps, QCP, SCP and
  SCP with an open instrument, desktop, landscape and portrait, 375 steps). Result after the fixes: 0 findings.
- Fixes it drove: scale labels are only offered while they lie completely inside the scale window (no half-cut label at
  the edge); tabs and exposure items keep a 44 px wide target; grouped selectors use 56 px cells (drive groups) and
  WB presets run 8 / 4 + 4 / 3 + 3 + 2 by width; the Full View toggle no longer shrinks; the watch instrument screen keeps
  its scrolling column; the connection status never wraps; the minimum panel size is enforced against the split.
  Known and accepted: while the scale strip animates (120 ms) a label can be half cut for an instant, and gallery chrome
  (the sticky bar) can cover the frame when the page is scrolled: both are not product defects. Not tested: real devices,
  safe areas and orientation change on hardware, long Kelvin values beyond the 56-value list.

**Precision Value Formatting V1.0 (2026-11-28, system wide):** minus marks a reduction (real minus "−"), plus an
increase, 0 the neutral start value (never "±"), an em dash "—" an unknown or unavailable value. Sign and digits share
one weight; tabular figures. Examples: Color Profile −3 / 0 / +3, Saturation and Monochrome strength −2 / 0 / +2, EV
−0.3 / 0.0 / +0.3, Contrast −1 / 0 / +1, Sharpness −2 / 0 / +2, WB correction −3 / 0 / +3. Hue indices and categorical
colour filters keep their own semantics. Code: `signed()`, `UNKNOWN` (`precision.js`), used by `formatValue` (EV),
the colour wheels and every placeholder in the panel (the SCP no longer shows "?" or "–").

**Capability notes (E-M1 Mark I, fw 4.6):** Color Creator is a picture mode of the body; with the stock firmware
hue/saturation have no USB or Wi-Fi property (firmware study 2026-11-24), Kamera 2 (patched `E1099999_pc.BIN`) has
USB `d0b4`/`d0b5`; Color Profile and the Monochrome filter strength are PEN-F
functions and would be computed by the app (software HSL), never written to the camera.

## Contextual Precision Controls (branch `claude/ds-precision-controls`, 2026-11-30)

Brief: "OMCAP - Contextual Precision Controls im SCP" (pasted 2026-11-30). Principle **Select -> Reveal -> Adjust**. Gallery only
(`index.html` not migrated); no camera test.

- **One container.** `mountControlPanel` is the Contextual Precision Control Container: one instrument area for scales, selectors and
  wheels, one state, one command path (`onRequest`). No second system; the wheels are the existing `mountColorRing` (V9.1), unchanged.
- **Declarative mapping** in `ds/controls.js` (pure, tested): Picture Mode / ART label -> wheel (`Partial Color` -> Partial Color wheel,
  `Color Creator` -> Color Creator wheel, `Monotone` -> Monochrome wheel), tile `colorprofile` -> Color Profile wheel V9. Everything else
  (aperture, shutter, ISO, EV, WB, other picture modes) keeps its scale or selector.
- **Capability gated.** A wheel is offered only where the host passes the capability (`wheels.partcolor | creator | mono | profile`).
  Where the body or connection has none, the instrument area shows the wheel's title and one note (never a dead wheel).
- **Behaviour (revised 2026-11-30, brief "Picture Mode Selector: Layout-Korrektur", variant "Mittelweg" under test).** Picture Mode and ART
  show a horizontal **Center Lock selector** (`mountSelector(..., {centerLock: true})`: the chosen mode in the middle, neighbours visible and
  fading, swipe, scroll, tap, arrow keys; a swipe sends one request when it comes to rest) and, **directly under it**, the wheel of the
  mode the camera confirmed. The selector stays, so the mode can change at any time; no confirm step, no opening button for the wheel.
  Modes without a wheel show nothing under the selector (no placeholder); a wheel the body does not offer shows one note.
- **One layout rule for every SCP tile (to be tested):** the instrument stays on top (as for scales, WB, Aspect, Drive); while a tile's
  instrument is open the tile grid shrinks to that one tile as its header, the exposure row stays; tapping the tile closes and brings the
  grid back. The variant "selector below the tile grid" was built first and dropped: small panels scroll the selector out of view, the
  position depends on the grid height, and it would be the only instrument not on top. If the Mittelweg fails the test, go back to the plain
  "instrument on top, full grid below" rule.
- **Wheels.** Partial Color: angle only, 18 camera steps (`colorphase`), no saturation, I/II/III stay separate effect parameters (not
  mapped). Color Creator: angle = hue (30), radius = saturation (-4..+3), two camera values (`colorcreatorhue`, `colorcreatorsat`),
  neutral position not invented (the ring shows what the camera reports). B&W Filter (E-M1 manual p.80; "Monotone" is the picture mode): filter ring (N, Y, O, R, G); strength only where
  the body reports it (E-M1: none). Color Profile: 12 colours, +-5, computed by the app on captured files (no camera write).
- **Themes.** Same components in Dark, Daylight, Astro Red; in Astro Red the segments are red and identified by index / hue number /
  filter initial (existing V9.1 rule).
- **Gallery.** QA control "Sample body": E-M1 as tested (fixtures: Partial Color over Wi-Fi only), Camera 2 (patched USB: Partial Color
  and Color Creator), Simulated body (adds B&W filter and strength, which no E-M1 has). Screenshots (local): `out/ds-precision-controls-2026-11-30/`.

## Incumbent design (0.4.0 – 0.8.x, still implemented)

Everything below describes the page as built today and stays binding until a migration step replaces it.

## Task-led redesign prototype

The 2026 redesign keeps the camera terminology and the live-view-first principle, but replaces the
long control stack with four task groups inspired by the current OM SYSTEM menu hierarchy:

1. **Camera** — shooting mode and exposure values.
2. **Focus** — AF Area, AF target visibility and manual-focus drive.
3. **Tools** — movie, time lapse, bracketing and long exposure.
4. **Files** — transfer settings and playback.

The shutter and self-timer remain visible in every group. Desktop uses a compact control rail beside
the image. Mobile turns the group selector into bottom navigation and keeps capture directly above it.
The Apple Watch-sized companion intentionally exposes only the live frame, the three most important
shooting values, autofocus and shutter release.

Typography now has explicit display, title, heading, body, metadata, label and camera-value levels.
Camera values retain IBM Plex Mono; navigation and explanatory text retain Inter/system UI.

### Manual-led fast workflow

The E-M1 manual establishes a mode-dependent control hierarchy rather than a flat settings grid:

- **P:** the camera balances shutter and aperture; exposure compensation is the immediate adjustment
  (manual pp. 38, 51).
- **A:** aperture is primary and the camera selects shutter speed (manual p. 39).
- **S:** shutter speed is primary and the camera selects aperture (manual p. 40).
- **M:** shutter speed and aperture are both primary; exposure compensation is unavailable
  (manual pp. 41, 51).
- **Movie:** P/A/S/M movie exposure is selected before recording; exposure values cannot be changed
  while recording (manual p. 71).
- **Focus:** the AF target is selected directly in the frame; AF Area changes the target-selection
  strategy rather than the shooting workflow (manual pp. 54–56).

The interface therefore shows only the mode-relevant exposure controls plus ISO and white balance by
default. Drive, color, metering, record mode and other Super Control Panel settings remain available
behind **All settings**. Navigation uses the user tasks **Shoot, Focus, Sequence, Review** rather than
camera implementation categories.

The **Sequence** navigation icon follows the E-M1 Sequential H/L symbol: stacked image frames with
motion lines on the left (manual p. 57). The H/L speed suffix is omitted because the tab also contains
bracketing, time lapse and movie sequences.

Playback icons follow the E-M1 touch UI (manual p. 34): Index is a framed thumbnail matrix, Calendar
adds a clock/date badge to that matrix, and Full-picture/close-up uses an image frame with the manual's
zoom marker.

On mobile, live-view size is automatic rather than another shooting control. The app starts at the
smallest stream that still covers the physical display resolution, up to 1280×960, then steps down
when a rolling five-second sample falls below 12 complete fps, exceeds 18% damaged frames, or stalls.
It never adapts while the camera is intentionally busy focusing, shooting, recording or indexing.
Desktop keeps the explicit size selector for monitoring and focus-check workflows.

## Principles

1. **Live view is the hero.** It takes the left/centre of the screen at 4:3; panels sit beside it on the
   computer and around it on the phone, never on top by default.
2. **The 9×9 AF grid is never covered.** Chips (status, histogram, last shot) sit at the edges of the
   image, outside the area most people tap.
3. **One bright control:** *Take picture*. Everything else is quiet.
4. **Values read like the camera:** a value strip under the image (mode, shutter speed, aperture,
   exposure compensation, ISO, white balance) in a monospaced font, and value tiles in the
   *LV super control panel*.
5. **Colour has meaning:** amber = selected or working, green = in focus / connected,
   red = recording or turning the camera off. Nothing else is coloured.
6. **Hide what the connection cannot do** (maintainer decision 2026-11-11): USB-only functions do not
   appear over Wi-Fi and vice versa, so the screen stays calm. Only missing write permission is shown
   as disabled with a reason ("Write is off …").
7. **Show a control only in the shooting modes where the camera lets you select it** (maintainer decision
   2026-11-12), following the manual's per-mode logic: e.g. BULB / LIVE TIME / LIVECOMP only in M, Art filter
   only in ART, AE BKT not in M. Over USB the modes iAUTO, ART, SCN and PHOTO STORY read as P and are treated as P.
   Where the manual is unclear or wrong, the camera decides: test it and record the result (maintainer, 2026-11-12).
8. **Handle the picture the way people do today, not the way the camera did in 2013** (maintainer decision
   2026-11-18). Zoom and drag follow the habits of current photo apps, maps and the iOS Camera app; the old
   flow of the camera and of Olympus/OM Capture (button for the zoom frame, arrow keys, ratio list, frame
   jumps) is deliberately overwritten. The camera's own functions stay the engine underneath – the app gives
   the E-M1 a modern touch, a "rebirth", without changing what the camera does.

## Zoom and drag (USB, REQ-F54) – modern handling on top of Zoom frame AF

The engine is the camera's Zoom frame AF/zoom AF (E-M1 manual p.56, ×3/×5/×7/×10/×14): a sharp crop from the
sensor, not an enlarged screen picture. The handling on top follows today's habits:

| Habit (today) | In the app | Instead of (old flow) |
|---|---|---|
| The point under the finger/pointer stays put while zooming | Wheel, trackpad and pinch zoom about the pointer; continuous while the gesture runs, snaps to the camera's next ratio at rest | Zoom button → zoom frame → ratio list, always about the frame |
| Grab the picture and move it | Drag moves the picture directly, without delay; the sharp crop moves over the last normal frame, so there are never black edges | Four arrow keys, one step per press |
| Where am I? | Overview map bottom left: whole picture, visible view, camera crop; click or drag in the map moves the view | No overview while magnified |
| Tap = act | A click in the zoomed view focuses (half press, no shot) | Separate AF button |
| Nothing flickers | One camera command only at rest (after the pointer is up / the wheel has stopped); the old crop keeps flowing until the new one is recognised in the picture; normal frames never show while zoomed; the view then glides to where the camera really is | Picture blanks or jumps on every frame move |

Rules learned on the camera (2026-11-16/18, maintainer's local research notes): the crop is exactly
1/ratio; the point (`0x9483`) is in the grid of the current live view size, with x landing 1.135× as far from
the centre as sent; the crop centre stays inside [0.1+0.5/r, 0.9−0.5/r]; a ratio change while zoomed goes
`d04b` off → `d0cf` → point → on; the live view lags 1–5 frames behind a switch, so the page recognises the new
crop by picture, not by time. One page drives the zoom; other open pages follow without sending.

Arrow buttons stay as a keyboard path (accessibility). Wi-Fi has no Zoom frame AF command; there the app keeps
its own screen zoom (REQ-F55) with the same handling and no camera command: wheel/pinch zoom continuously about
the pointer (1×–4×, the live view is at most 1280×960), drag pans inside the picture, the 1×/2×/4× buttons stay
and light up on a match, the overview map shows the current live frame and the visible view, and a click without
drag picks the AF target at that picture point, also while zoomed. On the phone the live view size goes up
while the zoom rests above 1.5× (1024×768 up to 2.5×, 1280×960 above) and returns to the adaptive size at 1×;
if the sharp size is too slow the app falls back and uses it only for focusing ("sharp on focus").

**Why it matters beyond comfort:** this precise, calm zoom is the base of the **Star AF aid (REQ-F24)** –
measuring star size/sharpness in the magnified sensor crop and focusing with the focus ring or the focus drive
(`0x9487`) needs a steady, sharp, correctly placed crop at ×10/×14. This zoom is the base for REQ-F24.

## Live view and shutter always together

The live view and *Take picture* are visible at the same time on every screen size, without scrolling:
- **Wide (> 1100 px):** the page fits the window; only the right column scrolls, and the shutter block
  sticks inside it (top and bottom). The live view box is limited by the window height.
- **Narrow, tablet, phone portrait (≤ 1100 px):** the live view sticks to the top (max. 45 % of the
  height), the shutter block is a bar fixed at the bottom, the panels scroll in between.
- **Phone landscape (≤ 520 px high):** three columns, nothing sticky.
- The live view box always stays exactly 4:3 (width derived from the available height), so the AF grid
  lies on the picture.

## Screen layout (computer)

| Area | Content |
|---|---|
| Header | App name, connection chip (E-M1 · Wi-Fi/USB), *Write enabled* chip, lens, battery (USB), card space, Playback, On the computer, Disconnect, Turn off camera (Wi-Fi) |
| Live view | Image, AF grid, Displayed Grid, Histogram, Highlight&Shadow, Peaking, focus status chip, self-timer countdown, last shot, value strip |
| Under the image | Zoom: over USB 1×/×3–×14 (camera Zoom frame AF, see "Zoom and drag"), over Wi-Fi smooth view zoom 1×–4× with buttons 1×/2×/4× (app only, see "Zoom and drag"), Size (Wi-Fi; USB only with libgphoto2 2.5.34.1 or later), live view aids as toggles, Second monitor, Webcam (OBS), Stop live view; one status line |
| Right column (340 px) | LV super control panel: shooting mode, value tiles; AF target (USB); read-only settings line; Movie and Shooting options; Self-timer; Press halfway + Take picture; Save to |

States: live view off, focusing (amber field), in focus (green field), self-timer running,
recording a movie, read only, Wi-Fi drop-out (last good frame kept, "No signal for N s").

## Phone layouts (redesign)

- **Landscape:** values on the left rail, image in the middle, shutter column on the right
  (LV super control panel, self-timer, Take picture 76 px, Press halfway, last shot).
- **Portrait:** header, image (full width), value chips, one value editor (scale), self-timer,
  LV super control panel button; bottom row last shot · Take picture 84 px · Press halfway.

## Playback and picture info

**Review & Playback V0.3 decisions (Codex `codex-review-playback-entscheidungen-2026-11-29.md`, approved by Holm 2026-11-29; design only, implementation and merge need their own approval):**
1. Review is a global mode on equal footing with Capture, entered from the global header with the canonical Review icon (Figma 13:239); the Capture Rail stays Timer | Capture | Voice; Review has its own contextual Action Rail; Full View gets no extra navigation.
2. Terms in the UI: **Delete** and **Index**; "Erase" and "Index display" only for manual and protocol references.
3. Rating in 1.0: local, 0-5, separate from camera state, keyed by a persistent shot ID with RAW and JPEG grouped; XMP only as an explicit non-destructive export after a Lightroom check of rating import and the RAW + JPEG pair; originals and the card untouched.
4. Capabilities: Protect only as read-only status where reliable readback is shown (otherwise no status, never imply "unlocked"); no Protect / Unlock action; no Delete over Wi-Fi; Share Order only where the connection reports that operation; the histogram is labelled **From preview**.
5. Order: design baseline in the gallery first (Review icons and tokens, the global entry, a state study), then P0 page logic on an agreed branch from `main` (Grid Cycle, anchor retention, selection sweep and desktop modifiers, Index Details).

**Design baseline built (gallery, `claude/ds-review-base`):** 25 Review masters in `ds/icons.svg` (Calendar, Index 2×2 / 3×3 / 5×5,
Protect, Unlocked, Delete, Transfer, Share, Share Order, Filter, Rating unrated / rated, Selection off / on, Light Box, Sync Zoom, Hotfolder,
Downloaded, Review Status pending / failed / read-only / unknown / disabled; Review 13:239 is the existing `i-review`); tokens
`--qp-review-mark` / `--qp-review-check` (Dark and Daylight #D4AA62 / #141414, Astro Red #FF7777 / #080000; Selected and Rated share
them, apart from the UI accent); the global Review entry in the app header (store `mode` capture / review, a view change only, Full
View toggle hidden in Review); `ds/review.js` state study: grid cycle Calendar -> 5×5 -> 3×3 -> 2×2 by one tap (the icon shows the
current level), INFO Full <-> Details (5×5: compact format R+J / RAW / JPG under the image where the cell is wide enough; 3×3 and 2×2: file
name and "RAW + JPEG", aspect only at 2×2 and when not 4:3; no INFO in the Calendar, which is the same in both),
Select / Done (selection marks only while selecting), marks Protect TL (only a confirmed protect; no readback = nothing, never
"unlocked"), Selection TR, Rating BR (star + number, only when rated), action bar Share / Rating / Delete (USB only) / Download,
disabled without a selection, state legend (pending, failed, read-only, unknown, disabled, downloaded, histogram "From preview").
Pinch (from the 0.8.1 page): two fingers (touch events) or a trackpad pinch (ctrl + wheel) scale the grid around the point
between them and settle on the nearest level (spread = bigger images; pinching in beyond 5×5 opens the Calendar, spreading the
Calendar opens 5×5; `pinchTarget`), keeping the image under that point in view; the selection stays across levels; Reduce Motion
skips the live scaling. The Review bar sticks to the top, the action bar to the bottom (Holm). Single Frame: a tap on a tile (not selecting) opens it;
the image takes the largest area, aspect kept; swipe sideways or the arrow keys go to the neighbour; INFO adds the shooting
data and the histogram labelled "From preview" (below in portrait, beside the image when the surface is at least 760 px wide);
In Review the header's global button shows the camera (Icon / Capture) and leads back to Capture; the header stays visible in Review
even when Capture is in Full View. Single Frame has no Index symbol (Holm): a typographic "Index", Esc or pinching in go back to the level it came from; the actions apply to this shot.
Single Frame from anywhere: a tap on a tile in the Index or on a day's picture in the Calendar (a tap on the date opens that day in the
Index). The Calendar and the Index run through all months with shots, one below the other under month headings (scroll); in the
Calendar the shot count sits on a small dark box (ground token) over the day's picture so it reads on any image (Holm). Watch Review (Holm 2026-11-29): the Single Frame only, starting at the newest shot,
with minimal details (position and the compact format), no bars, no INFO, no action bar; swipe to the neighbour; the watch pager
gets a third page Review (Full | Instrument | Review: swipe in the top strip, no dots (Holm), x back to Full); Codex' two-page watch
decision is extended by this page, to confirm in Figma. Sample shots only; nothing reaches a camera.
Review gate (peer-reviewer + qa-checker 2026-11-29): Protect marks need a proven readback per connection (`protectReadback`,
false by default; Wi-Fi has no Protect CGI, the USB ObjectInfo ProtectionStatus is unverified; the gallery shows the mark over USB
only as a sample). The **Unlocked** master is reserved and never used (no Unlock action, never imply "unlocked"). **Share** in the
action bar is the computer's own share sheet (app-side, both connections), not the camera's Share Order (Wi-Fi only, shown only
where the connection reports it). Delete in Single Frame, when built, goes through the same confirm bar with the file count
(JPG + ORF) as the Index. Single Frame details list only the values the source reports (no defaults). The watch keeps its place
on Esc / pinch (it has no Index); the pager dots stay as invisible keyboard-only tabs. The grid order Calendar -> 5×5 -> 3×3 -> 2×2
is the app's one-tap cycle; the camera offers 4, 9-100 frames and Calendar through Index display Settings (E-M1 manual p.110), so no
level is invented (100 is left out).
Selection sweep and desktop modifiers (P0, Soll-Ist §6; `sweepRange`): in Select a drag that starts on a tile selects the
range in Index order from that tile to the one under the pointer, all with the opposite of the first tile's state (sweeping back
shrinks it); mouse / pen after 6 px, touch only when the first move is sideways (vertical scrolls, the body is `pan-y` while
selecting; a second finger hands over to the pinch); near the top / bottom edge the surface scrolls along; the release does not
toggle again. Shift + click selects the range from the last touched tile, Cmd + click (Ctrl + click off macOS, where Ctrl + click is the context menu) toggles one; either starts Select.
While selecting the bar shows "n selected".
Single Frame navigation and zoom (Holm 2026-11-29: shot to shot by swipe or chevrons at the sides): a sideways swipe at Fit, the
arrow keys and the chevrons at the left / right edge of the image (previous / next, disabled at the first / last shot; PROPOSAL
icons `chevron-left` / `chevron-right`, no Figma master yet; none on the watch, swipe only) go to the neighbour and reset the zoom.
Zoom is modelled on the camera's close-up playback (E-M1 manual p.32 / p.63: still images only, 2× to 14× in steps, arrow pad scrolls) but is the app's view zoom: a video shot has no zoom; the app zooms steplessly
from Fit to 14× (`zoomAt`, `clampPan`, the image always covers the frame): pinch (touch, or trackpad pinch) around the point between
the fingers, double tap / double click Fit <-> 2×, `+` / `-` / `0` keys; zoomed, one finger / mouse drag, the wheel and the arrow
keys pan, the chevrons hide, the bar shows "n / N · z×"; Esc leaves the zoom first, then the Single Frame; pinching in at Fit
(below 0.8) goes back to the Index, a lighter pinch below Fit springs back. No zoom on the watch. Sample only, no camera. When wired the source is a thumbnail or screennail, not the camera's full-resolution file: load the full image on the first zoom, or cap the zoom at the source and mark it "From preview" like the histogram.
Filter panel (P1, Soll-Ist §6; `filterShots`, client side, sends nothing): the Filter button in the Review bar opens chips under it
and shows how many criteria are active. Format RAW / JPEG / Video (any of them; a RAW + JPEG shot matches both), Status: Rated
(app-local rating, tooltip says so), Not downloaded (no confirmed local copy; unknown counts as not downloaded), Protected (only
where Protect readback is proven; the gallery sample shows it over USB, real wiring stays off until the read-only USB ObjectInfo test passes) and Share Order (only where the connection reports it per shot; Wi-Fi in the gallery
sample). A criterion the connection cannot confirm is not offered and never filters. Index, Calendar and the Single Frame
neighbours follow the filter; a selection never keeps shots the filter hides (actions cannot reach them); no match shows
"No shots match the filter."; "n of N shots" and Clear sit at the bottom; the watch has no filter and ignores one set elsewhere (switching to the watch clears it). Delete (USB only), when built, names shots and files in its confirm bar ("3 shots, 5 files") even with a format filter active, because it removes the JPG and the ORF of a shot together. Share Order stays a camera
mode on the Wi-Fi page (list, Reset); this filter only narrows the view.
Not yet designed, kept from main (0.8.1) until they are (Design check 2026-11-29, qa-checker): Calendar details, light box; Index
sizes S/M/L (superseded by the grid cycle, not carried over); movie length badge and movie playback (player, play control, length);
the one-line EXIF on thumbnails (the Single Frame INFO has the shooting data); Overall-display extras on main (AF target, focus
distance and depth of field REQ-F75, "Overlay on live view"); Delete confirm bar (names shots and files, protected pictures are
refused by the camera) and its USB-only wiring; Share Order list / Reset (stays on the Wi-Fi page); Open in OM Workspace; HSL
profiles on a picture (before / after); download progress (the study has only the "Downloaded" state).
Wiring requirements the study cannot show (for the P0 brief on a branch from `main`): (1) entering Review is more than a view
change on the page: over Wi-Fi it needs the `play` switch (`switch_cammode`, get_screennail / get_resizeimg only work there) and
leaving it the `rec` switch with the live view size re-applied; over USB live view stops and restarts; the camera calls need
write permission and Holm's OK on the camera (hard rules 2 and 3). (2) Single Frame zoom loads the full image on the first zoom or
is capped at the source and marked "From preview". (3) Labels: the page still says "Index display" and "Erase" (FEATURES.md);
the design says Index and Delete (decision 2), map them when wiring. (4) Review is entered from the global header; in Full View
and Clean View the header is hidden, so the path is: leave Full View first, then Review (decision 1: no extra navigation in Full View).
(5) Watch pager tests: a swipe left from Instrument opens Review, a swipe right from Review goes back to Instrument, not to Full.

The list below describes the page as built (0.8.1 / main) until the redesign replaces it.

- **Index display:** thumbnail grid grouped by day, sizes S/M/L, multi-select (save to computer),
  "Share Order only" filter, badges ORF+JPG, movie length, Share. Optional one-line EXIF on each
  thumbnail (mode, shutter speed, aperture, ISO).
- **Grid zoom:** pinch apart moves 4×4 → 3×3 → 2×2; pinch together moves 2×2 → 3×3 → 4×4
  → Calendar. Trackpad pinch follows the same sequence. The compact toolbar mirrors these states
  with icons instead of explanatory text.
- **Calendar display:** month grid (weeks start Monday), a thumbnail and a count per day; a click
  opens that day in Index display.
- **Single-frame playback:** picture at 4:3 with the value strip, previous/next, Fit / 100 %
  (close-up playback), and the camera's INFO cycle **Image only / Simplified display /
  Overall display**. Overall display shows a histogram and the EXIF list (shooting mode, shutter
  speed, aperture value, exposure compensation, ISO, white balance, metering mode, flash, focal
  length, lens, Picture Mode, color space, record mode, pixel count, date/time, file number) and,
  if the maker note records it, the AF target used. Buttons: Overlay on live view, HSL…, Save to
  computer. The same info opens from the last shot after Take picture.
- Protect editing stays on the camera (no app action). Share Order: the list and Reset over Wi-Fi only. Erase (UI term Delete, decision 2) works over USB only, in Select mode, with a confirm bar (Wi-Fi has no erase CGI).
- Watch-sized view: the status line (live view size, fps, "Camera not found") is hidden on purpose; the picture alone shows whether the live view runs.

## Terms (checked against the E-M1 manual)

| In the app | Manual | Page |
|---|---|---|
| LV super control panel | "LV super control panel" (live view), "super control panel" (viewfinder) | p.19, p.24 |
| Level gauge (Horizon, Tilt) | "Level gauge" (INFO cycle in live view; tilt on the vertical bar, horizon on the horizontal bar) | p.35, p.37 |
| Zoom AF, Zoom ratio, Move the zoom frame | "Zoom frame AF/zoom AF", zoom frame, zoom ratio ×3–×14 (the app button switches the magnified stage, zoom AF) | p.56 |
| Hold angle, Clear angle, Angle matched, Δ Horizon / Δ Tilt, "Level ✓", Sound | app terms (no manual equivalent) for a held target horizon/tilt and the level feedback, built on "Horizon" and "Tilt" | p.35, p.37 |
| Phone, Open on a phone, Stay here, Auto · {size}, Live view adjusted to … | app terms (no manual equivalent) for the phone link, auto-connect and the automatic live view size | – |
| Shooting mode iAUTO / P / A / S / M / ART / Movie | iAUTO, Program shooting, Aperture priority, Shutter priority, Manual shooting, ART, movie mode | p.18, p.38–50 |
| Shutter speed, Aperture, Exposure compensation | Shutter speed, Aperture value, exposure compensation | p.40–41, p.51 |
| ISO | ISO sensitivity (panel legend), ISO (menus) | p.24, p.59 |
| White balance | White balance | p.58 |
| Sequential shooting/self-timer · Single-frame | Sequential shooting/self-timer; single-frame shooting, Sequential H/L, 12 SEC, 2 SEC, Custom Self-timer | p.24, p.57 |
| Picture Mode, Art filter | Picture Mode / Picture mode, Art filter | p.70 |
| AF target (AF Area): All Targets, Single Target, Small Target, Group Target | "Choosing a focus target (AF Area)", same four names | p.54–55 |
| Displayed Grid | Displayed Grid (options shown as icons; the app names them Rule of thirds, Crosshair, Grid) | p.95 |
| Histogram, Highlight&Shadow, Peaking | Histogram Settings, Highlight&Shadow, MF Assist › Peaking, Peaking Settings | p.95, p.102, p.176 |
| Live View Boost (Off / On1 / On2) | Live View Boost (Custom menu D) | p.95, p.176, p.179 |
| Star AF (app function, not a camera mode): Auto Star AF, Lock focus, Speed/Accuracy, HFR (star size) | app function, no manual page; MF Assist > Magnify (frame set by the AF target) | p.102 |
| Anti-Shock, Silent, Noise Reduct., BULB/TIME Timer, Digital Tele-converter | same | menus |
| Time lapse, AE BKT, LIVE TIME, LIVECOMP | Time Lapse Settings, AE BKT, LIVE TIME, LIVECOMP | p.41, p.85, menus |
| Press halfway / Take picture | "press the shutter button halfway" / "press fully" | p.20 |
| Index, Calendar, single-frame playback, close-up playback (UI; decision 2) | Index display, Calendar display, single-frame playback, close-up playback | p.31–33, p.63 |
| Delete (UI; decision 2) | Erase | p.33 |
| INFO Full / Details (UI) | INFO display: Image only / Simplified / Overall (the app shows two of the three) | p.62 |
| Rating (UI) | none: app-local 0-5, not a camera function (decision 3) | – |
| Histogram "From preview" in Review | not a camera function (computed from the preview image) | – |
| Image only / Simplified display / Overall display | INFO button cycle during playback | p.62 |
| Single Frame zoom (Review) | app view zoom, not the camera's close-up playback (still images, 2×–14× in steps, arrow pad scrolls, p.32 / p.63) | p.32, p.63 |
| View zoom 1×–4× (smooth; buttons 1×/2×/4×) | not a camera function (the camera's own is Magnify / Zoom frame AF, ×3–×14); label it as the app's view zoom | – |
| White balance presets: Auto, Sunny, Shade, Cloudy, Tungsten, Fluorescent, Underwater, Flash, One-touch WB 1–4, Custom WB (CWB 2000–14000 K) | same; CWB = custom white balance in Kelvin | p.58 |
| Color Creator (hue, saturation) | Color Creator, front dial hue, rear dial saturation | p.60 |
| Monotone · B&W Filter N / Ye / Or / R / G | Monotone, B&W Filter N, Ye, Or, R, G (the design system ring shows N, Y, O, R, G per Figma V9.1: open design decision) | p.70, p.80 |
| Image stabilizer: OFF, S-IS1 (Auto), S-IS2 (Vertical IS), S-IS3 (Horizontal IS), S-IS AUTO | Image stabilizer / IS Mode | p.68 |
| Face priority | Face priority | p.55 |
| Color Profile, Monochrome strength | app terms (no E-M1 equivalent; PEN-F functions), computed in software only | – |

## Build order for `omcap/web/index.html` (done in 0.4.0; kept as record)

1. Load the tokens (then `design/tokens.css`, removed 2026-11-28; inline copy in the page) and switch colours, type and radii to tokens; dark only.
2. New page skeleton: header row, two columns (live view 1044 px max / right column 340 px), responsive
   stack below 1100 px.
3. Live view overlays: value strip, focus status chip (amber → green), last shot bottom-right,
   histogram top-left; keep the AF grid hit area unchanged.
4. Toolbar under the image: view zoom segmented control, Size, aids as toggle chips, Second monitor,
   Webcam, Stop live view.
5. LV super control panel: mode segmented control (Wi-Fi) or read-only mode card (USB), value tiles
   with the editing state, read-only settings line.
6. Shutter block: self-timer segmented control, Press halfway (pressed state), Take picture, Save to.
7. Hide functions the connection cannot do; disabled-with-reason only for read-only mode; States (live view off, recording, read only,
   drop-out with last good frame and "No signal for N s").
8. Playback: Index display and Calendar display in the new style; single-frame playback with the
   info cycle and the Overall display panel (EXIF from `omcap/exif.py`, extended beyond lens data).
9. Phone layouts (portrait/landscape) as a media-query version of the same page.

Every step keeps all I18N keys, USB/Wi-Fi parity and the existing tests; camera tests happen in one
bundle after step 7.
