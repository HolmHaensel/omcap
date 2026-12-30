"""Software HSL colour profile modelled on the PEN-F front dial mode COLOR.

The numbers (12 sectors, order, slider -7..+7, H_native = -1000 x H,
L table -300..+300) come from oly_fw_analysis/docs/color/pen-f/HSL_TABLES.md
and docs/color/MODES.md. No code from the GPL research there is
taken over, only the documented values.

Choice of colour space: CIELAB LCh from linear sRGB (D65). The docs say the
sectors lie in a chroma space and not on RGB angles; LCh is perceptual
enough that equal steps look similarly strong.

Approximations (not the camera values):
- Sector centres as LCh angles (see SECTOR_ANGLES), set by hand.
- Hue: constant 3 degrees per step. Positive = towards the next sector in
  wheel direction (yellow -> orange -> red -> ...), i.e. falling LCh angle.
- Saturation: +-6 % chroma per step, equal in all sectors (the camera
  uses sector-dependent gain, not reproduced here).
- Lightness: L_native/1000 x 25 L* (+-300 -> +-7.5 L*).
- Weights: raised cosine between neighbouring sector centres (sum = 1,
  no hard edges), additionally weighted by chroma (grey stays).
"""
import json
import os

import numpy as np

SECTORS = ["yellow", "orange", "red", "rose", "magenta", "violet",
           "blue", "azure", "cyan", "teal", "green", "lime"]

# LCh angle (degrees) of the sector centres, approximations. sRGB: red ~40, yellow ~102,
# green ~136, cyan ~196, blue ~265, magenta ~328.
SECTOR_ANGLES = [100.0, 65.0, 40.0, 10.0, 335.0, 300.0,
                 265.0, 235.0, 195.0, 170.0, 140.0, 118.0]

SLIDER_MIN, SLIDER_MAX = -7, 7
# Film tone of a look: contrast S-curve, fade (lifted blacks), grain; mono 1 removes all colour (B&W looks)
TONE_RANGES = {"contrast": (SLIDER_MIN, SLIDER_MAX), "fade": (0, SLIDER_MAX), "grain": (0, SLIDER_MAX), "mono": (0, 1)}
PRESET_GROUPS = ("Look", "Film", "Monochrome")
GRAIN_REF_WIDTH = 1200  # grain cells across the width, so preview and saved file show the same grain
HUE_DEG_PER_STEP = 3.0
SAT_GAIN_PER_STEP = 0.06
L_STAR_PER_1000 = 25.0
# Slider -7..+7 -> L_native (from HSL_TABLES.md)
L_NATIVE = [-300, -250, -200, -150, -100, -50, -25, 0, 25, 50, 100, 150, 200, 250, 300]
# Chroma weight: untouched below C_LO, full from C_HI
C_LO, C_HI = 2.0, 14.0

_D65 = np.array([0.95047, 1.0, 1.08883])
_M = np.array([[0.4124564, 0.3575761, 0.1804375],
               [0.2126729, 0.7151522, 0.0721750],
               [0.0193339, 0.1191920, 0.9503041]])
_MI = np.linalg.inv(_M)
_EPS, _KAPPA = 216 / 24389, 24389 / 27

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
PRESET_FILE = os.path.join(DATA_DIR, "hsl_presets.json")


# ---------- Profile ----------

def neutral_profile(name="Neutral"):
    return {"name": name, "sectors": {s: {"h": 0, "s": 0, "l": 0} for s in SECTORS}}


def validate_profile(profile):
    """Returns a normalised profile, ValueError on errors."""
    if not isinstance(profile, dict):
        raise ValueError("profile must be a dict")
    out = neutral_profile(str(profile.get("name", "Profile")))
    sectors = profile.get("sectors", {})
    if not isinstance(sectors, dict):
        raise ValueError("sectors must be a dict")
    for name, vals in sectors.items():
        if name not in SECTORS:
            raise ValueError("unknown sector: %r" % (name,))
        if not isinstance(vals, dict):
            raise ValueError("sector %s must be a dict" % name)
        for k, v in vals.items():
            if k not in ("h", "s", "l"):
                raise ValueError("unknown key %r in sector %s" % (k, name))
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v):
                raise ValueError("%s.%s must be an integer" % (name, k))
            if not SLIDER_MIN <= v <= SLIDER_MAX:
                raise ValueError("%s.%s out of range %d..%d" % (name, k, SLIDER_MIN, SLIDER_MAX))
            out["sectors"][name][k] = int(v)
    tone_in = profile.get("tone")
    if tone_in is not None:
        if not isinstance(tone_in, dict):
            raise ValueError("tone must be a dict")
        tone = {k: 0 for k in TONE_RANGES}
        for k, v in tone_in.items():
            if k not in TONE_RANGES:
                raise ValueError("unknown tone key: %r" % (k,))
            lo, hi = TONE_RANGES[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v):
                raise ValueError("tone.%s must be an integer" % k)
            if not lo <= v <= hi:
                raise ValueError("tone.%s out of range %d..%d" % (k, lo, hi))
            tone[k] = int(v)
        if any(tone.values()):
            out["tone"] = tone
    return out


def set_all(profile, h=None, s=None, l=None):
    """'ALL' operation: sets the given controls in all 12 sectors."""
    out = validate_profile(profile)
    for name in SECTORS:
        for k, v in (("h", h), ("s", s), ("l", l)):
            if v is not None:
                out["sectors"][name][k] = v
    return validate_profile(out)


def load_slots(path):
    """File with three profile slots (COLOR1-3): {"slots": [p1, p2, p3]}."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    slots = data.get("slots")
    if not isinstance(slots, list) or not 1 <= len(slots) <= 3:
        raise ValueError("slot file needs a list 'slots' with 1-3 profiles")
    return [validate_profile(p) for p in slots]


def save_slots(path, profiles):
    if not 1 <= len(profiles) <= 3:
        raise ValueError("1-3 profiles")
    data = {"slots": [validate_profile(p) for p in profiles]}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def save_profile(path, profile):
    data = validate_profile(profile)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_presets():
    """Return the list of built-in preset dicts from PRESET_FILE."""
    with open(PRESET_FILE, encoding="utf-8") as f:
        presets = json.load(f)["presets"]
    out = []
    for p in presets:  # the filter group exists only for built-in looks
        v = validate_profile(p)
        if p.get("group") in PRESET_GROUPS:
            v["group"] = p["group"]
        out.append(v)
    return out


def load_profile(path_or_name):
    """Name of a preset (hsl_presets.json), or path to a profile/slot JSON.
    For a slot file the first slot counts; 'file.json#2' picks slot 2."""
    ref = str(path_or_name)
    path, _, slot = ref.partition("#")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "slots" in data:
            slots = load_slots(path)
            idx = int(slot) - 1 if slot else 0
            if not 0 <= idx < len(slots):
                raise ValueError("slot out of range")
            return slots[idx]
        return validate_profile(data)
    presets = load_presets()
    for p in presets:
        if p["name"].lower() == ref.lower():
            return p
    raise ValueError("no such preset or file: %s (presets: %s)"
                     % (ref, ", ".join(p["name"] for p in presets)))


# ---------- Colour space ----------

def _srgb_to_linear(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def srgb_to_lch(rgb, dtype=np.float64):
    lin = _srgb_to_linear(np.asarray(rgb, dtype=dtype))
    with np.errstate(invalid="ignore", over="ignore", divide="ignore"):  # false Accelerate FP warnings
        xyz = lin @ _M.T.astype(dtype) / _D65.astype(dtype)
    f = np.where(xyz > _EPS, np.cbrt(xyz), (_KAPPA * xyz + 16) / 116)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return L, np.hypot(a, b), np.degrees(np.arctan2(b, a)) % 360.0


def lch_to_srgb(L, C, h):
    a = C * np.cos(np.radians(h))
    b = C * np.sin(np.radians(h))
    fy = (L + 16) / 116
    fx, fz = fy + a / 500, fy - b / 200

    def inv(f):
        return np.where(f ** 3 > _EPS, f ** 3, (116 * f - 16) / _KAPPA)

    dt = np.asarray(L).dtype  # float32 in, float32 math (apply_hsl); float64 stays float64
    xyz = np.stack([inv(fx), inv(fy), inv(fz)], axis=-1) * _D65.astype(dt)
    # numpy with Apple Accelerate occasionally reports false FP warnings on matmul (result checked for NaN)
    with np.errstate(invalid="ignore", over="ignore", divide="ignore"):
        rgb = xyz @ _MI.T.astype(dt)
    return _linear_to_srgb(rgb)


# ---------- Application ----------

def _sector_weights(h):
    """Per angle: sector a, neighbour b (next centre with a larger angle)
    and weight t of the neighbour (raised cosine, a gets 1-t)."""
    order = sorted(range(12), key=lambda i: SECTOR_ANGLES[i])
    ang = np.array([SECTOR_ANGLES[i] for i in order])
    idx = np.array(order)
    pos = np.searchsorted(ang, h, side="right") - 1   # -1 = wrap around
    ang = ang.astype(h.dtype)  # keeps float32 input in float32
    lo = ang[pos % 12] - np.where(pos < 0, h.dtype.type(360), h.dtype.type(0))
    nxt = (pos + 1) % 12
    hi = ang[nxt] + np.where(pos + 1 >= 12, h.dtype.type(360), h.dtype.type(0))
    f = (h - lo) / (hi - lo)
    t = (1 - np.cos(h.dtype.type(np.pi) * f)) / 2
    return idx[pos % 12], idx[nxt], t


def apply_hsl(rgb_float, profile, dtype=np.float32, intensity=1.0, full_width=None):
    """rgb_float: H x W x 3 (or ... x 3), sRGB 0..1. Returns the same shape.

    intensity (0.0..1.0) scales the hue, saturation and lightness shifts and the tone (contrast, fade, grain, mono).
    float32 math halves memory and time; it stays within 1 LSB of 16-bit output (tests/test_hsl.py).
    """
    prof = validate_profile(profile)
    if isinstance(intensity, bool) or not isinstance(intensity, (int, float)):
        raise ValueError("intensity must be a number 0..1")
    k = float(intensity)
    if not 0.0 <= k <= 1.0:
        raise ValueError("intensity out of range 0..1")
    rgb = np.asarray(rgb_float, dtype=dtype)
    if rgb.shape[-1] != 3:
        raise ValueError("last axis must be 3 (RGB)")
    if k == 0.0:
        return np.clip(rgb, 0.0, 1.0).copy()
    sec = prof["sectors"]
    kf = dtype(k)
    dh = np.array([-HUE_DEG_PER_STEP * sec[s]["h"] for s in SECTORS], dtype=dtype) * kf
    gain = 1 + np.array([SAT_GAIN_PER_STEP * sec[s]["s"] for s in SECTORS], dtype=dtype) * kf
    dl = np.array([L_NATIVE[sec[s]["l"] - SLIDER_MIN] / 1000.0 * L_STAR_PER_1000
                   for s in SECTORS], dtype=dtype) * kf

    L, C, h = srgb_to_lch(rgb, dtype)
    a, b, t = _sector_weights(h)

    def mix(arr):
        return (1 - t) * arr[a] + t * arr[b]

    x = np.clip((C - C_LO) / (C_HI - C_LO), 0, 1)
    cw = x * x * (3 - 2 * x)
    h2 = (h + mix(dh) * cw) % 360.0
    C2 = np.maximum(C * (1 + (mix(gain) - 1) * cw), 0)
    L2 = np.clip(L + mix(dl) * cw, 0, 100)
    tone = prof.get("tone")
    if tone:
        con = tone.get("contrast", 0)
        if con:
            lx = L2 / dtype(100.0)
            ca = dtype(con / 7.0 * 0.85) * kf
            L2 = np.clip((lx + ca * lx * (dtype(1.0) - lx) * (dtype(2.0) * lx - dtype(1.0))) * dtype(100.0), 0, 100)
        if tone.get("mono"):
            C2 = C2 * (dtype(1.0) - kf)
        fade = tone.get("fade", 0)
        if fade:
            lmin = dtype(fade * 1.4) * kf
            L2 = np.clip(lmin + L2 * (dtype(1.0) - lmin / dtype(100.0)), 0, 100)
    out = lch_to_srgb(L2, C2, h2).reshape(rgb.shape)
    if tone and tone.get("grain", 0):
        w = np.clip(L2 / dtype(100.0), 0, 1)
        w *= dtype(1.0) - w
        w *= dtype(4.0 * tone["grain"] * 0.008) * kf  # strongest in the midtones
        w *= _grain_noise(L2.shape, full_width=full_width).astype(dtype, copy=False)
        out += w[..., None]
        np.clip(out, 0.0, 1.0, out=out)
    return out


def _grain_noise(shape, full_width=None):
    """Deterministic grain. Wider than GRAIN_REF_WIDTH: one noise cell per (width / GRAIN_REF_WIDTH) pixels,
    so the saved full-size file (and 100 % crop preview) shows the same grain as the screen preview."""
    rng = np.random.default_rng(42)
    ref_w = full_width if full_width is not None else (shape[1] if len(shape) == 2 else 0)
    if len(shape) != 2 or ref_w <= GRAIN_REF_WIDTH:
        return rng.standard_normal(shape, dtype=np.float32)
    h, w = shape
    cell = ref_w / GRAIN_REF_WIDTH
    nh = max(1, int(np.ceil(h / cell)))
    nw = max(1, int(np.ceil(w / cell)))
    ys = np.minimum((np.arange(h) / cell).astype(np.intp), nh - 1)
    xs = np.minimum((np.arange(w) / cell).astype(np.intp), nw - 1)
    small = rng.standard_normal((nh, nw), dtype=np.float32)
    return small[ys[:, None], xs[None, :]]


# ---------- Test images, input/output ----------

def wheel_chart(profile, size=360):
    """12-sector colour wheel (L*=65, chroma rises outwards): (before, after).
    Yellow on top, clockwise in wheel direction."""
    ys, xs = np.mgrid[0:size, 0:size]
    dx, dy = xs - (size - 1) / 2, (size - 1) / 2 - ys
    r = np.hypot(dx, dy) / (size / 2)
    pos = ((90 - np.degrees(np.arctan2(dy, dx))) % 360.0) / 30.0   # 0..12
    i0 = np.floor(pos).astype(int) % 12
    f = pos - np.floor(pos)
    ang = np.array(SECTOR_ANGLES)
    d = ((ang[(i0 + 1) % 12] - ang[i0] + 180) % 360) - 180
    hue = (ang[i0] + d * f) % 360.0
    img = lch_to_srgb(np.full(r.shape, 65.0), np.clip(r, 0, 1) * 70.0, hue)
    img[r > 1] = 1.0
    out = apply_hsl(img, profile)
    out[r > 1] = 1.0
    return img, out


def _read_image(path, auto_bright=False, half_size=False):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".orf", ".dng", ".raw"):
        import rawpy   # only needed for RAW
        from .rawfile import open_raw
        with open_raw(path) as raw:
            rgb = raw.postprocess(use_camera_wb=True, no_auto_bright=not auto_bright,
                                  half_size=bool(half_size),
                                  output_bps=16, output_color=rawpy.ColorSpace.sRGB)
        return rgb.astype(np.float32) / np.float32(65535.0), True  # float32: half the RAM (16 MP)
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            img = np.asarray(im)
        return img.astype(np.float32) / np.float32(255.0), False
    except ImportError:
        pass
    import imageio.v2 as imageio
    img = np.asarray(imageio.imread(path))[..., :3]
    return img.astype(np.float32) / np.float32(65535.0 if img.dtype == np.uint16 else 255.0), False


def _resize_max_width(rgb, max_width):
    """Downscale an H x W x 3 float image to at most max_width pixels wide (Lanczos, so fine patterns do not alias)."""
    if not max_width or rgb.shape[1] <= max_width:
        return rgb
    from PIL import Image
    h, w = rgb.shape[:2]
    nw = max(1, int(max_width))
    nh = max(1, round(h * nw / w))
    out = np.empty((nh, nw, rgb.shape[2]), dtype=np.float32)
    for c in range(rgb.shape[2]):
        im = Image.fromarray(np.ascontiguousarray(rgb[..., c], dtype=np.float32), mode="F")
        out[..., c] = np.asarray(im.resize((nw, nh), Image.Resampling.LANCZOS), dtype=np.float32)
    return np.clip(out, 0.0, 1.0)


def read_preview_source(path, max_width=960, auto_bright=False):
    """Load an image downscaled for fast interactive preview: (rgb_float32, is_raw)."""
    half = bool(max_width and max_width <= 1200)
    rgb, is_raw = _read_image(path, auto_bright=auto_bright, half_size=half)
    return _resize_max_width(rgb, max_width), is_raw


def read_crop_preview_source(path, size=(480, 360), auto_bright=False):
    """Load a 100 % centre crop of the full-resolution image: (rgb_float32, is_raw, full_width)."""
    rgb, is_raw = _read_image(path, auto_bright=auto_bright, half_size=False)
    h, w = rgb.shape[:2]
    cw, ch = min(size[0], w), min(size[1], h)
    y, x = (h - ch) // 2, (w - cw) // 2
    return np.ascontiguousarray(rgb[y:y + ch, x:x + cw]), is_raw, w


def render_preview(rgb_float, profile, intensity=1.0, full_width=None):
    """Apply HSL at the given intensity to a preview array and return uint8 RGB."""
    return _to_u8(apply_hsl(rgb_float, profile, intensity=intensity, full_width=full_width))


def _to_u8(x):
    return (np.clip(x, 0, 1) * 255 + 0.5).astype(np.uint8)


def _shrink(x, maxw=1200):
    step = max(1, x.shape[1] // maxw)
    return x[::step, ::step]


def process_file(path, profile, out_dir, sheet=False):
    import imageio.v2 as imageio
    rgb, is_raw = _read_image(path)
    res = apply_hsl(rgb, profile)
    stem = os.path.splitext(os.path.basename(path))[0]
    os.makedirs(out_dir, exist_ok=True)
    written = []
    if is_raw:
        p = os.path.join(out_dir, stem + "_hsl.tif")
        imageio.imwrite(p, (np.clip(res, 0, 1) * 65535 + 0.5).astype(np.uint16))
    else:
        p = os.path.join(out_dir, stem + "_hsl.jpg")
        imageio.imwrite(p, _to_u8(res), quality=95)
    written.append(p)
    if sheet:
        both = np.concatenate([_shrink(rgb), _shrink(res)], axis=1)
        p = os.path.join(out_dir, stem + "_hsl_sheet.jpg")
        imageio.imwrite(p, _to_u8(both), quality=90)
        written.append(p)
        before, after = wheel_chart(profile)
        p = os.path.join(out_dir, stem + "_hsl_wheel.jpg")
        imageio.imwrite(p, _to_u8(np.concatenate([before, after], axis=1)), quality=92)
        written.append(p)
    return written


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m omcap.hsl",
                                 description="Apply a software HSL colour profile to ORF/JPG files.")
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("--profile", required=True, help="preset name or JSON file (file.json#2 = slot 2)")
    ap.add_argument("--out", default=os.path.join("out", "hsl"))
    ap.add_argument("--sheet", action="store_true", help="also write before/after sheet and wheel chart")
    args = ap.parse_args(argv)
    profile = load_profile(args.profile)
    out_dir = os.path.abspath(args.out)
    if os.sep + "captures" + os.sep in out_dir + os.sep:
        ap.error("do not write into captures/")
    for src in args.inputs:
        if os.path.dirname(os.path.abspath(src)) == out_dir:
            ap.error("output folder must not be the source folder: %s" % src)
        for p in process_file(src, profile, out_dir, args.sheet):
            print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
