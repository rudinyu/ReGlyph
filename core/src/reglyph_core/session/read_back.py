"""Whether an edit of a picture's text can be trusted: the line is read again as the
edit leaves it, and held against what it should say. On a blurry fax a letter can be
drawn over its neighbour, or a part of the line be wiped out, with nothing to show it."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from difflib import SequenceMatcher

import numpy as np

_LOOSE_MARKS = frozenset(",;:!?。、「」『』《》〈〉…_")  # (_: the rule of a blank to fill in, read longer or shorter each time)
_ALIKE = str.maketrans("oOlIi|", "001111")  # which of them it is, a reading often cannot tell
CLOSE_ENDS = 0.15  # of the line's height, the paper read with it at either end the second time
CHANGED = 40  # difference of a pixel from which it was changed
READ_AT_ALL = 0.8  # of a line's characters found again in a second reading of it, or nothing can be told
HARD_TO_READ = 0.7  # mean confidence of a line's characters below which nothing vouches for its text
OUT_OF_PLACE = 0.5  # of its height, a new character's head or foot from where the line's others have theirs
_TALL = frozenset("ABCDEFGHIKLMNOPRSTUVWXYZ0123456789bdfhkl")  # as high as each other in most faces, on the baseline
_LOW = frozenset("acemnorsuvwxz")

Quad = list[list[float]]
# a picture (PNG) and the line's corners in it (None: all there is) -> its text, or None when it cannot be told
Reader = Callable[[bytes, Quad | None], str | None]


def ascii_word(c: str) -> bool:
    return c.isascii() and c.isalnum()


def read_marks(t: str) -> list[int]:
    """The positions in a line of what a reading of it is held to: not spaces, nor
    the marks it often loses (a sentence's last 。). A mark between two letters or
    digits is (1,000)."""
    at = [i for i, c in enumerate(t) if not c.isspace()]
    return [i for n, i in enumerate(at) if t[i] not in _LOOSE_MARKS
            or (0 < n < len(at) - 1 and ascii_word(t[at[n - 1]]) and ascii_word(t[at[n + 1]]))]


def _held(t: str) -> str:
    """What of a line is compared, in one script: 貨 among Simplified characters is read as 货."""
    from ..text.normalize import for_matching
    from ..text.script import char_script, counterparts

    t = for_matching(t)
    return "".join(counterparts(t[i])[0] if char_script(t[i]) == "zh-Hant" else t[i] for i in read_marks(t))


def alike(x: str, y: str) -> bool:
    return x.translate(_ALIKE) == y.translate(_ALIKE)


def _matched(x: str, y: str) -> dict[int, int]:
    return {i + k: j + k for i, j, size in SequenceMatcher(
        None, x.translate(_ALIKE), y.translate(_ALIKE), autojunk=False).get_matching_blocks() for k in range(size)}


def _fewer_beside(cut: tuple[int, int], put: tuple[int, int], ends: tuple[int, int], first: dict[int, int],
                  now: dict[int, int], had: int, got: int) -> bool:
    """Whether a character beside the changed ones is gone, though it was misread before (the O of
    HEREOF as Q): there are fewer than there should be between the nearest that both readings show."""
    (i1, i2), (j1, j2) = cut, put
    left = next((k for k in range(1, i1 + 1) if i1 - k in first and j1 - k in now), None)
    right = next((k for k in range(min(ends[0] - i2, ends[1] - j2)) if i2 + k in first and j2 + k in now), None)
    was = (had if right is None else first[i2 + right]) - (0 if left is None else first[i1 - left] + 1)
    are = (got if right is None else now[j2 + right]) - (0 if left is None else now[j1 - left] + 1)
    return are - was < (j2 - j1) - (i2 - i1)


def doubtful(old: str, new: str, before: str, after: str) -> bool:
    """Whether the line may not show ``new``. ``before`` and ``after``: what is read there
    without and with the edit. What was misread before is no fault of the edit, but where
    the line can hardly be read, nothing vouches for it."""
    was, want, had, got = (_held(t) for t in (old, new, before, after))
    if not want:  # erased
        return len(_matched(was, got)) > 0.3 * len(was)
    if want == got:
        return False
    first, now = _matched(was, had), _matched(want, got)
    if len(first) < READ_AT_ALL * len(was):
        return True
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, was, want, autojunk=False).get_opcodes():
        if tag == "equal":  # not touched, and no longer there
            if any(j1 + k not in now and i1 + k in first for k in range(i2 - i1)):
                return True
        elif any(j not in now or got[now[j]] != want[j] and (want[j].translate(_ALIKE) in was[i1:i2].translate(_ALIKE)
                                                             or not alike(got[now[j]], want[j])) for j in range(j1, j2)):
            return True  # (O read for the 0 that took the place of a 6 will do, but not where an O stood)
        if tag != "equal" and _fewer_beside((i1, i2), (j1, j2), (len(was), len(want)), first, now, len(had), len(got)):
            return True

    def beside(text: str, at: dict[int, int]) -> Counter:
        found = set(at.values())
        return Counter(c for i, c in enumerate(text.translate(_ALIKE)) if i not in found)

    return bool(beside(got, now) - beside(had, first))  # something left over, or drawn twice


SEEN_LEVELS = 8  # a pixel that changed by less (of 255) looks as it did
NOTHING_CHANGED = "the characters to change could not be found in the picture: nothing on the page would change"


def leaves_as_it_was(before: np.ndarray, after: np.ndarray, old_text: str, new_text: str) -> bool:
    """Whether an edit that should write other characters shows nothing on the page: the print of the
    changed characters was not found where they were read (tiny print of a photo, read wrongly)."""
    if "".join(old_text.split()) == "".join(new_text.split()):  # only blanks, or its colour or place
        return False
    import cv2

    return after is before or not (cv2.absdiff(before, after) > SEEN_LEVELS).any()


def reaching(quad: Quad, bbox) -> Quad:
    """The corners of a line, longer where the edit (``bbox``) went on past its ends."""
    q = np.array(quad, np.float64)
    along = (q[1] - q[0] + q[2] - q[3]) / 2
    size = float(np.linalg.norm(along))
    if bbox is None or size < 1:
        return q.tolist()
    u, x0, y0, x1, y1 = along / size, *bbox
    mid = (y0 + y1) / 2 if abs(u[0]) >= abs(u[1]) else (x0 + x1) / 2
    ends = ([x0, mid], [x1, mid]) if abs(u[0]) >= abs(u[1]) else ([mid, y0], [mid, y1])
    left, right = q[[0, 3]].mean(0), q[[1, 2]].mean(0)
    more = [max([0.0, *(float((np.array(e) - at) @ way) for e in ends)]) for at, way in ((left, -u), (right, u))]
    q[[0, 3]] -= more[0] * u
    q[[1, 2]] += more[1] * u
    return q.tolist()


def close_around(quad: Quad, before: np.ndarray, after: np.ndarray, bbox) -> Quad:
    """The corners of a line as far as the edit really changed it (``bbox``, where to look,
    has a margin of a line or two), and no narrower than what is read as a line, not a column."""
    q = np.array(quad, np.float64)
    if bbox is not None:
        x0, y0 = max(0, int(bbox[0])), max(0, int(bbox[1]))
        x1, y1 = int(bbox[2]), int(bbox[3])
        a, b = (p[y0:y1, x0:x1].astype(np.int16) for p in (before, after))
        ys, xs = np.nonzero((np.abs(a - b).reshape(*a.shape[:2], -1) > CHANGED).any(axis=2))
        if len(xs):
            q = np.array(reaching(quad, (x0 + int(xs.min()), y0 + int(ys.min()), x0 + int(xs.max()) + 1, y0 + int(ys.max()) + 1)))
    along, down = (q[1] - q[0] + q[2] - q[3]) / 2, (q[3] - q[0] + q[2] - q[1]) / 2
    wide, high = float(np.linalg.norm(along)), float(np.linalg.norm(down))
    if wide < 1:
        return q.tolist()
    more = max(CLOSE_ENDS * high, (high / 1.3 - wide) / 2) * along / wide
    q[[0, 3]] -= more
    q[[1, 2]] += more
    return q.tolist()


def unread_touched(before: np.ndarray, after: np.ndarray, rec: dict) -> bool:
    """Whether the edit changed the picture where the line may have a character that was not
    read (``maybe_unread``): it can be gone, and neither reading will tell."""
    ys = [p[1] for p in rec["quad"]]
    y0, y1 = max(0, int(min(ys))), int(max(ys)) + 1
    for x0, x1, _ in rec.get("maybe_unread") or ():
        a, b = (v[y0:y1, max(0, int(x0)):int(x1) + 1].astype(np.int16) for v in (before, after))
        if a.shape == b.shape and a.size and np.abs(a - b).max() > CHANGED:
            return True
    return False


def hard_to_read(rec: dict) -> bool:
    """Whether the line was read with so little certainty that a second reading proves nothing."""
    conf = [float(c[2]) for c in rec.get("chars") or ()]
    return bool(conf) and sum(conf) / len(conf) < HARD_TO_READ


def _height_kind(c: str) -> str:
    return "tall" if c in _TALL else "low" if c in _LOW else ""


def _heads_and_feet(gray: np.ndarray, quad: np.ndarray, spans: dict, paper: float, ink: float,
                    lh: float) -> dict[int, np.ndarray]:
    """The top and bottom row of each character's ink (``spans``: its columns), the line's
    slope taken off: of its largest piece near the middle of the line, and what is close above
    or below that (a broken stroke), not the pattern or the lines around it."""
    import cv2

    fall = (quad[1, 1] - quad[0, 1] + quad[2, 1] - quad[3, 1]) / 2 / max(1.0, quad[1, 0] - quad[0, 0])
    out = {}
    for i, (a, b) in spans.items():
        down = ((a + b) / 2 - quad[0, 0]) * fall
        mid = (quad[0, 1] + quad[3, 1]) / 2 + down
        y0, x0 = max(0, int(mid - 0.95 * lh)), max(0, int(a))
        cell = gray[y0:max(y0, int(mid + 0.95 * lh)), x0:int(np.ceil(b))]
        if min(cell.shape) < 2:
            continue
        n, _, st, _ = cv2.connectedComponentsWithStats(((paper - cell) > 0.45 * (paper - ink)).astype(np.uint8), connectivity=8)
        if n < 2:
            continue
        at = mid - y0
        k = max(range(1, n), key=lambda j: st[j, 4] * (
            1.0 if st[j, 1] <= at + 0.3 * lh and st[j, 1] + st[j, 3] >= at - 0.3 * lh else 0.1))
        head, foot = int(st[k, 1]), int(st[k, 1] + st[k, 3])
        for j in range(1, n):
            over = min(st[j, 0] + st[j, 2], st[k, 0] + st[k, 2]) > max(st[j, 0], st[k, 0])
            if st[j, 4] > 0.15 * st[k, 4] and over and max(st[j, 1] - foot, head - st[j, 1] - st[j, 3]) < 0.12 * lh:
                head, foot = min(head, int(st[j, 1])), max(foot, int(st[j, 1] + st[j, 3]))
        out[i] = np.array([y0 + head - down, y0 + foot - down])
    return out


def out_of_place(before: np.ndarray, after: np.ndarray, rec: dict, old: str, new: str, bbox) -> bool:
    """Whether a character the edit drew is much larger or smaller than the line's others of its
    kind, or stands above or below them: a reading may still have it right, a reader sees it at
    once. Nothing is said of a line whose own letters and digits do not agree."""
    import cv2

    from ..render.recolor import char_spans

    chars = [tuple(c) for c in rec.get("chars") or ()]
    if bbox is None or len(chars) != len(old) or any(rec.get(k) for k in ("column", "reflow", "transform")):
        return False
    quad = np.array(rec["quad"], np.float64)
    lh = float(quad[3, 1] - quad[0, 1] + quad[2, 1] - quad[1, 1]) / 2
    if lh < 8:
        return False
    # the part of the picture that matters, with a line's height around it
    H, W = before.shape[:2]
    x0, y0 = max(0, int(min(quad[:, 0].min(), bbox[0]) - lh)), max(0, int(min(quad[:, 1].min(), bbox[1]) - lh))
    x1, y1 = min(W, int(max(quad[:, 0].max(), bbox[2]) + lh)), min(H, int(max(quad[:, 1].max(), bbox[3]) + lh))
    was, now = before[y0:y1, x0:x1], after[y0:y1, x0:x1]
    drawn = (np.abs(was.astype(np.int16) - now).reshape(*was.shape[:2], -1) > CHANGED).any(axis=2)
    changed = drawn.any(axis=0)
    cols = np.flatnonzero(changed)
    if not len(cols):
        return False
    quad -= (x0, y0)
    chars = [(c, [b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0], conf) for c, b, conf in chars]
    inverted = bool(rec.get("inverted"))
    grays = [(cv2.cvtColor(v, cv2.COLOR_BGR2GRAY) if v.ndim == 3 else v).astype(np.float32) for v in (was, now)]
    if inverted:
        grays = [255 - g for g in grays]
    line = grays[0][max(0, int(quad[:, 1].min())):int(quad[:, 1].max()) + 1,
                    max(0, int(quad[:, 0].min())):int(quad[:, 0].max()) + 1]
    paper, ink = float(np.percentile(line, 90)), float(np.percentile(line, 1))
    if paper - ink < CHANGED:
        return False
    area = (int(cols[0]), 0, int(cols[-1]) + 1, was.shape[0])
    spans = char_spans(now, quad, chars, old, new, area, inverted)
    first = _heads_and_feet(grays[0], quad, char_spans(was, quad, chars, old, old, None, inverted), paper, ink, lh)
    stands = _heads_and_feet(grays[1], quad, spans, paper, ink, lh)
    # and by what the edit drew alone: the pattern behind a form, or a rule, may touch a character
    alone = _heads_and_feet(np.where(drawn, grays[1], paper), quad, spans, paper, ink, lh)
    usual = {}
    for kind in ("tall", "low"):
        rows = np.array([v for i, v in first.items() if _height_kind(old[i]) == kind])
        if len(rows) >= 3:
            usual[kind] = np.median(rows, axis=0), float(np.median(np.abs(rows - np.median(rows, axis=0)), axis=0).max())
    for tag, i1, _, j1, j2 in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        for j in range(j1, j2):
            kind = _height_kind(new[j])
            if j not in stands or j not in alone or kind not in usual:  # (not in alone: a speck beside it)
                continue
            due, spread = usual[kind]
            if tag == "equal":  # drawn again
                i = i1 + j - j1
                if not changed[int(spans[j][0]):int(spans[j][1]) + 1].any() or i not in first \
                        or np.abs(first[i] - due).max() > 0.15 * lh:
                    continue
                due = first[i]
            elif spread > 0.08 * lh:
                continue
            most = max(3.0, OUT_OF_PLACE * (due[1] - due[0]))
            if all(np.abs(v[j] - due).max() > most for v in (stands, alone)):
                return True
    return False


def line_png(pixels: np.ndarray, quad: Quad) -> tuple[bytes, Quad]:
    """A line with about its height around (PNG), and its corners there."""
    import cv2

    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    pad = max(4, int(0.6 * min(max(ys) - min(ys), max(xs) - min(xs))))
    h, w = pixels.shape[:2]
    x0, y0 = max(0, int(min(xs)) - 2 * pad), max(0, int(min(ys)) - pad)
    ok, png = cv2.imencode(".png", pixels[y0:min(h, int(max(ys)) + pad + 1), x0:min(w, int(max(xs)) + 2 * pad + 1)])
    return png.tobytes() if ok else b"", [[float(x) - x0, float(y) - y0] for x, y in quad]


def check(read: Reader, before: np.ndarray, after: np.ndarray, old: str, new: str, quad: Quad, whole: bool) -> bool:
    """``doubtful`` for the line at ``quad`` of a picture without and with the edit.
    ``whole``: the text is not in one line there (moved, or flowed on to the next)."""
    def text(pixels: np.ndarray) -> str | None:
        png, at = line_png(pixels, quad)
        return read(png, None if whole else at)

    got = text(after)
    if got is None or _held(got) == _held(new):
        return False
    had = text(before)
    return had is not None and doubtful(old, new, had, got)
