"""Computer-side AI Denoise (RAW model for ORF, E-M1 ISO-profiled DRUNet for JPG) and Upscaler (REQ-F58).

Runs strictly on local image files (ORF or JPG/PNG), never contacts the camera,
and writes results only to the chosen output directory (default out/ai/).

When `onnxruntime` and local ONNX weights are present in `models_dir`:
- Denoise uses noise-conditioned DRUNet (`drunet_color.onnx`, MIT) driven by the
  measured Olympus E-M1 Mark I ISO noise profile (darktable, GPL-3.0).
- Upscale uses a 2x SR ONNX model (`span_x2.onnx` / `upscale_x2.onnx`, Apache-2.0).

Without ONNX weights or `onnxruntime`, built-in pure-NumPy/Pillow fallbacks
(ISO-calibrated chroma/luma denoise + Lanczos/unsharp upscale) keep the feature
usable offline out of the box.
"""
import argparse
import io
import json
import math
import os
import threading
import time

import numpy as np

from omcap import exif as exif_mod

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
NOISE_PROFILE_FILE = os.path.join(DATA_DIR, "em1_noise_profile.json")
DRUNET_NAMES = ("drunet_color.onnx", "drunet_color_fp16.onnx")
RAW_DN_NAMES = ("rawnind_bayer.onnx",)
UPSCALE_NAMES = ("span_x2.onnx", "upscale_x2.onnx", "realesrgan_x2.onnx")

_noise_cache = None
_sess_lock = threading.Lock()
_sess_cache = {}  # (model_path, tuple(providers)) -> (session, input_name, active_provider)


def load_em1_noise_profile():
    """Return sorted list of Olympus E-M1 ISO noise profile entries."""
    global _noise_cache
    if _noise_cache is None:
        with open(NOISE_PROFILE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        _noise_cache = sorted(data["profiles"], key=lambda p: p["iso"])
    return _noise_cache


def sigma_for_iso(iso, strength=0.75):
    """Estimate DRUNet noise level sigma (0..255 scale) from E-M1 ISO profile and user strength (0..1).

    Note: ``em1_noise_profile.json`` was measured on unlifted linear RAW data, whereas ``_read_rgb``
    lifts RAW files by ``RAW_EXP_SHIFT`` (2.5x). Measured on two E-M1 ORFs (ISO 800/1600) the lift raises sRGB
    noise by ~1.5-2.0x; ISO 3200/6400 not yet measured.
    """
    s = float(strength)
    if not math.isfinite(s):
        s = 0.5
    s = max(0.0, min(1.0, s))
    if s <= 0.0:
        return 0.0
    profiles = load_em1_noise_profile()
    iso_val = float(iso) if iso and iso > 0 else 1600.0
    iso_val = max(float(profiles[0]["iso"]), min(float(profiles[-1]["iso"]), iso_val))

    # Log-linear interpolation between nearest measured ISO stops
    lo = profiles[0]
    hi = profiles[-1]
    for i in range(len(profiles) - 1):
        if profiles[i]["iso"] <= iso_val <= profiles[i + 1]["iso"]:
            lo, hi = profiles[i], profiles[i + 1]
            break
    if lo["iso"] == hi["iso"]:
        t = 0.0
    else:
        t = (math.log(iso_val) - math.log(lo["iso"])) / (math.log(hi["iso"]) - math.log(lo["iso"]))

    # Midtone linear variance var = a * 0.18 + b, mapped to sRGB-like sigma (0..255)
    a = [(1.0 - t) * lo["a"][c] + t * hi["a"][c] for c in range(3)]
    b = [(1.0 - t) * lo["b"][c] + t * hi["b"][c] for c in range(3)]
    mean_var = sum(a[c] * 0.18 + b[c] for c in range(3)) / 3.0
    # sRGB gamma slope around midtones amplifies linear std by ~2.0-2.5x
    base_sigma = 255.0 * math.sqrt(max(mean_var, 1e-10)) * 2.4
    # strength=0.5 -> 1.0x calibrated sigma; strength=1.0 -> 2.0x. Measured on an E-M1 ISO 800 shot the real noise
    # was about 2x the 0.5 value, so the default is 0.75 (about 0.75x of the measured noise, keeps detail).
    sigma = base_sigma * (2.0 * s)
    return round(max(1.0, min(50.0, sigma)), 2)


def read_iso_from_file(path):
    """Best-effort ISO readout from EXIF of a local JPG or ORF file, else None."""
    try:
        with open(path, "rb") as f:
            head = f.read(256 * 1024)
        info = exif_mod.picture_info(head) or {}
        iso = info.get("iso")
        if isinstance(iso, (int, float)) and iso > 0:
            return int(iso)
        if isinstance(iso, str) and iso.isdigit():
            return int(iso)
    except (OSError, ValueError, TypeError):
        pass
    return None


def _luma(rgb):
    return np.float32(0.299) * rgb[..., 0] + np.float32(0.587) * rgb[..., 1] + np.float32(0.114) * rgb[..., 2]


def measure_noise(rgb):
    """Luma noise (0..255) of a picture, read from its flattest 16x16 blocks; None if it has no usable block.

    Midtones only, if there are enough of them: near black and white a camera JPG shows hardly any noise, and those
    blocks would always win (checked on 14 E-M1 JPGs, ISO 200-1600).
    """
    h, w = rgb.shape[0] // 16 * 16, rgb.shape[1] // 16 * 16
    if not h or not w:
        return None
    y = _luma(rgb[:h, :w]) * np.float32(255.0)
    blocks = y.reshape(h // 16, 16, w // 16, 16)
    mean, std = blocks.mean(axis=(1, 3)), blocks.std(axis=(1, 3))
    mid = std[(mean >= 40) & (mean <= 200)]
    std = np.sort(mid if mid.size >= 20 else std[(mean >= 10) & (mean <= 245)])
    if not std.size:
        return None
    return float(np.median(std[:max(1, std.size // 10)]))


def sigma_for_jpg(iso, strength, noise):
    """DRUNet sigma for a camera JPG: the camera has already denoised it, so the RAW based ISO profile is only the
    upper limit. The default strength 0.75 is 1.0x the noise measured in the picture."""
    profile = sigma_for_iso(iso, strength)
    if profile <= 0.0 or noise is None:
        return profile
    return round(max(0.5, min(profile, noise * min(1.0, float(strength)) / 0.75)), 2)


def sharpen_raw(rgb, radius=1.0, amount=1.0):
    """Unsharp mask on the luma of a developed RAW. rawpy does not sharpen at all, the camera JPG is sharpened."""
    n = max(1, math.ceil(3 * radius))
    k = np.exp(-0.5 * (np.arange(-n, n + 1) / radius) ** 2)
    k = (k / k.sum()).astype(np.float32)
    y = _luma(rgb)
    blur = y
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (n, n)
        src = np.pad(blur, pad, mode="edge")
        size = y.shape[axis]
        blur = np.zeros_like(y)
        for i, f in enumerate(k):
            blur += f * (src[i:i + size] if axis == 0 else src[:, i:i + size])
    return np.clip(rgb + np.float32(amount) * (y - blur)[:, :, None], 0.0, 1.0)


def _find_model(models_dir, names):
    if not models_dir:
        return None
    dirs = [models_dir] if isinstance(models_dir, str) else list(models_dir)
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        for n in names:
            p = os.path.join(d, n)
            if os.path.isfile(p):
                return p
    return None


def _ort_module():
    try:
        import onnxruntime as ort
        return ort
    except ImportError:
        return None


def _get_session(model_path):
    ort = _ort_module()
    if ort is None:
        raise RuntimeError("onnxruntime is not installed (install with: pip install '.[ai]')")
    avail = ort.get_available_providers()
    providers = [p for p in ("CoreMLExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider") if p in avail]
    if not providers:
        providers = ["CPUExecutionProvider"]
    key = (os.path.abspath(model_path), tuple(providers))
    with _sess_lock:
        if key not in _sess_cache:
            sess = ort.InferenceSession(model_path, providers=providers)
            inp = sess.get_inputs()[0]
            inp_name = inp.name
            inp_dtype = np.float16 if "float16" in (inp.type or "") else np.float32
            active = sess.get_providers()[0] if sess.get_providers() else "CPUExecutionProvider"
            _sess_cache[key] = (sess, inp_name, inp_dtype, active)
        return _sess_cache[key]


def status(models_dir=None):
    """Describe available AI Denoise and Upscale engines on this computer."""
    ort = _ort_module()
    providers = ort.get_available_providers() if ort is not None else []
    drunet_path = _find_model(models_dir, DRUNET_NAMES)
    upscale_path = _find_model(models_dir, UPSCALE_NAMES)
    has_drunet = bool(ort is not None and drunet_path)
    has_raw = bool(ort is not None and _find_model(models_dir, RAW_DN_NAMES))
    has_upscale = bool(ort is not None and upscale_path)
    accel = "CoreML" if "CoreMLExecutionProvider" in providers else ("CUDA" if "CUDAExecutionProvider" in providers else "CPU")
    return {
        "onnxruntime": ort is not None,
        "accelerator": accel if ort is not None else None,
        "denoise_engine": "drunet" if has_drunet else "fast",
        "upscale_engine": "onnx" if has_upscale else "lanczos",
        "raw_engine": "rawnind" if has_raw else None,  # ORF only, runs on the CPU
        "drunet_model": os.path.basename(drunet_path) if drunet_path else None,
        "upscale_model": os.path.basename(upscale_path) if upscale_path else None,
        "em1_iso_profiles": len(load_em1_noise_profile()),
    }


# Fixed RAW exposure gain for AI Denoise reads (~+1.32 EV, full highlight preservation),
# offline-checked against E-M1 camera JPGs; avoids rawpy's scene-dependent auto-bright.
RAW_EXP_SHIFT = 2.5


def _read_rgb(path, half_size=False):
    """Load ORF (rawpy 16-bit sRGB) or JPG/PNG (Pillow EXIF-transposed) as float32 HxWx3 in [0, 1]."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".orf", ".dng", ".raw"):
        import rawpy
        with rawpy.imread(path) as raw:
            rgb = raw.postprocess(
                use_camera_wb=True, no_auto_bright=True,
                exp_shift=RAW_EXP_SHIFT, exp_preserve_highlights=1.0,
                half_size=bool(half_size),
                output_bps=16, output_color=rawpy.ColorSpace.sRGB,
            )
        return rgb.astype(np.float32) / np.float32(65535.0), True
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        arr = np.asarray(im)
    return arr.astype(np.float32) / np.float32(255.0), False


def _read_raw_denoised(path, strength, models_dir, engine, half_size=False):
    """Developed picture from denoised Bayer data, or None (no ORF, no model, sensor not supported)."""
    if engine != "auto" or strength <= 0 or os.path.splitext(path)[1].lower() not in (".orf", ".dng", ".raw"):
        return None
    model = _find_model(models_dir, RAW_DN_NAMES)
    if not model or _ort_module() is None:
        return None
    from omcap import rawdn
    try:
        return rawdn.develop(path, model, strength, half_size=half_size)
    except ValueError:
        return None


def _pad_to_mult(arr, mult=8):
    h, w = arr.shape[:2]
    ph = (mult - (h % mult)) % mult
    pw = (mult - (w % mult)) % mult
    if ph == 0 and pw == 0:
        return arr, h, w
    return np.pad(arr, ((0, ph), (0, pw), (0, 0)), mode="reflect"), h, w


def _run_drunet_tile(sess, inp_name, inp_dtype, tile_rgb, sigma_255):
    padded, h, w = _pad_to_mult(tile_rgb, 8)
    ph, pw = padded.shape[:2]
    nchw = np.empty((1, 4, ph, pw), dtype=inp_dtype)
    nchw[0, :3] = np.transpose(padded, (2, 0, 1)).astype(inp_dtype, copy=False)
    nchw[0, 3].fill(inp_dtype(sigma_255 / 255.0))
    out = sess.run(None, {inp_name: nchw})[0][0].astype(np.float32, copy=False)
    out_hwc = np.transpose(out, (1, 2, 0))[:h, :w, :]
    return np.clip(out_hwc, 0.0, 1.0)


def _tiled_apply(rgb, fn, tile_size=512, overlap=32, scale=1):
    """Apply fn(tile_hwc) across HxWx3 with overlap and linear feather blending."""
    h, w = rgb.shape[:2]
    if h <= tile_size and w <= tile_size:
        return fn(rgb)
    out_h, out_w = h * scale, w * scale
    acc = np.zeros((out_h, out_w, 3), dtype=np.float32)
    wgt = np.zeros((out_h, out_w, 1), dtype=np.float32)
    step = max(1, tile_size - overlap)
    ys = list(range(0, max(1, h - tile_size + 1), step))
    if ys[-1] + tile_size < h:
        ys.append(max(0, h - tile_size))
    xs = list(range(0, max(1, w - tile_size + 1), step))
    if xs[-1] + tile_size < w:
        xs.append(max(0, w - tile_size))

    for y0 in ys:
        y1 = min(h, y0 + tile_size)
        for x0 in xs:
            x1 = min(w, x0 + tile_size)
            tile_out = fn(rgb[y0:y1, x0:x1])
            th, tw = tile_out.shape[:2]
            wy = np.ones((th, 1), dtype=np.float32)
            wx = np.ones((1, tw), dtype=np.float32)
            ov = overlap * scale
            if ov > 0:
                ramp = np.linspace(0.05, 1.0, min(ov, th), dtype=np.float32)
                if y0 > 0:
                    wy[:len(ramp), 0] *= ramp
                if y1 < h:
                    wy[-len(ramp):, 0] *= ramp[::-1]
                rampx = np.linspace(0.05, 1.0, min(ov, tw), dtype=np.float32)
                if x0 > 0:
                    wx[0, :len(rampx)] *= rampx
                if x1 < w:
                    wx[0, -len(rampx):] *= rampx[::-1]
            mask = (wy * wx)[:, :, None]
            oy0, ox0 = y0 * scale, x0 * scale
            acc[oy0:oy0 + th, ox0:ox0 + tw] += tile_out * mask
            wgt[oy0:oy0 + th, ox0:ox0 + tw] += mask
    return np.clip(acc / np.maximum(wgt, 1e-6), 0.0, 1.0)


def _fast_denoise_rgb(rgb, sigma_255):
    """Built-in ISO-aware YCbCr chroma + edge-preserving luma denoise (pure Pillow/NumPy)."""
    if sigma_255 <= 0.5:
        return rgb
    from PIL import Image, ImageFilter
    # Convert to YCbCr so chroma noise (the dominant E-M1 high-ISO issue) is smoothed more than luma
    u8 = np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)
    ycbcr = Image.fromarray(u8).convert("YCbCr")
    y, cb, cr = ycbcr.split()
    chroma_r = max(0.6, min(4.0, sigma_255 / 7.5))
    cb_f = cb.filter(ImageFilter.GaussianBlur(radius=chroma_r))
    cr_f = cr.filter(ImageFilter.GaussianBlur(radius=chroma_r))
    # Blend edge-aware luma smoothing only where pixel difference is within ~2*sigma
    luma_r = max(0.4, min(2.0, sigma_255 / 16.0))
    y_blur = np.asarray(y.filter(ImageFilter.GaussianBlur(radius=luma_r)), dtype=np.float32)
    y_orig = np.asarray(y, dtype=np.float32)
    diff = np.abs(y_orig - y_blur)
    thresh = max(4.0, sigma_255 * 1.6)
    alpha = np.clip(1.0 - diff / thresh, 0.0, 1.0) * min(0.75, sigma_255 / 24.0)
    y_out = np.clip(y_orig * (1.0 - alpha) + y_blur * alpha, 0, 255).astype(np.uint8)
    out = Image.merge("YCbCr", (Image.fromarray(y_out), cb_f, cr_f)).convert("RGB")
    return np.asarray(out, dtype=np.float32) / np.float32(255.0)


def denoise_rgb(rgb, sigma_255, models_dir=None, engine="auto"):
    """Denoise HxWx3 float32 [0, 1] RGB image. Returns (rgb_out, engine_used)."""
    if sigma_255 <= 0.0:
        return rgb, "none"
    drunet_path = _find_model(models_dir, DRUNET_NAMES) if engine in ("auto", "drunet") else None
    if drunet_path and _ort_module() is not None:
        sess, inp_name, inp_dtype, active = _get_session(drunet_path)
        out = _tiled_apply(rgb, lambda tile: _run_drunet_tile(sess, inp_name, inp_dtype, tile, sigma_255), tile_size=512, overlap=32, scale=1)
        label = "drunet (CoreML)" if "CoreML" in active else "drunet (CPU)"
        return out, label
    if engine == "drunet":
        raise RuntimeError("DRUNet ONNX model not found in %s" % (models_dir,))
    return _fast_denoise_rgb(rgb, sigma_255), "fast"


def _run_upscale_tile(sess, inp_name, inp_dtype, tile_rgb):
    nchw = np.transpose(tile_rgb, (2, 0, 1))[None, ...].astype(inp_dtype, copy=False)
    out = sess.run(None, {inp_name: nchw})[0][0].astype(np.float32, copy=False)
    return np.clip(np.transpose(out, (1, 2, 0)), 0.0, 1.0)


def upscale_rgb(rgb, scale=2, models_dir=None, engine="auto"):
    """Upscale HxWx3 float32 [0, 1] RGB by scale in {1, 2, 4}. Returns (rgb_out, engine_used)."""
    scale = int(scale)
    if scale not in (1, 2, 4):
        raise ValueError("scale must be 1, 2, or 4")
    if scale == 1:
        return rgb, "none"
    up_path = _find_model(models_dir, UPSCALE_NAMES) if engine in ("auto", "onnx") else None
    if up_path and _ort_module() is not None:
        sess, inp_name, inp_dtype, active = _get_session(up_path)
        cur = rgb
        passes = 1 if scale == 2 else 2
        for _ in range(passes):
            cur = _tiled_apply(cur, lambda t: _run_upscale_tile(sess, inp_name, inp_dtype, t), tile_size=256, overlap=16, scale=2)
        label = "onnx (CoreML)" if "CoreML" in active else "onnx (CPU)"
        return cur, label
    if engine == "onnx":
        raise RuntimeError("Upscale ONNX model not found in %s" % (models_dir,))
    from PIL import Image, ImageFilter
    h, w = rgb.shape[:2]
    im = Image.fromarray(np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8))
    res = im.resize((w * scale, h * scale), Image.Resampling.LANCZOS)
    res = res.filter(ImageFilter.UnsharpMask(radius=1.0, percent=85, threshold=2))
    return np.asarray(res, dtype=np.float32) / np.float32(255.0), "lanczos"


def _resize_max_width(rgb, max_width):
    if not max_width or rgb.shape[1] <= max_width:
        return rgb
    from PIL import Image
    h, w = rgb.shape[:2]
    nw = max(1, int(max_width))
    nh = max(1, round(h * nw / w))
    im = Image.fromarray(np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8))
    return np.asarray(im.resize((nw, nh), Image.Resampling.LANCZOS), dtype=np.float32) / np.float32(255.0)


def process_preview(src, max_width=960, denoise=True, strength=0.75, scale=1, iso=None, models_dir=None, engine="auto"):
    """In-memory JPEG preview bytes for interactive single-frame comparison. Writes nothing to disk."""
    from PIL import Image
    cleaned = None
    is_raw = False
    if isinstance(src, str):
        half = bool(max_width and max_width <= 1200)
        cleaned = _read_raw_denoised(src, strength, models_dir, engine, half) if denoise else None
        rgb, is_raw = (cleaned, True) if cleaned is not None else _read_rgb(src, half_size=half)
        if cleaned is not None or (is_raw and not denoise):
            rgb = sharpen_raw(rgb, 0.5 if half else 1.0)  # before resizing, so it looks like the saved file
        if iso is None:
            iso = read_iso_from_file(src)
    else:
        rgb = src
    rgb = _resize_max_width(rgb, max_width)
    if denoise and cleaned is None:
        sigma = sigma_for_iso(iso, strength) if is_raw else sigma_for_jpg(iso, strength, measure_noise(rgb))
        if sigma > 0.0:
            rgb, _ = denoise_rgb(rgb, sigma, models_dir=models_dir, engine=engine)
        if is_raw:
            rgb = sharpen_raw(rgb, 0.5)
    if int(scale) > 1:
        # Keep preview crisp (avoid crushing 4x down to 240 px before upscaling) while capping output <= 1920 px
        sc = int(scale)
        cap_w = max(64, min(rgb.shape[1], max_width if sc == 2 else min(max_width, 480)))
        small = _resize_max_width(rgb, cap_w) if rgb.shape[1] > cap_w else rgb
        rgb, _ = upscale_rgb(small, scale=sc, models_dir=models_dir, engine=engine)
    buf = io.BytesIO()
    Image.fromarray(np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)).save(buf, format="JPEG", quality=88)
    return buf.getvalue()


_crop_cache = {}


def _center_of(rgb, size):
    h, w = rgb.shape[:2]
    cw, ch = min(size[0], w), min(size[1], h)
    y, x = (h - ch) // 2, (w - cw) // 2
    return np.ascontiguousarray(rgb[y:y + ch, x:x + cw])


def _center_crop_100(path, size=(480, 360)):
    """(centre crop at 100 %, is_raw, noise of the whole picture) of `path` (last file cached, develop takes seconds)."""
    key = (path, os.path.getmtime(path), size)
    hit = _crop_cache.get("k")
    if hit and hit[0] == key:
        return hit[1]
    rgb, is_raw = _read_rgb(path, half_size=False)
    # noise of the whole picture, so the crop gets the same sigma as the saved file
    res = (_center_of(rgb, size), is_raw, None if is_raw else measure_noise(rgb))
    _crop_cache["k"] = (key, res)
    return res


_raw_crop_cache = {}


def _raw_crop(path, strength, models_dir, engine, size=(480, 360)):
    """100 % centre crop of the RAW-denoised development, or None. The last one is cached per file, model and
    strength, so a scale change or a Before/After toggle does not develop the ORF again (a new strength still does)."""
    model = _find_model(models_dir, RAW_DN_NAMES)
    key = (path, os.path.getmtime(path), round(float(strength), 3), model, os.path.getmtime(model) if model else 0, engine, size)
    hit = _raw_crop_cache.get("k")
    if hit and hit[0] == key:
        return hit[1]
    full = _read_raw_denoised(path, strength, models_dir, engine)
    crop = None if full is None else _center_of(full, size)
    if crop is not None:
        _raw_crop_cache["k"] = (key, crop)
    return crop


def process_crop_preview(path, scale=2, denoise=True, strength=0.75, iso=None, models_dir=None, before=False, engine="auto"):
    """JPEG bytes of a 100 % centre crop for judging Denoise and Upscale. before=True: the same crop untouched (plainly
    enlarged with Lanczos for Upscale), otherwise denoised and AI-upscaled exactly like the full-size result. Writes nothing to disk."""
    from PIL import Image
    scale = int(scale)
    crop, is_raw, noise = _center_crop_100(path)
    if before and is_raw:
        crop = sharpen_raw(crop)  # same development as After, the divider shows only denoise/upscale
    if before and scale == 1:
        rgb = crop
    elif before:
        h, w = crop.shape[:2]
        im = Image.fromarray(np.clip(crop * 255.0 + 0.5, 0, 255).astype(np.uint8))
        rgb = np.asarray(im.resize((w * scale, h * scale), Image.Resampling.LANCZOS), dtype=np.float32) / np.float32(255.0)
    else:
        rgb = crop
        cleaned = _raw_crop(path, strength, models_dir, engine) if denoise else None
        if cleaned is not None:
            rgb = cleaned
        elif denoise:
            if iso is None:
                iso = read_iso_from_file(path)
            sigma = sigma_for_iso(iso, strength) if is_raw else sigma_for_jpg(iso, strength, noise)
            if sigma > 0.0:
                rgb, _ = denoise_rgb(rgb, sigma, models_dir=models_dir, engine=engine)
        if is_raw:
            rgb = sharpen_raw(rgb)
        if scale > 1:
            rgb, _ = upscale_rgb(rgb, scale=scale, models_dir=models_dir, engine=engine)
    buf = io.BytesIO()
    Image.fromarray(np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


MAX_OUTPUT_PIXELS = 70_000_000  # 2x of a full E-M1 RAW (4640x3472 = 64.4 MP) fits; 4x of 16 MP would need several GB of RAM


def process_image(path, out_dir, denoise=True, strength=0.75, scale=1, iso=None, tiff=False, models_dir=None, engine="auto"):
    """Run full-resolution AI Denoise and/or Upscale on `path`, saving to `out_dir` (never overwriting original)."""
    scale = int(scale)
    if scale not in (1, 2, 4):
        raise ValueError("scale must be 1, 2, or 4")
    if not denoise and scale == 1:
        raise ValueError("Enable denoise or choose scale 2x/4x")
    t0 = time.monotonic()
    cleaned = _read_raw_denoised(path, strength, models_dir, engine) if denoise else None
    rgb, is_raw = (cleaned, True) if cleaned is not None else _read_rgb(path, half_size=False)
    if tiff and not is_raw:
        raise ValueError("16-bit TIFF output is only supported for RAW (.ORF) files")
    if rgb.shape[0] * rgb.shape[1] * scale * scale > MAX_OUTPUT_PIXELS:
        raise ValueError("Result would exceed %d MP; use a smaller scale or picture" % (MAX_OUTPUT_PIXELS // 1_000_000))
    if iso is None:
        iso = read_iso_from_file(path)
    sigma = 0.0
    if denoise and cleaned is None:
        sigma = sigma_for_iso(iso, strength) if is_raw else sigma_for_jpg(iso, strength, measure_noise(rgb))
    d_eng = "none"
    u_eng = "none"
    if cleaned is not None:
        d_eng = "raw (CPU)"
    elif denoise and sigma > 0.0:
        rgb, d_eng = denoise_rgb(rgb, sigma, models_dir=models_dir, engine=engine)
    if is_raw:
        rgb = sharpen_raw(rgb)
    if scale > 1:
        rgb, u_eng = upscale_rgb(rgb, scale=scale, models_dir=models_dir, engine=engine)

    os.makedirs(out_dir, exist_ok=True)
    stem, raw_ext = os.path.splitext(os.path.basename(path))
    ext_tag = raw_ext.lstrip(".").lower()
    tags = [ext_tag] if ext_tag else []
    if cleaned is not None or (denoise and sigma > 0.0):
        tags.append("dn")
    if scale > 1:
        tags.append("%dx" % scale)
    suffix = "_" + "_".join(tags) if tags else "_ai"
    jpg_name = stem + suffix + ".jpg"
    jpg_path = os.path.join(out_dir, jpg_name)
    from PIL import Image
    Image.fromarray(np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)).save(jpg_path, format="JPEG", quality=94)

    tiff_name = None
    if tiff and is_raw:
        import imageio.v2 as imageio
        tiff_name = stem + suffix + ".tif"
        tiff_path = os.path.join(out_dir, tiff_name)
        imageio.imwrite(tiff_path, np.clip(rgb * 65535.0 + 0.5, 0, 65535).astype(np.uint16))

    return {
        "name": jpg_name,
        "path": jpg_path,
        "tiff": tiff_name,
        "iso": iso,
        "sigma": None if cleaned is not None else sigma,  # the RAW model needs no sigma
        "denoise_engine": d_eng,
        "upscale_engine": u_eng,
        "scale": scale,
        "width": int(rgb.shape[1]),
        "height": int(rgb.shape[0]),
        "seconds": round(time.monotonic() - t0, 2),
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="E-M1 ISO-profiled AI Denoise & Upscaler (computer-side, offline).")
    p.add_argument("input", help="Input ORF or JPG file")
    p.add_argument("--out", default=os.path.join("out", "ai"), help="Output directory (default: out/ai)")
    p.add_argument("--models-dir", default=os.path.join("out", "ai_models"), help="Directory with optional ONNX models")
    p.add_argument("--no-denoise", action="store_true", help="Disable denoise")
    p.add_argument("--strength", type=float, default=75.0, help="Denoise strength 0..100 (default 75)")
    p.add_argument("--scale", type=int, choices=(1, 2, 4), default=1, help="Upscale factor (1, 2, or 4)")
    p.add_argument("--iso", type=int, default=None, help="Override ISO for E-M1 noise profile")
    p.add_argument("--tiff", action="store_true", help="Also write 16-bit TIFF for RAW inputs")
    a = p.parse_args(argv)
    out_real = os.path.realpath(a.out)
    in_dir = os.path.realpath(os.path.dirname(os.path.abspath(a.input)))
    if out_real == in_dir or os.path.basename(out_real).lower() == "captures":
        p.error("--out must not be captures/ or the input file's directory")
    res = process_image(
        a.input, a.out, denoise=not a.no_denoise, strength=a.strength / 100.0,
        scale=a.scale, iso=a.iso, tiff=a.tiff, models_dir=a.models_dir,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
