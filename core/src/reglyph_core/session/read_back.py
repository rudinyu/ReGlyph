"""Whether an edit of a picture's text can be trusted: the line is read again as the
edit leaves it, and held against what it should say. On a blurry fax a letter can be
drawn over its neighbour, or a part of the line be wiped out, with nothing to show it."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from difflib import SequenceMatcher

import numpy as np

_LOOSE_MARKS = frozenset(",;:!?。、「」『』《》〈〉…")
_ALIKE = str.maketrans("oOlIi|", "001111")  # which of them it is, a reading often cannot tell
READ_AT_ALL = 0.8  # of a line's characters found again in a second reading of it, or nothing can be told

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


def _matched(x: str, y: str) -> dict[int, int]:
    return {i + k: j + k for i, j, size in SequenceMatcher(
        None, x.translate(_ALIKE), y.translate(_ALIKE), autojunk=False).get_matching_blocks() for k in range(size)}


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
        elif any(j not in now or got[now[j]] != want[j] for j in range(j1, j2)):
            return True

    def beside(text: str, at: dict[int, int]) -> Counter:
        found = set(at.values())
        return Counter(c for i, c in enumerate(text.translate(_ALIKE)) if i not in found)

    return bool(beside(got, now) - beside(had, first))  # something left over, or drawn twice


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
