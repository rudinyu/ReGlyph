"""Font matching for scanned or image text (architecture plan section 6, levels 1-3).

Input: a text-line image and its OCR characters (boxes in image pixels).
Output: the five installed faces whose rendering looks most like the image,
with scores and the gap between first and second place (the confidence; a
small gap means "several fonts look the same", plan section 6).

Level 1  hard filters: covers every character; script-appropriate family
         (a Traditional line never gets a font made for Simplified, Japanese
         or Korean); hidden system UI fonts excluded.
Level 2  quick look: a few representative characters (two CJK, five Latin) at the measured
         size and compared; the best 20 faces go on.
Level 3  every character rendered, centroid-aligned to its OCR box, and
         scored S = 0.4 * SSIM + 0.6 * (1 - Chamfer / d_max).
Level 4  (inverse rendering of the top 3) is phase 5.

Latin lines are compared word by word instead (levels 2 and 3): each word is
rendered with the font's own spacing and kerning at the height measured in
the image, blurred as much as the image, and scored the same way. Cutting a
Latin line into letters needs blank columns between them, which serif and
high-contrast faces do not leave once a scan blurs their hairlines (Didot's
letters fell apart in two crops each, phase 10 dataset); word spaces stay.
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
WORDS_LEVEL2 = 2  # longest words compared in the quick look ...
QUICK_H = 24  # ... at this ink height (pixels): enough to keep the right face in the best 20
QUICK_PX = 32.0  # em size the quick look renders at
WORDS_MAX = 6
MIN_WORD = 3  # characters
WORD_PX = 64.0  # em size words are rendered at, then scaled to the image (about the size of 300 dpi text)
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


def _line_height(chars: list[CharBox]) -> float:
    hs = [c.box[3] - c.box[1] for c in chars if not c.char.isspace()]
    return float(np.median(hs)) if hs else 1.0


def strip_rules(b: np.ndarray, line_h: float) -> np.ndarray:
    """Remove long horizontal and vertical strokes (table rules, underlines)
    from a binarized line image: they are not glyphs, and a rule under the
    line would leave no blank column between characters."""
    n = max(15, int(line_h * 3))
    horiz = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (n, 1)))
    vert = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, n)))
    return cv2.bitwise_and(b, cv2.bitwise_not(cv2.dilate(horiz | vert, np.ones((3, 3), np.uint8))))


def _snap_to_gaps(b: np.ndarray, chars: list[CharBox]) -> list[tuple[float, float, float, float]]:
    """OCR character boxes come from CTC frames: their centres are roughly
    right, their widths are not. Each character gets an expected extent
    (one em for CJK, the room up to its neighbours for the rest), and each
    edge moves to the blank column nearest to where it should be, so a crop
    holds exactly one glyph. Characters with internal gaps (川, 儿) stay whole
    because the search window is centred on the expected edge, not on the
    character's middle. Rules are ignored, and only the line's own rows count."""
    h, w = b.shape
    line_h = _line_height(chars)
    clean = strip_rules(b, line_h)
    y_lo = max(0, int(min(c.box[1] for c in chars)))
    y_hi = min(h, int(np.ceil(max(c.box[3] for c in chars))))
    ink_cols = (clean[y_lo:y_hi] > 0).any(axis=0) if y_hi > y_lo else (clean > 0).any(axis=0)
    centres = [(c.box[0] + c.box[2]) / 2 for c in chars]
    solid = [i for i, c in enumerate(chars) if not c.char.isspace()]
    out = []
    for i, c in enumerate(chars):
        x0, y0, x1, y1 = c.box
        cx = centres[i]
        if _is_han(c.char) or unicodedata_east_asian_wide(c.char):
            half = 0.5 * line_h
        else:
            others = [abs(centres[j] - cx) for j in solid if j != i]
            room = min(others) if others else line_h
            half = float(np.clip(0.5 * room, 0.12 * line_h, 0.5 * line_h))

        def edge(target: float) -> float:
            lo, hi = int(max(0, target - 0.7 * half)), int(min(w - 1, target + 0.7 * half))
            gaps = [x for x in range(lo, hi + 1) if not ink_cols[x]]
            return float(min(gaps, key=lambda x: abs(x - target))) if gaps else target

        out.append((edge(cx - half), y0, edge(cx + half) + 1, y1))
    _assign_runs(ink_cols, chars, centres, out)
    return out


def _segments(ink_cols: np.ndarray, lo: float, hi: float) -> list[tuple[int, int]]:
    """Runs of ink columns whose centre lies in [lo, hi)."""
    segs, start = [], None
    for x, ink in enumerate(np.append(ink_cols, False)):
        if ink and start is None:
            start = x
        elif not ink and start is not None:
            if lo <= (start + x) / 2 < hi:
                segs.append((start, x))
            start = None
    return segs


def _assign_runs(ink_cols: np.ndarray, chars: list[CharBox], centres: list[float], out: list) -> None:
    """Latin letters and digits are usually separated by blank columns, while
    OCR centres drift along a run of them. For each run of narrow characters,
    if the ink between its neighbours splits into exactly one piece per
    character, take those pieces in order (in place; otherwise keep ``out``)."""
    def wide(c: str) -> bool:
        return _is_han(c) or unicodedata_east_asian_wide(c)

    solid = [i for i, c in enumerate(chars) if not c.char.isspace()]
    k = 0
    while k < len(solid):
        if wide(chars[solid[k]].char):
            k += 1
            continue
        j = k
        while j + 1 < len(solid) and not wide(chars[solid[j + 1]].char) and solid[j + 1] == solid[j] + 1:
            j += 1
        run = solid[k:j + 1]
        prev = solid[k - 1] if k > 0 else None
        nxt = solid[j + 1] if j + 1 < len(solid) else None
        lo = (out[prev][2] if wide(chars[prev].char) else (centres[prev] + centres[run[0]]) / 2) if prev is not None else 0
        hi = (out[nxt][0] if wide(chars[nxt].char) else (centres[nxt] + centres[run[-1]]) / 2) if nxt is not None \
            else len(ink_cols)
        segs = _segments(ink_cols, lo, hi)
        if len(segs) == len(run):
            for i, (x0, x1) in zip(run, segs):
                out[i] = (float(x0), out[i][1], float(x1), out[i][3])
        k = j + 1


MIN_NON_PUNCT = 3


def _is_punct(c: str) -> bool:
    import unicodedata

    return unicodedata.category(c).startswith("P")


def unicodedata_east_asian_wide(c: str) -> bool:
    import unicodedata

    return unicodedata.east_asian_width(c) in ("W", "F")


UNREAD_EXCESS = 0.7  # ink beyond the characters by this share of the line height is not the text's


def trim_to_text(gray: np.ndarray, quad: list, chars: list[CharBox]) -> list:
    """The OCR line's quad, cut back where it reaches past its own characters:
    a detected line can take in a symbol beside the text (a ⊗ before an amount
    in words) that was not read, and a fit over that width spreads the
    characters to cover it. Everything is in ``gray``'s pixels; ``quad`` is
    (tl, tr, br, bl) and is returned unchanged when it fits its characters."""
    solid = [c for c in chars if not c.char.isspace()]
    if not solid:
        return quad
    line_h = _line_height(solid)
    snapped = _snap_to_gaps(_binarize(gray), solid)  # edges at blank columns beside the glyphs
    left = min(quad[0][0], quad[3][0])
    right = max(quad[1][0], quad[2][0])
    new_left = snapped[0][0] if snapped[0][0] - left > UNREAD_EXCESS * line_h else left
    new_right = snapped[-1][2] if right - snapped[-1][2] > UNREAD_EXCESS * line_h else right
    if (new_left, new_right) == (left, right) or new_right - new_left < line_h:
        return quad

    def cut(a, b, x):  # the point at ``x`` on the edge from a to b
        t = (x - a[0]) / ((b[0] - a[0]) or 1.0)
        return [x, a[1] + t * (b[1] - a[1])]

    tl, tr, br, bl = quad
    return [cut(tl, tr, new_left) if new_left != left else list(tl),
            cut(tl, tr, new_right) if new_right != right else list(tr),
            cut(bl, br, new_right) if new_right != right else list(br),
            cut(bl, br, new_left) if new_left != left else list(bl)]


class _Target:
    """The image side: one binarized crop per character, with its ink box."""

    def __init__(self, gray: np.ndarray, chars: list[CharBox], snap: bool = False):
        b = _binarize(gray)
        if chars:
            b = strip_rules(b, _line_height(chars))
        self.items = []
        h, w = b.shape
        boxes = _snap_to_gaps(b, chars) if snap else [tuple(c.box) for c in chars]
        # Punctuation says little about a typeface, and an OCR box for a mark is
        # rough (a restored 、 spans its whole gap): leave marks out when the
        # line has enough other characters.
        skip_punct = sum(not _is_punct(c.char) and not c.char.isspace() for c in chars) >= MIN_NON_PUNCT
        for c, box in zip(chars, boxes):
            if c.char.isspace() or (skip_punct and _is_punct(c.char)):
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
    han, latin = _distinct(items, han), _distinct(items, latin)
    picked = han[:2] + latin[:5]  # 5, not 3: phase 10 dataset, Latin top-5 87 % -> 93 %
    return picked or list(range(min(3, len(items))))


def _distinct(items: list[tuple[str, np.ndarray]], ids: list[int]) -> list[int]:
    """First occurrence of each character, then the repeats (five a's say less than a, g, e, s, R)."""
    seen: set[str] = set()
    first, rest = [], []
    for i in ids:
        (rest if items[i][0] in seen else first).append(i)
        seen.add(items[i][0])
    return first + rest


# ---------------------------------------------------------------- Latin words


def _blur_sigma(gray: np.ndarray) -> float:
    """Blur of a text image from its steepest edges (as render.inverse.measure)."""
    g = gray.astype(np.float32)
    lo, hi = np.percentile(g, 5), np.percentile(g, 95)
    contrast = float(hi - lo)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3) / 8, cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3) / 8
    mag = np.sqrt(gx * gx + gy * gy)
    if contrast < 16 or not (mag > 0).any():
        return 0.0
    peak = float(np.percentile(mag[mag > 0], 97))
    sigma = contrast / (peak * np.sqrt(2 * np.pi))
    return float(np.sqrt(max(0.0, sigma * sigma - 0.45 ** 2)))


def is_latin_line(chars: list[CharBox]) -> bool:
    letters = [c.char for c in chars if c.char.isalpha()]
    latin = sum(1 for c in letters if c.isascii())
    return latin >= 4 and latin * 2 >= len(letters)


def _halfwidth(c: str) -> str:
    """Full-width forms OCR returns for what is usually printed half-width
    (￥ for ¥, ０ for 0): the half-width character, for matching only. A
    Latin font has ¥ but not ￥, and would otherwise be left out."""
    import unicodedata

    if "\uff01" <= c <= "\uff5e" or "\uffe0" <= c <= "\uffe6":
        return unicodedata.normalize("NFKC", c)
    return c


class _Words:
    """The image side for Latin lines: one binarized crop per word, the line
    straightened first (so renderings need no rotation), and the image's blur."""

    def __init__(self, gray: np.ndarray, chars: list[CharBox]):
        from ..render.inverse import measure

        rotation = measure(gray, [(c.char, tuple(c.box)) for c in chars]).rotation_deg
        if abs(rotation) > 0.1:  # measure: positive = counter-clockwise; undo it
            h, w = gray.shape
            m = cv2.getRotationMatrix2D((w / 2, h / 2), -rotation, 1.0)
            gray = cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        self.blur = _blur_sigma(gray)
        line_h = _line_height(chars)
        b = strip_rules(_binarize(gray), line_h)
        h, w = b.shape
        solid = [c for c in chars if not c.char.isspace()]
        y_lo = max(0, int(min(c.box[1] for c in solid)) - 2) if solid else 0
        y_hi = min(h, int(np.ceil(max(c.box[3] for c in solid))) + 2) if solid else h
        band = b[y_lo:y_hi]
        segs = _segments((band > 0).any(axis=0), 0, w)
        margin = 0.2 * line_h  # OCR edges are approximate; word spaces are wider
        self.words: list[tuple[str, np.ndarray]] = []
        word: list[CharBox] = []
        for c in [*chars, CharBox(" ", (0, 0, 0, 0))]:
            if not c.char.isspace():
                word.append(c)
                continue
            if len(word) >= MIN_WORD:
                x0, x1 = word[0].box[0] - margin, word[-1].box[2] + margin
                # the ink runs whose middle falls inside the OCR word
                runs = [(a, z) for a, z in segs if x0 <= (a + z) / 2 <= x1]
                if runs:
                    crop = band[:, runs[0][0]:runs[-1][1]]
                    ib = _ink_box(crop)
                    if ib:
                        self.words.append(("".join(ch.char for ch in word), crop[ib[1]:ib[3], ib[0]:ib[2]]))
            word = []
        self.words.sort(key=lambda t: -len(t[0]))
        self.words = self.words[:WORDS_MAX]
        self.small = []
        for text, img in self.words[:WORDS_LEVEL2]:
            k = min(1.0, QUICK_H / img.shape[0])
            im = cv2.resize(img, (max(1, round(img.shape[1] * k)), max(1, round(img.shape[0] * k))),
                            interpolation=cv2.INTER_AREA)
            self.small.append((text, ((im > 127) * 255).astype(np.uint8), k))
        self._renders: dict[tuple[int, str, float], np.ndarray | None] = {}

    def rendered(self, face: FontFace, text: str, px: float = WORD_PX) -> np.ndarray | None:
        """The word in ``face`` at ``px`` per em (coverage, cropped to its ink), cached."""
        key = (face.id, text, px)
        if key not in self._renders:
            from ..render.text_renderer import FaceRef, RenderParams, render

            try:
                cov = render(text, RenderParams(FaceRef(face.path, face.index), px)).coverage
            except Exception:  # noqa: BLE001 - a broken font is just not a candidate
                cov = None
            ib = _ink_box(cov > 0.5) if cov is not None else None
            self._renders[key] = cov[ib[1]:ib[3], ib[0]:ib[2]] if ib and ib[3] > ib[1] else None
        return self._renders[key]


def _render_word(words: _Words, face: FontFace, text: str, target_h: int, blur: float,
                 px: float = WORD_PX) -> np.ndarray | None:
    """The word at the image's ink height, blurred as much as the image, binarized
    at the midpoint (as Otsu does to the image). The renderer is unhinted, so
    scaling the rendering is close to rendering at the size itself."""
    cov = words.rendered(face, text, px)
    if cov is None:
        return None
    k = target_h / cov.shape[0]
    small = cv2.resize(cov, (max(1, round(cov.shape[1] * k)), max(1, target_h)), interpolation=cv2.INTER_AREA)
    if blur > 0.3:
        pad = int(3 * blur) + 1
        small = cv2.GaussianBlur(cv2.copyMakeBorder(small, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0),
                                 (0, 0), blur)
    ink = small > 0.5
    ib = _ink_box(ink)
    if ib is None:
        return None
    return (ink[ib[1]:ib[3], ib[0]:ib[2]] * 255).astype(np.uint8)


def _word_score(face: FontFace, words: _Words, quick: bool = False) -> float | None:
    items = words.small if quick else [(t, im, 1.0) for t, im in words.words]
    total = weight = 0.0
    for text, img, k in items:
        g = _render_word(words, face, text, img.shape[0], words.blur * k, QUICK_PX if quick else WORD_PX)
        if g is None:
            return None
        s = _score_char(img, g) if 0.5 < g.shape[1] / max(1, img.shape[1]) < 2.0 else 0.0
        total += s * len(text)
        weight += len(text)
    return total / weight if weight else None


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
          embeddable_only: bool = False, cancelled=None, snap_boxes: bool = False, allow=None) -> MatchResult:
    """``snap_boxes``: the boxes come from OCR (approximate); snap them to the ink gaps.
    ``allow``: only the faces it says yes to are tried (a rebuilt page's monospaced lines)."""
    chars = [CharBox(_halfwidth(c.char), c.box) for c in chars] if not any(_is_han(c.char) for c in chars) else chars
    target = _Target(gray, chars, snap_boxes)
    if not target.items:
        return MatchResult([], 0.0, False, 0, 0.0)
    words = _Words(gray, chars) if is_latin_line(chars) else None
    if words is not None and not words.words:
        words = None
    # The x-height filter measures letter crops against OS/2 values; on Latin
    # lines the crops are what is unreliable (and fonts with the same Latin
    # glyphs can declare different values), and the words show the proportions.
    pool = [f for f in index.covering(target.text) if _script_ok(f, script) and (allow is None or allow(f))
            and (f.embeddable or not embeddable_only) and (words is not None or _xheight_ok(f, target.items))]
    # level 2: a few distinctive characters (or the longest words) at the measured size
    sample = _sample(target.items)
    quick = []
    for f in pool:
        if cancelled and cancelled():
            raise InterruptedError
        if words is not None:
            ws = _word_score(f, words, quick=True)
            if ws is not None:
                quick.append((ws, f))
            continue
        s = _face_score(f, target, sample)
        if s:
            quick.append((s[0], f))
    quick.sort(key=lambda x: -x[0])
    # level 3: all characters (or words) for the best 20
    full = []
    ppem_best = 0.0
    for _, f in quick[:LEVEL2_KEEP]:
        s = _face_score(f, target)
        if words is not None:
            ws = _word_score(f, words)
            if ws is not None:
                full.append(Candidate(f, round(ws, 4)))
        elif s:
            full.append(Candidate(f, round(s[0], 4)))
        if s and not ppem_best:
            ppem_best = s[1]
    full.sort(key=lambda c: -c.score)
    top = full[:TOP_K]
    margin = round(top[0].score - top[1].score, 4) if len(top) > 1 else 1.0
    return MatchResult(top, margin, margin < CLOSE_MARGIN, len(pool), round(ppem_best, 2))
