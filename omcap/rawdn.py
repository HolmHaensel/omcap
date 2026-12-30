"""Neural denoise on the Bayer RAW data of E-M1 ORF files (REQ-F58), used by AI Denoise in `ai.py`.

Runs darktable's `rawdenoise-nind` Bayer model (UtNet2 trained on RawNIND,
GPL-3.0, https://github.com/trougnouf/rawnind_jddc). Pre- and post-processing
follow darktable 5.6.2 `src/common/ai/restore_raw_bayer.c` (GPL-3.0-or-later),
Copyright (C) 2026 darktable developers, rewritten in NumPy for this project.
One difference: the brightness is matched on the re-mosaiced data, so it stays
like the input (darktable matches on the three-channel output).

Computer-side only, never contacts the camera.

    python -m omcap.rawdn captures/IMG.ORF
"""
import argparse
import os
import time

import numpy as np

from omcap import ai

TILE = 512      # packed (half resolution) model input
OVERLAP = 32    # packed tile overlap on each side
# output channel (R, G, B) kept at each position of an RGGB 2x2 block
RGGB = ((0, 0, 0), (0, 1, 1), (1, 0, 1), (1, 1, 2))


def _weights(core, first, last):
    """1-D blend weights over one tile's output (core plus margins on both sides)."""
    m = 2 * OVERLAP
    w = np.zeros(core + 2 * m, np.float32)
    w[m:m + core] = 1.0
    ramp = (np.arange(2 * m, dtype=np.float32) + 0.5) / (2 * m)
    if not first:
        w[:2 * m] = ramp
    if not last:
        w[core:] = ramp[::-1]
    return w


def denoise_mosaic(cfa, red_at, black, white, run):
    """Denoise a Bayer mosaic (HxW uint16).

    ``red_at`` is the (row, col) of the first red photosite, ``black`` the black
    level, ``run`` maps a (1, 4, T, T) float32 array to (1, 3, 2T, 2T).
    """
    y0, x0 = red_at
    hh, wh = (cfa.shape[0] - y0) // 2, (cfa.shape[1] - x0) // 2
    step = TILE - 2 * OVERLAP
    rows, cols = -(-hh // step), -(-wh // step)
    rng = float(white - black)
    work = (cfa[y0:y0 + 2 * hh, x0:x0 + 2 * wh].astype(np.float32) - black) / rng
    m = 2 * OVERLAP
    pad_y = 2 * (rows * step + 2 * OVERLAP) - 2 * hh - m
    pad_x = 2 * (cols * step + 2 * OVERLAP) - 2 * wh - m
    padded = np.pad(work, ((m, pad_y), (m, pad_x)), mode="reflect")

    acc = np.zeros((rows * 2 * step + 2 * m, cols * 2 * step + 2 * m), np.float32)
    total = np.zeros_like(acc)
    size = 2 * TILE
    for ty in range(rows):
        for tx in range(cols):
            y, x = ty * 2 * step, tx * 2 * step
            tile = padded[y:y + size, x:x + size]
            packed = np.stack([tile[r::2, c::2] for r, c, _ in RGGB])[None]
            out = run(packed)[0]
            mosaic = np.empty((size, size), np.float32)
            for r, c, ch in RGGB:
                mosaic[r::2, c::2] = out[ch, r::2, c::2]
            ref = float(mosaic.mean())
            if abs(ref) > 1e-6 * abs(float(packed.mean())):
                mosaic *= float(packed.mean()) / ref
            # the core is shorter in the last row/column
            h = min(2 * step, 2 * hh - y)
            w = min(2 * step, 2 * wh - x)
            wy = _weights(h, ty == 0, ty == rows - 1)
            wx = _weights(w, tx == 0, tx == cols - 1)
            blend = wy[:, None] * wx[None, :]
            acc[y:y + h + 2 * m, x:x + w + 2 * m] += mosaic[:h + 2 * m, :w + 2 * m] * blend
            total[y:y + h + 2 * m, x:x + w + 2 * m] += blend

    area = (slice(m, m + 2 * hh), slice(m, m + 2 * wh))
    den = acc[area] / total[area]
    result = cfa.copy()
    result[y0:y0 + 2 * hh, x0:x0 + 2 * wh] = np.clip(den * rng + black + 0.5, 0, white)
    return result


_sessions = {}  # (model path, model mtime) -> run function
_cache = {}     # last denoised mosaic: {"k": (key, mosaic)}


def _failed(model_path, error):
    return RuntimeError("RAW denoise model failed (%s). Delete %s and download the models again; "
                        'if it persists, reinstall onnxruntime: pip install --upgrade ".[ai]"'
                        % (str(error)[:120], model_path))


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _session(model_path):
    """CPU on purpose: the raw model output is around 1e6, which 16-bit float accelerators cannot hold."""
    mkey = (model_path, _mtime(model_path))  # a re-downloaded model replaces the old session
    if mkey not in _sessions:
        ort = ai._ort_module()
        if ort is None:
            raise RuntimeError('onnxruntime is missing: pip install ".[ai]"')
        try:
            sess = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
            name = sess.get_inputs()[0].name
        except Exception as e:  # onnxruntime errors are not RuntimeErrors
            raise _failed(model_path, e) from e

        def run(x):
            try:
                out = sess.run(None, {name: x})[0]
            except Exception as e:
                raise _failed(model_path, e) from e
            # a wrong model must not look like an unsupported sensor (ValueError makes ai.py fall back silently)
            want = (x.shape[0], 3, 2 * x.shape[2], 2 * x.shape[3])
            if tuple(out.shape) != want:
                raise _failed(model_path, "output shape %s, expected %s" % (tuple(out.shape), want))
            return out
        _sessions[mkey] = run
    return _sessions[mkey]


def _red_at(colors):
    """(row, col) of the first red photosite of the visible area; ``colors`` is rawpy's colour index per pixel."""
    return tuple(int(v) for v in np.argwhere(np.asarray(colors)[:2, :2] == 0)[0])


def develop(path, model_path, strength=1.0, half_size=False):
    """Denoise a Bayer RAW file and develop it like ``ai._read_rgb``: HxWx3 float32 in [0, 1].

    The network runs once per file; other strengths only blend, so the slider stays quick.
    Raises ValueError for unsupported sensors, RuntimeError if the model cannot be used.
    """
    import rawpy
    from .rawfile import open_raw

    with open_raw(path) as raw:
        pattern = raw.raw_pattern
        if pattern is None or pattern.shape != (2, 2) or raw.color_desc != b"RGBG":
            raise ValueError("only 2x2 RGB Bayer sensors are supported")
        blacks = set(raw.black_level_per_channel)
        if len(blacks) != 1:
            raise ValueError("only one black level for all channels is supported")
        visible = raw.raw_image_visible
        original = visible.copy()
        key = (os.path.abspath(path), os.path.getmtime(path), model_path, _mtime(model_path))
        hit = _cache.get("k")
        if hit and hit[0] == key:
            denoised = hit[1]
        else:
            # colours of the visible area: raw_pattern counts from the full sensor, margins can be odd
            red_at = _red_at(raw.raw_colors_visible)
            denoised = denoise_mosaic(original, red_at, blacks.pop(), raw.white_level, _session(model_path))
            _cache["k"] = (key, denoised)
        a = min(1.0, max(0.0, float(strength)))
        visible[:] = denoised if a >= 1.0 else np.rint(
            a * denoised.astype(np.float32) + (1.0 - a) * original.astype(np.float32))
        rgb = raw.postprocess(use_camera_wb=True, no_auto_bright=True, exp_shift=ai.RAW_EXP_SHIFT,
                              exp_preserve_highlights=1.0, half_size=bool(half_size),
                              output_bps=16, output_color=rawpy.ColorSpace.sRGB)
    return rgb.astype(np.float32) / np.float32(65535.0)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("input", help="Bayer RAW file (E-M1 ORF)")
    p.add_argument("--model", default=os.path.join("out", "ai_models", "rawnind_bayer.onnx"))
    p.add_argument("--out", default=os.path.join("out", "ai"))
    p.add_argument("--strength", type=float, default=100.0, help="0..100 (default 100)")
    a = p.parse_args(argv)
    from PIL import Image
    start = time.time()
    rgb = develop(a.input, a.model, a.strength / 100.0)
    os.makedirs(a.out, exist_ok=True)
    out_path = os.path.join(a.out, os.path.splitext(os.path.basename(a.input))[0] + "_rawdn.jpg")
    Image.fromarray(np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)).save(out_path, quality=95)
    print({"path": out_path, "seconds": round(time.time() - start, 1)})


if __name__ == "__main__":
    main()
