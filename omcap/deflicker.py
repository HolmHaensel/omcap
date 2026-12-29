"""Deflicker a time-lapse series (frames of an interval series) and optionally make a movie of it.

Method as in struffel/simple-deflicker (MIT, github.com/struffel/simple-deflicker), written anew in Python: every
frame's colour histogram (per channel) is matched to the rolling average of the histograms of its neighbours, so
sudden brightness jumps (auto ISO / shutter steps, changing light) are smoothed while slow changes such as a sunset stay.
Only global flicker is removed, not rolling flicker from mains-powered lights.

Needs numpy and imageio (pip install "em1-capture[film]"); the movie needs ffmpeg on the PATH.

  python3 -m omcap.deflicker FOLDER_WITH_JPGS OUT_FOLDER [--window 15]
                             [--movie timelapse.mp4 --fps 25 --size 1080p]
"""
import argparse
import glob
import os
import shutil
import subprocess

EXTS = (".jpg", ".jpeg", ".png")
MOVIE_SIZES = {"1080p": (1920, 1080), "4k": (3840, 2160)}
DEFAULT_SIZE = "1080p"


def _np():
    import numpy as np
    return np


def histograms(img):
    """Normalised cumulative histogram per channel, shape (channels, 256)."""
    np = _np()
    chans = img.shape[2] if img.ndim == 3 else 1
    flat = img.reshape(-1, chans)
    out = np.empty((chans, 256))
    for c in range(chans):
        h = np.bincount(flat[:, c], minlength=256).astype(np.float64)
        cdf = np.cumsum(h)
        out[c] = cdf / cdf[-1]
    return out


def rolling(cdfs, window):
    """Average of the cumulative histograms over `window` frames around each frame (shorter at the ends)."""
    np = _np()
    n, half = len(cdfs), max(1, int(window)) // 2
    return [np.mean(cdfs[max(0, i - half):min(n, i + half + 1)], axis=0) for i in range(n)]


def lut_for(src_cdf, target_cdf):
    """Per channel: the 8-bit value whose target CDF first reaches the source CDF (histogram matching)."""
    np = _np()
    luts = np.empty(src_cdf.shape, dtype=np.uint8)
    for c in range(src_cdf.shape[0]):
        luts[c] = np.clip(np.searchsorted(target_cdf[c], src_cdf[c], side="left"), 0, 255)
    return luts


def apply_lut(img, luts):
    np = _np()
    if img.ndim == 2:
        return luts[0][img]
    out = np.empty_like(img)
    for c in range(img.shape[2]):
        out[..., c] = luts[c][img[..., c]]
    return out


def frames_in(folder):
    return sorted(p for p in glob.glob(os.path.join(folder, "*")) if p.lower().endswith(EXTS))


def _read(path):
    """Picture as an array, turned upright: the written copies carry no EXIF orientation."""
    import imageio.v2 as imageio
    turn = {"rotate": True} if path.lower().endswith((".jpg", ".jpeg")) else {}
    return _np().asarray(imageio.imread(path, **turn))


def deflicker(paths, out_dir, window=15, quality=95, progress=None):
    """Write deflickered copies of `paths` (in order) to out_dir as NNNNN.jpg. Returns the written paths."""
    import imageio.v2 as imageio
    np = _np()
    if len(paths) < 2:
        raise ValueError("At least 2 frames are needed")
    os.makedirs(out_dir, exist_ok=True)
    cdfs = []
    for i, p in enumerate(paths):  # pass 1: histograms only, one picture in memory at a time
        img = _read(p)
        if img.dtype != np.uint8:
            raise ValueError("Only 8-bit pictures (JPG/PNG): %s" % os.path.basename(p))
        cdfs.append(histograms(img[..., :3] if img.ndim == 3 else img))
        if progress:
            progress(i + 1, 2 * len(paths))
    cdfs = np.asarray(cdfs)
    targets = rolling(cdfs, window)
    written = []
    for i, p in enumerate(paths):  # pass 2: match each frame to its neighbours' average
        img = _read(p)
        img = img[..., :3] if img.ndim == 3 else img
        dest = os.path.join(out_dir, "%05d.jpg" % (i + 1))
        imageio.imwrite(dest, apply_lut(img, lut_for(cdfs[i], targets[i])), quality=quality)
        written.append(dest)
        if progress:
            progress(len(paths) + i + 1, 2 * len(paths))
    return written


def movie_size(width, height, size=DEFAULT_SIZE):
    """Largest even size with the pictures' own aspect ratio inside Full HD or 4K (upright: turned)."""
    if size not in MOVIE_SIZES:
        raise ValueError("Movie size: one of %s" % ", ".join(MOVIE_SIZES))
    w, h = MOVIE_SIZES[size]
    if height > width:
        w, h = h, w
    k = min(w / width, h / height)
    return min(w, 2 * round(width * k / 2)), min(h, 2 * round(height * k / 2))


def make_movie(frame_dir, dest, fps=25, size=DEFAULT_SIZE):
    """H.264 MP4 of frame_dir/NNNNN.jpg with ffmpeg in Full HD or 4K (yuv420p for QuickTime). Returns dest."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found: install it (macOS: brew install ffmpeg) for the movie")
    first = os.path.join(frame_dir, "%05d.jpg" % 1)
    height, width = _read(first).shape[:2]
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", os.path.join(frame_dir, "%05d.jpg"),
           "-vf", "scale=%d:%d:flags=lanczos:out_range=tv,format=yuv420p,setsar=1" % movie_size(width, height, size),
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-color_range", "tv", "-crf", "18", dest]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: %s" % (r.stderr.strip() or r.returncode))
    return dest


def main(argv=None):
    p = argparse.ArgumentParser(description="Deflicker a time-lapse series (JPG/PNG) and optionally make an MP4.")
    p.add_argument("source", help="folder with the frames (sorted by name)")
    p.add_argument("dest", help="folder for the deflickered frames")
    p.add_argument("--window", type=int, default=15, help="frames averaged around each frame (default 15)")
    p.add_argument("--quality", type=int, default=95, help="JPEG quality (default 95)")
    p.add_argument("--movie", help="also write this MP4 (needs ffmpeg)")
    p.add_argument("--fps", type=int, default=25, help="movie frame rate (default 25)")
    p.add_argument("--size", choices=list(MOVIE_SIZES), default=DEFAULT_SIZE,
                   help="movie size, aspect ratio as the pictures (default %s)" % DEFAULT_SIZE)
    a = p.parse_args(argv)
    frames = frames_in(a.source)
    out = deflicker(frames, a.dest, a.window, a.quality,
                    progress=lambda d, t: print("\r%d/%d" % (d, t), end="", flush=True))
    print("\n%d frames -> %s" % (len(out), a.dest))
    if a.movie:
        print("movie:", make_movie(a.dest, a.movie, a.fps, a.size))


if __name__ == "__main__":
    main()
