"""Time-lapse movie export with deflicker (REQ-F77), on the computer.

Builds an H.264 MP4 from an interval series (JPG, PNG, TIFF or ORF) with the system `ffmpeg`.
Never contacts the camera; writes only to the chosen output file and a temporary folder.

Deflicker follows the method of simple-deflicker (struffel/simple-deflicker): each frame's
per-channel histogram is matched to the rolling mean of its neighbours' histograms, so slow
light changes stay and frame-to-frame brightness jumps (A/P-mode exposure steps, mains flicker)
go. Re-implemented here with NumPy; no code of that project is used.

    python -m omcap.timelapse captures/*.JPG -o out/timelapse/clip.mp4 --fps 25 --size 1080p
"""
import argparse
import glob
import os
import shutil
import subprocess
import tempfile
import threading
import time

import numpy as np

SIZES = {"720p": (1280, 720), "1080p": (1920, 1080), "4k": (3840, 2160)}
FPS_CHOICES = (24, 25, 30, 50, 60)
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".orf")
DEFAULT_WINDOW = 15


def ffmpeg_path():
    return shutil.which("ffmpeg")


def _load_rgb(path, half=True):
    """8-bit RGB array of a frame. ORF is rendered with rawpy (camera WB, half size if enough)."""
    if path.lower().endswith(".orf"):
        try:
            import rawpy
        except ImportError as e:
            raise ValueError("ORF frames need rawpy (pip install '.[film]')") from e
        with rawpy.imread(path) as raw:
            return raw.postprocess(use_camera_wb=True, output_bps=8, half_size=half)
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        return np.asarray(im.convert("RGB"))



def fit_frame(rgb, size):
    """Centre-crop to 16:9 and scale to `size` (w, h)."""
    from PIL import Image
    h, w = rgb.shape[:2]
    tw, th = size
    if w * th > h * tw:      # too wide: crop width
        cw, ch = h * tw // th, h
    else:                    # too tall: crop height
        cw, ch = w, w * th // tw
    x0, y0 = (w - cw) // 2, (h - ch) // 2
    im = Image.fromarray(np.ascontiguousarray(rgb[y0:y0 + ch, x0:x0 + cw]))
    if (cw, ch) != (tw, th):
        im = im.resize((tw, th), Image.LANCZOS)
    return np.asarray(im)


def histograms(rgb):
    """Per-channel 256-bin histograms, normalised (3, 256)."""
    h = np.stack([np.bincount(rgb[..., c].ravel(), minlength=256)[:256] for c in range(3)]).astype(np.float64)
    return h / h.sum(axis=1, keepdims=True)


def rolling_targets(hists, window):
    """Mean histogram over a centred window per frame (window clipped at the ends)."""
    n = len(hists)
    half = max(1, int(window)) // 2
    cs = np.concatenate([np.zeros((1,) + hists.shape[1:]), np.cumsum(hists, axis=0)])
    out = np.empty_like(hists)
    for i in range(n):
        a, b = max(0, i - half), min(n, i + half + 1)
        out[i] = (cs[b] - cs[a]) / (b - a)
    return out


def match_lut(src_hist, ref_hist):
    """LUT (3, 256) mapping each channel of a frame onto the reference histogram (CDF matching)."""
    lut = np.empty((3, 256), np.uint8)
    for c in range(3):
        s = np.cumsum(src_hist[c])
        r = np.cumsum(ref_hist[c])
        # each source level goes to the first reference level whose CDF reaches its own
        lut[c] = np.clip(np.searchsorted(r, s - 1e-9, side="left"), 0, 255).astype(np.uint8)
    return lut


def apply_lut(rgb, lut):
    out = np.empty_like(rgb)
    for c in range(3):
        out[..., c] = lut[c][rgb[..., c]]
    return out


def deflicker_luts(hists, window=DEFAULT_WINDOW):
    targets = rolling_targets(np.asarray(hists), window)
    return [match_lut(h, t) for h, t in zip(hists, targets)]


def list_frames(inputs):
    """Expand files, folders and globs to a sorted list of image files."""
    out = []
    for p in inputs:
        if os.path.isdir(p):
            out += [os.path.join(p, f) for f in sorted(os.listdir(p)) if f.lower().endswith(IMAGE_EXTS)]
        elif any(ch in p for ch in "*?["):
            out += sorted(f for f in glob.glob(p) if f.lower().endswith(IMAGE_EXTS))
        else:
            out.append(p)
    return out


def build(frames, out_path, fps=25, size="1080p", deflicker=True, window=DEFAULT_WINDOW,
          crf=18, progress=None, cancel=None):
    """Encode `frames` (paths, in order) to an H.264 MP4. Returns a summary dict.

    progress(stage, done, total) is called as it goes; cancel() returning True stops it."""
    if len(frames) < 2:
        raise ValueError("A time-lapse needs at least 2 frames")
    if size not in SIZES:
        raise ValueError("size must be one of %s" % ", ".join(SIZES))
    if int(fps) not in FPS_CHOICES:
        raise ValueError("fps must be one of %s" % ", ".join(map(str, FPS_CHOICES)))
    window = int(window)
    if not 3 <= window <= 101:
        raise ValueError("window must be 3 to 101 frames")
    ff = ffmpeg_path()
    if not ff:
        raise ValueError("ffmpeg not found: install it (macOS: brew install ffmpeg) and try again")
    for f in frames:
        if not os.path.isfile(f):
            raise ValueError("File not found: %s" % f)
    tw, th = SIZES[size]
    half = tw <= 1920  # half-size ORF (2304 px wide) is enough up to 1080p
    progress = progress or (lambda *a: None)
    cancel = cancel or (lambda: False)
    t0 = time.monotonic()
    n = len(frames)
    tmp = tempfile.mkdtemp(prefix="omcap-tl-")
    try:
        # pass 1: decode once, fit to the output size, keep a lossless-enough copy and its histograms
        from PIL import Image
        hists = []
        for i, f in enumerate(frames):
            if cancel():
                raise ValueError("Cancelled")
            rgb = fit_frame(_load_rgb(f, half), (tw, th))
            hists.append(histograms(rgb))
            Image.fromarray(rgb).save(os.path.join(tmp, "%06d.jpg" % i), quality=97, subsampling=0)
            progress("read", i + 1, n)
        luts = deflicker_luts(np.stack(hists), window) if deflicker else None
        # pass 2: correct and pipe raw RGB to ffmpeg
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        part = out_path + ".part.mp4"
        cmd = [ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", "%dx%d" % (tw, th), "-r", str(int(fps)), "-i", "-",
               "-c:v", "libx264", "-preset", "medium", "-crf", str(int(crf)),
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", part]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for i in range(n):
                if cancel():
                    raise ValueError("Cancelled")
                with Image.open(os.path.join(tmp, "%06d.jpg" % i)) as im:
                    rgb = np.asarray(im.convert("RGB"))
                if luts is not None:
                    rgb = apply_lut(rgb, luts[i])
                proc.stdin.write(np.ascontiguousarray(rgb).tobytes())
                progress("encode", i + 1, n)
            proc.stdin.close()
            err = proc.stderr.read().decode("utf-8", "replace")
            if proc.wait() != 0:
                raise ValueError("ffmpeg failed: %s" % err.strip()[-300:])
        except BaseException:
            proc.kill()
            proc.wait()
            if os.path.exists(part):
                os.remove(part)
            raise
        finally:
            for pipe in (proc.stdin, proc.stderr):
                try:
                    pipe.close()
                except OSError:
                    pass
        os.replace(part, out_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"path": out_path, "frames": n, "fps": int(fps), "size": [tw, th],
            "deflicker": bool(deflicker), "window": window if deflicker else None,
            "seconds": round(n / int(fps), 2), "elapsed_s": round(time.monotonic() - t0, 1),
            "bytes": os.path.getsize(out_path)}


class Job:
    """One background export at a time, for the server."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"running": False, "stage": None, "done": 0, "total": 0, "result": None, "error": None}
        self._cancel = False

    def status(self):
        with self.lock:
            return dict(self.state)

    def cancel(self):
        self._cancel = True

    def start(self, frames, out_path, **kw):
        with self.lock:
            if self.state["running"]:
                raise ValueError("A time-lapse export is already running")
            self.state = {"running": True, "stage": "read", "done": 0, "total": len(frames),
                          "result": None, "error": None}
        self._cancel = False

        def progress(stage, done, total):
            with self.lock:
                self.state.update(stage=stage, done=done, total=total)

        def run():
            try:
                res = build(frames, out_path, progress=progress, cancel=lambda: self._cancel, **kw)
                with self.lock:
                    self.state.update(running=False, stage="done", result=res)
            except Exception as e:  # reported in status, the server keeps running
                with self.lock:
                    self.state.update(running=False, stage="error", error=str(e))

        threading.Thread(target=run, daemon=True).start()
        return self.status()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Time-lapse MP4 from an interval series, with deflicker")
    ap.add_argument("inputs", nargs="+", help="frames, folders or globs (sorted by name)")
    ap.add_argument("-o", "--out", default=os.path.join("out", "timelapse", "timelapse.mp4"))
    ap.add_argument("--fps", type=int, default=25, choices=FPS_CHOICES)
    ap.add_argument("--size", default="1080p", choices=sorted(SIZES))
    ap.add_argument("--window", type=int, default=DEFAULT_WINDOW,
                    help="deflicker: frames in the rolling mean (default %d)" % DEFAULT_WINDOW)
    ap.add_argument("--no-deflicker", action="store_true")
    ap.add_argument("--crf", type=int, default=18, help="H.264 quality, lower = better (default 18)")
    a = ap.parse_args(argv)
    frames = list_frames(a.inputs)

    def progress(stage, done, total):
        print("\r%s %d/%d" % (stage, done, total), end="", flush=True)

    res = build(frames, a.out, fps=a.fps, size=a.size, deflicker=not a.no_deflicker,
                window=a.window, crf=a.crf, progress=progress)
    print("\n%s: %d frames, %s s at %d fps, %.1f MB, %.1f s" % (
        res["path"], res["frames"], res["seconds"], res["fps"], res["bytes"] / 1e6, res["elapsed_s"]))


if __name__ == "__main__":
    main()
