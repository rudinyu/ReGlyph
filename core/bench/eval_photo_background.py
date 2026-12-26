"""Prototype for ADR 0024: repairing photo backgrounds, measured on made-up pictures.

    uv run --offline --project core python core/bench/eval_photo_background.py OUT_DIR [--seeds 2] [--only sky,leaves]

Not product code: nothing here is imported by the app. The pictures are drawn by this script, so
the background behind the text is known. **They are not real photos**; the figures say which
method is better on them, not how good a real photo comes out.

For every ground (KINDS) x lettering (STYLES) x seed:

1. product: ``raster_edit.erase_line`` and ``raster_edit.apply`` as they are: what they answer today;
2. mask: how much of the lettering the product's ink mask and the proposed one (the fitted
   glyphs with the outline or shadow measured around them) cover, and how much ground they take;
3. fill: each method on the same (true) mask, against the true ground. ``cv2.inpaint`` is in the
   development wheel only: the OpenCV the releases ship has no photo module (ADR 0013);
4. rehearsal: the same hole is moved to clean ground beside the text, filled there and compared
   with what is really there. That needs no truth, so the app could do it: does it foretell (3)?
5. pattern: how regular and fine the ground is, to tell security printing from photos;
6. style: colour, blur, outline and shadow measured from the picture, and the new text drawn with
   them, against the text drawn as the old one really was.

Writes results.json, summary.txt, sheets/*.png (zoomed comparisons) and blind/*.png (the fills
without names, shuffled; key in blind/key.json) for judging by eye.
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import sys
import time
import zlib
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "src"))
import reglyph_core  # noqa: E402
from reglyph_core.render import inpaint, patchmatch, raster_edit  # noqa: E402
from reglyph_core.render.text_renderer import FaceRef, RenderParams, render  # noqa: E402

FONT = ROOT / "fonts" / "bundled"
H, W = 330, 1000
TEXT, NEW = "特價 NT$ 1,280 元", "特價 NT$ 3,975 元"


# ---------------------------------------------------------------- the grounds


def _noise(rng, beta: float, h: int = H, w: int = W, stretch: float = 1.0) -> np.ndarray:
    """Gaussian noise with a 1/f^beta amplitude spectrum, spread 1 (natural pictures: about 1)."""
    fy, fx = np.fft.fftfreq(h)[:, None] * stretch, np.fft.rfftfreq(w)[None, :]
    f = np.maximum(np.hypot(fy, fx), 1.0 / max(h, w))
    n = np.fft.irfft2(np.fft.rfft2(rng.normal(0, 1, (h, w))) / f ** beta, s=(h, w))
    return ((n - n.mean()) / n.std()).astype(np.float32)


def _leaves(rng, small: float, big: float, colours, n: int = 6000, soft: float = 0.0) -> np.ndarray:
    """Dead leaves: overlapping shapes with power-law sizes, which has the edges, occlusions and
    scale statistics of natural pictures (Lee, Mumford and Huang 2001)."""
    img = np.zeros((H, W, 3), np.uint8)
    for _ in range(n):
        r = (small ** -2 - rng.random() * (small ** -2 - big ** -2)) ** -0.5
        c = np.array(colours[rng.integers(len(colours))], float) * rng.uniform(0.6, 1.25)
        cv2.ellipse(img, (int(rng.integers(W)), int(rng.integers(H))), (max(1, int(r)), max(1, int(r * rng.uniform(.3, 1)))),
                    float(rng.uniform(0, 180)), 0, 360, np.clip(c, 0, 255).tolist(), -1, cv2.LINE_AA)
    return cv2.GaussianBlur(img, (0, 0), soft) if soft else img


def ground(kind: str, rng) -> np.ndarray:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    z = float(rng.uniform(.7, 1.5))  # how large the pattern is; other pictures have other scales
    if kind == "gradient":
        g = np.stack([200 - xx * .05, 160 + yy * .12, 120 + xx * .06], -1)
    elif kind == "sky":  # curved shading with soft clouds
        c = np.clip(_noise(rng, 2.0) * 28 + 20, 0, 90)[..., None]
        g = np.stack([215 - yy * .12, 150 + yy * .16, 80 + yy * .3], -1) + c
    elif kind == "bokeh":  # out of focus
        g = _leaves(rng, 18, 90, [(60, 90, 170), (40, 60, 80), (120, 170, 210), (50, 90, 60)], 500, soft=14)
    elif kind == "skin":  # smooth shading with fine pores
        s = 175 + 45 * np.sin(xx / 260 + rng.random() * 6) * np.cos(yy / 190) + _noise(rng, .4) * 3
        g = np.stack([s * .72, s * .84, s * 1.05], -1)
    elif kind == "concrete":
        g = (150 + _noise(rng, .8) * 14)[..., None] * np.array([.97, 1, 1.02])
    elif kind == "wood":
        s = np.sin((yy + _noise(rng, 1.6, stretch=5) * 16) * 2 * np.pi / (26 * z)) * 14 + _noise(rng, .9, stretch=.06) * 9
        g = np.stack([75 + s, 115 + s, 165 + s], -1)
    elif kind == "leaves":  # foliage: detail at every scale
        g = _leaves(rng, 3, 60, [(40, 120, 70), (30, 80, 50), (70, 160, 110), (25, 50, 30), (90, 170, 160)])
    elif kind == "objects":  # large things with sharp edges
        g = _leaves(rng, 30, 220, [(200, 190, 180), (60, 60, 160), (150, 110, 60), (90, 160, 200), (120, 120, 120)], 500, soft=.8)
        g = g + _noise(rng, .8)[..., None] * 3
    elif kind == "city":  # straight edges and windows
        g = np.stack([190 - yy * .1, 170 + yy * .05, 150 + yy * .1], -1).copy()
        x = 0
        while x < W:
            w, top, sy, sx = int(rng.integers(60, 150)), int(rng.integers(10, 150)), int(26 * z), int(20 * z)
            c = np.array([90, 95, 100]) * rng.uniform(.6, 1.7)
            g[top:, x:x + w] = c
            for wy in range(top + 12, H, sy):
                for wx in range(x + 8, x + w - sx // 2 - 2, sx):
                    g[wy:wy + sy // 2, wx:wx + sx // 2] = c * rng.uniform(.5, 1.5)
            x += w
    elif kind == "brick":  # regular, yet a photo
        g = np.full((H, W, 3), (150, 160, 165), np.float32)
        bh, bw = int(30 * z), int(80 * z)
        for r, y in enumerate(range(0, H, bh)):
            for x in range(-(r % 2) * bw // 2, W, bw):
                cv2.rectangle(g, (x + 2, y + 2), (x + bw - 4, y + bh - 4), (np.array([60, 75, 150.]) * rng.uniform(.75, 1.25)).tolist(), -1)
        g = g + _noise(rng, .8)[..., None] * 7
    elif kind == "halftone":  # a photo in print, scanned: 45 degree screen
        s = (_noise(rng, 2.0) * 35 + 150) / 255
        d = .5 + .25 * (np.cos((xx + yy) * 2 * np.pi / (9 * z)) + np.cos((xx - yy) * 2 * np.pi / (9 * z)))
        g = cv2.GaussianBlur(np.where(d < s, 235, 70).astype(np.float32), (0, 0), 1.2)[..., None] * np.array([1, .95, .9])
    elif kind == "weave":  # patterned paper, repaired today (ADR 0002)
        s = 225 + 12 * np.sin(xx * 2 * np.pi / 7) * np.sin(yy * 2 * np.pi / 7) + 8 * np.sin((xx + yy) * 2 * np.pi / 23)
        g = np.stack([s - 6, s + 4, s], -1)
    elif kind == "guilloche":  # security printing: interlaced fine lines in two inks
        g = np.full((H, W, 3), 238, np.float32)
        for k in range(-20, 60):
            for ph, c in ((0, (190, 170, 110)), (np.pi, (130, 150, 205))):
                xs = np.arange(0, W + 4, 4)
                ys = k * 8 * z + 24 * np.sin(xs / 47 + ph) + 11 * np.sin(xs / 19 + k * .22 + rng.random() * .01)
                cv2.polylines(g, [np.stack([xs, ys], -1).astype(np.int32)], False, c, 1, cv2.LINE_AA)
    elif kind == "rosette":  # security printing: a rosette over a fine wavy tint
        s = 232 + 10 * np.sin((yy + 6 * np.sin(xx / 31)) * 2 * np.pi / (5 * z))
        g = np.stack([s, s - 6, s - 14], -1).copy()
        t = np.linspace(0, 2 * np.pi, 1500)
        for cx in range(80, W, 190):
            for a in range(0, 12):
                r = 70 + 30 * np.sin(9 * t + a * 2 * np.pi / 12)
                p = np.stack([cx + r * np.cos(t), H / 2 + r * np.sin(t)], -1)
                cv2.polylines(g, [np.round(p * 8).astype(np.int32)], True, (150, 120, 180), 1, cv2.LINE_AA, 3)
    else:
        raise ValueError(kind)
    g = np.asarray(g, np.float32)
    if kind not in ("weave", "guilloche", "rosette", "halftone"):
        g = cv2.GaussianBlur(g, (0, 0), .7)  # the lens
    g = g + rng.normal(0, 2.0, (H, W, 1)) + rng.normal(0, 1.0, (H, W, 3))  # the sensor
    return np.clip(g, 0, 255).astype(np.uint8)


PHOTO = ["gradient", "sky", "bokeh", "skin", "concrete", "wood", "leaves", "objects", "city", "brick"]
PRINT = ["halftone", "weave", "guilloche", "rosette"]
SECURITY = {"guilloche", "rosette"}
KINDS = PHOTO + PRINT

# ---------------------------------------------------------------- the lettering

# size, face, colour (BGR), outline (px, colour), shadow (dx, dy, blur, strength), JPEG quality
STYLES = {
    "dark": (46, "NotoSansCJKtc-Regular.otf", (28, 26, 24), None, None, None),
    "white": (46, "NotoSansCJKtc-Bold.otf", (250, 250, 250), None, None, 85),
    "big": (92, "NotoSansCJKtc-Bold.otf", (250, 250, 250), None, None, 85),
    "outline": (56, "NotoSansCJKtc-Bold.otf", (250, 250, 250), (3, (20, 20, 20)), None, 85),
    "shadow": (56, "NotoSansCJKtc-Bold.otf", (60, 230, 250), None, (3, 4, 2.0, .7), 85),
}


def coverage(text: str, p: RenderParams, at) -> np.ndarray:
    r = render(text, p)
    m = np.float32([[1, 0, at[0] - r.origin[0]], [0, 1, at[1] - r.origin[1]]])
    return np.clip(cv2.warpAffine(r.coverage, m, (W, H)), 0, 1)


def letter(bg: np.ndarray, cov: np.ndarray, colour, outline=None, shadow=None) -> np.ndarray:
    out = bg.astype(np.float32)
    if shadow:
        dx, dy, blur, k = shadow
        s = cv2.GaussianBlur(cv2.warpAffine(cov, np.float32([[1, 0, dx], [0, 1, dy]]), (W, H)), (0, 0), blur)
        out *= 1 - k * s[..., None]
    if outline:
        w, c = outline
        o = cv2.dilate(cov, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * w + 1, 2 * w + 1)))[..., None]
        out = out * (1 - o) + np.array(c, np.float32) * o
    a = cov[..., None]
    return np.clip(out * (1 - a) + np.array(colour, np.float32) * a, 0, 255).astype(np.uint8)


def jpeg(img: np.ndarray, q) -> np.ndarray:
    return img if q is None else cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1], 1)


def scene(kind: str, style: str, seed: int) -> dict:
    size, face, colour, outline, shadow, q = STYLES[style]
    bg = ground(kind, np.random.default_rng(zlib.crc32(f"{kind}|{seed}".encode())))
    p = RenderParams(FaceRef(str(FONT / face)), size, color=colour, blur_sigma=.7)
    adv = render(TEXT, p).advance
    at = ((W - adv) / 2, H / 2 + size * .35)
    cov = coverage(TEXT, p, at)
    img = jpeg(letter(bg, cov, colour, outline, shadow), q)
    truth = jpeg(bg, q)
    r = render(TEXT, p)
    top, bot = at[1] - size * .88, at[1] + size * .14
    chars = [(c, (at[0] + r.char_x[i], top, at[0] + (r.char_x[i + 1] if i + 1 < len(TEXT) else adv), bot), .99)
             for i, c in enumerate(TEXT)]
    quad = ((at[0], top), (at[0] + adv, top), (at[0] + adv, bot), (at[0], bot))
    # what the lettering changed, outline and shadow and all
    touched = cv2.absdiff(letter(bg, cov, colour, outline, shadow), bg).max(axis=2) > 6
    hole = cv2.dilate((touched | (cov > .02)).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    return dict(bg=truth, img=img, p=p, at=at, cov=cov, hole=hole, lh=bot - top,
                geo=raster_edit.LineGeometry(quad, tuple(chars)), quality=q, colour=colour, outline=outline, shadow=shadow)


# ---------------------------------------------------------------- the fills


def membrane(img: np.ndarray, hole: np.ndarray, use: np.ndarray | None = None) -> np.ndarray:
    """The smoothest surface through the hole's edge (Laplace's equation). ``use``: pixels to
    take the edge from (default: all outside the hole). Coarse to fine, then relaxed."""
    use = ~hole if use is None else use & ~hole
    f, m = img.astype(np.float32), use.astype(np.float32)

    def solve(v, w):
        h_, w_ = w.shape
        if min(h_, w_) <= 4 or w.min() > 0:
            fill = (v * w[..., None]).sum((0, 1)) / max(float(w.sum()), 1e-6)
            return np.where(w[..., None] > 0, v, fill)
        s = cv2.resize(w, ((w_ + 1) // 2, (h_ + 1) // 2), interpolation=cv2.INTER_AREA)
        c = cv2.resize(v * w[..., None], (s.shape[1], s.shape[0]), interpolation=cv2.INTER_AREA) / np.maximum(s, 1e-6)[..., None]
        up = cv2.resize(solve(c, (s > 1e-3).astype(np.float32)).astype(np.float32), (w_, h_), interpolation=cv2.INTER_LINEAR)
        x = np.where(w[..., None] > 0, v, up).astype(np.float32)
        free = w == 0
        for _ in range(24):
            b = cv2.blur(x, (3, 3), borderType=cv2.BORDER_REPLICATE)
            x[free] = b[free]
        return x

    out = solve(f, m)
    res = f.copy()
    res[hole] = out[hole]
    return res


def _to8(f: np.ndarray, img: np.ndarray, hole: np.ndarray) -> np.ndarray:
    out = img.copy()
    out[hole] = np.clip(f[hole], 0, 255).astype(np.uint8)
    return out


def _ring(hole: np.ndarray, n: int, avoid=None) -> np.ndarray:
    r = (cv2.dilate(hole.astype(np.uint8), np.ones((2 * n + 1, 2 * n + 1), np.uint8)) > 0) & ~hole
    return r if avoid is None else r & ~avoid


def fill_smooth(img, hole, avoid, lh, seed):
    """Membrane plus the grain around the hole."""
    f = membrane(img, hole, ~avoid)
    ring = _ring(hole, max(3, int(lh / 4)), avoid)
    fine = img.astype(np.float32) - cv2.GaussianBlur(img.astype(np.float32), (0, 0), 1.0)
    v = fine[ring]
    sd = 1.4826 * float(np.median(np.abs(v - np.median(v)))) / .83 if len(v) else 0.0
    n = np.random.default_rng(seed).normal(0, sd, (*hole.shape, 1)).astype(np.float32)
    return _to8(f + n, img, hole)


def fill_layers(img, hole, avoid, lh, seed):
    """Two layers: shading by the membrane, detail by PatchMatch. Pieces are compared on their
    detail alone, so ground of another brightness can be copied from: the sources a photo has."""
    base_in = membrane(img, hole, ~avoid)
    known = membrane(base_in, avoid & ~hole) if (avoid & ~hole).any() else base_in  # nothing of other ink in the shading
    base = cv2.GaussianBlur(known, (0, 0), max(3.0, lh / 5))
    detail = np.clip(img.astype(np.float32) - base + 128, 0, 255).astype(np.uint8)
    d, _ = patchmatch.fill(detail, hole, avoid & ~hole, seed)
    return _to8(base + d.astype(np.float32) - 128, img, hole)


def fill_patch(img, hole, avoid, lh, seed):
    return patchmatch.fill(img, hole, avoid & ~hole, seed)[0]


def fill_clone(img, hole, avoid, lh, seed):
    return inpaint.clone_fill(img, hole.astype(np.uint8) * 255, (hole | avoid).astype(np.uint8) * 255, lh)


def fill_plane(img, hole, avoid, lh, seed):
    ring = (_ring(hole, int(lh / 2), avoid)).astype(np.uint8) * 255
    return inpaint.fill(img, hole.astype(np.uint8) * 255, inpaint.fit_background(img, ring), seed)


def _cv(flag):
    def f(img, hole, avoid, lh, seed):
        return cv2.inpaint(img, (hole | avoid).astype(np.uint8), 4, flag)
    return f


FILLS = {"plane": fill_plane, "clone": fill_clone, "patch": fill_patch, "smooth": fill_smooth, "layers": fill_layers,
         "telea": _cv(cv2.INPAINT_TELEA), "ns": _cv(cv2.INPAINT_NS)}
GOOD = .7  # rehearsed 'visible' up to which nothing better is looked for
AUTO = ("smooth", "layers")  # what the rehearsal chooses between: both need only what is shipped


def run(name: str, img, hole, avoid, lh, seed):
    """One fill in the window it needs: (picture or None, seconds)."""
    ys, xs = np.nonzero(hole)
    m = int(2 * lh) + 8
    w = (slice(max(0, ys.min() - m), ys.max() + m), slice(max(0, xs.min() - m), xs.max() + m))
    t = time.perf_counter()
    try:
        part = FILLS[name](img[w].copy(), hole[w], avoid[w], lh, seed)
    except (inpaint.ComplexBackground, patchmatch.NoSource):
        return None, time.perf_counter() - t
    out = img.copy()
    out[w][hole[w]] = part[hole[w]]
    return out, time.perf_counter() - t


# ---------------------------------------------------------------- how good


def score(out: np.ndarray, truth: np.ndarray, hole: np.ndarray, lh: float) -> dict:
    """tone: difference left after a slight blur (what shows at normal size), in gray levels;
    texture: strength of the fine detail in the hole over the truth's; visible: both over what the ground
    itself hides (its own variation at that size): the figure the levels are set on."""
    s = max(1.5, lh * .06)
    a, b = out.astype(np.float32), truth.astype(np.float32)
    d = cv2.GaussianBlur(a - b, (0, 0), s)[hole]
    tone = float(np.sqrt((d ** 2).mean()))
    near = hole | _ring(hole, int(lh / 2))
    g = cv2.GaussianBlur(b, (0, 0), s)
    own = float((g - cv2.GaussianBlur(b, (0, 0), 3 * s))[near].std())
    fine = [(x - cv2.GaussianBlur(x, (0, 0), s)) for x in (a, b)]
    have, want = float(fine[0][hole].std()), float(fine[1][hole].std())
    return dict(tone=tone, texture=have / max(want, .5),
                visible=math.hypot(tone / (2.0 + .5 * own), abs(have - want) / (1.5 + .25 * want)), rms=float(np.sqrt(((a - b)[hole] ** 2).mean())))


def rehearse(name: str, img, hole, avoid, lh, seed, places: int = 2) -> tuple[float | None, float]:
    """The fill tried where the ground is known: the hole moved off the text (a piece as long as
    fits), the worst 'visible' of a few places."""
    t = time.perf_counter()
    ys, xs = np.nonzero(hole)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    busy = hole | avoid
    w = min(x1 - x0, int(4 * lh))  # four characters are enough to tell
    got = []
    for k, (dy, sx) in enumerate([(-1, .5), (1, .5), (-1, .1), (1, .9), (-1, .9), (1, .1)]):
        if len(got) >= places:
            break
        sx0 = int(x0 + (x1 - x0 - w) * sx)
        piece = hole[y0:y1, sx0:sx0 + w]
        ty = y0 + dy * (y1 - y0 + 3)
        if ty < 0 or ty + piece.shape[0] > H or piece.sum() < 50:
            ty = 0 if dy < 0 else H - piece.shape[0]
        there = np.zeros_like(hole)
        there[ty:ty + piece.shape[0], sx0:sx0 + w] = piece
        there &= ~cv2.dilate(busy.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        if there.sum() < .5 * piece.sum():
            continue
        out, _ = run(name, img, there, busy & ~there, lh, seed + k)
        if out is not None:
            got.append(score(out, img, there, lh)["visible"])
    return (float(max(got)) if got else None), time.perf_counter() - t


# ---------------------------------------------------------------- the mask


def product_mask(s: dict) -> np.ndarray:
    """The ink the product finds (Otsu's threshold on the line), widened as ``inpaint.erase`` does."""
    q = np.array(s["geo"].quad)
    y0, y1 = int(q[:, 1].min()), int(q[:, 1].max())
    ink = raster_edit._ink(s["img"], slice(max(0, int(y0 - s["lh"])), int(y1 + s["lh"])))
    region = np.zeros((H, W), np.uint8)
    cv2.fillPoly(region, [np.round(q).astype(np.int32)], 255)
    halo = max(2, int(round(s["lh"] * .06)))
    return cv2.dilate(ink & cv2.dilate(region, np.ones((7, 7), np.uint8)), np.ones((2 * halo + 1, 2 * halo + 1), np.uint8)) > 0


def measure_style(s: dict, rng) -> dict:
    """What the lettering looks like, from the picture: the fitted glyphs are known (here with a
    fit's usual error: up to 1 px off, 1 % in size), the ground under them is guessed by a membrane
    from well outside; colour, blur and either an outline (width, colour) or a shadow (offset,
    blur, strength) are the ones that explain the pixels around the glyphs best."""
    size = s["p"].size_px * (1 + rng.uniform(-.01, .01))
    at = (s["at"][0] + rng.uniform(-1, 1), s["at"][1] + rng.uniform(-1, 1))
    q = np.array(s["geo"].quad)
    m = int(s["lh"] * .5)
    w = (slice(max(0, int(q[:, 1].min()) - m), int(q[:, 1].max()) + m), slice(max(0, int(q[:, 0].min()) - m), int(q[:, 0].max()) + m))
    img = s["img"].astype(np.float32)

    def cover(blur, dx=0.0, dy=0.0):
        return coverage(TEXT, s["p"].with_(size_px=size, blur_sigma=blur), (at[0] + dx, at[1] + dy))

    # a fit is refined on the picture itself: the size and shift that make the glyphs' pixels most alike
    def unlike(k, dx, dy):
        core = coverage(TEXT, s["p"].with_(size_px=size * k, blur_sigma=.5), (at[0] + dx, at[1] + dy)) > .95
        return float(img[core].std(axis=0).mean())

    steps = np.arange(-1.5, 1.51, .5)
    _, k, dx = min((unlike(k, dx, 0), k, dx) for k in np.arange(.985, 1.0151, .005) for dx in steps)
    _, dy = min((unlike(k, dx, dy), dy) for dy in steps)
    _, k, dx = min((unlike(k + e, dx + d, dy), k + e, dx + d) for e in (-.0025, 0, .0025) for d in (-.5, -.25, 0, .25, .5))
    size, at = size * k, (at[0] + dx, at[1] + dy)
    c0 = cover(.5)
    colour = np.median(img[cv2.erode((c0 > .95).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0], axis=0)
    dist = cv2.distanceTransform((c0 < .5).astype(np.uint8), cv2.DIST_L2, 5)
    far = max(7, int(s["lh"] * .2))
    rest = membrane(s["img"], dist <= far)
    zone = (dist <= far)[w]
    I, R = img[w][zone], rest[w][zone]

    def residual(under, cov):
        a = cov[w][zone][:, None]
        return float(np.minimum(np.abs(I - (under * (1 - a) + colour * a)), 60).mean())

    blur = min((.3, .7, 1.1, 1.6, 2.2), key=lambda b: residual(R, cover(b)))
    cov = cover(blur)
    plain = residual(R, cov)
    found = [(plain, dict(kind="plain"))]
    for k in range(1, max(3, int(s["lh"] * .1)) + 1):
        o = cv2.dilate(cov, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
        ring = (o > .95) & (dist > 1.5)
        if ring.sum() < 30:
            continue
        a, b = o[w][zone][:, None], 1 - cov[w][zone][:, None]
        x, y = a * b, I - (R * (1 - a) * b + colour * (1 - b))
        c = np.clip((x * y).sum(0) / max(float((x * x).sum()), 1e-6), 0, 255)  # least squares
        found.append((residual(R * (1 - a) + c * a, cov), dict(kind="outline", width=k, colour=c.tolist())))
    a = 1 - cov[w][zone][:, None]
    reach = max(3, int(s["lh"] * .1))
    for b in (1.0, 2.0, 3.5):
        sb = cv2.GaussianBlur(cov, (0, 0), b)
        for dy in range(-reach, reach + 1):
            for dx in range(-reach, reach + 1):
                v = cv2.warpAffine(sb, np.float32([[1, 0, dx], [0, 1, dy]]), (W, H))[w][zone][:, None]
                x, y = -(R * v * a), I - (R * a + colour * (1 - a))
                k = float(np.clip((x * y).sum() / max(float((x * x).sum()), 1e-6), 0, 1))
                if k > .1:
                    found.append((float(np.minimum(np.abs(y - k * x), 60).mean()), dict(kind="shadow", dx=dx, dy=dy, blur=b, strength=k)))
    r, deco = min(found, key=lambda f: f[0])
    if r > .9 * plain:  # not clearly better than bare letters: then it is the ground
        r, deco = plain, dict(kind="plain")
    if deco["kind"] == "outline":  # the edge was measured against the ground; now against the outline
        def again(b):
            c = cover(b)
            o = cv2.dilate(c, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * deco["width"] + 1,) * 2))[w][zone][:, None]
            return residual(R * (1 - o) + np.array(deco["colour"]) * o, c)
        blur = min((.3, .7, 1.1, 1.6, 2.2), key=again)
    return dict(colour=colour, blur=blur, at=at, size=size, deco=deco, residual=r, plain=plain)


def styled(st: dict, s: dict, text: str):
    """(coverage, outline, shadow) of ``text`` in the measured style, for ``letter``."""
    cov = coverage(text, s["p"].with_(size_px=st["size"], blur_sigma=st["blur"]), st["at"])
    d = st["deco"]
    return cov, ((d["width"], d["colour"]) if d["kind"] == "outline" else None), \
        ((d["dx"], d["dy"], d["blur"], d["strength"]) if d["kind"] == "shadow" else None)


def style_mask(st: dict, s: dict) -> np.ndarray:
    """The proposed mask: every pixel the measured lettering reaches, plus the edge of a fit's error."""
    cov, outline, shadow = styled(st, s, TEXT)
    white = np.full((H, W, 3), 255, np.uint8)
    m = cov > .02
    if outline:
        m |= cv2.absdiff(letter(white, cov, (255, 255, 255), (outline[0], (0, 0, 0))), white).max(axis=2) > 6
    if shadow:
        m |= cv2.absdiff(letter(white, cov, (255, 255, 255), None, shadow), white).max(axis=2) > 6
    halo = max(1, round(s["lh"] * .03))
    return cv2.dilate(m.astype(np.uint8), np.ones((2 * halo + 1, 2 * halo + 1), np.uint8)) > 0


# ---------------------------------------------------------------- security printing


def regularity(img: np.ndarray, hole: np.ndarray) -> float:
    """Share of the ground, in tiles, that repeats itself at a short step: fine printed lines and
    screens do, natural pictures do not."""
    g = cv2.cvtColor(_to8(membrane(img, hole), img, hole), cv2.COLOR_BGR2GRAY).astype(np.float32)
    g -= cv2.GaussianBlur(g, (0, 0), 8)
    n, hits, total = 64, 0, 0
    win = np.outer(np.hanning(n), np.hanning(n)).astype(np.float32)
    lag = np.hypot(*np.meshgrid(np.arange(-n // 2, n // 2), np.arange(-n // 2, n // 2)))
    own = np.fft.fftshift(np.fft.irfft2(np.abs(np.fft.rfft2(win)) ** 2, s=(n, n)))
    for y in range(0, H - n + 1, n // 2):
        for x in range(0, W - n + 1, n // 2):
            if hole[y:y + n, x:x + n].mean() > .15:
                continue
            t = g[y:y + n, x:x + n]
            t = t - t.mean()
            total += 1
            if t.std() < 3.0:
                continue
            ac = np.fft.fftshift(np.fft.irfft2(np.abs(np.fft.rfft2(t * win)) ** 2, s=(n, n))) / np.maximum(own, 1e-3)
            ac /= ac[n // 2, n // 2]
            # a dip and then a rise again, away from the middle: a repeat, not just a soft blob
            near = lag <= 16
            peak = (ac == cv2.dilate(ac.astype(np.float32), np.ones((5, 5), np.uint8))) & near & (lag >= 3.5)
            if peak.any() and float(ac[peak].max()) > .45 and float(ac[near].min()) < -.1:
                hits += 1
    return hits / max(total, 1)


# ---------------------------------------------------------------- the run


def crop_of(s: dict) -> tuple[slice, slice]:
    x = int(s["geo"].chars[7][1][0])
    y = int(np.mean([c[1] for c in s["geo"].quad]))
    r = int(max(60, s["lh"] * .85))
    return slice(max(0, y - r), y + r), slice(max(0, x - r // 2), x + int(2.6 * r))


def label(img: np.ndarray, text: str, zoom: int) -> np.ndarray:
    big = cv2.resize(img, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_NEAREST)
    bar = np.full((22, big.shape[1], 3), 255, np.uint8)
    cv2.putText(bar, text, (4, 16), cv2.FONT_HERSHEY_SIMPLEX, .5, (0, 0, 0), 1, cv2.LINE_AA)
    return np.vstack([bar, big])


def grid(tiles: list[np.ndarray], cols: int) -> np.ndarray:
    h, w = max(t.shape[0] for t in tiles), max(t.shape[1] for t in tiles)
    full = [cv2.copyMakeBorder(t, 0, h - t.shape[0], 0, w - t.shape[1] + 6, cv2.BORDER_CONSTANT, value=(255,) * 3) for t in tiles]
    full += [np.full_like(full[0], 255)] * (-len(full) % cols)
    return np.vstack([np.hstack(full[i:i + cols]) for i in range(0, len(full), cols)])


def changed(row: dict, pics: dict, s: dict, st: dict, gm: np.ndarray, want: np.ndarray, ed, n: int) -> None:
    """The edit people make: five characters for others, the rest of the line left as it is. The
    ground is repaired under those only, the new ones drawn in the measured style."""
    img, lh, geo = s["img"], s["lh"], s["geo"]
    x0, x1 = int(geo.chars[7][1][0]), int(geo.chars[12][1][0])
    few = gm.copy()
    few[:, :x0] = few[:, x1:] = False
    rest = gm & ~few
    t = time.perf_counter()
    first, use = rehearse("smooth", img, few, rest, lh, n)[0], "smooth"
    fore = first
    if first is None or first > GOOD:
        second = rehearse("layers", img, few, rest, lh, n)[0]
        if second is not None and (first is None or second < first):
            fore, use = second, "layers"
    out, _ = run(use, img, few, rest, lh, n)
    cov, ol, sh = styled(st, s, NEW)
    cov[:, :x0] = cov[:, x1:] = 0
    done = letter(out, cov, st["colour"], ol, sh)
    if s["quality"]:  # the noise of the picture's own compression, on the changed pixels only
        near = cv2.dilate((cv2.absdiff(done, img).max(axis=2) > 0).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        done = np.where(near[..., None], jpeg(done, s["quality"]), img)
    row["five"] = dict(s=time.perf_counter() - t, foretold=fore, method=use)
    pics["new text"] = done
    if ed is not None:
        pics["today new"] = ed
    # judged apart: the new characters, and the repaired ground still seen between them
    fresh = (letter(np.full((H, W, 3), 128, np.uint8), coverage(NEW, s["p"], s["at"]), s["colour"], s["outline"], s["shadow"])
             != 128).any(axis=2)
    old = s["hole"].copy()
    for m in (fresh, old):
        m[:, :x0 - 2] = m[:, x1 + 2:] = False
    old &= ~cv2.dilate(fresh.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    for name, p in (("today", ed), ("new", done)):
        if p is not None:
            row["five"][name] = dict(text=float(cv2.absdiff(p, want)[fresh].mean()), 
                                     ground=score(p, want, old, lh)["visible"] if old.sum() > 50 else None)  # none left to see


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--only", default="")
    ap.add_argument("--styles", default="")
    ap.add_argument("--edit-only", action="store_true", help="only the edit of five characters (step 6): quick")
    a = ap.parse_args()
    for d in ("sheets", "blind"):
        (a.out / d).mkdir(parents=True, exist_ok=True)
    print("core:", Path(reglyph_core.__file__).parent)
    rows, blind = [], []
    for kind in [k for k in KINDS if not a.only or k in a.only.split(",")]:
        for style in [k for k in STYLES if not a.styles or k in a.styles.split(",")]:
            for seed in range(a.seeds):
                s = scene(kind, style, seed)
                img, truth, hole, lh = s["img"], s["bg"], s["hole"], s["lh"]
                none = np.zeros_like(hole)
                n = zlib.crc32(f"{kind}|{style}|{seed}".encode())
                row = dict(kind=kind, style=style, seed=seed)
                work, geo, inv = img, s["geo"], bool(np.mean(s["colour"]) > 127)
                t = time.perf_counter()
                o, er = raster_edit.erase_line(work, geo, TEXT, inverted=inv)
                row["erase"] = dict(status=o.status, detail=o.detail, s=time.perf_counter() - t)
                if er is not None:
                    row["erase"].update(score(er, truth, hole, lh))
                p = s["p"]
                wk = 255 - img if inv else img
                pp = p.with_(color=tuple(255 - c for c in p.color)) if inv else p
                t = time.perf_counter()
                o2, ed = raster_edit.apply(wk, geo, TEXT, NEW, pp, s["at"], "align_left", span=True)
                row["apply"] = dict(status=o2.status, detail=o2.detail, s=time.perf_counter() - t)
                want = jpeg(letter(ground(kind, np.random.default_rng(zlib.crc32(f"{kind}|{seed}".encode()))),
                                   coverage(NEW, p, s["at"]), s["colour"], s["outline"], s["shadow"]), s["quality"])
                if ed is not None:
                    ed = 255 - ed if inv else ed
                # the masks
                t = time.perf_counter()
                st = measure_style(s, np.random.default_rng(n))
                gm = style_mask(st, s)
                row["style_s"] = time.perf_counter() - t
                core = hole
                for name, m in (("product", product_mask(s)), ("proposed", gm)):
                    row[f"mask_{name}"] = dict(found=float((m & core).sum() / core.sum()),
                                               extra=float((m & ~core).sum() / core.sum()))
                row["found"] = dict(st["deco"], blur_text=st["blur"], colour_off=float(np.abs(st["colour"] - s["colour"]).max()))
                row["regular"] = regularity(img, hole)
                if a.edit_only:
                    changed(row, pics := {}, s, st, gm, want, ed, n)
                    rows.append(row)
                    show = {"before": img, "today": ed, "proposed": pics["new text"], "ideal": want}
                    if seed == 0:
                        c, z = crop_of(s), (3 if lh < 70 else 2)
                        cv2.imwrite(str(a.out / "sheets" / f"edit-{kind}-{style}.png"),
                                    grid([label(v[c], f"{k}: {kind} / {style}", z) for k, v in show.items() if v is not None], 4))
                    print(f"{kind:9} {style:8} {seed} {row['apply']['status']:18} {row['found']} {row['five']}", flush=True)
                    continue
                # the fills
                pics, row["fills"], row["rehearsal"] = {}, {}, {}
                for name in FILLS:
                    out, sec = run(name, img, hole, none, lh, n)
                    row["fills"][name] = dict(s=sec, **(score(out, truth, hole, lh) if out is not None else {}))
                    pics[name] = out
                for name in AUTO:  # the quick one first; the slow one only where that would show
                    v, sec = rehearse(name, img, hole, none, lh, n)
                    row["rehearsal"][name] = dict(visible=v, s=sec)
                    if v is not None and v <= GOOD:
                        break
                best = min((k for k, v in row["rehearsal"].items() if v["visible"] is not None),
                           key=lambda k: row["rehearsal"][k]["visible"], default=None)
                row["auto"] = best and dict(method=best, foretold=row["rehearsal"][best]["visible"],
                                            **row["fills"][best])
                if best:  # with the mask the app would have, not the true one
                    out, _ = run(best, img, gm, none, lh, n)
                    pics["auto+mask"] = out
                    row["auto"]["real_mask"] = score(out, truth, hole, lh)["visible"]
                    pics["ideal new"] = want
                    changed(row, pics, s, st, gm, want, ed, n)
                rows.append(row)
                c, z = crop_of(s), (3 if lh < 70 else 2)
                tiles = [label(truth[c], "true ground", z), label(img[c], f"{kind} / {style}", z),
                         label(er[c] if er is not None else np.full_like(img[c], 255), f"today: {row['erase']['status']}", z)]
                tiles += [label(q[c], f"{k} {row['fills'][k]['visible']:.2f}" if k in row["fills"] else f"{k} ({best})", z)
                          for k, q in pics.items() if q is not None and k != "today"]
                if seed == 0:
                    cv2.imwrite(str(a.out / "sheets" / f"{kind}-{style}.png"), grid(tiles, 4))
                pics["today"] = er
                for k in ("today", "auto+mask"):
                    if pics.get(k) is not None and seed == 0:
                        blind.append((f"{kind}|{style}|{seed}|{k}", pics[k][c]))
                print(f"{kind:9} {style:8} {seed} erase={row['erase']['status'][:8]:8} apply={row['apply']['status'][:8]:8} "
                      f"mask {row['mask_product']['found']:.2f}+{row['mask_product']['extra']:.2f} -> "
                      f"{gm[core].mean():.2f}+{row['mask_proposed']['extra']:.2f} {row['found']['kind']:7} reg {row['regular']:.2f} "
                      + " ".join(f"{k}={v['visible']:.2f}" for k, v in row["fills"].items() if "visible" in v)
                      + (f" | {best} foretold {row['auto']['foretold']:.2f} real {row['auto']['real_mask']:.2f}" if best else ""),
                      flush=True)
    (a.out / "results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    if a.edit_only:
        text = edits(rows)
        (a.out / "summary.txt").write_text(text)
        print(text)
        return
    order = np.random.default_rng(7).permutation(len(blind))
    key = {}
    for i in range(0, len(order), 20):
        tiles = []
        for j, k in enumerate(order[i:i + 20]):
            key[i + j] = blind[k][0]
            tiles.append(label(cv2.resize(blind[k][1], (230, 146), interpolation=cv2.INTER_AREA), str(i + j), 2))
        cv2.imwrite(str(a.out / "blind" / f"{i // 20:02}.png"), grid(tiles, 4))
    (a.out / "blind" / "key.json").write_text(json.dumps(key, indent=1))
    text = summary(rows)
    (a.out / "summary.txt").write_text(text)
    print(text)


def edits(rows: list[dict]) -> str:
    v = [r["five"]["s"] for r in rows]
    L = ["", f"five characters changed: {np.median(v):.2f} s, slowest {max(v):.2f} (rehearsal, repair, drawing)",
         "  difference from the ideal: new characters (gray levels), ground seen between them ('visible')",
         "  today where it says ok | proposed on the same | proposed on all"]
    for key in ("style", "kind"):
        for st in dict.fromkeys(r[key] for r in rows):
            rs = [r for r in rows if r[key] == st]
            both = [r for r in rs if "today" in r["five"]]

            def mean(x, w):
                cells = []
                for k, form in (("text", "5.1f"), ("ground", "5.2f")):
                    v = [r["five"][w][k] for r in x if r["five"][w][k] is not None]
                    cells.append(format(np.mean(v), form) if v else "    -")
                return " / ".join(cells)
            L.append(f"  {st:10} {mean(both, 'today')} ({len(both):2}) | {mean(both, 'new')} | {mean(rs, 'new')} ({len(rs):2})"
                     + ("  found " + str(dict(collections.Counter(r["found"]["kind"] for r in rs))) if key == "style" else ""))
    return "\n".join(L)


def summary(rows: list[dict]) -> str:
    L = ["", "today, per ground (erase the line / change the digits):"]
    for k in dict.fromkeys(r["kind"] for r in rows):
        rs = [r for r in rows if r["kind"] == k]
        L.append(f"  {k:10}" + str(dict(collections.Counter(r["erase"]["status"] for r in rs))) + "  "
                 + str(dict(collections.Counter(r["apply"]["status"] for r in rs))))
    L += ["", "visible (median / worst) per ground, true mask; - = refused:"]
    L.append("  " + " " * 10 + "".join(f"{f:>14}" for f in FILLS) + "          auto   auto+mask  regular")
    for k in dict.fromkeys(r["kind"] for r in rows):
        rs = [r for r in rows if r["kind"] == k]

        def cell(v):
            return f"{np.median(v):6.2f} /{max(v):5.2f} " if v else "             -"
        L.append(f"  {k:10}" + "".join(cell([r["fills"][f]["visible"] for r in rs if "visible" in r["fills"][f]]) for f in FILLS)
                 + cell([r["auto"]["visible"] for r in rs if r["auto"]]) + cell([r["auto"]["real_mask"] for r in rs if r["auto"]])
                 + f"  {np.median([r['regular'] for r in rs]):.2f} ({min(r['regular'] for r in rs):.2f}-{max(r['regular'] for r in rs):.2f})")
    L += ["", "seconds (median / slowest):"]
    for f in FILLS:
        v = [r["fills"][f]["s"] for r in rows]
        L.append(f"  {f:8}{np.median(v):7.3f} /{max(v):7.3f}")
    v = [sum(v["s"] for v in r["rehearsal"].values()) for r in rows]
    L.append(f"  rehearsal, whole line {np.median(v):.2f} / {max(v):.2f}")
    au = [r for r in rows if r["auto"]]
    v = [r["style_s"] for r in rows]
    L.append(f"  measuring the style {np.median(v):.2f} / {max(v):.2f}")
    L += edits(au).split("\n")
    if len(au) > 2:
        f, t = np.array([r["auto"]["foretold"] for r in au]), np.array([r["auto"]["real_mask"] for r in au])
        rank = lambda v: np.argsort(np.argsort(v))  # noqa: E731
        L += ["", f"rehearsal against truth: rank correlation {np.corrcoef(rank(f), rank(t))[0, 1]:.2f}, "
              f"truth over foretold: median {np.median(t / f):.2f}, 90 % {np.percentile(t / f, 90):.2f}, most {max(t / f):.2f}"]
        L.append("  method chosen: " + str(dict(collections.Counter(r["auto"]["method"] for r in au))))
    for m in ("product", "proposed"):
        for st in dict.fromkeys(r["style"] for r in rows):
            rs = [r[f"mask_{m}"] for r in rows if r["style"] == st]
            L.append(f"  mask {m:8} {st:8} found {np.mean([x['found'] for x in rs]):.3f} (least {min(x['found'] for x in rs):.3f})"
                     f"  extra {np.mean([x['extra'] for x in rs]):.2f}")
    return "\n".join(L)


if __name__ == "__main__":
    main()
