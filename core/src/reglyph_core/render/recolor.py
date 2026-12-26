"""Text colour of image edits: characters of a line in a picture given another
colour, the ones the user selected (a character, a word, the whole line).

Nothing is redrawn: each pixel of a selected character keeps how much ink it
has (its darkness against the paper, 0 to 1) and only the ink's colour
changes, so the letters keep their own shapes, edges and grain. A pixel
``a`` ink of colour ``ink`` becomes ``pixel + a * (colour - ink)``: paper is
left alone and solid ink becomes the new colour.

Where each character is: a character the edit left where it was keeps the box
OCR found for it; the characters drawn by the edit are found in the ink of
the changed area, one run of ink between gaps per character (pieces of one
character joined, touching characters split where they have the least ink). Everything is computed from the edited pixels and
the record alone, so replaying an edit gives the same result."""
from __future__ import annotations

import numpy as np


BAND_PAD = 0.15  # of the line height, above and below the line's box
ALPHA_FLOOR = 0.12  # less ink than this is paper grain: left alone
INK_LEVEL = 0.4  # of the contrast: darker than this is ink (for finding the characters)
MIN_CONTRAST = 25.0  # gray levels between paper and ink; less: no text to recolour
END_PAD = 0.12  # of the line height: room for ink beyond the first and last character's box


def _gray(bgr: np.ndarray) -> np.ndarray:
    b = bgr.astype(np.float32)
    return b[..., 0] * 0.114 + b[..., 1] * 0.587 + b[..., 2] * 0.299


def _line_height(q: np.ndarray) -> float:
    return float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))


def _shared(old_text: str, new_text: str) -> tuple[int, int]:
    a = 0
    while a < min(len(old_text), len(new_text)) and old_text[a] == new_text[a]:
        a += 1
    c = 0
    while (c < min(len(old_text), len(new_text)) - a
           and old_text[len(old_text) - 1 - c] == new_text[len(new_text) - 1 - c]):
        c += 1
    return a, c


def _region(shape, quad, bbox) -> tuple[int, int, int, int, float]:
    q = np.array(quad, np.float32)
    lh = _line_height(q)
    x0, x1 = float(q[:, 0].min()), float(q[:, 0].max())
    if bbox is not None:
        x0, x1 = min(x0, bbox[0]), max(x1, bbox[2])
    y0 = float(q[:, 1].min()) - BAND_PAD * lh
    y1 = float(q[:, 1].max()) + BAND_PAD * lh
    h, w = shape[:2]
    return (max(0, int(np.floor(x0))), max(0, int(np.floor(y0))), min(w, int(np.ceil(x1))),
            min(h, int(np.ceil(y1))), lh)


def _levels(gray: np.ndarray) -> tuple[float, float] | None:
    paper, ink = float(np.percentile(gray, 90)), float(np.percentile(gray, 1))
    return (paper, ink) if paper - ink >= MIN_CONTRAST else None


def _pieces(mass: np.ndarray, n: int) -> list[tuple[int, int]]:
    """``n`` runs of ink columns, left to right, one per character: the runs
    between gaps in the ink; pieces of one character (the closest runs) joined,
    touching characters (the widest run) split where it has the least ink."""
    on = mass > 0
    runs: list[list[int]] = []
    for x in np.flatnonzero(on):
        if runs and x == runs[-1][1]:
            runs[-1][1] = x + 1
        else:
            runs.append([int(x), int(x) + 1])
    if not runs or n <= 0:
        return []
    while len(runs) > n:
        j = min(range(len(runs) - 1), key=lambda j: runs[j + 1][0] - runs[j][1])
        runs[j:j + 2] = [[runs[j][0], runs[j + 1][1]]]
    while len(runs) < n:
        j = max(range(len(runs)), key=lambda j: runs[j][1] - runs[j][0])
        a, b = runs[j]
        if b - a < 2:
            break
        lo, hi = a + max(1, (b - a) // 5), b - max(1, (b - a) // 5)
        cut = lo + int(np.argmin(mass[lo:hi])) if hi > lo else (a + b) // 2
        runs[j:j + 1] = [[a, cut], [cut, b]]
    return [(a, b) for a, b in runs] if len(runs) == n else []


def char_spans(pixels: np.ndarray, quad, chars, old_text: str, new_text: str, bbox=None,
               inverted: bool = False) -> dict[int, tuple[float, float]]:
    """Where each character of ``new_text`` is along the line in the edited
    ``pixels`` (image x, left and right), for the characters that are not
    spaces and could be found. ``quad`` and ``chars`` (char, box, confidence)
    are the old line's, ``bbox`` the area the edit changed (None: nothing
    changed)."""
    X0, Y0, X1, Y1, lh = _region(pixels.shape, quad, bbox)
    if X1 - X0 < 2 or Y1 - Y0 < 2:
        return {}
    gray = _gray(pixels[Y0:Y1, X0:X1])
    if inverted:
        gray = 255.0 - gray
    lv = _levels(gray)
    if lv is None:
        return {}
    paper, ink = lv
    mass = ((paper - gray) > INK_LEVEL * (paper - ink)).sum(axis=0)

    known: dict[int, tuple[float, float]] = {}
    if len(chars) == len(old_text):
        a, c = _shared(old_text, new_text)

        def kept(oi: int, ni: int) -> None:
            box = chars[oi][1]
            if bbox is None or box[2] <= bbox[0] or box[0] >= bbox[2]:  # pixels the edit did not touch
                known[ni] = (float(box[0]), float(box[2]))

        for i in range(a):
            kept(i, i)
        for j in range(c):
            kept(len(old_text) - 1 - j, len(new_text) - 1 - j)

    spans = {i: s for i, s in known.items() if not new_text[i].isspace()}
    k = 0
    n = len(new_text)
    while k < n:
        if k in known or new_text[k].isspace():
            k += 1
            continue
        m = k
        while m + 1 < n and m + 1 not in known:
            m += 1
        while new_text[m].isspace():
            m -= 1
        left = max((known[i][1] for i in known if i < k), default=float(X0))
        right = min((known[i][0] for i in known if i > m), default=float(X1))
        c0, c1 = int(max(left, X0)) - X0, int(min(right, X1)) - X0
        want = [i for i in range(k, m + 1) if not new_text[i].isspace()]
        pieces = _pieces(mass[c0:c1], len(want)) if c1 > c0 else []
        if pieces:
            for i, (a0, a1) in zip(want, pieces):
                spans[i] = (float(X0 + c0 + a0), float(X0 + c0 + a1))
        k = m + 1

    # each character up to halfway to its neighbours, so no ink at its edge is missed
    order = sorted(spans)
    out: dict[int, tuple[float, float]] = {}
    for j, i in enumerate(order):
        l, r = spans[i]
        if j > 0:
            pl, pr = spans[order[j - 1]]
            l = (pr + l) / 2 if pr <= l else (max(pl, l) + min(pr, r)) / 2
        else:
            l = max(float(X0), l - END_PAD * lh)
        if j + 1 < len(order):
            nl, nr = spans[order[j + 1]]
            r = (r + nl) / 2 if r <= nl else (max(l, nl) + min(r, nr)) / 2
        else:
            r = min(float(X1), r + END_PAD * lh)
        if r > l:
            out[i] = (l, r)
    return out


def part_spans(pixels: np.ndarray, quad, parts, inverted: bool = False) -> dict[int, tuple[float, float]]:
    """``char_spans`` for a line with print its reading left out, stretch by stretch
    (``RasterOutcome.parts``): the ink between them belongs to none of its characters."""
    q = np.array(quad, np.float32)
    out: dict[int, tuple[float, float]] = {}
    for at, old, new, chars, (left, right) in parts:
        def y(a, b, x):
            return a[1] + (x - a[0]) / ((b[0] - a[0]) or 1.0) * (b[1] - a[1])

        own = [[left, y(q[0], q[1], left)], [right, y(q[0], q[1], right)],
               [right, y(q[3], q[2], right)], [left, y(q[3], q[2], left)]]
        whole = (left, float(q[:, 1].min()), right, float(q[:, 1].max()))
        out.update({at + i: s for i, s in char_spans(pixels, own, chars, old, new, whole if old != new else None,
                                                     inverted).items()})
    return out


def recolor(pixels: np.ndarray, quad, spans: dict[int, tuple[float, float]], runs, bbox=None,
            inverted: bool = False) -> tuple[np.ndarray, tuple[int, int, int, int] | None]:
    """``pixels`` (BGR) with the characters of ``runs`` ([start, end, [r, g, b]
    0-1], indexes into the new text) in their colour; also the area changed.
    The input is not modified."""
    X0, Y0, X1, Y1, _lh = _region(pixels.shape, quad, bbox)
    if X1 - X0 < 2 or Y1 - Y0 < 2 or not spans:
        return pixels, None
    band = pixels[Y0:Y1, X0:X1]
    gray = _gray(band)
    if inverted:
        gray = 255.0 - gray
    lv = _levels(gray)
    if lv is None:
        return pixels, None
    paper, ink = lv
    alpha = np.clip((paper - gray) / (paper - ink), 0.0, 1.0)
    alpha[alpha < ALPHA_FLOOR] = 0.0
    solid = alpha > 0.8
    if not solid.any():
        return pixels, None
    ink_bgr = np.median(band[solid].astype(np.float32), axis=0)
    out = pixels.copy()
    acc = out[Y0:Y1, X0:X1].astype(np.float32)
    touched = np.zeros(X1 - X0, bool)
    for start, end, rgb in runs:
        bgr = np.array([rgb[2], rgb[1], rgb[0]], np.float32) * 255.0
        for i in range(max(0, int(start)), int(end)):
            s = spans.get(i)
            if s is None:
                continue
            c0, c1 = max(0, int(round(s[0])) - X0), min(X1 - X0, int(round(s[1])) - X0)
            if c1 <= c0:
                continue
            acc[:, c0:c1] = band[:, c0:c1].astype(np.float32) + alpha[:, c0:c1, None] * (bgr - ink_bgr)
            touched[c0:c1] = True
    if not touched.any():
        return pixels, None
    out[Y0:Y1, X0:X1] = np.clip(np.rint(acc), 0, 255).astype(np.uint8)
    cols = np.flatnonzero(touched)
    return out, (X0 + int(cols[0]), Y0, X0 + int(cols[-1]) + 1, Y1)
