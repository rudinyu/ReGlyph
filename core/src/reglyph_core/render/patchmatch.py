"""Exemplar-based hole filling with PatchMatch (plan section 12).

The classic, non-learned technique behind "content-aware fill": the hole is
filled with pixels of the image itself, chosen so that the patch around each
filled pixel looks like a patch of the clean background (Efros & Leung 1999,
texture synthesis by non-parametric sampling; Criminisi et al. 2004,
exemplar-based inpainting; the search is PatchMatch, Barnes et al. 2009).

The hole is filled from its edge inward, one ring of pixels at a time. For
every pixel of a ring the best source patch is searched by PatchMatch:
candidates come from the neighbours already filled (shifted by the same
step, so whole runs of texture are copied coherently), from random jumps
around the current best, and from random clean patches. Patches are compared
only on real or already filled pixels, never on guesses, so the copied grain
continues the surroundings' instead of a smooth estimate. The pixel then takes
its source patch's centre.

Everything is NumPy and OpenCV, deterministic for a given seed. Only pixels
inside the hole change. Pixels marked ``avoid`` (other ink, table rules) are
never copied from and do not count when patches are compared.
"""

from __future__ import annotations

import cv2
import numpy as np

from . import interrupt

PATCH_R = 4  # patches are 9×9
SEARCH_ITERS = 2  # propagation + random search passes per ring
FRESH = 4  # random clean candidates per pixel and pass
MIN_SOURCES = 200  # clean patch centres needed to fill from
# a source that continues a neighbour's (coherent copy) wins unless another
# is clearly better: pixel-by-pixel picks from all over would read as speckle
COHERENCE = 2.0
REFINE = 2  # refinement passes (search + vote)
VOTE_PCT, VOTE_K = 10.0, 0.2  # vote weights exp(-cost / (K · that percentile of the costs)): the best few patches


class NoSource(Exception):
    """Not enough clean background to copy from."""


def _offsets(r: int) -> np.ndarray:
    d = np.arange(-r, r + 1)
    return np.stack(np.meshgrid(d, d, indexing="ij"), -1).reshape(-1, 2)


OFFS = _offsets(PATCH_R)
NEIGH = np.array([(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)])


def _dist(img: np.ndarray, w: np.ndarray, pts: np.ndarray, src: np.ndarray) -> np.ndarray:
    """Weighted mean squared difference (summed over channels) between the
    patches at ``pts`` and at ``src``; weights are those of the ``pts`` side."""
    H, W = w.shape
    flat = img.reshape(H * W, -1)
    offs = OFFS[:, 0] * W + OFFS[:, 1]
    out = np.empty(len(pts), np.float32)
    step = 4096  # bounded memory: 4096 × 81 × channels floats per chunk
    for i in range(0, len(pts), step):
        p = (pts[i:i + step, 0] * W + pts[i:i + step, 1])[:, None] + offs
        q = (src[i:i + step, 0] * W + src[i:i + step, 1])[:, None] + offs
        ww = w.ravel()[p]
        d = flat[p] - flat[q]
        acc = (ww * np.einsum("nkc,nkc->nk", d, d)).sum(1)
        tot = ww.sum(1)
        out[i:i + step] = np.where(tot > 0, acc / np.maximum(tot, 1e-6), np.inf)
    return out


class _Search:
    """PatchMatch search state shared by the ring fill and the refinement."""

    def __init__(self, f, w, valid, sources, rng):
        self.f, self.w, self.valid, self.sources, self.rng = f, w, valid, sources, rng
        self.H, self.W = valid.shape

    def ok(self, c: np.ndarray) -> np.ndarray:
        inside = (c[:, 0] >= 0) & (c[:, 0] < self.H) & (c[:, 1] >= 0) & (c[:, 1] < self.W)
        res = np.zeros(len(c), bool)
        res[inside] = self.valid[c[inside, 0], c[inside, 1]]
        return res

    def run(self, pts: np.ndarray, best: np.ndarray, nnf: np.ndarray, coherence: float) -> np.ndarray:
        """Improve ``best`` (sources of ``pts``) in place; ``nnf`` holds the
        sources of every point searched so far. Returns the raw costs."""
        f, w, rng, sources = self.f, self.w, self.rng, self.sources
        cost = _dist(f, w, pts, best) * (1.0 + coherence)

        def improve(cand, penalty):
            idx = np.nonzero(self.ok(cand))[0]
            if len(idx):
                c = _dist(f, w, pts[idx], cand[idx]) * penalty
                b = c < cost[idx]
                best[idx[b]] = cand[idx[b]]
                cost[idx[b]] = c[b]

        for _ in range(SEARCH_ITERS):
            interrupt.check()
            # propagation: a neighbour's source, shifted by the same step
            for dy, dx in NEIGH:
                s = nnf[pts[:, 0] + dy, pts[:, 1] + dx]
                improve(np.where(s[:, :1] >= 0, s - (dy, dx), -1), 1.0)
            # random search around the current best, shrinking radius
            rad = max(self.H, self.W)
            while rad >= 1:
                improve(best + rng.integers(-rad, rad + 1, best.shape), 1.0 + coherence)
                rad //= 2
            for _ in range(FRESH):
                improve(sources[rng.integers(0, len(sources), len(pts))], 1.0 + coherence)
            nnf[pts[:, 0], pts[:, 1]] = best
        return _dist(f, w, pts, best)


def fill(img: np.ndarray, hole: np.ndarray, avoid: np.ndarray, seed: int) -> tuple[np.ndarray, float]:
    """Fill ``hole`` (bool) in ``img`` (uint8 BGR) from the clean background.

    ``avoid`` (bool): pixels that are neither copied from nor compared (other
    ink, rules). Returns the filled image and the mean patch difference (RMS
    over the channels' summed squares) of the patches touching the hole.
    Raises NoSource when too little clean background is left to copy from."""
    out = img.copy()
    if not hole.any():
        return out, 0.0
    rng = np.random.default_rng(seed)
    r = PATCH_R
    f = cv2.copyMakeBorder(img, r, r, r, r, cv2.BORDER_REFLECT).astype(np.float32)
    H, W = f.shape[:2]
    hl = np.zeros((H, W), bool)
    hl[r:H - r, r:W - r] = hole
    bad = np.ones((H, W), bool)
    bad[r:H - r, r:W - r] = avoid & ~hole
    w = (~bad & ~hl).astype(np.float32)  # filled pixels join in as they are filled
    k = np.ones((2 * r + 1, 2 * r + 1), np.uint8)
    valid = cv2.erode((~bad & ~hl).astype(np.uint8), k, borderValue=0) > 0
    sources = np.argwhere(valid)
    if len(sources) < MIN_SOURCES:
        raise NoSource("not enough clean background around the text to copy from")
    search = _Search(f, w, valid, sources, rng)

    # 1. rings from the edge inward, each pixel its best patch's centre
    nnf = np.full((H, W, 2), -1, np.int64)
    rings = np.ceil(cv2.distanceTransform(hl.astype(np.uint8), cv2.DIST_L2, 3)).astype(np.int32)
    for ring in range(1, int(rings.max()) + 1):
        interrupt.check()
        pts = np.argwhere(hl & (rings == ring))
        if not len(pts):
            continue
        best = sources[rng.integers(0, len(sources), len(pts))]
        search.run(pts, best, nnf, COHERENCE)
        f[pts[:, 0], pts[:, 1]] = f[best[:, 0], best[:, 1]]
        w[pts[:, 0], pts[:, 1]] = 1.0

    # 2. refinement: every patch touching the hole matched again, and each
    #    hole pixel the weighted vote of the patches covering it, which
    #    blends the seams between copied runs
    dom_mask = cv2.dilate(hl.astype(np.uint8), k) > 0
    dom_mask[:r] = dom_mask[H - r:] = False
    dom_mask[:, :r] = dom_mask[:, W - r:] = False
    dom = np.argwhere(dom_mask)
    dnnf = np.full((H, W, 2), -1, np.int64)
    dnnf[hl] = nnf[hl]
    best = dnnf[dom[:, 0], dom[:, 1]]
    miss = best[:, 0] < 0
    best[miss] = sources[rng.integers(0, len(sources), int(miss.sum()))]
    cost = None
    for _ in range(1 if interrupt.draft() else REFINE):  # draft: one pass, seams a little softer
        cost = search.run(dom, best, dnnf, 0.0)
        _vote(f, hl, dom, best, cost)
    _heal(f, hl, ~bad & ~hl)
    _grain(f, hl, ~bad & ~hl, rng)
    out[hole] = np.clip(f[r:H - r, r:W - r][hole], 0, 255).astype(np.uint8)
    return out, float(np.sqrt(np.mean(cost[np.isfinite(cost)]))) if cost is not None and np.isfinite(cost).any() else 0.0


def _vote(f: np.ndarray, hl: np.ndarray, dom: np.ndarray, src: np.ndarray, cost: np.ndarray) -> None:
    fin = np.isfinite(cost)
    sig = float(np.percentile(cost[fin], VOTE_PCT)) + 1e-3 if fin.any() else 1.0
    wp = np.where(fin, np.exp(-np.where(fin, cost, 0) / (VOTE_K * sig)), 0).astype(np.float32)
    acc = np.zeros(f.shape, np.float32)
    tot = np.zeros(hl.shape, np.float32)
    for dy, dx in OFFS:
        qy, qx = dom[:, 0] + dy, dom[:, 1] + dx
        sel = hl[qy, qx]
        np.add.at(acc, (qy[sel], qx[sel]), wp[sel, None] * f[src[sel, 0] + dy, src[sel, 1] + dx])
        np.add.at(tot, (qy[sel], qx[sel]), wp[sel])
    h = hl & (tot > 0)
    f[h] = acc[h] / tot[h, None]


def _heal(f: np.ndarray, hl: np.ndarray, clean: np.ndarray, sigma: float = 2.0) -> None:
    """Healing brush: the copied texture's brightness at the hole's edge is
    matched to the real surroundings just outside, and that correction is
    spread smoothly across the hole (sources from a lighter or darker part of
    the paper would otherwise leave a pale or dark trace of the old glyphs)."""
    hm = hl.astype(np.float32)
    cm = clean.astype(np.float32)
    edge = hl & (cv2.dilate(clean.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0)
    if edge.sum() < 10:
        return
    wo = cv2.GaussianBlur(cm, (0, 0), sigma)
    wi = cv2.GaussianBlur(hm, (0, 0), sigma)
    ok = edge & (wo > 0.05) & (wi > 0.05)
    if ok.sum() < 10:
        return
    for ch in range(f.shape[2]):
        c = f[..., ch]
        out_s = cv2.GaussianBlur(c * cm, (0, 0), sigma) / np.maximum(wo, 1e-6)
        in_s = cv2.GaussianBlur(c * hm, (0, 0), sigma) / np.maximum(wi, 1e-6)
        d = np.zeros_like(c)
        d[ok] = out_s[ok] - in_s[ok]
        # spread the edge correction into the hole: normalised smoothing of
        # the edge values, wide enough to reach the hole's middle
        wsm = cv2.GaussianBlur(ok.astype(np.float32), (0, 0), 3 * sigma)
        dsm = cv2.GaussianBlur(d, (0, 0), 3 * sigma) / np.maximum(wsm, 1e-6)
        c[hl] += np.where(wsm[hl] > 1e-3, dsm[hl], 0.0)


def _grain(f: np.ndarray, hl: np.ndarray, clean: np.ndarray, rng: np.random.Generator) -> None:
    """Voting averages away some of the finest grain: add back noise so the
    hole's fine detail has the surroundings' spread."""
    ring = cv2.dilate(hl.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
    ring &= clean
    if ring.sum() < 30:
        return
    for ch in range(f.shape[2]):
        c = f[..., ch]
        hf = c - cv2.GaussianBlur(c, (0, 0), 1.0)
        want, have = float(hf[ring].std()), float(hf[hl].std())
        if want > have:
            # white noise loses about half its spread to the same high-pass
            add = np.sqrt(want ** 2 - have ** 2) / 0.83
            c[hl] += rng.normal(0, add, int(hl.sum())).astype(np.float32)
