"""Join the pictures of an in-camera panorama series (SCN mode, Panorama; E-M1 manual p.47).

The camera only shows guide frames; it writes the pan direction and the frame number into every picture
(Olympus MakerNote, "panorama" in exif.picture_info). That gives the order, and the EXIF focal length gives the angle of
view, so neighbours only have to be shifted and slightly rotated on a cylinder. This finds the match where a
general feature-based stitcher gives up on a small, plain overlap.

Runs on the computer on JPG files, never writes to the originals. Needs numpy and Pillow.

  python3 -m omcap.panorama OUT.jpg FRAME1.JPG FRAME2.JPG [...]
"""
import argparse
import math
import os

SENSOR_W_MM = 17.3   # Four Thirds, 4:3 picture
MAX_FRAMES = 10      # manual p.47
JPEG_MAX = 65500     # longest side a JPG can have
MIN_SCORE = 0.25     # mean correlation of the overlap below this = no match (wrong pairs give 0)
RETRY_SCORE = 0.4    # the same for a second try at another pitch: more tries, more chance hits
ALIGN_W = (128, 1024)  # picture widths for the coarse search and the last refinement
BANDS = 8            # horizontal bands of the overlap that are matched one by one
LAYER_STEP = 0.03    # neighbouring bands this far apart (picture widths) = a near and a far layer
EDGE_GAIN = 0.9      # an edge found on evened frames must leave less than this share of the usual one's misfit
DOUBT, DOUBT_TOL = 0.01, 10.0  # what a seam pays per pixel left to the new picture beside a layer edge, above this difference
DOUBT_CUT = 1.15     # ... but it may not cut through more than this share of the usual seam's difference
DEPTH = 0.14         # near things may shift this much more or less than the rest (picture widths)


class StitchError(ValueError):
    """The frames cannot be joined; the text is meant for the user."""


def _np():
    import numpy as np
    return np


def _pil():
    from PIL import Image
    return Image


# ---------- series ----------
def series_name(first, frames):
    """File name of the joined picture; the same for a series on the card and its copy on the computer."""
    return "PANO_%s_%d.jpg" % ("".join(c for c in first["datetime"] if c.isdigit()), frames)


def find_series(items):
    """Group pictures into panorama series. `items`: dicts in shooting order with "pano" = (direction, frame) or None.

    A series is frame 1, 2, 3 ... of one direction without a gap; frame 1 starts a new one. Single frames and
    series without their first frame are left out. So is a series next to an item with "unread" (its head could not
    be read: it may be the next frame). Returns a list of lists of the given dicts.
    """
    out, cur = [], []
    for it in items:
        if it.get("unread"):
            cur = []
            continue
        tag = it.get("pano")
        if tag and cur and tag[0] == cur[-1]["pano"][0] and tag[1] == cur[-1]["pano"][1] + 1:
            cur.append(it)
            continue
        if len(cur) > 1:
            out.append(cur)
        cur = [it] if tag and tag[1] == 1 else []
    if len(cur) > 1:
        out.append(cur)
    return out


# ---------- geometry ----------
def _warp(img, f, pitch, theta, out_w, out_h, dx, dy, bend=None):
    """Picture on the cylinder around the pan axis, its centre at (dx, dy) of the output, rolled by theta (radians).

    pitch: how far the camera looked down while panning. Without it the neighbours would seem to roll.

    bend(u, v) -> (du, dv): further local shift in the picture's own px. Returns (rgb, mask) as PIL pictures.
    f = focal length in px."""
    np, Image = _np(), _pil()
    w, h = img.size
    grid = max(2, round(f / 50))  # the warp is linear inside a grid cell: error below 0.1 px up to f = 4000 px
    xs = np.unique(np.append(np.arange(0, out_w, grid), out_w))
    ys = np.unique(np.append(np.arange(0, out_h, grid), out_h))
    gx, gy = np.meshgrid(xs - dx, ys - dy)
    c, s = math.cos(theta), math.sin(theta)
    u, v = c * gx + s * gy, -s * gx + c * gy
    if bend:
        du, dv = bend(u, v)
        u, v = u - du, v - dv
    a = np.clip(u / f, -1.4, 1.4)
    down, ahead = v / f + math.tan(pitch), np.cos(a)
    z = np.maximum(math.sin(pitch) * down + math.cos(pitch) * ahead, 0.05)
    sx = np.sin(a) / z * f + w / 2
    sy = (math.cos(pitch) * down - math.sin(pitch) * ahead) / z * f + h / 2
    mesh = []
    for j in range(len(ys) - 1):
        for i in range(len(xs) - 1):
            q = (sx[j, i], sy[j, i], sx[j + 1, i], sy[j + 1, i],
                 sx[j + 1, i + 1], sy[j + 1, i + 1], sx[j, i + 1], sy[j, i + 1])
            if max(q[::2]) < 0 or min(q[::2]) > w or max(q[1::2]) < 0 or min(q[1::2]) > h:
                continue
            mesh.append(((int(xs[i]), int(ys[j]), int(xs[i + 1]), int(ys[j + 1])), tuple(map(float, q))))
    if not mesh:
        raise StitchError("The frames do not fit together")
    size = (out_w, out_h)
    rgb = img.transform(size, Image.MESH, mesh, Image.BICUBIC)
    mask = Image.new("L", (w, h), 255).transform(size, Image.MESH, mesh, Image.NEAREST)
    return rgb, mask


def _outline(w, h, f, pitch):
    """Rim of a w x h picture on the cylinder, relative to its centre: (x, y) arrays."""
    np = _np()
    s = np.linspace(-1, 1, 21)
    px = np.concatenate([s, s, -np.ones(21), np.ones(21)]) * w / 2 / f
    py = np.concatenate([-np.ones(21), np.ones(21), s, s]) * h / 2 / f
    y = math.cos(pitch) * py + math.sin(pitch)
    z = np.maximum(math.cos(pitch) - math.sin(pitch) * py, 0.05)
    return np.arctan2(px, z) * f, (y / np.hypot(px, z) - math.tan(pitch)) * f


def _detail(img, f, pitch, theta=0.0):
    """(high-pass luminance, mask) of a small picture on the cylinder, for the matching."""
    np, Image = _np(), _pil()
    from PIL import ImageFilter
    w, h = img.size
    g, m = _warp(img, f, pitch, theta, w, h, w / 2, h / 2)
    g = g.convert("L")
    # the empty rim takes the picture's mean, so it makes no strong edge
    arr, ok = np.asarray(g, dtype=np.float32), np.asarray(m) > 0
    arr = np.where(ok, arr, arr[ok].mean())
    low = np.asarray(Image.fromarray(arr.astype(np.uint8)).filter(ImageFilter.GaussianBlur(w / 64)), dtype=np.float32)
    ok &= np.asarray(m.filter(ImageFilter.MinFilter(5))) > 0
    return np.where(ok, arr - low, 0.0), ok


def _band_scores(a, ma, b, mb, dx, dy, edges, min_px):
    """Correlation of b, shifted by (dx, dy), with a in horizontal bands (`edges` = band limits in rows of a).

    Returns (correlation, pixels compared) per band; bands with fewer than min_px pixels get 0."""
    np = _np()
    h, w = a.shape
    k = len(edges) - 1
    x0, x1, y0, y1 = max(0, dx), min(w, w + dx), max(0, dy), min(h, h + dy)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return np.zeros(k), np.zeros(k)
    y0 = min(max(y0, edges[0]), h)  # only the rows of the bands: most of the time goes into these sums
    y1 = max(y0, min(y1, edges[-1]))
    sa, sb = np.s_[y0:y1, x0:x1], np.s_[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
    ok = ma[sa] & mb[sb]
    p, q = a[sa] * ok, b[sb] * ok
    rows = np.zeros((6, h + 1))
    for i, v in enumerate((ok, p, q, p * p, q * q, p * q)):
        rows[i, y0 + 1:y1 + 1] = v.sum(axis=1)
    c = np.cumsum(rows, axis=1)
    n, sp, sq, spp, sqq, spq = c[:, edges[1:]] - c[:, edges[:-1]]
    m = np.maximum(n, 1)
    var = (spp - sp * sp / m) * (sqq - sq * sq / m)
    r = np.where(n >= min_px, (spq - sp * sq / m) / np.sqrt(np.maximum(var, 1e-6)), 0.0)
    return r, n


def _spread(vol, rx, ry):
    """Per place the best value within +-rx, +-ry minus a small cost for the distance (axes: ..., dx, dy)."""
    np = _np()
    out = vol.copy()
    nx, ny = vol.shape[-2:]
    for ex in range(-rx, rx + 1):
        for ey in range(-ry, ry + 1):
            if not (ex or ey) or abs(ex) >= nx or abs(ey) >= ny:
                continue
            cost = 1.0 - 0.3 * max(abs(ex) / max(rx, 1), abs(ey) / max(ry, 1))
            dst = np.s_[..., max(0, -ex):nx - max(0, ex), max(0, -ey):ny - max(0, ey)]
            src = np.s_[..., max(0, ex):nx - max(0, -ex), max(0, ey):ny - max(0, -ey)]
            out[dst] = np.maximum(out[dst], vol[src] * cost)
    return out


def _small(img, w):
    return img.resize((w, max(BANDS * 4, round(img.height * w / img.width))), _pil().LANCZOS)


def _edges(h):
    return _np().linspace(0, h, BANDS + 1).round().astype(int)


def _volume(da, ma, db, mb, dxs, dys):
    """Match quality for every shift at once, per band of a: array (BANDS, dx, dy) of correlation * sqrt(pixels).

    The sums over the common pixels are FFT correlations."""
    np = _np()
    h, w = da.shape
    e, shape = _edges(h), (2 * h, 2 * w)
    band = np.zeros((BANDS, h, w), dtype=np.float32)
    for k in range(BANDS):
        band[k, e[k]:e[k + 1]] = ma[e[k]:e[k + 1]]
    fa = [np.fft.rfft2(band * v, shape) for v in (1.0, da, da * da)]
    fb = [np.conj(np.fft.rfft2(v, shape)) for v in (mb.astype(np.float32), db * mb, db * db * mb)]
    at = np.ix_(range(BANDS), [y % shape[0] for y in dys], dxs)
    n, sp, spp, sq, sqq, spq = (np.fft.irfft2(fa[i] * fb[j], shape)[at].transpose(0, 2, 1)
                                for i, j in ((0, 0), (1, 0), (2, 0), (0, 1), (0, 2), (1, 1)))
    m = np.maximum(n, 1)
    var = np.maximum((spp - sp * sp / m) * (sqq - sq * sq / m), 1.0)
    vol = np.where(n >= w * h * 0.02 / BANDS, np.maximum(spq - sp * sq / m, 0) / np.sqrt(var), 0.0)
    return np.minimum(vol, 1.0) * np.sqrt(np.maximum(n, 0))  # a wide strip counts more than a narrow one


def _coarse(a, b, f_rel, pitch):
    """(quality, dx, dy) at width ALIGN_W[0]: every shift to the right (5 to 97 % of the width) and up to 15 % up or
    down. The bands vote together, each may deviate by DEPTH sideways."""
    np = _np()
    w = ALIGN_W[0]
    (da, ma), (db, mb) = (_detail(_small(i, w), f_rel * w, pitch) for i in (a, b))
    h = da.shape[0]
    dm = round(h * 0.15)
    dxs, dys = range(round(w * 0.05), round(w * 0.97)), range(-dm, dm + 1)
    vol = _volume(da, ma, db, mb, dxs, dys)
    total = _spread(vol, round(w * DEPTH), 1).sum(axis=0)
    i, j = np.unravel_index(int(np.argmax(total)), total.shape)
    return float(total[i, j]), dxs[i], dys[j]


def _find_pitch(frames, f_rel):
    """How far the camera looked up or down (radians), from the first two pairs; the series shares one pitch."""
    pairs = list(zip(frames, frames[1:]))[:2]

    def quality(deg):  # slightly in favour of a level camera: with little overlap the pitch is not sharp
        return sum(_coarse(a, b, f_rel, math.radians(deg))[0] for a, b in pairs) * (1 - abs(deg) / 100)
    known = {d: quality(d) for d in range(-30, 31, 6)}
    top = max(known, key=known.get)
    known.update({d: quality(d) for d in (top - 3, top + 3)})
    top = max(known, key=known.get)
    return math.radians(top)


def _match(a, b, f_rel, pitch):
    """Place picture b to the right of picture a. Returns a dict, lengths in picture widths:

    dx, dy, theta: shift and roll of the whole picture; score: mean correlation of the overlap;
    rows, ex, ey: further shift per height, because near things (table, ground) move more between hand-held
    frames than the background. A single shift for the whole picture would only fit one of them.
    """
    np = _np()
    # 1. the whole picture, coarse
    w, th = ALIGN_W[0], 0.0
    _, dx, dy = _coarse(a, b, f_rel, pitch)
    # 2. each band by itself, finer and finer, together with the roll
    off, reach = np.tile([dx, dy], (BANDS, 1)), round(w * DEPTH)
    for w2, rolls in ((w * 2, (0, -2, -1, 1, 2)), (w * 4, (0, -0.5, 0.5)), (ALIGN_W[1], (0, -0.25, 0.25))):
        off, w = off * (w2 // w), w2
        sa, sb = _small(a, w), _small(b, w)
        h = sa.height
        da, ma = _detail(sa, f_rel * w, pitch)
        e = _edges(h)
        found = None
        for d in rolls:
            t = th + math.radians(d)
            db, mb = _detail(sb, f_rel * w, pitch, t)
            now, val, wgt, rx, ry = off.copy(), np.zeros(BANDS), np.zeros(BANDS), 3, 3
            if w == ALIGN_W[0] * 2:  # first the whole range of depths, all bands at once
                dxs = range(max(1, off[0][0] - reach * 2), min(w, off[0][0] + reach * 2 + 1))
                dys = range(off[0][1] - 4, off[0][1] + 5)
                vol = _volume(da, ma, db, mb, dxs, dys)
                near = 1 - 0.1 * np.abs(np.array(dxs) - off[0][0]) / (reach * 2)
                for k in range(BANDS):
                    i, j = np.unravel_index(int(np.argmax(vol[k] * near[:, None])), vol[k].shape)
                    now[k] = dxs[i], dys[j]
                rx, ry = 0, 0
            start = now.copy()
            for k in range(BANDS):
                top = -1.0
                for ox in range(-rx, rx + 1):
                    for oy in range(-ry, ry + 1):
                        x, y = int(start[k][0]) + ox, int(start[k][1]) + oy
                        r, n = _band_scores(da, ma, db, mb, x, y, e[k:k + 2], w * h * 0.02 / BANDS)
                        v = r[0] * math.sqrt(n[0])
                        if v > top:
                            top, now[k], val[k], wgt[k] = v, (x, y), r[0], n[0]
            s = float((val * np.sqrt(wgt)).sum())
            if found is None or s > found[0]:
                found = (s, now, val, wgt, t)
        _, off, val, wgt, th = found
    # 3. bands without a clear match follow their neighbours; the common part is the shift of the whole picture
    good = val > 0.4
    score = float((val * wgt).sum() / max(wgt.sum(), 1))
    # neighbouring bands of a true match sit at nearly the same shift; chance hits scatter
    agree = sum(bool(good[k] and good[k + 1] and abs(off[k][0] - off[k + 1][0]) < 0.03 * w
                     and abs(off[k][1] - off[k + 1][1]) < 0.012 * w) for k in range(BANDS - 1))
    if agree < 2:
        return {"dx": dx, "dy": dy, "theta": th, "score": 0.0, "rows": [0.0], "ex": [0.0], "ey": [0.0]}
    mid = (e[:-1] + e[1:]) / 2
    ox, oy = (np.interp(mid, mid[good], off[good][:, i].astype(float)) for i in (0, 1))
    gx, gy = float(np.median(ox)), float(np.median(oy))
    return {"dx": gx / w, "dy": gy / w, "theta": th, "score": score, "agree": agree,
            "rows": (mid - h / 2) / w, "ex": (ox - gx) / w, "ey": (oy - gy) / w}


# ---------- blending ----------
def _seam(cost, ok):
    """Top-to-bottom path of the least difference through `cost`, only through pixels where `ok`. One x per row."""
    np = _np()
    h, w = cost.shape
    c = np.where(ok, cost, 1e6).astype(np.float64)
    acc = c.copy()
    for y in range(1, h):
        up = acc[y - 1]
        left, right = np.append(np.inf, up[:-1]), np.append(up[1:], np.inf)
        acc[y] += np.minimum(up, np.minimum(left, right))
    path = np.empty(h, dtype=int)
    path[-1] = int(np.argmin(acc[-1]))
    for y in range(h - 2, -1, -1):
        x = path[y + 1]
        lo = max(0, x - 1)
        path[y] = lo + int(np.argmin(acc[y, lo:min(w, x + 2)]))
    return path


def _blur(arr, radius):
    """Gaussian blur of a float32 plane at reduced size (radius in px)."""
    np, Image = _np(), _pil()
    from PIL import ImageFilter
    h, w = arr.shape
    k = max(1, int(radius // 4))
    sw, sh = max(1, w // k), max(1, h // k)
    small = Image.fromarray(arr.astype(np.float32)).resize((sw, sh), Image.BOX)
    # Pillow blurs no float pictures: 3 box passes with numpy instead
    a, r = np.asarray(small, dtype=np.float32), max(1, round(radius / k))
    for axis in (0, 1) * 3:
        pad = [(0, 0), (0, 0)]
        pad[axis] = (r + 1, r)
        c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
        n = a.shape[axis]
        a = ((np.take(c, range(2 * r + 1, 2 * r + 1 + n), axis) - np.take(c, range(0, n), axis)) / (2 * r + 1)).astype(np.float32)
    return np.asarray(Image.fromarray(a).resize((w, h), Image.BICUBIC))


def _join(canvas, have, new, mask, x0, doubt=None):
    """Blend `new` (its left edge at canvas column x0) into `canvas` in place, along the seam of least difference.

    Two bands: brightness and colour change softly over a wide strip, detail within a few pixels.
    `doubt`: where `new` can show things twice, beside the edge of its near layer; the seam then rather keeps `canvas`."""
    np, Image = _np(), _pil()
    h, w = mask.shape
    old, ok_old = canvas[:, x0:x0 + w], have[:, x0:x0 + w]
    both = ok_old & mask
    cols = np.flatnonzero(both.any(axis=0))
    if not len(cols):
        raise StitchError("The frames do not overlap")
    c0, c1 = int(cols[0]), int(cols[-1]) + 1
    o, n = old[:, c0:c1].astype(np.float32), new[:, c0:c1].astype(np.float32)
    mo, mn, b = ok_old[:, c0:c1], mask[:, c0:c1], both[:, c0:c1]
    oh, ow = b.shape
    # seam on a small copy
    k = max(1, max(oh, ow) // 800)
    sz = (max(2, ow // k), max(2, oh // k))
    diff = np.abs(o - n).mean(axis=2)
    diff = np.asarray(Image.fromarray(diff).resize(sz, Image.BOX))
    okb = np.asarray(Image.fromarray(b.astype(np.uint8) * 255).resize(sz, Image.BOX)) > 250
    mid = np.abs(np.linspace(-1, 1, sz[0]))[None, :]
    cost = diff + 1.0 + 4.0 * mid ** 4  # keeps a little away from the rims
    path = _seam(cost, okb)
    if doubt is not None:
        small = lambda i: np.asarray(Image.fromarray(i.astype(np.uint8)).resize(sz, Image.BOX), dtype=np.float32)
        full = np.maximum(_blur(okb.astype(np.float32), sz[0] / 12), 1e-3)
        d = small(n) - small(o)
        off = np.mean([np.abs(d[..., ch] - _blur(np.where(okb, d[..., ch], 0.0), sz[0] / 12) / full)
                       for ch in range(3)], axis=0)  # without the difference in brightness
        near = np.asarray(Image.fromarray(doubt[:, c0:c1].astype(np.uint8) * 255).resize(sz, Image.BOX)) > 127
        bad = np.where(near & okb, np.maximum(off - DOUBT_TOL, 0.0), 0.0)
        # a seam pays for what it leaves to the new picture; taken only if it does not cut through more itself
        other = _seam(cost + DOUBT * np.cumsum(bad[:, ::-1], axis=1)[:, ::-1], okb)
        ys = np.flatnonzero(okb[np.arange(sz[1]), path] & okb[np.arange(sz[1]), other])
        if len(ys) and off[ys, other[ys]].mean() <= DOUBT_CUT * off[ys, path[ys]].mean():
            path = other
    row = np.interp((np.arange(oh) + 0.5) / k, np.arange(sz[1]) + 0.5, path + 0.5) * k
    pick = (np.arange(ow)[None, :] + 0.5 > row[:, None]).astype(np.float32)  # 1 = new picture
    pick[mn & ~mo], pick[mo & ~mn] = 1.0, 0.0
    fine = np.clip(_blur(pick, max(2.0, ow / 200)), 0, 1)
    wide = np.clip(_blur(pick, max(4.0, ow / 6)), 0, 1)
    # a seam close to the rim cuts the strip off there: end at the full value of the one picture, else a step shows
    at, first, last = np.arange(ow)[None, :], b.argmax(axis=1)[:, None], ow - 1 - b[:, ::-1].argmax(axis=1)[:, None]
    ramp = np.clip((last - first) / 2, 1, max(4.0, ow / 4))  # rows with little overlap: both ends still full
    ease = lambda gap: (lambda t: t * t * (3 - 2 * t))(np.clip(gap / ramp, 0, 1))
    wide = (1 - (1 - wide * ease(at - first)) * ease(last - at)).astype(np.float32)
    fine[mn & ~mo], fine[mo & ~mn] = 1.0, 0.0
    radius = max(4.0, ow / 12)
    # each picture's own mean difference at low frequency, only from pixels both have
    weight = np.maximum(_blur(b.astype(np.float32), radius), 1e-3)
    for ch in range(3):
        d = _blur(np.where(b, n[..., ch] - o[..., ch], 0.0), radius) / weight  # low band of new - old
        # old + wide*d is the smooth transition; the detail switches at the seam
        lo_o = o[..., ch] + wide * d
        lo_n = n[..., ch] - (1.0 - wide) * d
        res = lo_o * (1.0 - fine) + lo_n * fine
        o[..., ch] = np.where(b, res, np.where(mn, n[..., ch], o[..., ch]))
    old[:, c1:][mask[:, c1:]] = new[:, c1:][mask[:, c1:]]
    old[:, :c0][mask[:, :c0] & ~ok_old[:, :c0]] = new[:, :c0][mask[:, :c0] & ~ok_old[:, :c0]]
    old[:, c0:c1] = np.clip(o + 0.5, 0, 255).astype(np.uint8)
    ok_old |= mask


def _crop_box(have):
    """Largest simple crop without empty corners: takes away the side with the most empty pixels, step by step."""
    np = _np()
    k = max(1, max(have.shape) // 1500)
    m = have[::k, ::k]
    y0, y1, x0, x1 = 0, m.shape[0], 0, m.shape[1]
    while y1 - y0 > 2 and x1 - x0 > 2:
        s = m[y0:y1, x0:x1]
        gaps = [1 - s[0].mean(), 1 - s[-1].mean(), 1 - s[:, 0].mean(), 1 - s[:, -1].mean()]
        i = int(np.argmax(gaps))
        if gaps[i] <= 0:
            break
        y0, y1, x0, x1 = y0 + (i == 0), y1 - (i == 1), x0 + (i == 2), x1 - (i == 3)
    # one sample inwards: the rim between two samples is not checked
    H, W = have.shape
    return (min((x0 + 1) * k, W - 1), min((y0 + 1) * k, H - 1), max((x1 - 1) * k, 1), max((y1 - 1) * k, 1))


# ---------- even brightness ----------
def _linear(v):
    """sRGB values 0 to 1 -> light."""
    np = _np()
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def _srgb(y):
    """Light 0 to 1 -> list of 8 bit sRGB values."""
    np = _np()
    y = np.where(y <= 0.0031308, 12.92 * y, 1.055 * np.maximum(y, 1e-9) ** (1 / 2.4) - 0.055)
    return [int(v) for v in np.clip(y * 255 + 0.5, 0, 255)]


def _exposure(ex):
    """ln of the light let in (time, aperture, ISO) from an Exif IFD, or None."""
    try:
        t, n, iso = float(ex[0x829A]), float(ex[0x829D]), ex[0x8827]
        return math.log(t * float(iso[0] if isinstance(iso, tuple) else iso) / n ** 2)
    except (KeyError, TypeError, ValueError, ZeroDivisionError, IndexError):
        return None


def _tone_step(a, b, link, f_rel, pitch):
    """ln(light in a / light in b) of the common part, per channel, or None when too little of it is well exposed."""
    np = _np()
    from PIL import ImageFilter
    w = 320
    a, b = (_small(i, w).filter(ImageFilter.GaussianBlur(2)) for i in (a, b))
    h = b.height
    (pa, ma), (pb, mb) = (_warp(i, f_rel * w, pitch, 0, w, h, w / 2, h / 2) for i in (a, b))
    pa, pb = np.asarray(pa, dtype=np.float32), np.asarray(pb, dtype=np.float32)
    gy, gx = np.mgrid[0:h, 0:w]
    u, v, c, s = gx - w / 2, gy - h / 2, math.cos(link["theta"]), math.sin(link["theta"])
    x, y = c * u - s * v + link["dx"] * w, s * u + c * v + link["dy"] * w
    ex, ey = (np.interp(y / w, link["rows"], link[k]) * w for k in ("ex", "ey"))
    xi, yi = np.round(x + ex + w / 2).astype(int), np.round(y + ey + h / 2).astype(int)
    ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h) & (np.asarray(mb) > 0)
    xi, yi = xi.clip(0, w - 1), yi.clip(0, h - 1)
    va = pa[yi, xi]
    ok &= np.asarray(ma)[yi, xi] > 0
    for v8 in (va, pb):  # neither burnt out nor black
        ok &= (v8.min(axis=2) > 10) & (v8.max(axis=2) < 235)
    if ok.sum() < w * h * 0.01:
        return None
    return np.median(np.log(_linear(va[ok] / 255) / _linear(pb[ok] / 255)), axis=0)


def _gains(frames, links, exposures, f_rel, pitch):
    """ln of the gain per frame and channel that makes the series equally bright, [n, 3].

    The neighbours' common part decides; the exposure data stand in where it is burnt out, black or contradicts them
    by more than one stop. Colour (automatic white balance) follows by at most 15 %, per step and in all. The brightness of the whole lies
    between those of the frames, where the middle of the panorama comes closest to a normal exposure; when even the
    brightest frame is too dark for that, above it by as much as the frames differ, at most one stop."""
    np = _np()
    stop, total = math.log(2), [np.zeros(3)]
    for a, b, link, ea, eb in zip(frames, frames[1:], links, exposures, exposures[1:]):
        told = None if ea is None or eb is None else ea - eb
        step = _tone_step(a, b, link, f_rel, pitch)
        if step is None:
            light, colour = told or 0.0, np.zeros(3)
        else:
            light, colour = float(step.mean()), step - step.mean()
            if told is not None and abs(light - told) > stop:
                light = told
        if told is not None and abs(told) < 0.05 and abs(light) < 0.15:
            light = 0.0  # same exposure: the rest is the lens or the match, not the camera
        colour = np.clip(colour, -math.log(1.15), math.log(1.15)) if np.abs(colour).max() > 0.04 else np.zeros(3)
        total.append(total[-1] + light + colour)
    g = np.array(total)
    light = g.mean(axis=1)
    colour = g - light[:, None]
    if np.ptp(light) > 0:
        lum = np.concatenate([np.log(np.maximum(_linear(np.asarray(_small(i, 128).convert("L")) / 255.0), 1e-4)).ravel()
                              + l for i, l in zip(frames, light)])
        want = math.log(0.16) - float(np.median(lum))
        low, high = float(light.min()), float(light.max())
        shift, most = min(max(want, -high), min(stop, high - low) - low), 3 * stop
        if high - low <= 2 * most:  # all gains inside the limits, else the frames would differ again
            shift = min(max(shift, -most - low), most - high)
        light = np.clip(light + shift, -most, most)
    limit = math.log(1.15)
    return light[:, None] + np.clip(colour - colour.mean(axis=0), -limit, limit)


def _brighten(img, gain):
    """Picture times gain (ln, per channel) in light; white stays white, bright parts run softly into it.

    Large bright areas (a window, the sky) keep their own exposure, so nothing more burns out."""
    np, Image = _np(), _pil()
    from PIL import ImageFilter
    if np.abs(gain).max() < 0.01:
        return img
    x, table = _linear(np.arange(256) / 255.0), []
    for g in np.exp(gain):
        k = min(0.5, 0.5 / g)
        u = np.maximum(x - k, 0) / (1 - k)
        bend = g * (1 - k) / (1 - g * k)
        y = np.where(x <= k, g * x, g * k + (1 - g * k) * u * bend / (1 + u * (bend - 1)))
        table += _srgb(y)
    v = np.arange(256.0)
    keep = np.clip((v - 150) / 75, 0, 1)
    more = np.array(table).reshape(3, 256).mean(axis=0)
    if gain.mean() > 0:  # what is brighter stays brighter: the lift ends on a line that meets the picture at 225
        want = np.maximum(np.minimum(more, v + 0.6 * (225 - v)), v)
        keep = np.where(more - v > 0.5, (more - want) / np.maximum(more - v, 0.5), keep)
    bright = _small(img, 256).convert("L").point([int(k * 255 + 0.5) for k in keep])
    bright = bright.filter(ImageFilter.GaussianBlur(2)).resize(img.size, Image.BICUBIC)
    return Image.composite(img, img.point(table), bright)


# ---------- main step ----------
# How a series is turned so that the pan runs left to right in the picture data (PIL transpose operations).
_TURN = {"right": (), "left": ("ROTATE_180",), "down": ("ROTATE_90",), "up": ("ROTATE_270",)}
WAYS = tuple(_TURN)
_BACK = {"right": (), "left": ("ROTATE_180",), "down": ("ROTATE_270",), "up": ("ROTATE_90",)}


def _turn(img, ops):
    Image = _pil()
    for op in ops:
        img = img.transpose(getattr(Image, op))
    return img


def _place(frames, f_rel, pitch, progress=None):
    """Chain of the neighbours: [(x, y, theta)] in picture widths relative to the first frame, and the matches."""
    pos, links = [(0.0, 0.0, 0.0)], []
    for i in range(1, len(frames)):
        m = _match(frames[i - 1], frames[i], f_rel, pitch)
        if m["score"] < MIN_SCORE:
            err = StitchError("Frames %d and %d do not overlap enough" % (i, i + 1))
            err.link = i - 1
            raise err
        links.append(m)
        x, y, t = pos[-1]
        c, s = math.cos(t), math.sin(t)
        pos.append((x + c * m["dx"] - s * m["dy"], y + s * m["dx"] + c * m["dy"], t + m["theta"]))
        if progress:
            progress(i)
    return pos, links


def _bend(link, following, w):
    """Local shift of a frame towards the one on its left: full at that seam, gone at the next seam."""
    np = _np()
    start = link["dx"] / 2                       # middle of the overlap, seen from the left frame's centre
    end = start + min(0.45, following["dx"] if following else 0.45)
    c, s = math.cos(link["theta"]), math.sin(link["theta"])

    def bend(u, v):
        x, y = (c * u - s * v) / w + link["dx"], (s * u + c * v) / w + link["dy"]
        k = np.clip((end - x) / (end - start), 0, 1) * w
        ex, ey = np.interp(y, link["rows"], link["ex"]) * k, np.interp(y, link["rows"], link["ey"]) * k
        return c * ex + s * ey, -s * ex + c * ey
    return bend


def _layers(link):
    """The link split into (upper, lower) where its bands jump from far to near things, or None without a jump."""
    np = _np()
    step = np.abs(np.diff(link["ex"]))
    if not len(step) or step.max() < LAYER_STEP:
        return None
    j = int(step.argmax()) + 1
    out = []
    for s in (slice(0, j), slice(j, None)):
        rows, ex = link["rows"][s], link["ex"][s]
        # sideways one straight line per layer (median of the slopes): upright edges stay straight, a stray band has
        # no say. The height stays per band, else level edges get a step at the seam.
        up, lo = np.triu_indices(len(rows), 1)
        m = float(np.median((ex[lo] - ex[up]) / (rows[lo] - rows[up]))) if len(rows) > 2 else 0.0
        part = {"rows": rows, "ex": np.median(ex - m * rows) + m * rows, "ey": link["ey"][s]}
        out.append({**link, **part})
    return tuple(out)


def _layer_misfit(a, b, layers, f_rel, pitch):
    """(picture b on the cylinder, its difference to a with each layer's shift, where both exist), 640 px wide."""
    np = _np()
    w = 640
    a, b = _small(a, w), _small(b, w)
    h = b.height
    (pa, ma), (pb, mb) = (_warp(i, f_rel * w, pitch, 0, w, h, w / 2, h / 2) for i in (a, b))
    pa, pb = np.asarray(pa, dtype=np.float32), np.asarray(pb, dtype=np.float32)
    ma, mb = np.asarray(ma) > 0, np.asarray(mb) > 0
    gy, gx = np.mgrid[0:h, 0:w]
    u, v = gx - w / 2, gy - h / 2
    diff, both = [], mb
    for l in layers:
        c, s = math.cos(l["theta"]), math.sin(l["theta"])
        x, y = c * u - s * v + l["dx"] * w, s * u + c * v + l["dy"] * w
        ex, ey = (np.interp(y / w, l["rows"], l[k]) * w for k in ("ex", "ey"))
        xi, yi = np.round(x + ex + w / 2).astype(int), np.round(y + ey + h / 2).astype(int)
        ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)
        xi, yi = xi.clip(0, w - 1), yi.clip(0, h - 1)
        both = both & ok & ma[yi, xi]
        diff.append(np.minimum(np.abs(pa[yi, xi] - pb).mean(axis=2), 40))
    return pb, diff, both


def _layer_edge(pb, diff, both, layers):
    """Where the lower layer of picture b starts: one height per column of the cylinder, in picture widths.

    A line from left to right that crosses as little as possible: along the outline of near things (a table, a bag) or
    through plain areas. In the overlap with picture a, the layer that fits a better decides (from _layer_misfit)."""
    np = _np()
    h, w = both.shape
    fit = np.where(both, diff[0] - diff[1], 0.0)  # > 0: the lower layer fits better
    r = np.arange(h)
    mid = (layers[0]["rows"][-1] + layers[1]["rows"][0]) / 2 * w + h / 2
    cost = np.cumsum(np.vstack([np.zeros((1, w)), fit]), axis=0)[:h] * 0.15
    cost += np.maximum(np.abs(r - mid) - h * 0.06, 0)[:, None] * 0.3  # stays near the jump of the bands
    acc, back = cost[:, 0], np.zeros((h, w), dtype=int)
    for x in range(1, w):
        steps = []
        for k in range(-6, 7):
            q = np.clip(r + k, 0, h - 1)
            steps.append(acc[q] + 3.0 * np.abs(pb[r, x] - pb[q, x - 1]).mean(axis=1) + 0.6 * abs(k))
        best = np.argmin(steps, axis=0)
        acc = np.min(steps, axis=0) + cost[:, x]
        back[:, x] = np.clip(r + best - 6, 0, h - 1)
    edge, y = np.empty(w), int(acc.argmin())
    for x in range(w - 1, -1, -1):
        edge[x], y = y, back[y, x]
    # highest place nearby: the outline itself belongs to the near thing
    pad = np.pad(edge, 2, mode="edge")
    return (np.min([pad[i:i + w] for i in range(5)], axis=0) - 1 - h / 2) / w


def _best_edge(a, b, gain, layers, f_rel, pitch):
    """_layer_edge of a pair. gain: ln of the light a needs more than b (per channel) to be equally bright.

    With a step in brightness neither layer seems to fit, and the edge can run across the background, which then
    appears twice. So it is also looked for on equally bright frames and taken from there when it clearly fits better."""
    np = _np()
    edge = _layer_edge(*_layer_misfit(a, b, layers, f_rel, pitch), layers)
    if np.abs(gain).max() < 0.05:
        return edge
    x = _linear(np.arange(256) / 255.0)
    a, b = (i.point([v for g in np.minimum(k, 0) for v in _srgb(x * math.exp(g))])  # the brighter one gets darker
            for i, k in ((a, gain), (b, -gain)))
    even = _layer_misfit(a, b, layers, f_rel, pitch)
    other, (_, diff, both) = _layer_edge(*even, layers), even
    h, w = both.shape
    y = (np.arange(h)[:, None] + 0.5 - h / 2) / w
    old, new = (np.where(y > e, diff[1], diff[0])[both].sum() for e in (edge, other))
    return other if new < EDGE_GAIN * old else edge


def _warp_layers(img, f, pitch, theta, out_w, out_h, dx, dy, bends, edge, spread):
    """_warp of a picture with a far (upper) and a near (lower) layer, each with its own bend; the near one covers.
    Also returns where the edge between them is closer than `spread`."""
    np = _np()
    w = img.width
    at = (np.arange(len(edge)) + 0.5) / len(edge) - 0.5
    (far, far_ok), (near, near_ok) = (
        tuple(np.asarray(i) for i in _warp(img, f, pitch, theta, out_w, out_h, dx, dy, b)) for b in bends)
    c, s = math.cos(theta), math.sin(theta)
    pick = np.empty((out_h, out_w), dtype=np.float32)
    gx = np.arange(out_w) - dx
    for y0 in range(0, out_h, 256):  # in strips: small memory
        gy = np.arange(y0, min(out_h, y0 + 256))[:, None] - dy
        u, v = c * gx + s * gy, -s * gx + c * gy
        du, dv = bends[1](u, v)
        pick[y0:y0 + 256] = (v - dv) / w > np.interp((u - du) / w, at, edge)
    soft = np.clip(_blur(pick, max(2.0, w / 1000)), 0, 1)
    soft[near_ok == 0], soft[(far_ok == 0) & (near_ok > 0)] = 0.0, 1.0
    out = np.empty_like(far)
    for ch in range(3):
        out[..., ch] = far[..., ch] * (1 - soft) + near[..., ch] * soft + 0.5
    # beside the edge things can appear twice or be missing: as far as the two layers shift against each other
    line = np.abs(_blur(pick, spread) - 0.5) < 0.49
    return out, np.where(pick > 0, near_ok, far_ok), line


def _level(pos):
    """Turn the whole chain so that the centres lie on a horizontal line (the camera was panned, not climbed)."""
    x0, y0, _ = pos[0]
    x1, y1, _ = pos[-1]
    a = -math.atan2(y1 - y0, x1 - x0)
    a = max(-math.radians(10), min(math.radians(10), a))
    c, s = math.cos(a), math.sin(a)
    return [(c * x - s * y, s * x + c * y, t + a) for x, y, t in pos]


def _place_near(frames, f_rel, pitch, progress=None):
    """_place; when a pair fails, the pitches 3 and 6 degrees beside the found one. With little overlap the pitch of
    the whole series is not sharp, and a pair can fail at one pitch and match clearly at the next."""
    try:
        return (pitch,) + _place(frames, f_rel, pitch, progress)
    except StitchError as e:
        failed = e
    for step in (3, 6):
        found = []
        for p in (pitch - math.radians(step), pitch + math.radians(step)):
            try:
                pos, links = _place(frames, f_rel, p, progress)
            except StitchError:
                continue  # the pairs before the failed one matched at the first pitch: they need no better score
            found.append((min(m["score"] for m in links[failed.link:]), p, pos, links))
        best = max(found, key=lambda x: x[0], default=None)
        if best and best[0] >= RETRY_SCORE:
            return best[1:]
    raise failed


def stitch(paths, dest, direction=None, quality=95, progress=None, way=None):
    """Join JPG frames (in shooting order) into dest. Returns {"width", "height", "score", "frames"}.

    direction: the camera's code; 1 = left to right (checked on an E-M1). Any other code is not verified, so all
    four pan directions are tried and the best match wins. way: "right", "left", "up" or "down" in the stored picture
    (not turned by the orientation tag) when the caller knows it, wins over direction. Raises StitchError when the frames do not match.
    """
    np, Image = _np(), _pil()
    from PIL import ImageFile
    from . import exif
    if not 2 <= len(paths) <= MAX_FRAMES:
        raise StitchError("A panorama needs 2 to %d frames" % MAX_FRAMES)
    n, total = len(paths), 2 * len(paths) - 1
    tell = (lambda d: progress(d, total)) if progress else (lambda d: None)
    info, size, icc, orient, small, exposures = None, None, None, 1, [], []
    for p in paths:
        with Image.open(p) as im:
            if size is None:
                size, icc, orient = im.size, im.info.get("icc_profile"), im.getexif().get(0x0112) or 1
                with open(p, "rb") as fh:
                    info = exif.picture_info(fh.read(exif.HEAD_BYTES)) or {}
                src_exif = im.getexif()
            elif im.size != size:
                raise StitchError("The frames have different sizes")
            exposures.append(_exposure(im.getexif().get_ifd(0x8769)))
            im.draft("RGB", (ALIGN_W[1], ALIGN_W[1]))
            small.append(im.convert("RGB"))
    focal = info.get("focal")
    if not focal:
        raise StitchError("No focal length in the picture data")
    w, h = size
    f_px = focal * max(w, h * 4 / 3) / SENSOR_W_MM  # aspects narrower than 4:3 crop the width
    # held upright (orientation set), code 1 is not verified either
    ways = ["right"] if direction == 1 and orient == 1 else ["right", "left", "down", "up"]
    if way in _TURN:
        ways = [way]
    if len(ways) > 1:
        def first(way):
            a, b = (_turn(s, _TURN[way]) for s in small[:2])
            f_rel = f_px / (w if way in ("right", "left") else h)
            return _match(a, b, f_rel, _find_pitch((a, b), f_rel))["score"]
        ways = [max(ways, key=first)]
    way = ways[0]
    frames = [_turn(s, _TURN[way]) for s in small]
    if way in ("down", "up"):
        w, h = h, w
    pitch = _find_pitch(frames, f_px / w)
    pitch, pos, links = _place_near(frames, f_px / w, pitch, tell)
    gains = _gains(frames, links, exposures, f_px / w, pitch)
    pos = _level(pos)
    # output size: rims of all frames
    ox, oy = _outline(w, h, f_px, pitch)
    xs = [x * w + math.cos(t) * ox - math.sin(t) * oy for x, y, t in pos]
    ys = [y * w + math.sin(t) * ox + math.cos(t) * oy for x, y, t in pos]
    left, top = min(float(x.min()) for x in xs), min(float(y.min()) for y in ys)
    cw, ch = math.ceil(max(float(x.max()) for x in xs) - left), math.ceil(max(float(y.max()) for y in ys) - top)
    zoom = min(1.0, JPEG_MAX / cw)
    cw, ch = min(JPEG_MAX, math.ceil(cw * zoom)), math.ceil(ch * zoom)
    canvas, have = np.zeros((ch, cw, 3), dtype=np.uint8), np.zeros((ch, cw), dtype=bool)
    for i, p in enumerate(paths):
        with Image.open(p) as im:
            full = _brighten(_turn(im.convert("RGB"), _TURN[way]), gains[i])
        if zoom < 1:
            full = full.resize((round(w * zoom), round(h * zoom)), Image.LANCZOS)
        x, y, t = pos[i]
        cx, cy = (x * w - left) * zoom, (y * w - top) * zoom
        x0 = max(0, math.floor((float(xs[i].min()) - left) * zoom))
        x1 = min(cw, math.ceil((float(xs[i].max()) - left) * zoom))
        geo = (full, f_px * zoom, pitch, t, x1 - x0, ch, cx - x0, cy)
        after = links[i] if i < len(links) else None
        layers = _layers(links[i - 1]) if i else None
        doubt = None
        if layers:
            jump = abs(layers[1]["ex"][0] - layers[0]["ex"][-1])
            edge = _best_edge(frames[i - 1], frames[i], gains[i - 1] - gains[i], layers, f_px / w, pitch)
            rgb, mask, doubt = _warp_layers(*geo, [_bend(l, after, w * zoom) for l in layers], edge,
                                            max(8.0, jump * w * zoom))
        else:
            rgb, mask = _warp(*geo, _bend(links[i - 1], after, w * zoom) if i else None)
        rgb, mask = np.asarray(rgb), np.asarray(mask) > 0
        if i == 0:
            canvas[:, x0:x1][mask], have[:, x0:x1][mask] = rgb[mask], True
        else:
            _join(canvas, have, rgb, mask, x0, doubt)
        tell(n + i)
    out = _turn(Image.fromarray(canvas).crop(_crop_box(have)), _BACK[way])
    ex = _exif(src_exif, n, orient, out.size)
    extra = {"icc_profile": icc} if icc else {}
    ImageFile.MAXBLOCK = max(ImageFile.MAXBLOCK, 1 << 22)
    part = dest + ".part"
    try:
        out.save(part, "JPEG", quality=quality, subsampling=0, exif=ex, **extra)
        try:
            os.link(part, dest)  # fails when dest was created meanwhile: nothing is overwritten
        except FileExistsError:
            raise StitchError("%s exists already" % os.path.basename(dest))
        except OSError:  # volume without hard links
            if os.path.exists(dest):
                raise StitchError("%s exists already" % os.path.basename(dest))
            os.rename(part, dest)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return {"width": out.width, "height": out.height, "score": round(min(m["score"] for m in links), 2), "frames": n}


# Exif tags taken over from the first picture. Left out: MakerNote, sizes and thumbnail (wrong for the result).
_KEEP_EXIF = (0x829A, 0x829D, 0x8822, 0x8827, 0x8830, 0x9000, 0x9003, 0x9004, 0x9010, 0x9011, 0x9012, 0x9204, 0x9205,
              0x9207, 0x9208, 0x9209, 0x920A, 0xA001, 0xA402, 0xA403, 0xA406, 0xA432, 0xA434, 0xA500)


def _exif(src_exif, n, orient, size):
    """Shooting data of the first picture for the panorama, without the MakerNote: it must not look like a frame of a
    series. No projection data (GPano): the picture is not a full or partial sphere."""
    ex, sub = _pil().Exif(), src_exif.get_ifd(0x8769)
    for tag in (0x010F, 0x0110, 0x0132, 0x013E, 0x013F):  # camera, time, white point and primaries (Adobe RGB)
        if tag in src_exif:
            ex[tag] = src_exif[tag]
    for tag in (0x013B, 0x8298):  # Artist, Copyright: the camera fills unused ones with zero bytes
        text = str(src_exif.get(tag, "")).strip("\0 ")
        if text:
            ex[tag] = text
    ex[0x010E] = "Panorama, %d pictures" % n  # exposure data below: first picture
    ex[0x0112] = orient
    gps = src_exif.get_ifd(0x8825)
    if gps:
        ex.get_ifd(0x8825).update(gps)
    dst = ex.get_ifd(0x8769)
    for tag in _KEEP_EXIF:
        if tag in sub:
            dst[tag] = sub[tag]
    dst[0xA002], dst[0xA003] = size
    if sub.get(0xA005):  # interoperability "R03": tells readers without a profile that this is Adobe RGB
        dst[0xA005] = {k: v for k, v in src_exif.get_ifd(0xA005).items() if k in (1, 2)}
    return ex


def main(argv=None):
    p = argparse.ArgumentParser(description="Join the frames of a panorama series (JPG, in shooting order).")
    p.add_argument("dest", help="new JPG file")
    p.add_argument("frames", nargs="+")
    p.add_argument("--direction", type=int, help="pan direction code of the camera (1 = left to right); default: try all")
    a = p.parse_args(argv)
    if os.path.exists(a.dest):
        p.error("%s exists already" % a.dest)
    print(stitch(a.frames, a.dest, a.direction))


if __name__ == "__main__":
    main()
