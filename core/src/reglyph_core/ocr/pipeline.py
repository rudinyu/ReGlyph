"""PP-OCRv5 detection + recognition pipeline (architecture plan section 5, phase 3).

Image in (BGR uint8), text lines out: each line has a quadrilateral, text,
confidence and per-character quads and confidences, all in input-image
pixels. Mapping to PDF user space happens in the caller.

Detection post-processing follows PaddleOCR's DBPostProcess (bitmap at
``thresh``, contour -> minimum-area box, mean-probability score, unclip by
``area * ratio / perimeter``). The unclip is applied to the minimum-area box
instead of the raw contour, which avoids a polygon-offset dependency and is
equivalent for the near-rectangular boxes of horizontal text lines.

Large crops (tall text, e.g. 10.5 pt at 300 dpi) are also read at half size,
and that reading wins when it is more confident or when it is the same text
with punctuation the full-size reading missed: PP-OCRv5 drops the centred
Taiwanese 、 in sharp, large crops (phase 10 dataset: 46 of 56 missed at
300 dpi, 12 of 56 at 150 dpi).

Punctuation the greedy CTC decode dropped is restored from the model's own
evidence (``restore_punct``): a CJK line where one gap is a full character
cell wider than the line's pitch, with 、。， probable in that gap at either
scale, gets the mark back; a "·" the model nearly read as "。" becomes "。"
(Taiwanese fonts centre 。). Restored marks are flagged, with what was read.

The detector boxes neighbouring table cells as one line when no rule
separates them (數量 24 | 單價 982.70, 技術 | 無). A detected line is split
where a blank run is at least ``COLUMN_GAP`` times its ink height (word
spaces are ~0.4, the gap around a centred 、 ~0.45; cell gaps measured
0.83-1.07), and each piece is recognised as its own line. Simplified and
Japanese fonts draw 、。，： at the left of their cell (and （ at the right), so
the blank beside them reaches 0.7-0.95: where a piece ends with such a mark,
or the next starts with one, and the blank is under ``MARK_GAP_MAX``, the
pieces are read again as one line. So are pieces cut at a wide word space:
Courier's space is a whole character cell, and so is about the Latin space of
Taiwanese CJK fonts (0.71-0.92); a gap under ``WORD_GAP_MAX`` with a Latin
letter on either side, a dash standing between spaces or a currency sign
before it is a word space. Between digits and Han characters it stays a column.

A nearly square box can hold two or three short lines, one above the other: the
label of a narrow table cell (付款 | 人). It is cut at the blank between the rows
(``stacked_rows``), unless it reads as one character (品).

A small lexicon fixes look-alike misreadings that make no word in context
(騰本 -> 謄本); the corrected characters keep a flag and the original
reading as an alternative, so the user sees them.

Crops taller than 1.5x their width are columns of vertical text (``columns``,
ADR 0022): pieces of one column are joined, and it is read turned and cell by
cell. They come back with ``orientation=90``, upright quads and the characters
from top to bottom; what is no vertical writing has no text.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np

from . import char_boxes, columns, seals
from .ppocr_onnx import CTC_STRIDE, PUNCT_CLASSES, PpOcrDetector, PpOcrRecognizer, RecChar, RecResult

PIPELINE_VERSION = 19  # bump when the same image can give different text (OCR caches are keyed by it)
COLUMN_GAP = 0.7  # blank run / ink height at which one detected line is two cells
# ... unless a full-width mark beside it explains the blank: up to this (marks
# at the left of their cell left 0.70-0.95 in the phase 10 dataset; a cell gap
# of 0.83 plus a mark's own ~0.6 is wider)
MARK_GAP_MAX = 1.3
# drawn at the left of their cell (the model often returns the half-width form)
CLOSING_MARKS = set("、。，．：；！？）」』】〕》〉］｝,:;!?)]")
OPENING_MARKS = set("（「『【〔《〈［｛([")  # drawn at the right
# ... and a word space: Courier's is a whole character cell, a Taiwanese CJK
# font's Latin space about as wide (0.71-0.92 in the phase 10 dataset)
WORD_GAP_MAX = 1.1
CURRENCY = set("$€£¥￥＄")
DASHES = {"-", "–", "—", "－"}
LINE_ASPECT = 1.3  # width a row of a stack has at least: its height / this (from 1 / 1.5 it is read as a column)
STACKED = 0.75  # height / width from which a box may hold short lines one above the other (two Han side by side: 0.6)
HALF_SCALE_MIN_H = 36  # crops at least this tall are also read at half size
PUNCT = set("、，。；：·,.;:")
# (misread, corrected): only where the misread is not a word.
LEXICON = [("騰本", "謄本"), ("騰寫", "謄寫"), ("騰錄", "謄錄"), ("騰抄", "謄抄"), ("騰印", "謄印")]
FLAG_LEXICON = "lexicon"
FLAG_PUNCT = "restored_punctuation"
PUNCT_MIN_P = 0.1  # a dropped mark: the model's probability somewhere in the gap
PUNCT_GAP = 1.6  # ... and the gap is this many times the line's character pitch
DOT_TO_STOP_P = 0.25  # "·" read where "。" was nearly as likely
FLAGGED_MAX_CONF = 0.79  # below the app's low-confidence line, so corrected characters are shown


def _wide(c: str) -> bool:
    import unicodedata

    return unicodedata.east_asian_width(c) in ("W", "F") and c not in PUNCT_CLASSES


CJK_PUNCT = 3  # the first PUNCT_CLASSES are the CJK marks restored after wide characters


def _gap_punct(results: list[RecResult], f0: int, f1: int) -> tuple[str, float]:
    best, p = "", 0.0
    for r in results:
        if r.punct is None or f1 <= f0:
            continue
        seg = r.punct[f0:min(f1, len(r.punct)), :CJK_PUNCT]
        if seg.size:
            k = int(seg.max(0).argmax())
            if float(seg[:, k].max()) > p:
                best, p = PUNCT_CLASSES[k], float(seg[:, k].max())
    return best, p


def restore_punct(r: RecResult, others: list[RecResult] = ()) -> list[tuple[RecChar, tuple[str, ...] | None]]:
    """The reading's characters, with dropped CJK punctuation put back.

    Returns (char, alternatives) pairs; alternatives is None for characters
    as read and a tuple (what was read; empty for an inserted mark) for
    restored ones. ``others``: readings of the same crop at another scale
    (same frame grid: every crop is resized to the model's height)."""
    out: list[tuple[RecChar, tuple[str, ...] | None]] = [(c, None) for c in r.chars]
    if r.punct is None or len(r.frames) != len(r.chars):
        return out
    results = [r, *[o for o in others if o.punct is not None]]
    starts = [f[0] for f in r.frames]
    pitches = [starts[i + 1] - starts[i] for i in range(len(r.chars) - 1)
               if _wide(r.chars[i].char) and _wide(r.chars[i + 1].char)]
    for i, c in enumerate(r.chars):
        if c.char == "·" and i and _wide(r.chars[i - 1].char):
            f0, f1 = r.frames[i]
            mark, p = _gap_punct(results, f0, f1)
            if mark == "。" and p >= DOT_TO_STOP_P:
                out[i] = (RecChar("。", min(p, FLAGGED_MAX_CONF), c.x0, c.x1), ("·",))
    if len(pitches) < 2:
        return out
    pitch = float(np.median(pitches))
    restored = []
    for i in range(len(r.chars) - 1):
        a, b = r.chars[i], r.chars[i + 1]
        if not _wide(a.char) or b.char in PUNCT or b.char.isspace():
            continue
        if starts[i + 1] - starts[i] < PUNCT_GAP * pitch:
            continue
        f0, f1 = r.frames[i][1], r.frames[i + 1][0]
        mark, p = _gap_punct(results, f0, f1)
        if p >= PUNCT_MIN_P:
            x0, x1 = r.at(f0), r.at(f1)
            restored.append((i + 1, (RecChar(mark, min(p, FLAGGED_MAX_CONF), x0, x1), ())))
    for k, item in reversed(restored):
        out.insert(k, item)
    return out


COMMA_MIN_P = 0.05  # a dropped thousands comma: the model's probability somewhere in the gap
COMMA_GAP = 1.3  # ... and the gap is this many times the digits' own pitch
COMMA_SURE_P = 0.2  # ... or, whatever the gap, at least this probability


def _comma_p(results: list[RecResult], f0: int, f1: int) -> float:
    """Highest probability of a comma (ASCII or full-width) in frames f0..f1."""
    i_full, i_ascii = PUNCT_CLASSES.index("，"), PUNCT_CLASSES.index(",")
    p = 0.0
    for r in results:
        if r.punct is None or r.punct.shape[1] <= i_ascii:
            continue
        seg = r.punct[max(0, f0):min(max(f1, f0 + 1), len(r.punct))]
        if seg.size:
            p = max(p, float(seg[:, [i_full, i_ascii]].max()))
    return p


SEPARATOR_SURE = 0.95  # a separator read with more confidence than this is left as it is
_AMOUNT = re.compile(r"(?<![0-9.,])[0-9]{1,3}(?:[.,][0-9]{3})+[.,][0-9]{2}(?![0-9.,])")


def _mixed_separators(text: str) -> list[tuple[int, str]]:
    """Separators that do not fit the amount they are in, as (index, what it
    should be). Groups of three digits and two digits at the end can only be
    thousands and decimals: commas between the groups, a point before the last
    two. An amount that uses the two the other way round all along
    (1.234.567,89) is written so on purpose."""
    out = []
    for m in _AMOUNT.finditer(text):
        at = [i for i in range(m.start(), m.end()) if text[i] in ".,"]
        marks = "".join(text[i] for i in at)
        if marks == "." * (len(marks) - 1) + ",":
            continue
        out += [(i, want) for i, want in zip(at, "," * (len(at) - 1) + ".") if text[i] != want]
    return out


def restore_commas(pairs: list[tuple[RecChar, tuple[str, ...] | None]], r: RecResult,
                   others: list[RecResult] = ()) -> list[tuple[RecChar, tuple[str, ...] | None]]:
    """Thousands separators in numbers, after ``restore_punct``.

    * A full-width comma between digits with exactly three digits after it
      is a thousands separator: written as ","  (第1，2條 keeps its ，).
    * A comma the greedy decode dropped (textured paper): between two digits
      of a number's integer part, at a thousands position, where the gap is
      wider than the digits' own pitch and the model saw a comma there. Put
      back flagged, like restored punctuation.
    * A comma read as a point, or a point read as a comma (2.269.43 or
      2,269,43 for 2,269.43): see ``_mixed_separators``."""
    out = list(pairs)

    def digit(k):
        return 0 <= k < len(out) and out[k][0].char.isascii() and out[k][0].char.isdigit()

    for k, (c, alts) in enumerate(out):
        if c.char == "，" and digit(k - 1) and all(digit(k + j) for j in (1, 2, 3)) and not digit(k + 4):
            out[k] = (RecChar(",", c.confidence, c.x0, c.x1), alts)
    if r.punct is None or len(r.frames) != len(r.chars):
        return out
    results = [r, *[o for o in others if o.punct is not None]]
    # positions in ``out`` of the reading's own characters (restore_punct only inserts marks)
    idx = [k for k, (_c, alts) in enumerate(out) if alts is None or alts == ("·",) or alts == ("，",)]
    if len(idx) != len(r.chars):
        return out
    starts = [f[0] for f in r.frames]
    text = "".join(c.char for c in r.chars)
    for i, right in _mixed_separators(text):
        c = r.chars[i]
        seen = _comma_p(results, *r.frames[i]) >= COMMA_MIN_P if right == "," else True
        if seen and c.confidence < SEPARATOR_SURE:
            out[idx[i]] = (RecChar(right, min(c.confidence, FLAGGED_MAX_CONF), c.x0, c.x1), (c.char,))
    inserts = []
    i = 0
    n = len(r.chars)
    while i < n:
        if not (r.chars[i].char.isascii() and r.chars[i].char.isdigit()):
            i += 1
            continue
        j = i
        while j + 1 < n and (r.chars[j + 1].char in ",." or r.chars[j + 1].char.isdigit()) and r.chars[j + 1].char.isascii():
            j += 1
        run = list(range(i, j + 1))
        dot = next((k for k in run if r.chars[k].char == "."), None)
        whole = [k for k in run if dot is None or k < dot]  # integer part: digits and commas
        ints = [k for k in whole if r.chars[k].char.isdigit()]
        digits = [k for k in run if r.chars[k].char.isdigit()]
        pitches = [starts[b] - starts[a] for a, b in zip(digits, digits[1:]) if b == a + 1]
        if len(ints) >= 4 and pitches:
            pitch = float(np.median(pitches))
            for pos, k in enumerate(ints[:-1]):
                after = len(ints) - 1 - pos
                if after % 3 or ints[pos + 1] != k + 1:
                    continue  # not a thousands position, or a separator is already there
                p = _comma_p(results, r.frames[k][1], r.frames[k + 1][0])
                wide = starts[k + 1] - starts[k] >= COMMA_GAP * pitch
                if (wide and p >= COMMA_MIN_P) or p >= COMMA_SURE_P:
                    x0, x1 = r.at(r.frames[k][1]), r.at(r.frames[k + 1][0])
                    inserts.append((idx[k] + 1, (RecChar(",", min(p, FLAGGED_MAX_CONF), x0, x1), ())))
        i = j + 1
    for k, item in sorted(inserts, key=lambda t: -t[0]):
        out.insert(k, item)
    return out


def _strip_punct(t: str) -> str:
    return "".join(c for c in t if c not in PUNCT)


def _swaps_script(full: str, half: str) -> bool:
    """Whether ``half`` reads some character of ``full`` as its other-script
    counterpart (營 -> 营): a confident reading is not a reason to accept that."""
    from difflib import SequenceMatcher

    from ..text.script import counterparts

    for op, a0, a1, b0, b1 in SequenceMatcher(None, full, half, autojunk=False).get_opcodes():
        if op == "replace" and a1 - a0 == b1 - b0:
            if any(h in counterparts(f) for f, h in zip(full[a0:a1], half[b0:b1])):
                return True
    return False


def better_reading(full: RecResult, half: RecResult) -> bool:
    """Whether the half-size reading should replace the full-size one."""
    if _strip_punct(half.text) == _strip_punct(full.text):
        return len(half.text) > len(full.text) or half.confidence > full.confidence
    return half.confidence > full.confidence and not _swaps_script(full.text, half.text)


MARGIN = 0.35  # of the line's height
UNSURE = 0.9  # a line of CJK read with less confidence is read again
_KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")


def wants_margin(r: RecResult) -> bool:
    """Whether to read a line once more with a margin of plain paper around it. Cut right at
    the ink, small kana and the first or last character are left out of the reading, and the
    CJK of poor print is read wrongly. Not for Latin letters and figures: they get narrower
    with it, and one of two alike goes missing (Annual)."""
    wide = sum(_wide(c.char) for c in r.chars)
    return wide >= 2 and wide >= 0.5 * len(r.chars) and (r.confidence < UNSURE or bool(_KANA.search(r.text)))


def better_with_margin(plain: RecResult, framed: RecResult) -> bool:
    if _KANA.search(plain.text):
        return framed.confidence > plain.confidence - 0.05
    return framed.confidence > plain.confidence and not _swaps_script(plain.text, framed.text)


def _with_widths_of(framed: RecResult, plain: RecResult) -> RecResult:
    """``framed`` with brackets and colons as wide as ``plain`` has them: in the margin they
    look narrower than they are ((必填) for （必填）)."""
    if len(framed.chars) != len(plain.chars):
        return framed
    chars = tuple(replace(a, char=b.char) if a.char != b.char and unicodedata.normalize("NFKC", b.char) == a.char else a
                  for a, b in zip(framed.chars, plain.chars))
    return replace(framed, chars=chars, text="".join(c.char for c in chars))


def apply_lexicon(chars: list[OcrChar]) -> list[OcrChar]:
    text = "".join(c.char for c in chars)
    out = list(chars)
    for wrong, right in LEXICON:
        start = text.find(wrong)
        while start >= 0:
            for k, (a, b) in enumerate(zip(wrong, right)):
                if a != b:
                    c = out[start + k]
                    out[start + k] = OcrChar(b, c.quad, min(c.confidence, FLAGGED_MAX_CONF), (*c.flags, FLAG_LEXICON), (a,),
                                             apart=c.apart)
            start = text.find(wrong, start + 1)
    return out

Point = tuple[float, float]
Quad = tuple[Point, Point, Point, Point]  # top-left, top-right, bottom-right, bottom-left


@dataclass(frozen=True)
class OcrChar:
    char: str
    quad: Quad
    confidence: float
    flags: tuple[str, ...] = ()  # e.g. ("cross_script",)
    alternatives: tuple[str, ...] = ()
    rivals: tuple[tuple[str, float], ...] = ()  # what else the model saw there (``choose``)
    apart: Quad | None = None  # where it stands if a character of the line was not read (``char_boxes.snap_apart``)


@dataclass(frozen=True)
class OcrLine:
    text: str
    quad: Quad
    confidence: float
    chars: tuple[OcrChar, ...]
    orientation: int = 0  # 0 = horizontal; 90 = vertical (without text: no vertical writing)
    reading_order: int = 0


@dataclass
class DetParams:
    thresh: float = 0.3
    box_thresh: float = 0.6
    unclip_ratio: float = 1.5
    min_size: float = 3.0
    max_candidates: int = 1000
    max_side: int = 2560  # long side the detector sees; small text needs resolution
    min_line_conf: float = 0.3


# ---------------------------------------------------------------- detection


def _order(pts: np.ndarray) -> np.ndarray:
    """Order 4 points as top-left, top-right, bottom-right, bottom-left."""
    e = pts[[1, 2]] - pts[[0, 1]]  # two sides of the rectangle
    long = e[int(np.hypot(*e.T).argmax())]
    if min(np.hypot(*e.T)) * columns.TALL <= np.hypot(*long) and abs(long[1]) > abs(long[0]):
        return columns.order_tall(pts)
    pts = pts[np.argsort(pts[:, 0])]
    left, right = pts[:2], pts[2:]
    tl, bl = left[np.argsort(left[:, 1])]
    tr, br = right[np.argsort(right[:, 1])]
    return np.array([tl, tr, br, bl], np.float32)


def _box_score(prob: np.ndarray, box: np.ndarray) -> float:
    h, w = prob.shape
    xs, ys = box[:, 0], box[:, 1]
    x0, x1 = int(np.clip(np.floor(xs.min()), 0, w - 1)), int(np.clip(np.ceil(xs.max()), 0, w - 1))
    y0, y1 = int(np.clip(np.floor(ys.min()), 0, h - 1)), int(np.clip(np.ceil(ys.max()), 0, h - 1))
    mask = np.zeros((y1 - y0 + 1, x1 - x0 + 1), np.uint8)
    cv2.fillPoly(mask, [(box - [x0, y0]).astype(np.int32)], 1)
    return float(cv2.mean(prob[y0:y1 + 1, x0:x1 + 1], mask)[0])


def boxes_from_prob(prob: np.ndarray, p: DetParams, scale_x: float, scale_y: float) -> list[np.ndarray]:
    """DB post-processing: probability map -> ordered quads in input-image pixels."""
    bitmap = (prob > p.thresh).astype(np.uint8)
    contours, _ = cv2.findContours(bitmap, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in contours[: p.max_candidates]:
        (cx, cy), (bw, bh), ang = cv2.minAreaRect(c)
        if min(bw, bh) < p.min_size:
            continue
        box = cv2.boxPoints(((cx, cy), (bw, bh), ang))
        if _box_score(prob, box) < p.box_thresh:
            continue
        d = bw * bh * p.unclip_ratio / (2 * (bw + bh))
        (cx, cy), (bw, bh), ang = (cx, cy), (bw + 2 * d, bh + 2 * d), ang
        if min(bw, bh) < p.min_size + 2:
            continue
        box = _order(cv2.boxPoints(((cx, cy), (bw, bh), ang)))
        box[:, 0] = np.clip(box[:, 0] * scale_x, 0, prob.shape[1] * scale_x)
        box[:, 1] = np.clip(box[:, 1] * scale_y, 0, prob.shape[0] * scale_y)
        out.append(box)
    return out


def drop_overlapping(boxes: list[np.ndarray], max_shared: float = 0.3) -> list[np.ndarray]:
    """Remove small boxes that mostly overlap larger neighbours.

    DB probability can bleed into the gap between two words and produce a
    sliver box that clips both; its crop then reads as stray punctuation.
    """
    areas = [cv2.contourArea(b) for b in boxes]
    keep = []
    for i, b in enumerate(boxes):
        if areas[i] <= 0:
            continue
        shared = 0.0
        for j, o in enumerate(boxes):
            if j != i and areas[j] > areas[i]:
                shared += cv2.intersectConvexConvex(b.astype(np.float32), o.astype(np.float32))[0]
        if shared / areas[i] < max_shared:
            keep.append(b)
    return keep


def trim_overlaps(boxes: list[np.ndarray]) -> list[np.ndarray]:
    """Two boxes on one row that overlap a little (less than drop_overlapping
    removes): the smaller one is cut back to where the larger ends, or its crop
    would hold part of the neighbour's glyph (務 | 無 read as 务無)."""
    out = [b.copy() for b in boxes]
    for i, b in enumerate(out):
        bx0, bx1 = b[:, 0].min(), b[:, 0].max()
        by0, by1 = b[:, 1].min(), b[:, 1].max()
        for j, o in enumerate(out):
            if j == i:
                continue
            ox0, ox1 = o[:, 0].min(), o[:, 0].max()
            oy0, oy1 = o[:, 1].min(), o[:, 1].max()
            if (ox1 - ox0) <= (bx1 - bx0):  # only the smaller box is cut
                continue
            v = min(by1, oy1) - max(by0, oy0)
            if v < 0.5 * min(by1 - by0, oy1 - oy0):
                continue
            w = bx1 - bx0
            if ox0 < bx0 < ox1 < bx1:  # the larger box reaches into this one's left part
                u0 = (ox1 - bx0) / w
                if u0 < 0.5:
                    b = np.array(sub_quad(b, u0, 1.0, 0.0, 1.0), np.float32)
            elif bx0 < ox0 < bx1 < ox1:  # ... or into its right part
                u1 = (ox0 - bx0) / w
                if u1 > 0.5:
                    b = np.array(sub_quad(b, 0.0, u1, 0.0, 1.0), np.float32)
            bx0, bx1 = b[:, 0].min(), b[:, 0].max()
        out[i] = b
    return out


def reading_order(boxes: list[np.ndarray]) -> list[np.ndarray]:
    """Top to bottom; boxes whose vertical centres are within half a line height
    form one row, read left to right. Columns of vertical text come right to left,
    a block of them before the first row that starts below its top."""
    if not boxes:
        return []
    cols = [b for b in boxes if columns.is_tall(b)]
    if cols:
        out = reading_order([b for b in boxes if not columns.is_tall(b)])
        for block in columns.blocks(cols):
            top = min(float(b[:, 1].min()) for b in block)
            at = next((i for i, b in enumerate(out) if not columns.is_tall(b) and b[:, 1].mean() > top), len(out))
            out[at:at] = block
        return out
    items = sorted(boxes, key=lambda b: (b[:, 1].mean(), b[:, 0].min()))
    rows: list[list[np.ndarray]] = []
    for b in items:
        cy, h = b[:, 1].mean(), b[:, 1].max() - b[:, 1].min()
        if rows:
            r = rows[-1]
            rcy = np.mean([x[:, 1].mean() for x in r])
            rh = np.mean([x[:, 1].max() - x[:, 1].min() for x in r])
            if abs(cy - rcy) < 0.5 * max(h, rh):
                r.append(b)
                continue
        rows.append([b])
    return [b for r in rows for b in sorted(r, key=lambda x: x[:, 0].min())]


def crop_quad(img: np.ndarray, quad: np.ndarray) -> np.ndarray:
    """Perspective-rectify a text-line quad (as PaddleOCR's get_rotate_crop_image)."""
    w = int(max(np.linalg.norm(quad[0] - quad[1]), np.linalg.norm(quad[3] - quad[2])))
    h = int(max(np.linalg.norm(quad[0] - quad[3]), np.linalg.norm(quad[1] - quad[2])))
    w, h = max(w, 1), max(h, 1)
    dst = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)
    m = cv2.getPerspectiveTransform(quad.astype(np.float32), dst)
    return cv2.warpPerspective(img, m, (w, h), borderMode=cv2.BORDER_REPLICATE, flags=cv2.INTER_CUBIC)


def _lerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    return a + (b - a) * t


def sub_quad(quad: np.ndarray, u0: float, u1: float, v0: float, v1: float) -> Quad:
    """The part of ``quad`` between fractions u0..u1 along the line and v0..v1 across it."""
    def at(u: float, v: float) -> np.ndarray:
        return _lerp(_lerp(quad[0], quad[1], u), _lerp(quad[3], quad[2], u), v)

    return tuple(tuple(round(float(c), 2) for c in at(u, v)) for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1)))


def ink_extent(crop: np.ndarray) -> tuple[float, float, float, float]:
    """Fractions (left, right, top, bottom) of the rectified crop that hold the
    text's ink. The detector's boxes are grown on purpose (DB unclip), so they
    are a few pixels larger than the text; the app's highlight and edit
    geometry use the ink. Long rules (underlines, table lines) are ignored."""
    h, w = crop.shape[:2]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    t, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # a little darker than Otsu's threshold: the blur halo around strokes is not
    # text (scaled by the contrast, so faint text never vanishes)
    shift = min(20.0, 0.3 * max(0.0, t - float(np.percentile(gray, 5))))
    _, b = cv2.threshold(gray, t - shift, 255, cv2.THRESH_BINARY_INV)
    n = max(15, 3 * h)
    rules = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (n, 1)))
    b = cv2.bitwise_and(b, cv2.bitwise_not(cv2.dilate(rules, np.ones((3, 3), np.uint8))))
    rows = np.nonzero((b > 0).sum(axis=1) >= max(1, 0.002 * w))[0]
    cols = np.nonzero((b > 0).sum(axis=0) >= 1)[0]
    if not len(rows) or not len(cols):
        return 0.0, 1.0, 0.0, 1.0
    # never shrink by more than 40 % of the height on a side (a light line must not vanish)
    t = min(max(0, rows[0] - 1), 0.4 * h) / h
    btm = max(min(h, rows[-1] + 2), 0.6 * h) / h
    lft = min(max(0, cols[0] - 1), 0.5 * h) / w
    rgt = max(min(w, cols[-1] + 2), w - 0.5 * h) / w
    return lft, rgt, t, btm


def stacked_rows(crop: np.ndarray) -> list[tuple[float, float, float, float]]:
    """The lines of text one above the other in a box, as fractions of it (left, right,
    top, bottom): rows of ink about as high as each other and higher than the blank
    between them, where the box is cut; at the sides without the rules of a table cell.
    Empty for one line: the dot of an i or the strokes of 二 are no such rows."""
    h, w = crop.shape[:2]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    _, b = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if min(h, w) < 16 or (b > 0).mean() > 0.5:
        return []
    # the sides of the table cell, which go on past the box
    for shape in ((1, int(0.8 * h)), (int(0.9 * w), 1)):
        line = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, shape))
        b = cv2.bitwise_and(b, cv2.bitwise_not(cv2.dilate(line, np.ones((3, 3), np.uint8))))
    ys = np.nonzero((b > 0).any(axis=1))[0]
    if not len(ys):
        return []
    rows = [[int(ys[0]), int(ys[0]) + 1]]
    for y in ys[1:]:
        if y - rows[-1][1] >= max(1, 0.02 * h):
            rows.append([int(y), int(y) + 1])
        rows[-1][1] = int(y) + 1
    rows = [r for r in rows if r[1] - r[0] > 0.05 * h]  # not dust, or what the lines left at the edges
    high = [z - a for a, z in rows]
    blank = [d[0] - c[1] for c, d in zip(rows, rows[1:])]
    if not 2 <= len(rows) <= 3 or min(high) < 0.6 * max(high) or min(high) < 1.2 * max(blank):
        return []
    # a row of a stack is a line: somewhere two characters stand side by side
    if not any(np.ptp(np.nonzero((b[a:z] > 0).any(axis=0))[0]) >= 1.5 * (z - a) for a, z in rows):
        return []
    cuts = [0.0, *((c[1] + d[0]) / 2 / h for c, d in zip(rows, rows[1:])), 1.0]
    out, inside = [], np.nonzero((b > 0).any(axis=0))[0]
    for (a, z), top, bottom in zip(rows, cuts, cuts[1:]):
        xs, room = np.nonzero((b[a:z] > 0).any(axis=0))[0], 0.15 * (z - a)
        x0, x1 = xs[0] - room, xs[-1] + 1 + room
        # one narrow character (人) in the paper around it, or it would be read as a column
        wide = min((bottom - top) * h / LINE_ASPECT, inside[-1] + 1 - inside[0])
        if x1 - x0 < wide:
            x0 = min(max((x0 + x1 - wide) / 2, inside[0]), inside[-1] + 1 - wide)
            x1 = x0 + wide
        out.append((max(0.0, x0 / w), min(1.0, x1 / w), top, bottom))
    return out


def column_pieces(crop: np.ndarray) -> list[tuple[float, float]]:
    """Fractions (u0, u1) along a rectified line crop of the pieces separated
    by column gaps; one piece (0, 1) when there is none."""
    return column_gaps(crop)[0]


def column_gaps(crop: np.ndarray) -> tuple[list[tuple[float, float]], list[float]]:
    """``column_pieces`` and, for each cut between them, its blank run in ink
    heights."""
    whole: tuple[list[tuple[float, float]], list[float]] = ([(0.0, 1.0)], [])
    h, w = crop.shape[:2]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    _, b = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if (b > 0).mean() > 0.5:
        return whole
    n = max(15, 3 * h)
    rules = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (n, 1)))
    b = cv2.bitwise_and(b, cv2.bitwise_not(cv2.dilate(rules, np.ones((3, 3), np.uint8))))
    rows = np.nonzero((b > 0).sum(axis=1) >= 1)[0]
    if len(rows) < 2:
        return whole
    ink_h = rows[-1] - rows[0] + 1
    cols = (b > 0).any(axis=0)
    xs = np.nonzero(cols)[0]
    if not len(xs):
        return whole
    cuts, gaps, run = [], [], 0
    for x in range(xs[0], xs[-1] + 1):
        if cols[x]:
            if run >= COLUMN_GAP * ink_h:
                cuts.append(x - run / 2)
                gaps.append(run)
            run = 0
        else:
            run += 1
    if not cuts:
        return whole
    # A word set with wide letter spacing (數　量, 合　計) is single characters
    # at even distances, not cells: keep it one line.
    bounds = [xs[0]] + [int(c) for c in cuts] + [xs[-1] + 1]
    widths = []
    for a, z in zip(bounds, bounds[1:]):
        ink = np.nonzero(cols[a:z])[0]
        widths.append(ink[-1] - ink[0] + 1 if len(ink) else 0)
    if all(wd <= 1.3 * ink_h for wd in widths) and max(gaps) <= 1.6 * min(gaps):
        return whole
    edges = [0.0] + [c / w for c in cuts] + [1.0]
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)], [g / ink_h for g in gaps]


def _mark_gap(left: str, right: str, gap: float) -> bool:
    """Whether the blank (``gap`` ink heights) between two pieces of a line is
    not a column: a full-width mark's own (the left piece ends with a closing
    mark or the right starts with an opening one), or a wide word space (a
    Latin letter on either side, a dash standing between spaces, or the space
    after a currency sign, as in NT$ 1,200). Between digits and Han characters
    a column it stays: 數量 24 | 單價 982.70, 技術 | 無."""
    left, right = left.rstrip(), right.lstrip()
    if gap < MARK_GAP_MAX and (left[-1:] in CLOSING_MARKS or right[:1] in OPENING_MARKS):
        return True
    return gap < WORD_GAP_MAX and (_is_latin_letter(left[-1:]) or _is_latin_letter(right[:1])
                                   or left[-1:] in CURRENCY or left in DASHES or right in DASHES)


def _is_latin_letter(c: str) -> bool:
    return len(c) == 1 and c.isalpha() and ord(c) < 0x250


SPACED_MAX_GAP = 6.0  # character heights


def _box(q) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in q], [p[1] for p in q]
    return min(xs), min(ys), max(xs), max(ys)


def _is_han(c: str) -> bool:
    return "\u3400" <= c <= "\u9fff"


def merge_spaced_chars(lines: list) -> list:
    """Join single Han characters that stand alone on one row, set with very
    wide spacing across a cell (合　　　計): the detector boxes each one
    separately. Joined only when they are the same size, at most
    SPACED_MAX_GAP character heights apart, and no other text lies between."""
    single = [ln for ln in lines if ln.orientation == 0 and len(ln.text) == 1 and _is_han(ln.text)]
    if len(single) < 2:
        return lines
    boxes = {id(ln): _box(ln.quad) for ln in lines}
    single.sort(key=lambda ln: (boxes[id(ln)][1], boxes[id(ln)][0]))
    groups: list[list] = []
    for ln in sorted(single, key=lambda ln: boxes[id(ln)][0]):
        b = boxes[id(ln)]
        h = b[3] - b[1]
        for g in groups:
            lb = boxes[id(g[-1])]
            lh = lb[3] - lb[1]
            overlap = min(lb[3], b[3]) - max(lb[1], b[1])
            gap = b[0] - lb[2]
            between = [o for o in lines if o not in g and o is not ln and o.orientation == 0
                       and boxes[id(o)][0] < b[0] and boxes[id(o)][2] > lb[2]
                       and min(boxes[id(o)][3], b[3]) - max(boxes[id(o)][1], b[1]) > 0.3 * h]
            if (overlap > 0.7 * min(h, lh) and abs(h - lh) < 0.25 * max(h, lh)
                    and 0 <= gap <= SPACED_MAX_GAP * max(h, lh) and not between):
                g.append(ln)
                break
        else:
            groups.append([ln])
    merged_ids, out_merged = set(), []
    for g in groups:
        if len(g) < 2:
            continue
        b0, b1 = boxes[id(g[0])], boxes[id(g[-1])]
        quad = (g[0].quad[0], g[-1].quad[1], g[-1].quad[2], g[0].quad[3])
        chars = tuple(c for ln in g for c in ln.chars)
        conf = round(min(ln.confidence for ln in g), 4)
        out_merged.append((g[0], OcrLine("".join(ln.text for ln in g), quad, conf, chars, 0, g[0].reading_order)))
        merged_ids.update(id(ln) for ln in g)
    if not out_merged:
        return lines
    first = {id(a): m for a, m in out_merged}
    return [first.get(id(ln), ln) for ln in lines if id(ln) not in merged_ids or id(ln) in first]


def char_quads(quad: np.ndarray, crop_w: int, spans: list[tuple[float, float]]) -> list[Quad]:
    """Map horizontal extents within the rectified crop back onto the line quad."""
    out = []
    for x0, x1 in spans:
        t0, t1 = max(0.0, x0 / crop_w), min(1.0, x1 / crop_w)
        tl, tr = _lerp(quad[0], quad[1], t0), _lerp(quad[0], quad[1], t1)
        bl, br = _lerp(quad[3], quad[2], t0), _lerp(quad[3], quad[2], t1)
        out.append(tuple(tuple(round(float(v), 2) for v in p) for p in (tl, tr, br, bl)))
    return out


# ---------------------------------------------------------------- pipeline


@dataclass
class OcrModels:
    det: Path
    rec: Path
    dictionary: Path
    rec_providers: list[str] = field(default_factory=lambda: ["CPUExecutionProvider"])

    @property
    def id(self) -> str:
        return f"{self.det.stem}+{self.rec.stem}"


class OcrPipeline:
    def __init__(self, models: OcrModels, params: DetParams | None = None, cache: Path | None = None):
        """``cache``: where what loading the models prepares is kept for the next launch."""
        self.models = models
        self.params = params or DetParams()
        # Mobile detection stays on CPU (faster than Core ML there, Spike C).
        self.det = PpOcrDetector(models.det, ["CPUExecutionProvider"], limit_side=self.params.max_side, cache=cache)
        self.rec = PpOcrRecognizer(models.rec, models.dictionary, models.rec_providers, cache=cache)

    def detect(self, img: np.ndarray) -> list[np.ndarray]:
        h, w = img.shape[:2]
        prob = self.det.prob_map(img)
        boxes = boxes_from_prob(prob, self.params, w / prob.shape[1], h / prob.shape[0])
        boxes = columns.join_pieces(trim_overlaps(drop_overlapping(boxes)))
        return reading_order([r for b in boxes for r in self._rows_of(img, b)])

    def _rows_of(self, img: np.ndarray, box: np.ndarray) -> list[np.ndarray]:
        """The lines of a detected box: itself, or the two or three short ones it holds
        (付款 over 人 in a narrow table cell). Read as one line they lose characters, and
        an edit draws them over each other."""
        w = max(np.linalg.norm(box[0] - box[1]), np.linalg.norm(box[3] - box[2]))
        h = max(np.linalg.norm(box[0] - box[3]), np.linalg.norm(box[1] - box[2]))
        if columns.is_tall(box) or h < STACKED * w:
            return [box]
        crop = crop_quad(img, box)
        rows = stacked_rows(crop)
        if not rows:
            return [box]
        one = self.rec.recognize_batch([crop])[0]
        if len(one.text.strip()) < 2:  # 品 is one character
            return [box]
        return [np.array(sub_quad(box, *r), np.float32) for r in rows]

    @staticmethod
    def line_boxes(img: np.ndarray, quads: list[np.ndarray]) -> list[Quad]:
        """Where the text of the detected lines stands, without reading it: split at
        column gaps and fitted to the ink as ``recognize_quads`` does. A piece may
        differ from a line read later (the text decides whether two belong together)."""
        out = []
        for q in quads:
            c = crop_quad(img, q)
            for u0, u1 in column_gaps(c)[0] if c.shape[0] < 1.5 * c.shape[1] else [(0.0, 1.0)]:
                piece = np.array(sub_quad(q, u0, u1, 0.0, 1.0), np.float32)
                out.append(sub_quad(piece, *ink_extent(crop_quad(img, piece))))
        return out

    def recognize_quads(self, img: np.ndarray, quads: list[np.ndarray], batch: int = 8) -> list[OcrLine]:
        # neighbouring table cells detected as one line: split at column gaps
        pieces: list[tuple[int, float, float, float]] = []  # (detected line, u0, u1, gap before it)
        for k, q in enumerate(quads):
            c = crop_quad(img, q)
            spans, gaps = column_gaps(c) if c.shape[0] < 1.5 * c.shape[1] else ([(0.0, 1.0)], [])
            pieces += [(k, u0, u1, gaps[n - 1] if n else 0.0) for n, (u0, u1) in enumerate(spans)]

        def quad_of(p):
            k, u0, u1, _ = p
            return quads[k] if (u0, u1) == (0.0, 1.0) else np.array(sub_quad(quads[k], u0, u1, 0.0, 1.0), np.float32)

        lines = self._read(img, [quad_of(p) for p in pieces], batch)
        # ... but not where the blank is a full-width mark's own (、 and 。 sit at
        # the left of their cell in Simplified and Japanese fonts, （ at the right)
        # or a wide word space (Courier's)
        joined, runs = [], []
        for i, p in enumerate(pieces):
            if (runs and runs[-1][-1][0] == p[0] and lines[i - 1] is not None and lines[i] is not None
                    and _mark_gap(lines[i - 1].text, lines[i].text, p[3])):
                runs[-1].append(p)
                joined.append(len(runs) - 1)
            else:
                runs.append([p])
        if joined:
            whole = [(r[0][0], r[0][1], r[-1][2], r[0][3]) for r in runs]
            again = sorted(set(joined))
            by_run = dict(zip(again, self._read(img, [quad_of(whole[n]) for n in again], batch)))
            out, i = [], 0
            for n, r in enumerate(runs):
                out.append(by_run[n] if n in by_run else lines[i])
                i += len(r)
            lines = [replace(ln, reading_order=n) if ln is not None else None for n, ln in enumerate(out)]
        return merge_spaced_chars([ln for ln in lines if ln is not None and
                                   (ln.orientation != 0 or (ln.text.strip() and ln.confidence >= self.params.min_line_conf))])

    def _read(self, img: np.ndarray, quads: list[np.ndarray], batch: int = 8) -> list[OcrLine | None]:
        """Recognise each quad as one line, in order (its ``reading_order``)."""
        crops = []
        quads = [columns.with_end_marks(img, q) if columns.is_tall(q) else q for q in quads]
        for q in quads:
            c = crop_quad(img, q)
            crops.append(c)
        lines: list[OcrLine | None] = [None] * len(quads)
        horiz = [i for i, c in enumerate(crops) if c.shape[0] < 1.5 * c.shape[1]]
        for i, c in enumerate(crops):
            if i not in horiz:
                lines[i] = self._read_column(c, np.asarray(quads[i], np.float32), i)
        japanese = False
        for k in range(0, len(horiz), batch):
            ids = horiz[k:k + batch]
            read = self._recognise([crops[i] for i in ids], japanese)
            japanese = 2 * sum(bool(_KANA.search(r.text)) for r, *_ in read) > len(read)
            for i, (r, others, width) in zip(ids, read):
                q = quads[i]
                lf, rt, tp, bt = ink_extent(crops[i])
                chars = []
                read_chars = restore_commas(restore_punct(r, others), r, others)
                w = crops[i].shape[1]
                spots = [(c.char, c.x0 / width * w, c.x1 / width * w) for c, _ in read_chars]
                inked = char_boxes.snap(crops[i], spots)
                apart = char_boxes.snap_apart(crops[i], spots, inked) if inked else None
                for n, (c, alts) in enumerate(read_chars):
                    x0, x1 = c.x0 / width, c.x1 / width
                    if inked and not char_boxes.is_wide(c.char):  # (a Han character fills its cell: its frames say enough)
                        x0, x1 = (v / w for v in inked[n])
                    cq = sub_quad(q, max(lf, x0), min(rt, x1), tp, bt)
                    flags = () if alts is None else (FLAG_PUNCT,)
                    aq = None
                    if apart and not char_boxes.is_wide(c.char):
                        aq = sub_quad(q, max(lf, apart[n][0] / w), min(rt, apart[n][1] / w), tp, bt)
                    chars.append(OcrChar(c.char, cq, round(c.confidence, 4), flags, alts or (), c.rivals, aq))
                chars = apply_lexicon(chars)
                text = "".join(c.char for c in chars)
                lines[i] = OcrLine(text, sub_quad(q, lf, rt, tp, bt), round(r.confidence, 4), tuple(chars), 0, i)
        return lines

    def _recognise(self, crops: list[np.ndarray], japanese: bool = False) -> list[tuple[RecResult, list[RecResult], int]]:
        """Each crop's reading, its other readings, and the width of the picture read:
        large crops are read at half size too (see the module notes), some lines with a
        margin (``wants_margin``). ``japanese``: the lines before were, so begin with that
        one, which is then the only one for most."""
        if japanese:
            framed = self.rec.recognize_batch(crops, MARGIN)
            left = [n for n, r in enumerate(framed) if not (wants_margin(r) and r.confidence >= UNSURE)]
            out = [(r, [], c.shape[1]) for r, c in zip(framed, crops)]
            for n, plain in zip(left, self._recognise([crops[n] for n in left]) if left else ()):
                out[n] = plain
            return out
        results = self.rec.recognize_batch(crops)
        widths = [c.shape[1] for c in crops]
        others: list[list[RecResult]] = [[] for _ in crops]
        big = [n for n, c in enumerate(crops) if c.shape[0] >= HALF_SCALE_MIN_H]
        if big:
            halves = [cv2.resize(crops[n], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA) for n in big]
            for n, h_img, h in zip(big, halves, self.rec.recognize_batch(halves)):
                if better_reading(results[n], h):
                    others[n].append(results[n])
                    results[n] = h
                    widths[n] = h_img.shape[1]
                else:
                    others[n].append(h)
        again = [n for n, r in enumerate(results) if wants_margin(r)]
        if again:
            for n, m in zip(again, self.rec.recognize_batch([crops[n] for n in again], MARGIN)):
                if better_with_margin(results[n], m):
                    results[n], others[n], widths[n] = _with_widths_of(m, results[n]), [], crops[n].shape[1]  # (its frames are its own)
        return list(zip(results, others, widths))

    def _read_column(self, crop: np.ndarray, q: np.ndarray, order: int) -> OcrLine:
        """Read a column of vertical text; without text when it is none."""
        nothing = OcrLine("", _quad(q), 0.0, (), orientation=90, reading_order=order)
        grid = columns.find_grid(crop)
        if grid is None:
            return nothing
        h = crop.shape[0]
        turned, strip = np.ascontiguousarray(np.rot90(crop)), columns.cells_image(crop, grid)
        (r, others, w), (cr, _, cw) = self._recognise([turned, strip])
        down = [(c.char, c.x0 / w * h, c.x1 / w * h, c.confidence, alts) for c, alts in restore_punct(r, others)]
        upright = [(c.char, (c.x0 + c.x1) / 2 / cw * grid.count, c.confidence) for c in cr.chars if not c.char.isspace()]

        def look(k: int) -> tuple[str, float] | None:
            """A mark the readings left out: what the model nearly read there, or what
            it reads with only the characters beside it."""
            y0, y1 = grid.cell(k)
            per = CTC_STRIDE * r.scale / w * h  # pixels down the column in one of the model's frames
            lead = r.lead / w * h
            mark, p = _gap_punct([r, *others], int((y0 + lead) / per), int(np.ceil((y1 + lead) / per)))
            if p >= PUNCT_MIN_P:
                return mark, p
            a, b = max(0, int(y0 - 1.5 * grid.pitch)), min(h, int(np.ceil(y1 + 1.5 * grid.pitch)))
            near = np.ascontiguousarray(turned[:, a:b])
            half = cv2.resize(near, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
            found = [(c.char.translate(columns.UPRIGHT), c.confidence)
                     for rr, k_ in zip(self.rec.recognize_batch([near, half]), (1, 2)) for c in rr.chars
                     if y0 <= a + k_ * (c.x0 + c.x1) / 2 <= y1]
            return max((f for f in found if f[0] in columns.MARKS), key=lambda f: f[1], default=None)

        got = columns.merge(down, upright, grid, columns._ink(crop), look)
        if not got:
            return nothing
        lf, rt, tp, bt = columns.ink_box(crop)
        seen = [(c.char, (c.x0 + c.x1) / 2 / w * h, c.rivals) for c in r.chars]

        def rivals(char: str, y0: float, y1: float) -> tuple:
            return next((also for c, y, also in seen if c == char and y0 <= y <= y1), ())

        chars = [OcrChar(c, sub_quad(q, lf, rt, min(max(y0 / h, 0.0), 1.0), min(max(y1 / h, 0.0), 1.0)), round(conf, 4),
                         (FLAG_PUNCT,) if flagged and c in PUNCT else (), alts, rivals(c, y0, y1))
                 for c, y0, y1, conf, flagged, alts in got]
        chars = apply_lexicon(chars)
        return OcrLine("".join(c.char for c in chars), sub_quad(q, lf, rt, tp, bt),
                       round(float(np.mean([c.confidence for c in chars])), 4), tuple(chars), 90, order)

    @staticmethod
    def prepare(img: np.ndarray) -> np.ndarray:
        """The image the OCR reads: BGR, with red or blue seal ink made
        transparent so the text under a seal is read and the seal's own
        characters are not (``seals``). The document itself never changes."""
        if img.ndim == 2:
            return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        return seals.see_through(img)[0]

    def run(self, img: np.ndarray) -> list[OcrLine]:
        img = self.prepare(img)
        return self.recognize_quads(img, self.detect(img))


def _quad(q: np.ndarray) -> Quad:
    return tuple(tuple(round(float(v), 2) for v in p) for p in q)  # type: ignore[return-value]


def quad_iou(a: Quad, b: Quad) -> float:
    """IoU of two quads (as polygons)."""
    pa, pb = np.array(a, np.float32), np.array(b, np.float32)
    inter, _ = cv2.intersectConvexConvex(pa, pb)
    union = cv2.contourArea(pa) + cv2.contourArea(pb) - inter
    return float(inter / union) if union > 0 else 0.0

