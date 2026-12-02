"""Font matching for scanned or image text (architecture plan section 6, levels 1-3).

Input: a text-line image and its OCR characters (boxes in image pixels).
Output: the five installed faces whose rendering looks most like the image,
with scores and the gap between first and second place (the confidence; a
small gap means "several fonts look the same", plan section 6).

Level 1  hard filters: covers every character; script-appropriate family
         (a Traditional line never gets a font made for Simplified, Japanese
         or Korean); hidden system UI fonts excluded.
Level 2  quick look: two representative characters rendered at the measured
         size and compared; the best 20 faces go on.
Level 3  every character rendered, centroid-aligned to its OCR box, and
         scored S = 0.4 * SSIM + 0.6 * (1 - Chamfer / d_max).
Level 4  (inverse rendering of the top 3) is phase 5.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

from .index import CP_CJK, CP_SIMPLIFIED, CP_TRADITIONAL, FontFace, FontIndex
from .raster import render_glyph

W_SSIM, W_CHAMFER = 0.4, 0.6
LEVEL2_KEEP = 20
TOP_K = 5
CLOSE_MARGIN = 0.02

_NOT_HANT = re.compile(r"(SC|GB|CN|JP|KR|Simplified|Japanese|Korean|Kana|Hangul|Gothic Neo|Myungjo|Mincho|"
                       r"Hiragino Sans GB|Jian|Hei SC|Song SC)", re.I)
_IS_HANT = re.compile(r"(\bTC\b|-TC|TC-|\bHK\b|\bTW\b|Traditional|BiauKai|LiSung|LiSong|TW-)", re.I)
_IS_HANS = re.compile(r"(\bSC\b|-SC|SC-|\bGB\b|Simplified)", re.I)
_NOT_HANS = re.compile(r"(TC|HK|TW|Traditional|JP|KR|Japanese|Korean|Kana|Hangul|Gothic Neo|Myungjo|Mincho)",
                       re.I)


@dataclass(frozen=True)
class CharBox:
    char: str
    box: tuple[int, int, int, int]  # x0, y0, x1, y1 in image pixels


@dataclass(frozen=True)
class Candidate:
    face: FontFace
    score: float


@dataclass(frozen=True)
class MatchResult:
    candidates: list[Candidate]
    margin: float  # score of #1 minus #2
    close: bool  # margin below CLOSE_MARGIN: the top fonts are practically indistinguishable
    considered: int  # faces that passed level 1
    px_per_em: float  # measured size of the text in the image


def _binarize(gray: np.ndarray) -> np.ndarray:
    _, b = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return b  # ink = 255


def _ink_box(b: np.ndarray) -> tuple[int, int, int, int] | None:
    ys, xs = np.nonzero(b)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _ssim(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a.astype(np.float32) / 255, b.astype(np.float32) / 255
    c1, c2 = 0.01**2, 0.03**2
    mu_a, mu_b = cv2.GaussianBlur(a, (7, 7), 1.5), cv2.GaussianBlur(b, (7, 7), 1.5)
    s_a = cv2.GaussianBlur(a * a, (7, 7), 1.5) - mu_a**2
    s_b = cv2.GaussianBlur(b * b, (7, 7), 1.5) - mu_b**2
    s_ab = cv2.GaussianBlur(a * b, (7, 7), 1.5) - mu_a * mu_b
    m = ((2 * mu_a * mu_b + c1) * (2 * s_ab + c2)) / ((mu_a**2 + mu_b**2 + c1) * (s_a + s_b + c2))
    return float(m.mean())


def _chamfer(a: np.ndarray, b: np.ndarray) -> float:
    """Symmetric mean distance between the edges of two binary images (pixels)."""
    ea, eb = cv2.Canny(a, 50, 150), cv2.Canny(b, 50, 150)
    if not ea.any() or not eb.any():
        return 1e6
    da = cv2.distanceTransform(255 - ea, cv2.DIST_L2, 3)
    db = cv2.distanceTransform(255 - eb, cv2.DIST_L2, 3)
    return float((db[ea > 0].mean() + da[eb > 0].mean()) / 2)


def _snap_to_gaps(b: np.ndarray, chars: list[CharBox]) -> list[tuple[float, float, float, float]]:
    """OCR character boxes come from CTC frames and are only roughly placed
    horizontally. Move each edge to the blank column (no ink) nearest to where
    the edge should be, so a crop holds exactly one glyph. Characters with
    internal gaps (川, 儿) stay whole because the search window is centred on
    the expected edge, not on the character's middle."""
    ink_cols = (b > 0).any(axis=0)
    h, w = b.shape
    ys = np.nonzero((b > 0).any(axis=1))[0]
    line_h = (ys.max() - ys.min() + 1) if len(ys) else h
    out = []
    for c in chars:
        x0, y0, x1, y1 = c.box
        cx = (x0 + x1) / 2
        is_wide = _is_han(c.char) or unicodedata_east_asian_wide(c.char)
        half = (0.5 * line_h) if is_wide else max(1.0, (x1 - x0) / 2)

        def edge(target: float) -> float:
            lo, hi = int(max(0, target - 0.35 * half * 2)), int(min(w - 1, target + 0.35 * half * 2))
            gaps = [x for x in range(lo, hi + 1) if not ink_cols[x]]
            return float(min(gaps, key=lambda x: abs(x - target))) if gaps else target

        out.append((edge(cx - half), y0, edge(cx + half) + 1, y1))
    return out


def unicodedata_east_asian_wide(c: str) -> bool:
    import unicodedata

    return unicodedata.east_asian_width(c) in ("W", "F")


class _Target:
    """The image side: one binarized crop per character, with its ink box."""

    def __init__(self, gray: np.ndarray, chars: list[CharBox], snap: bool = False):
        b = _binarize(gray)
        self.items = []
        h, w = b.shape
        boxes = _snap_to_gaps(b, chars) if snap else [tuple(c.box) for c in chars]
        for c, box in zip(chars, boxes):
            if c.char.isspace():
                continue
            x0, y0, x1, y1 = (int(round(v)) for v in box)
            # pad vertically only: horizontal padding would pull in the neighbours' ink
            pad = max(2, (y1 - y0) // 6)
            x0, y0, x1, y1 = max(0, x0 - 1), max(0, y0 - pad), min(w, x1 + 1), min(h, y1 + pad)
            crop = b[y0:y1, x0:x1]
            ib = _ink_box(crop)
            if ib is None:
                continue
            self.items.append((c.char, crop[ib[1]:ib[3], ib[0]:ib[2]]))

    @property
    def text(self) -> str:
        return "".join(c for c, _ in self.items)


def _score_char(target: np.ndarray, glyph: np.ndarray) -> float:
    """Centroid-align the rendered glyph on the target ink and score them."""
    th, tw = target.shape
    gh, gw = glyph.shape
    H, W = max(th, gh) + 4, max(tw, gw) + 4
    a = np.zeros((H, W), np.uint8)
    g = np.zeros((H, W), np.uint8)
    a[(H - th) // 2:(H - th) // 2 + th, (W - tw) // 2:(W - tw) // 2 + tw] = target
    g[(H - gh) // 2:(H - gh) // 2 + gh, (W - gw) // 2:(W - gw) // 2 + gw] = (glyph > 96).astype(np.uint8) * 255
    d_max = max(2.0, 0.08 * th)
    return W_SSIM * _ssim(a, g) + W_CHAMFER * (1 - min(1.0, _chamfer(a, g) / d_max))


def _ink_height_per_em(face: FontFace, ch: str) -> float | None:
    r = render_glyph(face, ch, 200)
    if r is None or r[0].size <= 1:
        return None
    ib = _ink_box(r[0] > 96)
    return (ib[3] - ib[1]) / 200 if ib else None


def _face_score(face: FontFace, target: _Target, sample: list[int] | None = None) -> tuple[float, float] | None:
    items = target.items if sample is None else [target.items[i] for i in sample]
    # font size: median over characters of (image ink height / glyph ink height per em)
    ratios = []
    for ch, img in items:
        hpe = _ink_height_per_em(face, ch)
        if hpe:
            ratios.append(img.shape[0] / hpe)
    if not ratios:
        return None
    ppem = float(np.median(ratios))
    scores = []
    for ch, img in items:
        r = render_glyph(face, ch, ppem)
        if r is None:
            return None
        ib = _ink_box(r[0] > 96)
        if ib is None:
            continue
        scores.append(_score_char(img, r[0][ib[1]:ib[3], ib[0]:ib[2]]))
    return (float(np.mean(scores)), ppem) if scores else None


def _script_ok(face: FontFace, script: str) -> bool:
    """A Traditional line only gets fonts made for Traditional (plan section 6, level 1).
    The OS/2 code-page bits say what a font was made for; names are the fallback."""
    name = f"{face.family} {face.postscript_name}"
    if script == "zh-Hant":
        if _IS_HANT.search(name):  # an explicit name wins: some fonts declare wrong code pages
            return True
        if _NOT_HANT.search(name):
            return False
        return bool(face.code_pages & CP_TRADITIONAL) if face.code_pages & CP_CJK else True
    if script == "zh-Hans":
        if _IS_HANS.search(name):
            return True
        if _NOT_HANS.search(name):
            return False
        return bool(face.code_pages & CP_SIMPLIFIED) if face.code_pages & CP_CJK else True
    return True


# Distinctive shapes first; a bare stem ("I", "l", "1") says little about a font.
_LATIN_PREF = "agesRQGKkyw&2357986AeMBSCD04"
_LATIN_POOR = set("Iil1|.,:;'`-_")


def _is_han(c: str) -> bool:
    return "㐀" <= c <= "鿿" or "豈" <= c <= "﫿"


def _sample(items: list[tuple[str, np.ndarray]]) -> list[int]:
    han = [i for i, (c, _) in enumerate(items) if _is_han(c)]
    latin = [i for i, (c, _) in enumerate(items) if c.isalnum() and not _is_han(c) and c not in _LATIN_POOR]
    latin.sort(key=lambda i: _LATIN_PREF.find(items[i][0]) if items[i][0] in _LATIN_PREF else 99)
    picked = han[:2] + latin[:3]
    return picked or list(range(min(3, len(items))))


_X_LETTERS = set("acemnorsuvwxz")
_CAP_LETTERS = set("ABCDEFGHIKLMNOPRSTUVWXYZ")


def _xheight_ok(face: FontFace, items: list[tuple[str, np.ndarray]], tol: float = 0.12) -> bool:
    """x-height / cap-height measured in the image vs the font's OS/2 values."""
    xs = [img.shape[0] for c, img in items if c in _X_LETTERS]
    caps = [img.shape[0] for c, img in items if c in _CAP_LETTERS]
    if not xs or not caps or not face.x_height or not face.cap_height:
        return True
    measured = float(np.median(xs)) / float(np.median(caps))
    expected = face.x_height / face.cap_height
    return abs(measured - expected) <= tol * expected


def match(index: FontIndex, gray: np.ndarray, chars: list[CharBox], script: str = "und",
          embeddable_only: bool = False, cancelled=None, snap_boxes: bool = False) -> MatchResult:
    """``snap_boxes``: the boxes come from OCR (approximate); snap them to the ink gaps."""
    target = _Target(gray, chars, snap_boxes)
    if not target.items:
        return MatchResult([], 0.0, False, 0, 0.0)
    pool = [f for f in index.covering(target.text) if _script_ok(f, script)
            and (f.embeddable or not embeddable_only) and _xheight_ok(f, target.items)]
    # level 2: a few distinctive characters at the measured size
    sample = _sample(target.items)
    quick = []
    for f in pool:
        if cancelled and cancelled():
            raise InterruptedError
        s = _face_score(f, target, sample)
        if s:
            quick.append((s[0], f))
    quick.sort(key=lambda x: -x[0])
    # level 3: all characters for the best 20
    full = []
    ppem_best = 0.0
    for _, f in quick[:LEVEL2_KEEP]:
        s = _face_score(f, target)
        if s:
            full.append(Candidate(f, round(s[0], 4)))
            if not ppem_best:
                ppem_best = s[1]
    full.sort(key=lambda c: -c.score)
    top = full[:TOP_K]
    margin = round(top[0].score - top[1].score, 4) if len(top) > 1 else 1.0
    return MatchResult(top, margin, margin < CLOSE_MARGIN, len(pool), round(ppem_best, 2))
