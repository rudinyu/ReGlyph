"""EditSession: the one entry point the UI uses for editing (plan section 10).

State is the original document plus an ordered list of edit records. Every
change (commit, undo, redo, turning an edit on or off) restores the affected
pages to their original content streams and replays the enabled edits on
them in order, so the result never depends on the path taken. Edits whose
text can no longer be found are reported as conflicts, never guessed.

The original file is never written. Render workers read a working copy that
is rewritten after each change; page revisions tell the UI which tiles to
reload.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import time
import unicodedata
import uuid
import zipfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

import pymupdf

from ..files import imwrite, remove_scratch
from .. import __version__
from ..document.pdf.added_text import MAX_CHARS, AddedText, Drawn, draw, formula_image, hide_picture, picture_name, unmark
from ..document.pdf.editor import (
    OVERFLOW_TOLERANCE_PT,
    Anchor,
    EditOutcome,
    EditStatus,
    Frame,
    Layout,
    PdfEditor,
    TextStyle,
    covered_until,
    same_place,
    span_painted,
)
from ..document.pdf.page_space import to_mupdf
from ..plugins import Plugins
from ..render import locked
from ..text.normalize import plain_hyphens
from ..text.numbers import Seen, Style, decimal_at, find_number, formats, page_style, parse_format, reformat
from .placing import Place
from .read_back import (
    NOTHING_CHANGED,
    Reader,
    ascii_word,
    close_around,
    hard_to_read,
    leaves_as_it_was,
    line_png,
    out_of_place,
    reaching,
    read_marks,
    unread_touched,
)
from .read_back import check as check_line
from .xmp import add_edit_record

AMOUNT_SIGNS = "@＠#＃+＋-－−–±~～≈=＝*＊×<>＜＞≤≥△▲▽▼([{（［｛【「"  # and every currency sign
AMOUNT_CODE = re.compile(r"[A-Z]{1,3}|新?[臺台]幣|人民[幣币]|[港美日歐欧]元?[幣币]?")


def is_amount_sign(before: str, after: str) -> bool:
    """Whether all there is beside a number is a sign of the kind amounts carry:
    "@", "¥", "NT$", "CN¥", "USD", "≈ $", a bracket, 元 or % after it. A bullet, a
    colon or words are not: what follows those starts where it starts."""
    def signs(s: str) -> str:
        return "".join(c for c in s if not (c.isspace() or c in AMOUNT_SIGNS or unicodedata.category(c) == "Sc"))

    code = signs(before)
    tail = "".join(c for c in after if not (c.isspace() or c in ")]}）］｝】」%％‰*＊-－元圓圆円整正"))
    return not tail and (not code or AMOUNT_CODE.fullmatch(code) is not None) and len(before.split()) <= 3


PROJECT_FORMAT = 1
PROJECT_FORMAT_STYLED = 2  # has PDF text at another size or in a text box
PROJECT_FORMAT_MOVED = 3  # has image text that was moved or resized (0.1.26 reads 2, but knows no such edit)
PROJECT_FORMAT_RUNS = 4  # has an edit of text over several operators
PROJECT_FORMAT_OUTLINE = 5  # has an edit of text drawn as shapes
PROJECT_FORMAT_ALIGN = 6  # has a text box whose lines stand at another side than the one it keeps
PROJECT_FORMAT_ADDED = 7  # has text added where there was none
PROJECT_FORMAT_OBJECTS = 8  # has a picture split into objects (ADR 0015)
PROJECT_FORMAT_OBJECT_EDITS = 9  # has a split object moved or deleted (0.1.56 would draw it where it was)
PROJECT_FORMAT_LIFTED = 10  # has something taken off the text under it, an edit made anyway, or text drawn twice
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")
# A project holds a small manifest and one line per edit. Reading is capped, whatever the
# archive declares: a few kilobytes of deflate can inflate to gigabytes.
MAX_MANIFEST_BYTES = 1 << 20
MAX_EDITS_BYTES = 128 << 20
PROJECT_SUFFIX = ".reglyph"
# Why invisible text over an image (a searchable scan's OCR layer) is not
# edited as text: the page shows the image, which would keep the old text.
HIDDEN_ON_SCAN = ("the text is invisible: it is the text layer of a scanned image, and the page shows the image. "
                  "Changing only that layer would leave the old text in the picture; edit the image instead "
                  "(in the ReGlyph app, click the line on the page)")
HIDDEN_ON_MIXED = ("the text is invisible: it is the text layer of an image, and the page shows the image. "
                   "Changing only that layer would leave the old text in the picture, and ReGlyph edits an "
                   "image only on a page that is one scanned image with no drawn text")


def project_source_ref(source: Path, project_dir: Path, home: Path | None = None) -> str:
    """How a project file names its source: a path relative to the project's
    folder, with "/" separators on every platform. Only the file name when no
    relative path exists (another Windows drive), or when the relative path
    would have to name folders above both files: their only common folder is
    the root of the disk, or lies above the home folder that holds the source.
    Such a path climbs to the top and spells out the user name and folders the
    project promises not to reveal."""
    src, proj = Path(source).resolve(), Path(project_dir).resolve()
    home = Path(home if home is not None else Path.home()).resolve()
    try:
        rel = os.path.relpath(src, proj)
        common = Path(os.path.commonpath([src, proj]))
    except ValueError:
        return src.name
    above_home = src.is_relative_to(home) and common != home and home.is_relative_to(common)
    if common == Path(common.anchor) or above_home:
        return src.name
    return Path(rel).as_posix()


def _read_member(z: zipfile.ZipFile, name: str, limit: int) -> bytes:
    """One archive member, never more than ``limit`` bytes of it in memory."""
    with z.open(name) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{name} is larger than {limit // (1 << 20)} MB")
    return data


class SessionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class EditRecord:
    id: str
    timestamp: str
    page: int
    op: int
    start: int
    end: int
    old_text: str
    new_text: str
    layout: str
    allow_overflow: bool = False
    enabled: bool = True
    kind: str = "text"  # "text" | "number"; "image" | "shape" | "line" | "annotation" for send_behind
    engine: str = "pdf_text"  # "pdf_text" | "raster" | "outline" | "send_behind" | "insert" | "objects"
    # raster edits: line geometry, fitted parameters, origin (image pixels); outline edits
    # (text drawn as shapes): the line's quad and characters (user space) and the faces to draw from
    raster: dict | None = None
    preferred_font: str | None = None  # installed PostScript name selected for PDF text fallback
    # send_behind: the drawing to move (zorder target) and, for showing it, its fill colour;
    # old_text and new_text both hold the text it hid
    target: dict | None = None
    style: dict | None = None  # PDF text drawn at another size or in a text box (editor.TextStyle)
    end_op: int | None = None  # the last operator of PDF text that several draw (editor.Anchor)
    box: dict | None = None  # insert: where and how the new text stands (added_text.AddedText)
    # PDF text the page draws more than once in the same place (bold made by drawing it twice, a
    # shadow, an invisible copy): the other copies, [op, start, end, end_op], changed with it
    also: list | None = None

    @property
    def anchor(self) -> Anchor:
        return Anchor(self.page, self.op, self.start, self.end, self.old_text, self.end_op)

    @property
    def anchors(self) -> list[Anchor]:
        """Of every copy of the text, the last on the page first: an edit moves only the
        anchors after it."""
        copies = [Anchor(self.page, int(op), int(a), int(b), self.old_text, None if end is None else int(end))
                  for op, a, b, end in self.also or ()]
        return sorted([self.anchor, *copies], key=lambda c: (c.op, c.start), reverse=True)


@dataclass
class Selection:
    page: int
    op: int
    start: int
    end: int
    text: str
    kind: str  # "text" | "number"
    rect: tuple[float, float, float, float]  # user space x0, y0, x1, y1
    font: str
    font_size: float
    embedded: bool
    editable: bool
    reason: str = ""
    default_layout: str = Layout.ALIGN_LEFT.value
    direction: tuple[float, float] = (1.0, 0.0)  # user space: the way the text runs (down for vertical text)
    end_op: int | None = None  # the last operator, when several draw the text (editor.Anchor)
    color: tuple[float, float, float] | None = None  # the text's fill colour as drawn (r, g, b 0-1), when known

    @property
    def anchor(self) -> Anchor:
        return Anchor(self.page, self.op, self.start, self.end, self.text, self.end_op)


@dataclass
class _Cmd:
    kind: str  # "add" | "replace" | "toggle" | "batch" | "many"
    before: EditRecord | None
    after: EditRecord | None
    batch: list[EditRecord] = field(default_factory=list)  # "batch": records added together; "many": records after
    befores: list[EditRecord] = field(default_factory=list)  # "many": the same records before


@dataclass
class Match:
    selection: Selection
    context: str  # the text around it, for showing the hit in a list
    replacement: str | None = None  # a regex search's replacement template, expanded for this match
    context_start: int = 0  # where in ``context`` the hit is


@dataclass
class ApplyReport:
    statuses: dict[str, str] = field(default_factory=dict)  # edit id -> status
    page_revs: dict[int, int] = field(default_factory=dict)


def _plain(v):
    """NumPy scalars and tuples -> plain JSON values (edit records are saved in projects)."""
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):
        return v.item()
    return v


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _raster_step(raster: dict, old_text: str, new_text: str, layout: str) -> str:
    # the hidden text layer an edit also changes (``text_layer``), carries (``hidden``) or
    # deletes (``hidden_drop``) does not change its pixels; nor does saying where they are (``areas``)
    pixels = {k: v for k, v in raster.items()
              if k not in ("text_layer", "text_layers", "hidden", "over", "hidden_drop", "areas", "seal",
                           "under", "lift")}
    return json.dumps([pixels, old_text, new_text, layout], sort_keys=True, ensure_ascii=False, default=str)


def _direction(g) -> tuple[float, float]:
    """The way the text of glyph ``g`` runs, in user space."""
    u = (Frame.of(g) or Frame()).u
    return u[0] + 0.0, -u[1] + 0.0


def _xref(rec: EditRecord) -> int:
    """The picture of a native page a raster edit changes (its image object), or
    0 for the image of a scan or an image document."""
    return int((rec.raster or {}).get("xref", 0) or 0)


def _lifted(rec: EditRecord) -> bool:
    """An edit that took what lies over the text off the page (a stamp, a mark, a picture)."""
    raster = rec.raster if isinstance(rec.raster, dict) else {}
    return bool(raster.get("upper") if rec.engine in ("drop", "pdf_text") else
                rec.engine == "raster" and (raster.get("clip") or {}).get("upper"))


@dataclass(frozen=True)
class _Put:
    """A step of a page image's replay that is no edit: what ``rec`` takes off comes off
    (``on`` False) or goes on again."""
    rec: EditRecord
    on: bool

    @property
    def key(self) -> str:
        return ("put on " if self.on else "take off ") + _raster_step(self.rec.raster, "", "", self.rec.layout)


def _chain_seed(source_sha256: str, pno: int, xref: int = 0) -> str:
    tag = f"{source_sha256}|{pno}" if not xref else f"{source_sha256}|{pno}|{xref}"
    return hashlib.sha1(tag.encode()).hexdigest()


def _changed_parts(old: str, new: str) -> list[tuple[int, int, str]]:
    """Where ``new`` differs from ``old``: (start, end in ``new``, what stood there
    in ``old``) of each part. A word or number counts whole; a Chinese character
    counts by itself, as a line of them is one long word. Where something was only
    taken out, the characters on either side."""
    import difflib

    def word(t: str, i: int) -> bool:  # characters i - 1 and i are of one word
        return 0 < i < len(t) and all(ascii_word(c) or c in ".,:/-" for c in (t[i - 1], t[i]))

    out: list[tuple[int, int, str]] = []
    for tag, i0, i1, j0, j1 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        while word(old, i0) and word(new, j0):
            i0, j0 = i0 - 1, j0 - 1
        while word(old, i1) and word(new, j1):
            i1, j1 = i1 + 1, j1 + 1
        if j0 == j1:
            i0, j0, i1, j1 = i0 - (j0 > 0), max(0, j0 - 1), i1 + (j1 < len(new)), min(len(new), j1 + 1)
        if out and j0 < out[-1][1]:  # the same word
            continue
        out.append((j0, j1, old[i0:i1]))
    return out


def _reads_as(readings: list[str], old: str, new: str) -> bool:
    """Whether OCR of an edited line shows the edit (``_unread``)."""
    return _unread(readings, old, new) == []


def _unread(readings: list[str], old: str, new: str, either_script: bool = False) -> list[tuple[int, int]] | None:
    """The changed parts of ``new`` (start, end) that OCR of the edited line does
    not show. ``readings``: of the line alone, then of it with its surroundings;
    what one misses the other may have. None when the edit went wrong otherwise:
    the old text is still read, or the rest of the line is not mostly as it was
    (wiped out around the change). Another character misread is no fault of the
    edit: a line is not refused for it. ``either_script``: a character read in its
    other form (货 for 貨) will do."""
    import difflib
    from bisect import bisect_left

    from ..text.normalize import for_matching
    from ..text.script import char_script, counterparts

    def squash(t: str) -> str:
        return "".join(t[i] for i in read_marks(t))

    def fold(t: str) -> str:
        """In one script: in a line of Simplified characters OCR reads the few
        Traditional ones left as Simplified too, and the reverse."""
        return "".join(counterparts(c)[0] if char_script(c) == "zh-Hant" else c for c in t)

    def alike(x: str, y: str) -> dict[int, int]:
        return {i + k: j + k for i, j, size in difflib.SequenceMatcher(None, x, y, autojunk=False).get_matching_blocks()
                for k in range(size)}

    old, new = for_matching(old), for_matching(new)
    held, want = read_marks(new), squash(new)
    parts = [(bisect_left(held, a), bisect_left(held, b), squash(was), (a, b)) for a, b, was in _changed_parts(old, new)]
    parts = [p for p in parts if p[0] < p[1]]
    left, share = set(range(len(parts))), 0.0
    for n, got in enumerate(squash(for_matching(r)) for r in readings):
        if n == 0 and any(was and was in got and was not in want and fold(was) != fold(squash(new[a:b]))
                          for *_, was, (a, b) in parts):
            return None
        at = alike(fold(want), fold(got)) if either_script else alike(want, got)
        share = max(share, len(alike(fold(want), fold(got))) / max(1, len(want)))
        left -= {k for k in left if (r := range(*parts[k][:2])) and all(i in at for i in r)
                 and at[r[-1]] - at[r[0]] == len(r) - 1}
    return [parts[k][3] for k in sorted(left)] if share >= 0.8 else None


def _changed_words(old: str, new: str) -> tuple[int, int, int] | None:
    """Where two versions of a line differ, widened to whole words (runs of
    non-space characters): (start, end in ``old``, end in ``new``), or None
    when they are the same."""
    if old == new:
        return None
    n = min(len(old), len(new))
    p = 0
    while p < n and old[p] == new[p]:
        p += 1
    q = 0
    while q < n - p and old[-1 - q] == new[-1 - q]:
        q += 1
    a = p
    while a > 0 and not old[a - 1].isspace() and not new[a - 1].isspace():
        a -= 1
    tail = q
    while tail > 0 and not old[len(old) - tail].isspace():
        tail -= 1
    return a, len(old) - tail, len(new) - tail


def _differing(old: str, new: str) -> tuple[int, int, int, int]:
    """The characters that differ: (start, end in ``old``, start, end in ``new``). Where some
    were only added or only removed, the one before them (or after) goes along, so that
    neither side is empty."""
    n = min(len(old), len(new))
    p = 0
    while p < n and old[p] == new[p]:
        p += 1
    q = 0
    while q < n - p and old[-1 - q] == new[-1 - q]:
        q += 1
    if new and (p == len(old) - q or p == len(new) - q):
        if p > 0:
            p -= 1
        else:
            q -= 1
    return p, len(old) - q, p, len(new) - q


def _changed_in_reading(text: str, old: str, new: str) -> tuple[int, int, int, int] | None:
    """Where the change from ``old`` to ``new`` belongs in ``text``, another reading of ``old``
    ("NT 12,345" for "NT$12,345"): (start, end in ``text``, start, end in ``new``), or None when
    the two readings have too little in common to tell. All without spaces."""
    a, b, _p, end = _differing(old, new)
    tail = len(old) - b  # after the change, both are the same
    ops = SequenceMatcher(None, text, old, autojunk=False).get_opcodes()
    if sum(j2 - j1 for kind, _i1, _i2, j1, j2 in ops if kind == "equal") < 0.6 * len(old):
        return None
    start = stop = None
    for kind, i1, i2, j1, j2 in ops:  # a side of the change within a stretch read another way: all of that
        if start is None and j1 <= a < j2:
            start = (i1 + a - j1, a) if kind == "equal" else (i1, j1)
        if j1 < b <= j2:
            stop = (i1 + b - j1, b) if kind == "equal" else (i2, j2)
    if start is None or stop is None or not start[0] < stop[0] <= start[0] + 2 * (stop[1] - start[1]) + 2:
        return None
    return start[0], stop[0], start[1], end + tail - (len(old) - stop[1])


def _wide(text: str) -> float:
    """The room a text takes, about, in full-width characters."""
    return sum(1.0 if unicodedata.east_asian_width(c) in "WF" else 0.5 for c in text)


def _past_ends(rec_raster: dict, old_text: str, new_text: str, layout: str) -> tuple[float, float]:
    """How far the ink of a line's new text reaches past the old one's, left and right, in image
    pixels: both as the font of the edit draws them. (0, 0) when that font is not there."""
    import numpy as np

    from ..render.raster_edit import params_from_dict
    from ..render.text_renderer import render

    d = rec_raster.get("params")
    if not d or not old_text.strip() or not new_text.strip() or not os.path.exists(d["path"]):
        return 0.0, 0.0
    p = params_from_dict(d).with_(rotation_deg=0.0, blur_sigma=0.0)  # along the line

    def reach(text: str) -> tuple[float, float, float]:
        out = render(text, p)
        cols = np.nonzero((out.coverage > 0.3).any(axis=0))[0]
        if not len(cols):
            return 0.0, out.advance, out.advance
        return float(cols[0] - out.origin[0]), float(cols[-1] + 1 - out.origin[0]), out.advance

    (a0, a1, a), (b0, b1, b) = reach(old_text), reach(new_text)
    moves = {"align_left": (0.0,), "align_right": (a - b,), "align_decimal": (0.0, a - b)}.get(layout, ((a - b) / 2,))
    return max(0.0, *(a0 - b0 - m for m in moves)), max(0.0, *(b1 + m - a1 for m in moves))


class RasterCache:
    """Page images after a chain of raster edits (see ``EditSession._chain``),
    least recently used first out, within a memory budget. Stored arrays are
    read-only: the raster editor never writes into its input. What became of each
    edit is kept when its image goes: the edits before one still held are not run again."""

    def __init__(self, budget_bytes: int = 512 << 20):  # about 20 states of a 300-dpi A4 page
        from collections import OrderedDict

        self.budget = budget_bytes
        self.items: OrderedDict[str, tuple] = OrderedDict()
        self.statuses: dict[str, str] = {}
        self.bytes = 0

    def get(self, key: str):
        v = self.items.get(key)
        if v is not None:
            self.items.move_to_end(key)
        return v

    def put(self, key: str, pixels, status: str) -> None:
        if key in self.items:
            self.items.move_to_end(key)
            return
        pixels.flags.writeable = False
        self.items[key] = (pixels, status)
        self.statuses[key] = status
        # the same array may stand for several steps (an edit that changed nothing)
        if not any(v[0] is pixels for k, v in self.items.items() if k != key):
            self.bytes += pixels.nbytes
        while self.bytes > self.budget and len(self.items) > 1:
            _k, (old, _st) = self.items.popitem(last=False)
            if not any(v[0] is old for v in self.items.values()):
                self.bytes -= old.nbytes

    def clear(self) -> None:
        self.items.clear()
        self.bytes = 0


class EditSession:
    def __init__(self, source: Path, work_dir: Path, source_sha256: str | None = None, font_index=None,
                 recovery_path: Path | None = None, plugins: Plugins | None = None,
                 shown: Path | None = None, password: str | None = None, permissions: int = -1):
        """``shown``: the user's file when ``source`` is an unlocked copy of it (a
        PDF that needs ``password`` to open); projects name it, saving never
        writes it, and a saved copy is encrypted again with the same password
        and ``permissions``."""
        self.plugins = plugins or Plugins()
        self.source = Path(source).resolve()
        self.source_sha256 = source_sha256 or _sha256(self.source)
        self.shown = Path(shown).resolve() if shown else None
        self.project_sha256 = _sha256(self.shown) if self.shown else self.source_sha256
        self.password, self.permissions = password, permissions
        self.doc = pymupdf.open(str(self.source))
        self.is_image = not self.doc.is_pdf  # PNG/JPEG/...: the page is the image
        self.font_index = font_index
        # page -> raster.PageImage of a scan (loaded on first raster use);
        # (page, xref) -> one picture of a native page
        self._images: dict = {}
        self._picture_cells: dict = {}  # as ``_images``: the table cells of a picture (``in_cell.Look``)
        self._picture_pages: dict[int, list[int]] = {}  # image object -> the pages that draw it
        self.fits: dict[tuple, tuple] = {}  # line key -> (RenderParams, origin px, residual)
        self.raster_cache = RasterCache()
        self._doubts: dict[str, bool] = {}  # edits read back, by the same keys (``_doubtful``)
        self._reflowed: tuple | None = None  # the last reflow previewed: its cache key and outcome
        self.editor = PdfEditor(self.doc, self._fallbacks(self.doc))
        self.records: list[EditRecord] = []
        self.statuses: dict[str, str] = {}
        # PDF text edits: the area each one changed when last applied (old and new
        # glyphs, MuPDF page space), for checking a saved copy
        self.areas: dict[str, tuple[float, float, float, float]] = {}
        self._added_plain: dict[str, str | None] = {}  # added text: what can be found of it in the file
        # what a saved copy should show, taken when it was written (path -> plan),
        # so an edit or undo after the save does not change the check
        self._save_plans: dict[str, tuple[list, list, int, list]] = {}
        self._undo: list[_Cmd] = []
        self._redo: list[_Cmd] = []
        self._tick = None  # called for each text edit made, while a batch is applied
        self.page_rev: dict[int, int] = {}
        # Page revisions restart at 1 in every session, so cached tiles of edited
        # pages are also keyed by this session (a new run must not reuse them).
        self.token = uuid.uuid4().hex[:8]
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._work_seq = 0
        self.work_path: Path = self.source  # workers read the original until the first edit
        self.signature_warning_acknowledged = False
        self.closed = False
        # per page, judged on the original: whether it is a scan (document.opener.page_is_scan),
        # and where its images are (invisible text over them is a scan's text layer)
        self._scan_pages: dict[int, bool] = {}
        self._image_rects: dict[int, list] = {}
        # raster edits: how the hidden text layer change they carry was last applied
        self.layer_statuses: dict[str, str] = {}
        self._hidden: dict[tuple, tuple] = {}  # (editor, page, image) -> box of a picture an added text stands for
        self._cover_cache: dict[int, tuple[int, list]] = {}  # page -> (revision, zorder covers)
        # Unsaved edits are mirrored to a recovery project after every change, so a
        # quit that bypasses the app (AppleScript, logout, a crash) loses nothing.
        self.recovery_path = Path(recovery_path) if recovery_path else None

    def _fallbacks(self, doc):
        from ..fonts.embed import FallbackFonts

        return FallbackFonts(doc, self.font_index) if self.font_index is not None else None

    @property
    def is_signed(self) -> bool:
        return (not self.is_image) and self.doc.get_sigflags() > 0

    @contextmanager
    def _open(self):
        """Hold the document lock, refusing once the document is closed: a
        request still queued when the user closed the document fails cleanly
        instead of touching a closed MuPDF document."""
        with self.editor.lock:
            if self.closed:
                raise SessionError("not_found", "the document was closed")
            yield

    def close(self) -> None:
        # waits for an edit, replay or save in progress to finish
        with self.editor.lock:
            if self.closed:
                return
            self.closed = True
            self.raster_cache.clear()
            self.doc.close()
            for p in self.work_dir.glob(f"{self._prefix()}*"):
                remove_scratch(p)

    @contextmanager
    def _own_content(self, pno: int, doc=None):
        """The page without the text added to it (``document.pdf.added_text``)."""
        if self.is_image or (doc is not None and doc is not self.doc):
            yield
            return
        with self.editor.added.off(pno):
            yield

    # ------------------------------------------------------------ raster pages (phase 6)

    def page_image(self, pno: int, doc=None, cache=None, xref: int = 0):
        """The image behind a page (a scan, or an image document's own image);
        with ``xref``, that picture of a native page."""
        from ..document import raster

        doc = doc or self.doc
        cache = self._images if cache is None else cache
        key = (pno, xref) if xref else pno
        if key not in cache:
            try:
                with self._own_content(pno, doc):
                    cache[key] = raster.load(doc, pno, str(self.source) if self.is_image else None, xref)
            except raster.RasterError as e:
                raise SessionError("unsupported", str(e)) from e
        return cache[key]

    def _cells_in(self, pno: int, im, xref: int = 0):
        """The table cells of a picture, those with certain sides. Found once: edits move no rules."""
        from ..document.image_cells import image_cells, true_unit
        from ..render.in_cell import Look

        key = (pno, xref) if xref else pno
        if key not in self._picture_cells:
            unit = 1 / math.sqrt(abs(im.to_page.a * im.to_page.d - im.to_page.b * im.to_page.c))
            unit = true_unit(max(im.original.shape[:2]) / unit, unit)
            self._picture_cells[key] = Look([c.quad for c in image_cells(im.original, 72 * unit) if c.sure], unit)
        return self._picture_cells[key]

    def picture_at(self, pno: int, quad_user) -> int:
        """The image object of the picture under a line of a native page (user
        space corners), checked for editing in place; SessionError says why not."""
        from ..document import raster

        with self._open():
            pts = [self._to_mu(pno, x, y) for x, y in quad_user]
            try:
                with self._own_content(pno):
                    xref = raster.find_picture(self.doc, pno, pts, self._picture_pages)
            except raster.RasterError as e:
                raise SessionError("unsupported", str(e)) from e
            # text the page draws over the picture is the page's own, not its pixels
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            line = pymupdf.Rect(min(xs), min(ys), max(xs), max(ys))
            if any(line.contains(c) for c, _ in self._own_text(pno)):
                raise SessionError("unsupported", "the text there is the page's own text, drawn over the picture")
            self.page_image(pno, xref=xref)  # loads it, or says why it cannot be
        return xref

    # ------------------------------------------------------------ text drawn as shapes

    def _outline_edit(self, editor: PdfEditor, pno: int, rec: dict, new_text: str, layout: str, allow_overflow: bool,
                      style: dict | None):
        """(outcome, content streams, patches) of an edit of text drawn as shapes
        (``document.pdf.outline_text``). Raises OutlineError."""
        from ..document.pdf import outline_text as ot

        m = editor.page_model(pno)  # (its forms are part of the page from now on)
        doc = editor.doc
        page = doc[pno]
        xrefs = editor.contents(pno)
        streams = [doc.xref_stream(x) or b"" for x in xrefs]
        if len(set(xrefs)) != len(xrefs):
            raise ot.OutlineError("the page draws the same content twice")
        line = ot.find_line(streams, rec["quad"], [(c, q) for c, q, _ in rec["chars"]])
        faces = []
        for path, index, name in rec["faces"]:
            if not os.path.exists(path):  # a project from another computer
                face = self.font_index.by_postscript_name(name) if self.font_index is not None else None
                if face is None:
                    continue
                path, index = face.path, face.index
            faces.append(ot.Face(path, index, name))
        inv = ~to_mupdf(page)
        boxes = [g.bbox for g in (*m.glyphs, *(v[0] for v in m.locked)) if g.painted and not g.char.isspace()]
        boxes += [i["bbox"] for i in page.get_image_info()]
        s = TextStyle.of(style)
        cell = None
        if not allow_overflow:  # (an edit that was made is made again as it was)
            old = pymupdf.Rect(line.box) * ~line.frame * ~inv
            dx, dy = editor._along(pno, Frame(), s)
            cell = editor.cell_around(pno, (old.x0 + dx, old.y0 + dy, old.x1 + dx, old.y1 + dy), Frame())
        around = ot.Obstacles([tuple(pymupdf.Rect(b) * inv) for b in boxes],
                              tuple(page.rect * page.derotation_matrix * inv),
                              None if cell is None else tuple(pymupdf.Rect(cell) * inv))
        # right and down on the screen -> user space -> along and across the line, directions only
        t = pymupdf.Matrix(page.derotation_matrix) * inv * line.frame
        upright = abs(t.a) >= abs(t.b)
        kwargs = {"scale": (s.width, s.height) if upright else (s.height, s.width),
                  "move": (s.dx_pt * t.a + s.dy_pt * t.c, s.dx_pt * t.b + s.dy_pt * t.d)} if not s.plain else {}
        if layout == Layout.FIT_BOX.value:
            layout = Layout.ALIGN_LEFT.value
        out, patches = ot.edit_line(line, new_text, layout, faces, around, allow_overflow, **kwargs)
        return out, xrefs, streams, patches

    def _outline_place(self, pno: int, rec: dict, old_text: str, new_text: str, layout: Place | str | None, allow_overflow: bool,
                       style: dict | None):
        """``_outline_edit`` as a preview or commit makes it, and its layout: an
        amount without room on its right grows to the left."""
        from ..document.pdf.outline_text import OutlineError

        place = Place.of(layout)

        def made(lay: str, overflow: bool):
            return self._outline_edit(self.editor, pno, rec, new_text, lay, overflow, style)

        try:
            first = made(Layout.ALIGN_LEFT.value, allow_overflow)
            ways = self._ways(place, first[0].width_delta_pt > 0.05, old_text, bool(TextStyle.of(style).moved))
            found = None
            for lay in ways:
                tried = first if lay == Layout.ALIGN_LEFT.value else made(lay, allow_overflow)
                if found is None:
                    found = tried, lay
                if tried[0].status == "ok" and (len(ways) == 1 or tried[0].overflow_pt <= 0.5):
                    return tried, lay
            return found
        except OutlineError as e:
            raise SessionError("no_shapes", str(e)) from e

    @staticmethod
    def _outline_write(editor: PdfEditor, pno: int, xrefs: list[int], streams: list[bytes], patches) -> None:
        from ..document.pdf.outline_text import write

        for si, data in write(streams, patches).items():
            editor.keep_stream(pno, xrefs[si])
            editor.doc.update_stream(xrefs[si], data)
        editor.invalidate(pno)

    def _user_box_to_mu(self, pno: int, r) -> tuple[float, float, float, float]:
        return tuple(pymupdf.Rect(r) * to_mupdf(self.doc[pno]))

    def outline_check(self, pno: int, rec: dict) -> str:
        """Why a recognised line cannot be edited as shapes, or "" when it can be."""
        from ..document.pdf import outline_text as ot

        with self._open():
            self.editor.page_model(pno)
            try:
                streams = [self.doc.xref_stream(x) or b"" for x in self.editor.contents(pno)]
                ot.find_line(streams, rec["quad"], [(c, q) for c, q, _ in rec["chars"]])
            except ot.OutlineError as e:
                return str(e)
            except ValueError as e:
                return f"the page's content cannot be read: {e}"
        return ""

    def outline_preview(self, pno: int, rec: dict, old_text: str, new_text: str, layout: Place | str | None, allow_overflow: bool,
                        style: dict | None, out_dir: Path, scale: float = 4.0) -> dict:
        rec = _plain(rec)
        with self._open():
            (o, xrefs, streams, patches), layout = self._outline_place(pno, rec, old_text, new_text, layout,
                                                                  allow_overflow, style)
            # the popup counts in pixels; here a pixel is 1/96 inch
            res = {"status": o.status, "detail": o.detail, "overflow_px": round(o.overflow_pt * 4 / 3, 1),
                   "banked": o.copied, "layout": layout, "in_cell": o.in_cell}
            if not patches:
                return res
            area = pymupdf.Rect(self._user_box_to_mu(pno, o.rect))
            area = pymupdf.Rect(area.x0 - 2, area.y0 - 2, area.x1 + 2, area.y1 + 2)
            kept = set(self.editor._original)
            try:
                self._outline_write(self.editor, pno, xrefs, streams, patches)
                page = self.doc[pno]
                area &= page.rect * page.derotation_matrix
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=area * page.rotation_matrix, alpha=False)
            finally:
                for x, data in zip(xrefs, streams):
                    self.doc.update_stream(x, data)
                for x in set(self.editor._original) - kept:
                    del self.editor._original[x]
                self.editor.invalidate(pno)
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
            f.write_bytes(pix.tobytes("png"))
            res.update(file=str(f), rect=self._rect_to_user(pno, area), w=pix.width, h=pix.height)
            return res

    def outline_commit(self, pno: int, rec: dict, old_text: str, new_text: str, layout: Place | str | None, allow_overflow: bool,
                       style: dict | None) -> tuple[dict, ApplyReport]:
        rec = _plain(rec)
        with self._open():
            (o, *_), layout = self._outline_place(pno, rec, old_text, new_text, layout, allow_overflow, style)
            res = {"status": o.status, "detail": o.detail, "overflow_px": round(o.overflow_pt * 4 / 3, 1)}
            if o.status != "ok":
                return res, ApplyReport()
            rec = dict(rec, faces=[[o.face.path, o.face.index, o.face.name]])  # the one that fitted
            new = EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, len(old_text), old_text, new_text, layout,
                             allow_overflow, True, "text", "outline", rec,
                             style=None if TextStyle.of(style).plain else style)
            cmd = _Cmd("add", None, new)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({pno})
            return dict(res, status=report.statuses.get(new.id, "ok"), edit_id=new.id), report

    def user_to_px(self, pno: int, pts, xref: int = 0):
        """PDF user space points -> pixels of the page's image (or of that picture)."""
        im = self.page_image(pno, xref=xref)
        tm = to_mupdf(self.doc[pno])
        out = []
        for x, y in pts:
            q = pymupdf.Point(x, y) * tm * im.to_pixel
            out.append((q.x, q.y))
        return out

    def px_rect_to_user(self, pno: int, bbox, xref: int = 0) -> tuple[float, float, float, float]:
        im = self.page_image(pno, xref=xref)
        inv = ~to_mupdf(self.doc[pno])
        x0, y0, x1, y1 = bbox
        pts = [pymupdf.Point(x, y) * im.to_page * inv for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
        return (round(min(q.x for q in pts), 3), round(min(q.y for q in pts), 3),
                round(max(q.x for q in pts), 3), round(max(q.y for q in pts), 3))

    def image_lines(self, pno: int) -> list[tuple[float, float, float, float]]:
        """Where the edited lines of the page's images stand (user space)."""
        out = []
        with self._open():
            for r in self.records:
                quad = (r.raster or {}).get("quad") if r.engine == "raster" else None
                if r.page == pno and r.enabled and quad:
                    xs, ys = [q[0] for q in quad], [q[1] for q in quad]
                    try:
                        out.append(self.px_rect_to_user(pno, (min(xs), min(ys), max(xs), max(ys)), _xref(r)))
                    except SessionError:  # a picture that can no longer be edited: its edit is not applied
                        continue
        return out

    def raster_geometry(self, pno: int, quad_user, chars_user, xref: int = 0) -> dict:
        """Line geometry in image pixels, as stored in raster edit records; for a
        picture of a native page the record names its image object (``xref``)."""
        quad = [list(p) for p in self.user_to_px(pno, quad_user, xref)]
        chars = []
        for ch, q, conf in chars_user:
            pts = self.user_to_px(pno, q, xref)
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            chars.append([ch, [min(xs), min(ys), max(xs), max(ys)], conf])
        return {"quad": quad, "chars": chars, "xref": xref} if xref else {"quad": quad, "chars": chars}

    def _raster_apply(self, im, rec_raster: dict, old_text: str, new_text: str, layout: str,
                      allow_overflow: bool, dry_run: bool = False):
        from ..render import ground

        # (edits recorded before the ground was looked at replay as they were: ADR 0024)
        force = bool(rec_raster.get("force"))  # "edit anyway": the user takes how it looks (ADR 0026)
        with ground.scope(bool(rec_raster.get("ground")) or force, forced=force):
            quad = rec_raster.get("quad") if old_text != new_text or rec_raster.get("transform") else None
            clip = rec_raster.get("clip") or {}
            if clip.get("upper") or clip.get("erase") and force:
                x0, y0, x1, y1 = clip["src"]
                quad = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
            if ground.checked() and quad and ground.patterned(im.pixels, quad):
                from ..render.raster_edit import RasterOutcome

                # LOCKED, also with ``force``: see render/locked.py
                return RasterOutcome("security_pattern", ground.PATTERN), None
            o, pix = self._raster_edit(im, rec_raster, old_text, new_text, layout, allow_overflow, dry_run)
            if force and o.status == "unread" and rec_raster.get("unread"):
                # what was not read cannot be placed: the line is written as it was read
                o, pix = self._raster_edit(im, {**rec_raster, "unread": []}, old_text, new_text, layout,
                                           allow_overflow, dry_run)
            return o, pix

    def _raster_try(self, pno: int, im, rec_raster: dict, old_text: str, new_text: str, layout: str,
                    allow_overflow: bool, dry_run: bool = False):
        """``_raster_apply`` for an edit not made yet: it stays in its table cell (ADR 0023),
        unless the user lets it go over. A paragraph and a column have their own sides."""
        from ..render import in_cell

        def shows(o, pix):  # an edit that would leave the page as it is is not made (nor counted as done)
            if o.status == "ok" and pix is not None and leaves_as_it_was(im.pixels, pix, old_text, new_text):
                return replace(o, status="no_change", detail=NOTHING_CHANGED), None
            return o, pix

        if allow_overflow or rec_raster.get("reflow") or rec_raster.get("column") or not rec_raster.get("quad"):
            return shows(*self._raster_apply(im, rec_raster, old_text, new_text, layout, allow_overflow, dry_run))
        with in_cell.scope(self._cells_in(pno, im, rec_raster.get("xref", 0))) as look:
            look.hit = False, False
            o, pix = self._raster_apply(im, rec_raster, old_text, new_text, layout, False, dry_run)
        left, right = look.hit
        if o.status == "overflow" and {"align_left": right, "align_right": left}.get(layout, left or right):
            o = replace(o, in_cell=True, detail=f"the new text goes {o.overflow_px:.0f} px over the side of its table cell")
        return shows(o, pix)

    def _raster_edit(self, im, rec_raster: dict, old_text: str, new_text: str, layout: str,
                     allow_overflow: bool, dry_run: bool = False):
        if rec_raster.get("reflow"):  # and the lines after it in the paragraph (ADR 0022)
            from types import SimpleNamespace

            from ..render import reflow

            alone = {k: v for k, v in rec_raster.items() if k != "reflow"}
            return reflow.edit(im.pixels, rec_raster, old_text, new_text, lambda pixels: self._raster_apply(
                SimpleNamespace(pixels=pixels), alone, old_text, new_text, layout, True), dry_run)
        if rec_raster.get("column"):  # a column of vertical text (ADR 0022), its colours too
            from ..render.column_edit import edit
            from ..render.raster_edit import params_from_dict

            return edit(im.pixels, rec_raster, old_text, new_text, params_from_dict(rec_raster["params"]),
                        allow_overflow, dry_run)
        o, pix = self._raster_apply_base(im, rec_raster, old_text, new_text, layout, allow_overflow, dry_run)
        colors = rec_raster.get("colors")
        if not colors or o.status != "ok" or dry_run:  # (a dry run asks only whether the edit can be made)
            return o, pix
        # the selected characters in another colour (text colour of image edits)
        from ..render.recolor import char_spans, part_spans, recolor

        base = im.pixels if pix is None else pix
        bbox = o.bbox if old_text != new_text else None
        inverted = rec_raster.get("inverted", False)
        if o.parts:  # a line with unread print: that ink is none of the characters'
            spans = part_spans(base, colors["quad"], o.parts, inverted)
        else:
            spans = char_spans(base, colors["quad"], colors["chars"], old_text, new_text, bbox, inverted)
        out, area = recolor(base, colors["quad"], spans, colors["runs"], bbox, inverted)
        if area is None:
            return o, pix
        if o.bbox is not None:
            area = (min(area[0], o.bbox[0]), min(area[1], o.bbox[1]), max(area[2], o.bbox[2]),
                    max(area[3], o.bbox[3]))
        o.bbox = area
        return o, out

    def _raster_apply_base(self, im, rec_raster: dict, old_text: str, new_text: str, layout: str,
                           allow_overflow: bool, dry_run: bool = False):
        from ..render.raster_edit import LineGeometry, apply, params_from_dict, paste_clip
        from ..render.text_renderer import FaceRef

        if rec_raster.get("erase_lines"):  # a page rebuilt as text: its text lines taken off the picture
            from ..render.raster_edit import LineGeometry, RasterOutcome, erase_line

            pix, boxes = im.pixels, []
            for k, q in enumerate(rec_raster["erase_lines"]):
                o, out = erase_line(pix, LineGeometry(tuple(tuple(v) for v in q), ()), f"rebuild{k}")
                if o.status == "ok" and out is not None:
                    pix = out
                    if o.bbox:
                        boxes.append(o.bbox)
            if not boxes:
                return RasterOutcome("ok", bbox=None), (None if dry_run else pix)
            bbox = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                    max(b[3] for b in boxes))
            return RasterOutcome("ok", bbox=bbox), (None if dry_run else pix)
        if rec_raster.get("glyphs"):  # the page's own letters copied into the line's cells
            from ..render.glyph_copy import apply_ops

            return apply_ops(im.pixels, rec_raster["glyphs"], dry_run)
        if rec_raster.get("piece"):  # a part of another page (or of PDF text) pasted, kept in the edit
            from ..render.raster_edit import paste_piece
            from .clipboard import unpng

            p = rec_raster["piece"]
            return paste_piece(im.pixels, unpng(p["png"]), tuple(p["at"]), dry_run)
        if rec_raster.get("clip"):  # a part of the picture copied (or cut) and pasted, or erased
            c = rec_raster["clip"]
            return paste_clip(im.pixels, c["src"], c["dst"], c.get("cut", False), c.get("replace", False), dry_run,
                              c.get("align", "center"), tuple(c.get("shift", (0.0, 0.0))), c.get("erase", False),
                              c.get("upper", False), bool(rec_raster.get("force")))
        geo = LineGeometry(tuple(tuple(p) for p in rec_raster["quad"]),
                           tuple((c, tuple(b), conf) for c, b, conf in rec_raster["chars"]))
        if rec_raster.get("transform"):
            from ..render.raster_move import Transform, apply_moved

            return apply_moved(
                im.pixels, geo, old_text, new_text, params_from_dict(rec_raster["params"]),
                tuple(rec_raster["origin"]), layout, Transform.of(rec_raster["transform"]), allow_overflow, dry_run,
                rec_raster.get("ignore_stamp", False), rec_raster.get("inverted", False),
                use_bank=rec_raster.get("bank", True), span=rec_raster.get("span", False),
                fine=rec_raster.get("fine", False),
                donors=rec_raster.get("donors"), unread=rec_raster.get("unread", ()),
                digit_faces=[FaceRef(f, i) for f, i in rec_raster.get("digit_faces", ()) if os.path.exists(f)])
        return apply(im.pixels, geo, old_text, new_text, params_from_dict(rec_raster["params"]),
                     tuple(rec_raster["origin"]), layout, allow_overflow, rec_raster.get("bank", True), dry_run,
                     rec_raster.get("span", False),  # edits recorded before span editing replay as before
                     donors=rec_raster.get("donors"), ignore_stamp=rec_raster.get("ignore_stamp", False),
                     digit_faces=[FaceRef(f, i) for f, i in rec_raster.get("digit_faces", ()) if os.path.exists(f)],
                     inverted=rec_raster.get("inverted", False), fine=rec_raster.get("fine", False),
                     unread=rec_raster.get("unread", ()))  # (nor did edits recorded before it look for any)

    def raster_transform(self, pno: int, style: dict | None, xref: int = 0) -> dict | None:
        """The size and move of ``style`` (as seen on the screen, pt) in the pixels
        of the page's image; None when it changes nothing."""
        from ..render.raster_move import Transform

        s = TextStyle.of(style)
        with self._open():
            page = self.doc[pno]
            # screen -> the page without /Rotate -> the image's pixels, directions only
            m = pymupdf.Matrix(page.derotation_matrix) * self.page_image(pno, xref=xref).to_pixel
        w, h = (s.width, s.height) if abs(m.a) >= abs(m.b) else (s.height, s.width)
        t = Transform(w, h, s.dx_pt * m.a + s.dy_pt * m.c, s.dx_pt * m.b + s.dy_pt * m.d)
        return None if t.plain else asdict(t)

    @staticmethod
    def _ways(place: Place, longer: bool, old_text: str, moved: bool) -> list[str]:
        """The layouts to try for text in an image or drawn as shapes. Left to
        itself, only an amount may take the room on its left: words would no
        longer start where the lines around them do."""
        ways = place.candidates(longer)
        if moved or (place.align is None and not any(c.isdigit() for c in old_text)):
            ways = ways[:1]
        return ways

    def _raster_ways(self, rec_raster: dict, old_text: str, new_text: str, layout: Place | str | None) -> list[str]:
        from ..render.raster_edit import params_from_dict
        from ..render.text_renderer import render

        if rec_raster.get("reflow"):  # its first line starts where it did
            return [Layout.ALIGN_LEFT.value]
        if rec_raster.get("column"):  # its first character stays, and it grows down
            return ["align_left"]
        place = Place.of(layout)
        if place.layout is not None:
            return [place.layout]
        p = params_from_dict(rec_raster["params"])
        # nothing to draw (the line deleted): it is not longer
        longer = bool(new_text.strip()) and render(new_text, p).advance > render(old_text, p).advance + 0.5
        return self._ways(place, longer, old_text, bool(rec_raster.get("transform")))

    def raster_preview(self, pno: int, rec_raster: dict, old_text: str, new_text: str, layout: Place | str | None,
                       allow_overflow: bool, out_dir: Path, cancelled=None, draft: bool = False,
                       paragraph: dict | None = None, read_back: Reader | None = None) -> dict:
        """``paragraph``: the lines after this one in its paragraph, as ``reflow`` in a record has
        them, to say whether the text could go on there (``past_edge``). ``read_back``: reads the line
        as the edit leaves it (not a draft), to say whether that is ``doubtful``."""
        import cv2

        # the same plain values the record will hold, so the preview is
        # exactly what committing replays (float32 vs float64 differ slightly)
        from ..render import interrupt

        rec_raster = _plain(rec_raster)
        xref = rec_raster.get("xref", 0)
        with self._open(), interrupt.scope(cancelled, draft):
            im = self.page_image(pno, xref=xref)
            ways = self._raster_ways(rec_raster, old_text, new_text, layout)
            layout = ways[0]
            o, pix = self._raster_try(pno, im, rec_raster, old_text, new_text, layout, allow_overflow)
            for lay in ways[1:]:
                if o.status != "overflow":
                    break
                other, shown = self._raster_try(pno, im, rec_raster, old_text, new_text, lay, False)
                if other.status == "ok":
                    o, pix, layout = other, shown, lay
            res = {"status": o.status, "detail": o.detail, "overflow_px": round(o.overflow_px, 1),
                   "banked": o.banked, "layout": layout, "in_cell": o.in_cell}
            if o.lines is not None:
                self._reflowed = (self._next_key(pno, rec_raster, old_text, new_text, layout), o)
            if paragraph is not None:
                from ..render.reflow import past_edge

                res["past_edge"] = o.status == "overflow" or o.bbox is not None and past_edge(
                    dict(rec_raster, reflow=_plain(paragraph)), o.bbox, im.pixels.shape[1])
            if pix is None or o.bbox is None:  # no picture, or nothing to redraw (the same text)
                return res
            if o.status == "ok" and not draft and (allow_overflow or o.overflow_px <= 0):
                # exactly what committing this edit will replay (replay allows
                # overflow; without any, the flag changes nothing)
                self.raster_cache.put(self._next_key(pno, rec_raster, old_text, new_text, layout), pix, "ok")
            x0, y0, x1, y1 = o.bbox
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
            imwrite(f, pix[y0:y1, x0:x1])
            res.update(file=str(f), rect=self.px_rect_to_user(pno, o.bbox, xref), w=x1 - x0, h=y1 - y0)
            before, key = im.pixels, self._next_key(pno, rec_raster, old_text, new_text, layout)
        if o.status == "ok" and not draft and read_back is not None:
            res["doubtful"] = self._doubtful(key, before, pix, rec_raster, old_text, new_text, o.bbox, read_back)
        return res

    def _doubtful(self, key: str, before, after, rec_raster: dict, old_text: str, new_text: str, bbox,
                  read_back: Reader) -> bool:
        """Whether the edited line, read again, may not say what it should (``read_back.check``)."""
        if old_text == new_text:  # only its colour or its place
            return False
        if key not in self._doubts:
            quad, close = rec_raster["quad"], None
            whole = bool(rec_raster.get("reflow") or rec_raster.get("transform"))
            if rec_raster.get("column"):
                from ..render.column_edit import new_quad

                quad = max(quad, new_quad(rec_raster, old_text, new_text), key=lambda q: q[2][1] - q[0][1])
            else:
                close = None if whole else close_around(quad, before, after, bbox)
                quad = reaching(quad, bbox)
            if whole and bbox is not None:  # wherever the text went
                xs, ys = ([p[k] for p in quad] + [bbox[k], bbox[k + 2]] for k in (0, 1))
                x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
                quad = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
            if len(self._doubts) > 64:
                self._doubts.clear()
            # read with what stands around it, a short line can come out wrong; read close, a blurry
            # one can: it is doubtful when neither reading is right
            self._doubts[key] = (
                hard_to_read(rec_raster) or unread_touched(before, after, rec_raster)
                or out_of_place(before, after, rec_raster, old_text, new_text, bbox)
                or all(check_line(read_back, before, after, old_text, new_text, q, whole)
                       for q in (quad, close) if q is not None))
        return self._doubts[key]

    def clip_preview(self, pno: int, clip: dict, out_dir: Path, xref: int = 0) -> dict:
        """A part of the picture copied (``clip``: src box and dst top-left in its
        pixels, cut or not) on top of the edits made: the changed area as a picture."""
        import cv2

        rec = _plain({"clip": clip, **({"xref": xref} if xref else {})})
        with self._open():
            im = self.page_image(pno, xref=xref)
            o, pix = self._raster_apply(im, rec, "", "", "align_left", True)
            res = {"status": o.status, "detail": o.detail, "overflow_px": 0.0, "banked": 0, "layout": "align_left"}
            if pix is None or o.bbox is None:
                return res
            self.raster_cache.put(self._next_key(pno, rec, "", "", "align_left"), pix, "ok")
            x0, y0, x1, y1 = o.bbox
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
            imwrite(f, pix[y0:y1, x0:x1])
            res.update(file=str(f), rect=self.px_rect_to_user(pno, o.bbox, xref), w=x1 - x0, h=y1 - y0)
            return res

    def glyph_plan(self, pno: int, geo: dict, old_text: str, new_text: str, anchor: str | None,
                   picked_px: dict, page_lines_px, library=None) -> dict:
        """The cells to erase and the letters to copy (``render.glyph_copy``), measured on the
        picture as it is now, with the edits made."""
        from ..render.glyph_copy import plan

        with self._open():
            im = self.page_image(pno, xref=geo.get("xref", 0))
            return plan(im.pixels, geo["quad"], geo["chars"], old_text, new_text, anchor, picked_px, page_lines_px,
                        library)

    def glyph_preview(self, pno: int, rec: dict, old_text: str, new_text: str, out_dir: Path) -> dict:
        import cv2

        rec = _plain(rec)
        xref = rec.get("xref", 0)
        with self._open():
            im = self.page_image(pno, xref=xref)
            o, pix = self._raster_apply(im, rec, old_text, new_text, "align_left", True)
            res = {"status": o.status, "detail": o.detail, "overflow_px": 0.0, "banked": len(rec["glyphs"]["paste"]),
                   "layout": "align_left", "library": rec["glyphs"].get("library", "")}
            if pix is None or o.bbox is None:
                return res
            self.raster_cache.put(self._next_key(pno, rec, old_text, new_text, "align_left"), pix, "ok")
            x0, y0, x1, y1 = o.bbox
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
            imwrite(f, pix[y0:y1, x0:x1])
            res.update(file=str(f), rect=self.px_rect_to_user(pno, o.bbox, xref), w=x1 - x0, h=y1 - y0)
            return res

    def glyph_commit(self, pno: int, rec: dict, old_text: str, new_text: str) -> tuple[dict, ApplyReport]:
        rec = _plain(rec)
        with self._open():
            im = self.page_image(pno, xref=rec.get("xref", 0))
            if self.raster_cache.get(self._next_key(pno, rec, old_text, new_text, "align_left")) is None:
                o, _ = self._raster_apply(im, rec, old_text, new_text, "align_left", True, dry_run=True)
                if o.status != "ok":
                    return {"status": o.status, "detail": o.detail, "overflow_px": 0.0}, ApplyReport()
            layer, note = self._text_layer_edit(pno, im, rec, old_text, new_text)
            if layer is not None:
                rec = dict(rec, text_layer=layer)
            r = EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, len(old_text), old_text, new_text, "align_left",
                           True, True, "text", "raster", rec)
            cmd = _Cmd("add", None, r)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({pno})
            return {"status": report.statuses.get(r.id, "ok"), "detail": note, "edit_id": r.id,
                    "overflow_px": 0.0}, report

    def rebuild_page(self, pno: int, xref: int, plan: list[dict], objects: bool = False) -> tuple[dict, ApplyReport]:
        """A scanned page rebuilt as PDF text (ADR 0012): each planned line (``quad`` in the
        picture's pixels, ``texts``: added-text boxes and texts) is taken off the picture and
        added as text; a line that cannot be erased (a seal, a complex ground) stays as it is,
        and gets no text. One edit, undone at once."""
        from ..render import ground
        from ..render.raster_edit import LineGeometry, erase_line

        if self.is_image:
            raise SessionError("unsupported", "text can be added to PDF pages only, not to image files yet")
        with self._open():
            im = self.page_image(pno, xref=xref)
            pix, done = im.pixels, []
            for k, line in enumerate(plan):
                with ground.scope(True):
                    if ground.patterned(pix, line["quad"]):
                        continue
                    o, out = erase_line(pix, LineGeometry(tuple(tuple(v) for v in line["quad"]), ()), f"rebuild{k}")
                if o.status == "ok" and out is not None:
                    pix = out
                    done.append(line)
            if not done:
                return {"status": "complex_background", "lines": 0, "skipped": len(plan)}, ApplyReport()
            raster = _plain({"erase_lines": [line["quad"] for line in done], "ground": 1, **({"xref": xref} if xref else {})})
            recs = [EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, 0, "", "", "align_left",
                               True, True, "text", "raster", raster)]
            for line in done:
                for box, text in line["texts"]:
                    at = AddedText.of(box)
                    recs.append(EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, 0, "", text,
                                           Layout.ALIGN_LEFT.value, engine="insert", box=at.plain()))
            found = 0
            if objects:  # what is left of the picture, as objects of their own (ADR 0015)
                from ..ocr.layout import find_layout, picture_boxes
                from ..render.objects import find_objects

                model = find_layout(self._layout_plugin_dir())
                # read on the page as it was: the text tells the layout model what the rest is
                regions = picture_boxes(model, im.pixels) if model is not None else None
                blocks, rules = find_objects(pix, regions)
                found = len(blocks) + len(rules)
                split = _plain({"layout": model is not None, "blocks": [list(b.box) for b in blocks],
                                "rules": [[*r.start, *r.end, round(r.width, 2), *(round(c, 4) for c in r.color)]
                                          for r in rules], **({"xref": xref} if xref else {})})
                recs.append(EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, 0, "", "", "align_left",
                                       True, True, "image", "objects", split))
            cmd = _Cmd("batch", None, None, recs)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({pno})
            return {"status": "ok", "lines": len(done), "skipped": len(plan) - len(done), "objects": found}, report

    def clip_commit(self, pno: int, clip: dict, xref: int = 0) -> tuple[dict, ApplyReport]:
        rec_raster = _plain({"clip": clip, **({"xref": xref} if xref else {})})
        with self._open():
            im = self.page_image(pno, xref=xref)
            if self.raster_cache.get(self._next_key(pno, rec_raster, "", "", "align_left")) is None:
                o, _ = self._raster_apply(im, rec_raster, "", "", "align_left", True, dry_run=True)
                if o.status != "ok":
                    return {"status": o.status, "detail": o.detail, "overflow_px": 0.0}, ApplyReport()
            rec_raster.update(self._clip_hidden(pno, im, rec_raster["clip"]))
            rec = EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, 0, "", "", "align_left",
                             True, True, "text", "raster", rec_raster)
            cmd = _Cmd("add", None, rec)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({pno})
            return {"status": report.statuses.get(rec.id, "ok"), "detail": "", "edit_id": rec.id,
                    "overflow_px": 0.0}, report

    def _clip_hidden(self, pno: int, im, clip: dict) -> dict:
        """What a copy, cut or erasing of a part of a picture does to the invisible text
        over it (a searchable scan's OCR layer): carried to where the part lands
        (``hidden``), deleted from where it was cut (``hidden_drop``)."""
        from .clipboard import Clipboard

        if self.is_image or clip.get("replace"):  # (copying the page's letters: kept in step as a text edit)
            return {}

        def mu(x0: float, y0: float, x1: float, y1: float) -> pymupdf.Rect:
            pts = [pymupdf.Point(x, y) * im.to_page for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
            return pymupdf.Rect(min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts),
                                max(p.y for p in pts))

        board = Clipboard(self)
        try:
            sx0, sy0, sx1, sy1 = (float(v) for v in clip["src"])
            src = mu(min(sx0, sx1), min(sy0, sy1), max(sx0, sx1), max(sy0, sy1))
            out = {}
            if not clip.get("erase"):
                d = [float(v) for v in clip["dst"]]
                if len(d) == 4:
                    d = [min(d[0], d[2]), min(d[1], d[3]), max(d[0], d[2]), max(d[1], d[3])]
                else:
                    d = [d[0], d[1], d[0] + abs(sx1 - sx0), d[1] + abs(sy1 - sy0)]
                # a scan: what is drawn over it there (its invisible text); a picture of a page of
                # PDF text: the invisible text over it
                scan = im.picture is None
                over = board.over(pno, src, pno, mu(*d)) if scan else board.hidden(pno, src, pno, mu(*d))
                if over:
                    out["over" if scan else "hidden"] = over
            if clip.get("cut") or clip.get("erase"):
                drop = board.hidden_drop(pno, src)
                if drop:
                    out["hidden_drop"] = drop
            return out
        except (KeyError, TypeError, ValueError, IndexError):
            return {}

    def raster_commit(self, pno: int, rec_raster: dict, old_text: str, new_text: str, layout: Place | str | None,
                      allow_overflow: bool, style: dict | None = None,
                      read_back: Reader | None = None) -> tuple[dict, ApplyReport]:
        """``read_back``: as in ``raster_preview`` (read already when the preview shown was not a draft)."""
        rec_raster = _plain(rec_raster)
        with self._open():
            im = self.page_image(pno, xref=rec_raster.get("xref", 0))
            before, bbox = im.pixels, None
            overflow = 0.0
            o = None
            ways = self._raster_ways(rec_raster, old_text, new_text, layout)
            layout = ways[0]
            for lay in ways:
                if o is not None and o.status != "overflow":
                    break
                done = self.raster_cache.get(self._next_key(pno, rec_raster, old_text, new_text, lay))
                if done is not None and done[1] == "ok":
                    layout, o = lay, None
                    break
                # not previewed as it is now: make it first (nothing is kept on failure)
                tried, pix = self._raster_try(pno, im, rec_raster, old_text, new_text, lay, allow_overflow)
                if o is None or tried.status == "ok":
                    o, layout = tried, lay
                if tried.status == "ok" and pix is not None and (allow_overflow or tried.overflow_px <= 0):
                    # what the replay below would work out again (as in ``raster_preview``)
                    self.raster_cache.put(self._next_key(pno, rec_raster, old_text, new_text, lay), pix, "ok")
            key = self._next_key(pno, rec_raster, old_text, new_text, layout)
            if o is not None:
                if o.status != "ok":
                    return {"status": o.status, "detail": o.detail, "overflow_px": round(o.overflow_px, 1)}, ApplyReport()
                overflow, bbox = o.overflow_px, o.bbox
            if rec_raster.get("reflow"):
                if o is None or o.lines is None:  # as previewed, or worked out again
                    o = self._reflowed[1] if self._reflowed and self._reflowed[0] == key else \
                        self._raster_apply(im, rec_raster, old_text, new_text, layout, True, dry_run=True)[0]
                rec_raster = dict(rec_raster, areas=o.areas)
                layers, note = self._reflow_layers(pno, im, rec_raster, old_text, new_text, o.lines)
                if layers:
                    rec_raster["text_layers"] = layers
            else:
                layer, note = self._text_layer_edit(pno, im, rec_raster, old_text, new_text)
                if layer is not None:
                    rec_raster = dict(rec_raster, text_layer=layer)
            rec = EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, len(old_text), old_text, new_text, layout,
                             allow_overflow, True, "text", "raster", _plain(rec_raster),
                             style=style if rec_raster.get("transform") else None)
            cmd = _Cmd("add", None, rec)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({pno})
            status, after = report.statuses.get(rec.id, "ok"), self.page_image(pno, xref=rec_raster.get("xref", 0)).pixels
        doubt = status == "ok" and read_back is not None and self._doubtful(
            key, before, after, rec_raster, old_text, new_text, bbox, read_back)
        return {"status": status, "detail": note, "edit_id": rec.id, "overflow_px": round(overflow, 1),
                "doubtful": doubt}, report

    def raster_commit_many(self, items: list[tuple[int, dict, str, str]], dry_run: bool,
                           read_back=None, progress=None) -> tuple[list[dict], ApplyReport]:
        """Several image lines edited at once (image text replaced in a batch):
        each (page, record, old text, new text) is checked as ``raster_commit``
        checks it, and those that pass are added together, as one undo step.
        With nobody looking at a preview, ``read_back`` (PNG bytes of the edited
        line, and its corners there or None to read all of the picture -> the text
        OCR reads) must find the new text in it, or the line is left alone as
        "unreadable". Nothing is kept on a dry run. ``progress(done)`` hears of
        each item. One outcome per item, in order."""
        outs: list[dict] = []
        recs: list[EditRecord] = []
        with self._open():
            for n, (pno, rec_raster, old_text, new_text) in enumerate(items):
                if progress is not None:
                    progress(n)
                rec_raster = _plain(rec_raster)
                im = self.page_image(pno, xref=rec_raster.get("xref", 0))
                ways = self._raster_ways(rec_raster, old_text, new_text, None)
                o, layout = None, ways[0]
                for lay in ways:
                    if o is not None and o.status != "overflow":
                        break
                    tried, _ = self._raster_try(pno, im, rec_raster, old_text, new_text, lay, False, dry_run=True)
                    if o is None or tried.status == "ok":
                        o, layout = tried, lay
                if o.status != "ok":
                    outs.append({"status": o.status, "detail": o.detail})
                    continue
                if read_back is not None:
                    pix = self._raster_apply(im, rec_raster, old_text, new_text, layout, False)[1]
                    pix = im.pixels if pix is None else pix
                    if leaves_as_it_was(im.pixels, pix, old_text, new_text):
                        outs.append({"status": "no_change", "detail": NOTHING_CHANGED})
                        continue
                    png, quad = self._edited_line_png(pix, rec_raster, old_text, new_text)
                    # the line by itself; with its surroundings only when that is not enough
                    # (the new text is longer than the line was)
                    got = [read_back(png, quad)]
                    if not _reads_as(got, old_text, new_text):
                        got.append(read_back(png, None))
                        unread = _unread(got, old_text, new_text)
                        # among Simplified characters OCR reads 貨 as 货, whichever is there
                        if unread and _unread(got, old_text, new_text, either_script=True) == [] \
                                and self._drawn_as(png, quad, rec_raster, old_text, new_text, unread):
                            unread = []
                        if unread != []:
                            outs.append({"status": "unreadable", "detail": got[0] or got[1]})
                            continue
                if dry_run:
                    outs.append({"status": "ok", "detail": ""})
                    continue
                layer, note = self._text_layer_edit(pno, im, rec_raster, old_text, new_text)
                if layer is not None:
                    rec_raster = dict(rec_raster, text_layer=layer)
                rec = EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, len(old_text), old_text, new_text,
                                 layout, False, True, "text", "raster", _plain(rec_raster))
                recs.append(rec)
                outs.append({"status": "ok", "detail": note, "edit_id": rec.id})
            if dry_run or not recs:
                return outs, ApplyReport()
            cmd = _Cmd("batch", None, None, recs)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({r.page for r in recs})
            for o in outs:
                if o.get("edit_id"):
                    o["status"] = report.statuses.get(o["edit_id"], "ok")
            return outs, report

    @staticmethod
    def _edited_line_png(pix, rec_raster: dict, old_text: str, new_text: str) -> tuple[bytes, list[list[float]]]:
        """The line as the edit would leave it (a PNG of it and a line's height
        around, and the line's corners in it)."""
        quad = rec_raster["quad"]
        if rec_raster.get("column"):
            from ..render.column_edit import new_quad

            quad = new_quad(rec_raster, old_text, new_text)
        return line_png(pix, quad)

    @staticmethod
    def _drawn_as(png: bytes, quad: list[list[float]], rec_raster: dict, old_text: str, new_text: str,
                  parts: list[tuple[int, int]]) -> bool:
        """Whether the characters of ``parts`` look more like the new text's than the
        old text's in the picture of an edited line (its corners there: ``quad``)."""
        import cv2
        import numpy as np

        from ..render.raster_edit import params_from_dict
        from ..render.text_renderer import render

        if not len(old_text) == len(new_text) == len(rec_raster["chars"]):
            return False
        gray = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
        ink = (gray if rec_raster.get("inverted") else 255 - gray).astype(np.float32)
        dx, dy = (quad[0][k] - rec_raster["quad"][0][k] for k in (0, 1))
        p = params_from_dict(rec_raster["params"])
        for i in (i for a, b in parts for i in range(a, b) if old_text[i] != new_text[i]):
            x0, y0, x1, y1 = rec_raster["chars"][i][1]
            m = 0.3 * (y1 - y0)
            seen = ink[max(0, int(y0 + dy - m)):int(y1 + dy + m) + 1, max(0, int(x0 + dx - m)):int(x1 + dx + m) + 1]

            def like(ch: str) -> float:
                glyph = render(ch, p).coverage.astype(np.float32)
                h, w = (min(n, k) for n, k in zip(glyph.shape, seen.shape))
                return float(cv2.matchTemplate(seen, glyph[:h, :w], cv2.TM_CCOEFF_NORMED).max())

            new, old = like(new_text[i]), like(old_text[i])
            if new <= old:
                return False
        return True

    def _text_layer_edit(self, pno: int, im, rec_raster: dict, old_text: str,
                         new_text: str) -> tuple[dict | None, str]:
        """The change a raster edit makes to the page's invisible text layer (a
        searchable scan's OCR text), so that search and copy find what the image
        now shows: (anchor and new text, or None; a note when the layer has the
        old text there but cannot take the new one). The changed words of the
        line are looked for in the invisible text over the edited line; the
        occurrence nearest to where they are in the line is taken."""
        if self.is_image:
            return None, ""
        span = _changed_words(old_text, new_text)
        if span is None:
            return None, ""
        a, b_old, b_new = span
        if not old_text[a:b_old].strip():
            # only new words: the word before them goes along, or the one after them
            head = old_text[:a].rstrip()
            if head:
                a = len(head) - len(head.split()[-1])
            else:
                rest = old_text[b_old:]
                more = len(rest) - len(rest.lstrip()) + len((rest.split() or [""])[0])
                b_old, b_new = b_old + more, b_new + more
        old_seg, new_seg = old_text[a:b_old], new_text[a:b_new]
        if not old_seg.strip():
            return None, ""
        m = self.editor.page_model(pno)
        if m.problem or all(g.painted for g in m.glyphs):
            return None, ""
        pts = [pymupdf.Point(*pt) * im.to_page for pt in rec_raster["quad"]]
        line = pymupdf.Rect(min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts),
                            max(p.y for p in pts))
        # where the changed words sit along the line
        want_x = line.x0 + line.width * (a + b_old) / 2 / max(1, len(old_text))
        if rec_raster.get("column"):
            return self._column_layer_edit(pno, m, line, (a + b_old) / 2 / max(1, len(old_text)), old_seg, new_seg,
                                           (old_text, new_text))
        best = None
        layer_here = False  # invisible text over the line, whatever it reads
        for op in m.ops:
            glyphs = m.by_op.get(op.ordinal, [])
            layer_here = layer_here or any(
                not g.painted and line.y0 <= (g.bbox[1] + g.bbox[3]) / 2 <= line.y1
                and g.bbox[2] >= line.x0 and g.bbox[0] <= line.x1 for g in glyphs)
            text = "".join(g.char for g in glyphs)
            k = text.find(old_seg)
            while k >= 0:
                gs = glyphs[k:k + len(old_seg)]
                box = pymupdf.Rect(min(g.bbox[0] for g in gs), min(g.bbox[1] for g in gs),
                                   max(g.bbox[2] for g in gs), max(g.bbox[3] for g in gs))
                mid_y = (box.y0 + box.y1) / 2
                if not any(g.painted for g in gs) and line.y0 <= mid_y <= line.y1 \
                        and box.x1 >= line.x0 and box.x0 <= line.x1:
                    d = abs((box.x0 + box.x1) / 2 - want_x)
                    if best is None or d < best[0]:
                        best = (d, op.ordinal, k)
                k = text.find(old_seg, k + 1)
        if best is None and layer_here:
            # the recogniser often leaves out the spaces the layer has (it reads
            # "NT$21,950元" where the layer has "NT$ 21,950 元"), or the layer draws
            # each word by itself: look again ignoring both
            found = self._loose_layer_edit(pno, m, line, want_x, old_seg, new_seg, (old_text, new_text))
            if found is not None:
                return found
        if best is None:
            # no text layer there: nothing to keep in step; or one that does not
            # read these words as one piece (another reading, or split up)
            return None, (f"it does not read {old_seg!r} as one piece of text there" if layer_here else "")
        _, op, k = best
        anchor = Anchor(pno, op, k, k + len(old_seg), old_seg)
        o = self.editor.replace(anchor, new_seg, Layout.ALIGN_LEFT, allow_overflow=True, dry_run=True)
        if o.status != EditStatus.OK:
            return None, f"it still reads {old_seg!r} ({o.detail})"
        return {"op": op, "start": k, "end": k + len(old_seg), "old": old_seg, "new": new_seg}, ""

    def _reflow_layers(self, pno: int, im, rec_raster: dict, old_text: str, new_text: str,
                       lines: dict[int, str]) -> tuple[list[dict], str]:
        """``_text_layer_edit`` for a paragraph that was reflowed: every line's own invisible
        text, the last line's with what went to new lines. When one of them cannot follow,
        only the changed words do, which keeps them all searchable."""
        own = rec_raster["reflow"]["lines"]
        texts = {n: t for n, t in lines.items() if n < len(own)}
        new = "".join(t for n, t in sorted(lines.items()) if n >= len(own))
        if new:
            last = len(own) - 1
            texts[last] = texts.get(last, "".join(c for c, *_ in own[last][1])) + new
        layers, note = [], ""
        for n, text in sorted(texts.items()):
            was = "".join(c for c, *_ in own[n][1])
            layer, why = self._text_layer_edit(pno, im, dict(rec_raster, quad=own[n][0], chars=own[n][1]), was, text)
            if layer is not None:
                layers.append(layer)
            note = note or why
        if not note and len({d["op"] for d in layers}) == len(layers):
            return layers, ""
        layer, note = self._text_layer_edit(pno, im, rec_raster, old_text, new_text)
        return ([layer] if layer is not None else []), note

    def _column_layer_edit(self, pno: int, m, line, at: float, old_seg: str, new_seg: str,
                           whole: tuple[str, str]) -> tuple[dict | None, str]:
        """``_text_layer_edit`` for a column: its invisible text runs down the page."""
        want, best, here = line.y0 + line.height * at, None, False
        for op in m.ops:
            glyphs = m.by_op.get(op.ordinal, [])
            over = [not g.painted and line.x0 <= (g.bbox[0] + g.bbox[2]) / 2 <= line.x1
                    and g.bbox[3] >= line.y0 and g.bbox[1] <= line.y1 for g in glyphs]
            here = here or any(over)
            text = "".join(g.char for g in glyphs)
            k = text.find(old_seg)
            while k >= 0:
                n = k + len(old_seg)
                if all(over[k:n]):
                    d = abs((min(g.bbox[1] for g in glyphs[k:n]) + max(g.bbox[3] for g in glyphs[k:n])) / 2 - want)
                    if best is None or d < best[0]:
                        best = (d, op.ordinal, k)
                k = text.find(old_seg, k + 1)
        if best is None:
            found = self._loose_layer_edit(pno, m, line, want, old_seg, new_seg, whole,
                                           down=True) if here else None
            return found or (None, f"it does not read {old_seg!r} as one piece of text there" if here else "")
        _, op, k = best
        o = self.editor.replace(Anchor(pno, op, k, k + len(old_seg), old_seg), new_seg, Layout.ALIGN_LEFT,
                                allow_overflow=True, dry_run=True)
        if o.status != EditStatus.OK:
            return None, f"it still reads {old_seg!r} ({o.detail})"
        return {"op": op, "start": k, "end": k + len(old_seg), "old": old_seg, "new": new_seg}, ""

    def _loose_layer_edit(self, pno: int, m, line, want: float, old_seg: str, new_seg: str, whole: tuple[str, str],
                          down: bool = False) -> tuple[dict | None, str] | None:
        """``_text_layer_edit`` for ``old_seg`` found in the invisible text over ``line`` with
        spaces ignored on both sides, and in however many operators it stands (``down``: a column).
        Just the characters that differ are changed, so the layer keeps its own spacing
        ("NT$ 21,950 元" becomes "NT$ 22,950 元", not "NT$22,950元"). Where they stand in
        several operators each takes its own word (``also``: those after the first). The
        occurrence nearest to ``want`` wins; where there is none, as the layer reads a character
        of it another way, the ``whole`` line (old, new) tells the place. None when neither does."""
        if "".join(old_seg.split()) == "".join(new_seg.split()):
            return None, ""  # only spaces changed: the layer keeps its own
        lo, hi, across, over = (1, 3, 0, 2) if down else (0, 2, 1, 3)  # along the line, and across it
        slack = min(line.width, line.height)
        here = []  # (operator, index in it, character, middle along the line)
        for op in m.ops:
            for i, g in enumerate(m.by_op.get(op.ordinal, [])):
                box = g.bbox
                if (not g.painted and not g.char.isspace()
                        and line[across] <= (box[across] + box[over]) / 2 <= line[over]
                        and box[hi] >= line[lo] - slack and box[lo] <= line[hi] + slack):
                    here += [(op.ordinal, i, c, (box[lo] + box[hi]) / 2) for c in g.char]  # (ﬁ is two)
        text = "".join(g[2] for g in here)
        old_ns, best = "".join(old_seg.split()), None
        k = text.find(old_ns)
        while k >= 0:
            d = abs((here[k][3] + here[k + len(old_ns) - 1][3]) / 2 - want)
            if best is None or d < best[0]:
                best = (d, k)
            k = text.find(old_ns, k + 1)
        if best is not None:
            a, b, p, end = _differing(old_ns, "".join(new_seg.split()))
            a, b = best[1] + a, best[1] + b
        else:
            new_seg = whole[1]
            span = _changed_in_reading(text, *("".join(t.split()) for t in whole))
            if span is None:
                return None
            a, b, p, end = span
        at = [i for i, c in enumerate(new_seg) if not c.isspace()]  # spaceless index -> index in ``new_seg``
        core = "".join(new_seg[i] for i in at[p:end])
        parts: dict[int, tuple[int, int]] = {}  # operator -> from, to
        for op, i, _c, _mid in here[a:b]:
            parts[op] = (parts.get(op, (i, 0))[0], i + 1)
        ops, texts = list(parts), [core]
        if len(ops) > 1 and core:
            # each word where the layer has one, the last of them with the rest of its own word;
            # more words than that go into the last, and one that is left over goes out
            until = parts[ops[-1]][1]
            rest = (self.editor.op_text(pno, ops[-1])[until:].split(" ") or [""])[0]
            words = (new_seg[at[p]:at[end - 1] + 1] + rest).split()
            texts = [*words[:len(ops) - 1], " ".join(words[len(ops) - 1:])]
            for n, op in enumerate(ops):
                own = self.editor.op_text(pno, op)
                # (the blank after a word stays, but for one that nothing follows any more)
                parts[op] = (parts[op][0], until + len(rest) if n == len(ops) - 1 else
                             len(own.rstrip() if n < len(words) - 1 else own))
        edits = []
        for n, (op, (start, stop)) in enumerate(parts.items()):
            was, new = self.editor.op_text(pno, op)[start:stop], texts[n] if n < len(texts) else ""
            if was == new:
                continue
            o = self.editor.replace(Anchor(pno, op, start, stop, was), new, Layout.ALIGN_LEFT, allow_overflow=True,
                                    dry_run=True)
            if o.status != EditStatus.OK:
                return None, f"it still reads {was!r} ({o.detail})"
            edits.append({"op": op, "start": start, "end": stop, "old": was, "new": new})
        if not edits:
            return None, ""
        return dict(edits[0], **({"also": edits[1:]} if edits[1:] else {})), ""

    def _next_key(self, pno: int, rec_raster: dict, old_text: str, new_text: str, layout: str) -> str:
        """Cache key of the page after one more raster edit on top of the
        current enabled ones of the same image (what a commit of this edit would replay)."""
        xref = rec_raster.get("xref", 0)
        prev = self._chain(pno, self._raster_steps(pno, xref), xref)
        h = prev[-1] if prev else _chain_seed(self.source_sha256, pno, xref)
        return hashlib.sha1((h + _raster_step(_plain(rec_raster), old_text, new_text, layout)).encode()).hexdigest()

    def _prefix(self) -> str:
        return f"w{id(self):x}_"

    # ------------------------------------------------------------ coordinates

    def _to_mu(self, pno: int, x: float, y: float) -> tuple[float, float]:
        p = pymupdf.Point(x, y) * to_mupdf(self.doc[pno])
        return p.x, p.y

    def _rect_to_user(self, pno: int, r) -> tuple[float, float, float, float]:
        inv = ~to_mupdf(self.doc[pno])
        rr = pymupdf.Rect(r)
        pts = [rr.tl * inv, rr.br * inv, rr.tr * inv, rr.bl * inv]
        xs, ys = [p.x for p in pts], [p.y for p in pts]
        return (round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3))

    # ------------------------------------------------------------ invisible text over images

    def page_is_scan(self, pno: int) -> bool:
        """Whether a page is a scanned image whose text, if any, is not drawn
        (``document.opener.page_is_scan``), judged on the original file: edits
        do not change what kind a page is."""
        if self.is_image:
            return True
        hit = self._scan_pages.get(pno)
        if hit is None:
            from ..document.opener import page_is_scan

            with pymupdf.open(str(self.source)) as doc:
                hit = page_is_scan(doc[pno])
            self._scan_pages[pno] = hit
        return hit

    def _hidden_reason(self, pno: int, glyphs) -> str:
        """Why these glyphs of a page are not edited as text, or
        "" when they may be: some of them are invisible (render mode 3) and lie
        over an image. That is the OCR text layer of a searchable scan; editing
        it alone would make search and copy disagree with what the page shows.
        Invisible text over nothing is edited as usual."""
        hidden = [g for g in glyphs if not g.painted]
        if not hidden:
            return ""
        rects = self._image_rects.get(pno)
        if rects is None:
            rects = [pymupdf.Rect(i["bbox"]) for i in self.doc[pno].get_image_info()]
            self._image_rects[pno] = rects
        if not any(pymupdf.Rect(g.bbox).intersects(r) for g in hidden for r in rects):
            return ""
        return HIDDEN_ON_SCAN if self.page_is_scan(pno) else HIDDEN_ON_MIXED

    def _also(self, sel: Selection) -> list | None:
        """The other copies of the selected text drawn in its place, as a record keeps them."""
        return [[a.op, a.start, a.end, a.end_op] for a in self.editor.twins(sel.anchor)] or None

    def _refuse_hidden(self, sel: Selection) -> dict | None:
        why = self._hidden_reason(sel.page, self.editor.glyphs_of(sel.anchor)) if sel.op >= 0 else ""
        if not why:
            return None
        return {"status": EditStatus.UNSUPPORTED.value, "detail": why, "text": sel.text, "width_delta_pt": 0.0,
                "overflow_pt": 0.0, "missing": [], "fallback_font": "", "substituted": False}

    # ------------------------------------------------------------ selection

    def select(self, pno: int, x: float, y: float, mode: str = "word") -> Selection | None:
        """Selection under user-space point (x, y). mode: char | word | line."""
        if self.is_image:
            return None  # no native text: image text is selected through OCR (ocr.at)
        with self._open():
            if not 0 <= pno < self.doc.page_count:
                raise SessionError("invalid_params", f"page {pno} out of range")
            xm, ym = self._to_mu(pno, x, y)
            m = self.editor.page_model(pno)
            if m.problem:
                hit = self._raw_hit(pno, xm, ym)
                if hit is None or self.page_is_scan(pno):
                    return None
                return Selection(pno, -1, 0, 0, hit[0], "text", self._rect_to_user(pno, hit[1]), hit[2], hit[3],
                                 True, False, m.problem)
            found = self.editor.glyph_at(pno, xm, ym)
            if found is None:
                locked = self._locked_hit(pno, m, xm, ym)
                near = None if locked else self._near_glyph(pno, m, xm, ym)
                if near is None:
                    return locked
                found = m, near
            _, gi = found
            g = m.glyphs[gi]
            run = self.editor.run_of(pno, g.op)
            text = run.text
            start, end, kind = self._expand(text, run.starts[g.op] + g.index, mode, self._number_style(pno))
            if start == end:
                return None
            glyphs = run.glyphs[start:end]
            at = self.editor.anchor_in(pno, run, start, end)
            rect = (min(q.bbox[0] for q in glyphs), min(q.bbox[1] for q in glyphs),
                    max(q.bbox[2] for q in glyphs), max(q.bbox[3] for q in glyphs))
            codec = self.editor.codec_for(pno, m.ops[g.op])
            from ..document.pdf.editor import SUBSET_TAG
            sel_text = text[start:end]
            layout = Layout.ALIGN_LEFT
            if kind == "number" and is_amount_sign(text[:start], text[end:]):
                # an amount on its own, with or without a sign: digits are added on the
                # left, as in a column of figures, and the sign makes room
                layout = Layout.ALIGN_RIGHT if decimal_at(sel_text) is None else Layout.ALIGN_DECIMAL
            hidden = self._hidden_reason(pno, glyphs)
            if hidden == HIDDEN_ON_SCAN:
                return None  # a searchable scan: the line is edited as an image (ocr.at)
            return Selection(pno, at.op, at.start, at.end, sel_text, kind, self._rect_to_user(pno, rect),
                             SUBSET_TAG.sub("", codec.base_font), m.size_of(glyphs[0]),
                             codec.program_kind != "", not hidden, hidden, layout.value, _direction(g), at.end_op,
                             self._colour_at(pno, glyphs[0].bbox))

    def _colour_at(self, pno: int, bbox) -> tuple[float, float, float] | None:
        """The fill colour (r, g, b 0-1) MuPDF draws the character at ``bbox`` (MuPDF
        page space) in, as the user sees it; None when there is none to tell."""
        mid = pymupdf.Point((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)
        try:
            for span in self.doc[pno].get_texttrace():
                if span.get("type") not in (0, 2) or not pymupdf.Rect(span["bbox"]).contains(mid):
                    continue
                c = [float(v) for v in span.get("color") or ()]
                if len(c) == 1:
                    c = c * 3
                elif len(c) == 4:  # CMYK, roughly
                    k = c[3]
                    c = [(1 - min(1.0, v + k)) for v in c[:3]]
                if len(c) == 3:
                    return tuple(round(min(1.0, max(0.0, v)), 4) for v in c)
        except (RuntimeError, ValueError, TypeError):
            pass
        return None

    def text_objects(self, pno: int) -> list[tuple[tuple[float, float, float, float], bool]]:
        """The visible pieces of text of a page, each with its box (user space)
        and whether it can be edited: one for each text operator that draws
        something, or run of operators that go on from each other, without the
        blanks around it. A scan has none: its text is
        recognised instead."""
        if self.is_image:
            return []
        with self._open():
            if not 0 <= pno < self.doc.page_count:
                raise SessionError("invalid_params", f"page {pno} out of range")
            if self.page_is_scan(pno):
                return [(tuple(a["rect"]), True) for a in self._added_on(pno)]
            m = self.editor.page_model(pno)
            locked: dict[int, list] = {}
            for g, *_ in m.locked:
                if g.op >= 0:
                    locked.setdefault(g.op, []).append(g)
            pieces = [] if m.problem else [(r.ops[0], r.glyphs, True) for r in self.editor.runs(pno)]
            pieces += [(k, glyphs, False) for k, glyphs in locked.items() if k not in m.by_op]
            out = []
            for _, glyphs, editable in sorted(pieces, key=lambda p: p[0]):
                inked = [g for g in glyphs if g.painted and not g.char.isspace()]
                if inked:
                    box = (min(g.bbox[0] for g in inked), min(g.bbox[1] for g in inked),
                           max(g.bbox[2] for g in inked), max(g.bbox[3] for g in inked))
                    out.append((self._rect_to_user(pno, box), editable))
            out += [(tuple(a["rect"]), True) for a in self._added_on(pno)]
            return out

    def _near_glyph(self, pno: int, m, xm: float, ym: float) -> int | None:
        """The glyph a click just misses: beside it by less than a third of its
        size, where no picture is (a click there means the picture's text)."""
        if any(pymupdf.Rect(i["bbox"]).contains(pymupdf.Point(xm, ym)) for i in self.doc[pno].get_image_info()):
            return None
        best = None
        for i, g in enumerate(m.glyphs):
            if not g.painted or g.char.isspace():
                continue
            x0, y0, x1, y1 = g.bbox
            d = max(x0 - xm, xm - x1, y0 - ym, ym - y1)
            if d <= 0.33 * min(12.0, y1 - y0) and (best is None or d < best[0]):
                best = d, i
        return best[1] if best else None

    def _own_text(self, pno: int) -> list[tuple[pymupdf.Point, bool]]:
        """The middles (MuPDF page space) of the characters a page draws as text, and whether they
        can be edited. (Word puts blanks where a picture stands in the text: they show nothing.)"""
        m = self.editor.page_model(pno)
        boxes = [(g.bbox, True) for g in m.glyphs if g.painted and not g.char.isspace()]
        boxes += [(g.bbox, False) for g, *_ in m.locked if g.painted and not g.char.isspace()]
        if m.problem:  # nothing was told apart: as it is drawn
            page = self.doc[pno]
            under = covered_until(page)
            boxes = [(ch[3], False) for span in page.get_texttrace()
                     if span_painted(span) and span.get("seqno", 0) >= under
                     for ch in span["chars"] if ch[0] < 0 or not chr(ch[0]).isspace()]
        # (the second letter of a shape that stands for two has no box of its own: a click cannot hit it)
        return [(pymupdf.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), can) for b, can in boxes
                if b[2] > b[0] and b[3] > b[1]]

    def native_in(self, pno: int, quad, x: float, y: float, own=None) -> tuple[float, float] | None:
        """A point (user space) on the page's own text inside a recognised line,
        the nearest to (x, y), on text that can be edited if there is any: the line
        was read from text that is drawn, not from a picture, and is edited there.
        None when there is none. ``own``: ``_own_text``, when several lines are asked for."""
        with self._open():
            pts = [self._to_mu(pno, *p) for p in quad]
            line = pymupdf.Rect(min(p[0] for p in pts), min(p[1] for p in pts),
                                max(p[0] for p in pts), max(p[1] for p in pts))
            xm, ym = self._to_mu(pno, x, y)
            inside = [(not can, (c.x - xm) ** 2 + (c.y - ym) ** 2, c.x, c.y)
                      for c, can in (self._own_text(pno) if own is None else own) if line.contains(c)]
            if not inside:
                return None
            _, _, cx, cy = min(inside)
            r = self._rect_to_user(pno, (cx, cy, cx, cy))
            return r[0], r[1]

    def picture_lines(self, pno: int, quads) -> list[int]:
        """Which recognised lines of a native page (by their quads, user space)
        are text of a picture: inside one, and not the page's own text."""
        with self._open():
            rects = [pymupdf.Rect(i["bbox"]) for i in self.doc[pno].get_image_info()]
            own, out = self._own_text(pno), []
            for k, quad in enumerate(quads):
                pts = [self._to_mu(pno, *p) for p in quad]
                c = pymupdf.Point(sum(p[0] for p in pts) / 4, sum(p[1] for p in pts) / 4)
                if any(r.contains(c) for r in rects) and self.native_in(pno, quad, 0, 0, own) is None:
                    out.append(k)
            return out

    def page_state(self, pno: int) -> str:
        """Names what the page shows now: "" for the original, else a hash of the
        edits in force on it, text added to it aside (the OCR does not read that).
        The same edits give the same name in any session."""
        edits = [[r.engine, r.op, r.start, r.end, r.end_op, r.old_text, r.new_text, r.layout, r.preferred_font,
                  r.raster, r.target, r.style] for r in self.records
                 if r.page == pno
                 and r.enabled and (r.engine != "insert" or (r.box or {}).get("hide"))]
        if not edits:
            return ""
        return hashlib.sha1(json.dumps(edits, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()

    def _locked_hit(self, pno: int, m, xm: float, ym: float) -> Selection | None:
        """The visible character under the point that cannot be edited, as a
        selection that says why; the rest of the page is not affected."""
        for g, font, size, why in reversed(m.locked):  # the topmost first
            r = pymupdf.Rect(g.bbox)
            if g.painted and r.contains(pymupdf.Point(xm, ym)):
                if self.page_is_scan(pno):
                    return None  # edited as an image (ocr.at)
                return Selection(pno, -1, 0, 0, g.char, "text", self._rect_to_user(pno, r), font, size,
                                 True, False, why)
        return None

    def _raw_hit(self, pno, xm, ym):
        for span in self.doc[pno].get_texttrace():
            for ch in span["chars"]:
                r = pymupdf.Rect(ch[3])
                if r.contains(pymupdf.Point(xm, ym)):
                    return chr(ch[0]), r, span["font"], span["size"]
        return None

    @staticmethod
    def _expand(text: str, i: int, mode: str, style: Style | None = None) -> tuple[int, int, str]:
        if mode == "line":
            s, e = 0, len(text)
            while s < e and text[s].isspace():
                s += 1
            while e > s and text[e - 1].isspace():
                e -= 1
            kind = "number" if parse_format(text[s:e], style) else "text"
            return s, e, kind
        num = find_number(text, i, style)
        if mode == "word" and num:
            return num[0], num[1], "number"
        if mode == "char" or text[i].isspace():
            return i, i + 1, "number" if text[i].isdigit() else "text"

        def cls(c: str) -> str:
            if c.isspace():
                return "space"
            if "㐀" <= c <= "鿿" or "豈" <= c <= "﫿" or "\U00020000" <= c <= "\U0003134f":
                return "han"
            if c.isalnum() or c in "_'’-":
                return "word"
            return "punct" + c
        k = cls(text[i])
        s = e = i
        while s > 0 and cls(text[s - 1]) == k:
            s -= 1
        while e < len(text) and cls(text[e]) == k:
            e += 1
        return s, e, "text"

    # ------------------------------------------------------------ preview / commit

    def _suggest(self, sel: Selection, new_text: str) -> tuple[str, str]:
        """The kind of an edit, and for a number how the document would write it, if that is
        not as typed. It is only told: what is written is what was typed."""
        written = reformat(sel.text, new_text, self._numbers_around(sel)) if sel.kind == "number" else None
        if written is None:
            return "text", ""
        return "number", written if written != new_text else ""

    def _number_style(self, pno: int) -> Style | None:
        """The marks this page writes its numbers with, if they tell."""
        return page_style(r.text for r in self.editor.runs(pno))

    def _numbers_around(self, sel: Selection) -> Seen:
        """How the other numbers of the page are written: those above and below
        this one, if it stands by itself as in a table, and the amounts of the page."""
        run = self.editor.run_of(sel.page, sel.op)
        style = self._number_style(sel.page)
        seen = Seen(style)
        if run is None:
            return seen
        k = run.starts[sel.op] + sel.start
        if find_number(run.text, k, style) != (k, k + len(sel.text)):
            return seen  # a digit of a number, or a line with one in it

        def reach(glyphs) -> tuple[Frame, tuple[float, float]] | None:
            inked = [g for g in glyphs if not g.char.isspace()]
            frame = Frame.of(inked[0]) if inked else None
            if frame is None:
                return None
            boxes = [frame.rect(g.bbox) for g in inked]
            return frame, (min(b[0] for b in boxes), max(b[2] for b in boxes))

        def alone(text: str, a: int, b: int) -> bool:
            return is_amount_sign(text[:a], text[b:])

        mine = reach(run.glyphs[k:k + len(sel.text)]) if alone(run.text, k, k + len(sel.text)) else None
        for r in self.editor.runs(sel.page):
            text = r.text
            if not any(c.isdigit() for c in text):
                continue
            for a, b, fmt in formats(text, style):
                if r is run and a < k + len(sel.text) and b > k:
                    continue
                if fmt.amount:
                    seen.page.add(fmt)
                if mine is None or not alone(text, a, b):
                    continue
                frame, (s0, s1) = mine
                other = r.glyphs[a:b]
                if not frame.same(other[0]):
                    continue
                boxes = [frame.rect(g.bbox) for g in other]
                o0, o1 = min(v[0] for v in boxes), max(v[2] for v in boxes)
                if min(s1, o1) - max(s0, o0) > 0.5 * min(s1 - s0, o1 - o0):
                    seen.column.add(fmt)
        return seen

    def _place(self, sel: Selection, text: str, layout: Place | str | None, allow_overflow: bool,
               preferred_font: str | None, style: dict | None) -> tuple[EditOutcome, Layout]:
        """Check an edit, and the layout it is made with: the one asked for, or
        what the box and the alignment asked for come to (``placing.Place``).

        Left to itself, only a number chooses: words start where the lines around
        them do. A number in a column of figures keeps its right end, if that
        moves nothing but a sign before it ("@", "¥"). Any other grows to the
        right when no text, rule, cell or picture is in the way there, else to
        the left. Other text is moved only when neither side is free: what
        follows first, then what comes before."""
        place = Place.of(layout)
        asked = TextStyle.of(style)

        def check(lay: Layout) -> EditOutcome:
            return self.editor.replace(sel.anchor, text, lay, allow_overflow, dry_run=True,
                                       preferred_font=preferred_font, style=asked)

        if place.layout is not None:
            return check(Layout(place.layout)), Layout(place.layout)
        if asked.box_width_pt is not None or asked.moved:
            return check(Layout(place.box)), Layout(place.box)
        first = check(Layout.ALIGN_LEFT)
        if not place.automatic and first.status in (EditStatus.OK, EditStatus.OVERFLOW):
            longer = first.width_delta_pt > OVERFLOW_TOLERANCE_PT / 10
            if longer or place.align is not None:
                return self._first_that_fits(sel, check, place.candidates(longer))
        if first.status not in (EditStatus.OK, EditStatus.OVERFLOW):
            return first, Layout.ALIGN_LEFT
        glyphs = self.editor.glyphs_of(sel.anchor)
        frame = Frame.of(glyphs[0]) if glyphs else None
        if frame is not None and first.status == EditStatus.OVERFLOW and first.in_cell:
            # no room to the right in its table cell: text in the middle of it, or at its right, stays there
            side = self._side_in_cell(sel.page, glyphs, frame)
            if side is not None and (kept := check(side)).status == EditStatus.OK and not kept.pushed_pt:
                return kept, side
        run = self.editor.run_of(sel.page, sel.op)
        if frame is None or run is None or not any(c.isdigit() for c in sel.text):
            return first, Layout.ALIGN_LEFT
        k = run.starts[sel.op] + sel.start
        before, after = run.text[:k], run.text[k + len(sel.text):]
        keep_end = Layout.ALIGN_RIGHT if sel.kind != "number" or None in (decimal_at(sel.text), decimal_at(text)) \
            else Layout.ALIGN_DECIMAL
        other = check(keep_end)

        def fits(out: EditOutcome) -> bool:
            return (out.status == EditStatus.OK and out.overflow_pt <= OVERFLOW_TOLERANCE_PT
                    and not self._crosses(sel.page, glyphs, frame, out))

        left = fits(other)
        alone = left and (other.pushed_pt == 0 or is_amount_sign(before, ""))
        if alone and is_amount_sign(before, after) and self._in_column(sel.page, run, frame):
            return other, keep_end
        goes_on = bool(after.strip()) and not is_amount_sign("", after)  # a sentence moves on after it
        right = fits(first)
        if right and (goes_on or not first.pushed_pt):
            return first, Layout.ALIGN_LEFT
        if alone or left and sel.kind == "number" and not right:
            return other, keep_end
        return first, Layout.ALIGN_LEFT

    def _first_that_fits(self, sel: Selection, check, layouts: list[str]) -> tuple[EditOutcome, Layout]:
        tried = None
        glyphs = self.editor.glyphs_of(sel.anchor)
        frame = (Frame.of(glyphs[0]) if glyphs else None) or Frame()
        for lay in map(Layout, layouts):
            out = check(lay)
            if tried is None:
                tried = out, lay
            if len(layouts) == 1 or (out.status == EditStatus.OK and out.overflow_pt <= OVERFLOW_TOLERANCE_PT
                                     and not self._crosses(sel.page, glyphs, frame, out)):
                return out, lay
        return tried

    def _crosses(self, pno: int, glyphs, frame: Frame, out: EditOutcome) -> bool:
        """Whether an edit carries text over an edge drawn on the page beside it:
        a table rule, the side of a cell, a picture."""
        if out.rect_mu is None:
            return True
        old = [frame.rect(g.bbox) for g in glyphs]
        s0, s1, em = min(b[0] for b in old), max(b[2] for b in old), frame.em(glyphs[0])
        base, (near, far) = frame.base(glyphs[0]), frame.band
        new = frame.rect(out.rect_mu)
        lo, hi = new[0] + 0.12 * em, new[2] - 0.12 * em  # (the area has a margin)
        for box in self.editor.drawn(pno):
            b = frame.rect(box)
            if b[1] < base + (far - 0.1) * em and b[3] > base + (near + 0.1) * em:
                if any(s1 - 0.1 * em <= e < hi or lo < e <= s0 + 0.1 * em for e in (b[0], b[2])):
                    return True
        return False

    def _side_in_cell(self, pno: int, glyphs, frame: Frame) -> Layout | None:
        """How text that is alone in the width of its table cell is set there, if not to the left."""
        old = [frame.rect(g.bbox) for g in glyphs]
        box = min(b[0] for b in old), min(b[1] for b in old), max(b[2] for b in old), max(b[3] for b in old)
        cell, em = self.editor.cell_around(pno, box, frame), frame.em(glyphs[0])
        if cell is None:
            return None
        left, right = box[0] - cell[0], cell[2] - box[2]
        if abs(left - right) < 0.3 * em:
            return Layout.ALIGN_CENTER
        return Layout.ALIGN_RIGHT if right < left else None

    def _in_column(self, pno: int, run, frame: Frame) -> bool:
        """Whether a line ends where other figures do, in a column set to the right."""
        def ends(r) -> tuple[float, float, float, float] | None:
            inked = [g for g in r.glyphs if not g.char.isspace() and g.painted]
            if not inked or not frame.same(inked[0]):
                return None
            b = [frame.rect(g.bbox) for g in inked]
            return min(v[0] for v in b), max(v[2] for v in b), frame.base(inked[0]), frame.em(inked[0])

        mine = ends(run)
        if mine is None:
            return False
        near = 0.15 * mine[3]
        starts = stops = 0
        for r in self.editor.runs(pno):
            if r is run or not any(c.isdigit() for c in r.text):
                continue
            e = ends(r)
            if e is None or abs(e[2] - mine[2]) < 0.5 * mine[3]:
                continue
            stops += abs(e[1] - mine[1]) <= near
            starts += abs(e[0] - mine[0]) <= near
        return stops > 0 and stops >= starts

    def preview(self, sel: Selection, new_text: str, layout: Place | str | None, scale: float, out_dir: Path,
                allow_overflow: bool = False, preferred_font: str | None = None,
                style: dict | None = None) -> dict:
        """Render the selection's line area with the edit applied, without keeping it."""
        with self._open():
            text, (_, suggested) = new_text, self._suggest(sel, new_text)
            refused = self._refuse_hidden(sel)
            if refused is not None:
                return dict(refused, text=text)
            pno = sel.page
            xrefs = self.editor.contents(pno)
            saved = {x: self.doc.xref_stream(x) for x in xrefs}
            anchor = sel.anchor
            dry, lay = self._place(sel, text, layout, allow_overflow, preferred_font, style)
            result = dict(self._outcome_dict(dry, text), layout=lay.value, suggested=suggested)
            if dry.status != EditStatus.OK and not (dry.status == EditStatus.OVERFLOW and allow_overflow):
                return result
            sel_mu = pymupdf.Rect(self._user_rect_to_mu(pno, sel.rect))
            area = sel_mu | pymupdf.Rect(dry.rect_mu)
            page = self.doc[pno]
            area = pymupdf.Rect(area.x0 - 2, area.y0 - 2, area.x1 + 2, area.y1 + 2) & (page.rect * page.derotation_matrix)
            try:
                copies = [anchor, *self.editor.twins(anchor)]  # (as committing does it)
                for at in sorted(copies, key=lambda c: (c.op, c.start), reverse=True):
                    self.editor.replace(at, text, lay, allow_overflow=True, preferred_font=preferred_font,
                                        style=TextStyle.of(style))
                page = self.doc[pno]
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=area * page.rotation_matrix, alpha=False)
            finally:
                for x, data in saved.items():
                    self.doc.update_stream(x, data)
                self.editor.invalidate(pno)
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
            f.write_bytes(pix.tobytes("png"))
            result.update(file=str(f), rect=self._rect_to_user(pno, area), w=pix.width, h=pix.height)
            return result

    def _user_rect_to_mu(self, pno, rect):
        x0, y0, x1, y1 = rect
        a = pymupdf.Point(x0, y0) * to_mupdf(self.doc[pno])
        b = pymupdf.Point(x1, y1) * to_mupdf(self.doc[pno])
        return (min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y))

    @staticmethod
    def _outcome_dict(o: EditOutcome, text: str) -> dict:
        return {"status": o.status.value, "detail": o.detail, "text": text,
                "width_delta_pt": round(o.width_delta_pt, 3), "overflow_pt": round(o.overflow_pt, 3),
                "missing": o.missing, "fallback_font": o.fallback_font,
                "substituted": o.substituted, "overflow_axis": o.overflow_axis,
                "room_pt": round(o.room_pt, 3), "lines": o.lines, "pushed_pt": round(o.pushed_pt, 3),
                "in_cell": o.in_cell}

    def commit(self, sel: Selection, new_text: str, layout: Place | str | None = None,
               allow_overflow: bool = False, preferred_font: str | None = None,
               style: dict | None = None) -> tuple[dict, ApplyReport]:
        with self._open():
            text, (kind, suggested) = new_text, self._suggest(sel, new_text)
            refused = self._refuse_hidden(sel)
            if refused is not None:
                return dict(refused, text=text), ApplyReport()
            if style and style.get("align") == Place.of(layout).box:
                style = dict(style, align=None)  # nothing to tell apart
            # Editing text that an earlier edit produced: amend that edit.
            # Not when either changes the size or the place: those are relative to the
            # text they were chosen for, so that edit stays and this one goes on top of it.
            asked = TextStyle.of(style)
            prev = next((r for r in reversed(self.records) if r.enabled and r.page == sel.page and r.op == sel.op
                         and sel.end_op is None and r.start == sel.start
                         and plain_hyphens(r.new_text) == plain_hyphens(sel.text)), None)
            if prev is not None and ("\n" in prev.new_text + text or not TextStyle.of(prev.style).plain
                                     or not asked.plain):
                prev = None
            dry, lay = self._place(sel, text, layout, allow_overflow, preferred_font, style)
            if prev is not None and Place.of(layout).automatic and lay.value != prev.layout:
                # it goes on the way it was made, as long as there is room
                same, _ = self._place(sel, text, prev.layout, allow_overflow, preferred_font, style)
                if same.status == EditStatus.OK and same.overflow_pt <= OVERFLOW_TOLERANCE_PT:
                    dry, lay = same, Layout(prev.layout)
            if dry.status != EditStatus.OK:
                return dict(self._outcome_dict(dry, text), layout=lay.value, suggested=suggested), ApplyReport()
            if asked.plain:
                style = {"push": True} if dry.pushed_pt else None
            # (another layout keeps another side of the text as it is now, not of the original)
            if prev is not None and lay.value == prev.layout:
                # applied to the original text, where it may need room it has here
                style = {"push": True} if asked.push or prev.style else None
                new = replace(prev, new_text=text, layout=lay.value, allow_overflow=allow_overflow, style=style,
                              preferred_font=preferred_font, timestamp=_now())
                cmd = _Cmd("replace", prev, new)
            else:
                new = EditRecord(uuid.uuid4().hex[:12], _now(), sel.page, sel.op, sel.start, sel.end,
                                 sel.text, text, lay.value, allow_overflow, True, kind,
                                 preferred_font=preferred_font, style=style, end_op=sel.end_op, also=self._also(sel))
                cmd = _Cmd("add", None, new)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({sel.page})
            out = dict(self._outcome_dict(dry, text), layout=lay.value, suggested=suggested)
            out["edit_id"] = new.id
            out["status"] = report.statuses.get(new.id, out["status"])
            return out, report

    # ------------------------------------------------------------ added text (ADR 0009)

    def _added_on(self, pno: int) -> list[dict]:
        """The texts added to a page and shown now, with their area (user space)."""
        return [{"edit_id": r.id, "page": pno, "text": r.new_text, "box": r.box,
                 "rect": list(self._rect_to_user(pno, self.areas[r.id]))}
                for r in self.records if r.engine == "insert" and r.page == pno and r.enabled and r.id in self.areas]

    def added_on(self, pno: int) -> list[dict]:
        with self._open():
            return self._added_on(pno)

    def _split_objects(self, pno: int) -> list[dict]:
        """The objects a split picture of the page became (ADR 0015), as they stand now:
        ``edit_id``, ``part`` ("b3" a picture, "r1" a line), ``kind`` and ``rect`` (user space)."""
        out = []
        for r in self.records:
            if r.page != pno or not r.enabled or r.engine != "objects":
                continue
            split = r.raster or {}
            try:
                im = self.page_image(pno, xref=_xref(r))
            except Exception:  # noqa: BLE001 - the picture is gone: nothing to pick
                continue
            inv = ~to_mupdf(self.doc[pno])
            moved, removed = split.get("moved") or {}, set(split.get("removed") or ())

            def at(x: float, y: float, part: str) -> pymupdf.Point:
                dx, dy = moved.get(part) or (0, 0)
                return pymupdf.Point(x, y) * im.to_page * inv + (float(dx), float(dy))

            unit = abs(pymupdf.Point(1, 0) * im.to_page * inv - pymupdf.Point(0, 0) * im.to_page * inv)
            for i, box in enumerate(split.get("blocks", ())):
                part = f"b{i}"
                x0, y0, x1, y1 = (int(v) for v in box)
                if x1 <= x0 or y1 <= y0 or part in removed:
                    continue
                rect = pymupdf.Rect(at(x0, y0, part), at(x1, y1, part)).normalize()
                rect |= at(x1, y0, part)
                rect |= at(x0, y1, part)
                out.append({"edit_id": r.id, "part": part, "kind": "picture", "rect": tuple(rect)})
            for i, (sx, sy, ex, ey, w, *_rgb) in enumerate(split.get("rules", ())):
                part = f"r{i}"
                if part in removed:
                    continue
                pad = max(w * unit / 2, 2.0)  # a thin line is still easy to hit
                rect = pymupdf.Rect(at(sx, sy, part), at(ex, ey, part)).normalize()
                out.append({"edit_id": r.id, "part": part, "kind": "line",
                            "rect": (rect.x0 - pad, rect.y0 - pad, rect.x1 + pad, rect.y1 + pad)})
        return out

    def object_at(self, pno: int, x: float, y: float) -> dict | None:
        """The split object under user-space point (x, y): a line before a picture (lines are
        drawn over them), and the smallest picture first, so one inside another can be picked."""
        if self.is_image:
            return None
        with self._open():
            hits = [o for o in self._split_objects(pno)
                    if o["rect"][0] <= x <= o["rect"][2] and o["rect"][1] <= y <= o["rect"][3]]
        if not hits:
            return None
        area = lambda o: (o["kind"] != "line", (o["rect"][2] - o["rect"][0]) * (o["rect"][3] - o["rect"][1]))  # noqa: E731
        return {**min(hits, key=area), "page": pno}

    def objects_on(self, pno: int) -> list[dict]:
        """Every split object of the page, as ``object_at`` gives them."""
        if self.is_image:
            return []
        with self._open():
            return [{**o, "page": pno} for o in self._split_objects(pno)]

    def object_edit(self, pno: int, edit_id: str, part: str, dx: float = 0.0, dy: float = 0.0,
                    remove: bool = False) -> tuple[dict, ApplyReport]:
        """Move a split object by (dx, dy) in user space, or take it off the page. The split's
        record is replaced, so Undo puts the object back where it was."""
        with self._open():
            prev = next((r for r in self.records if r.id == edit_id and r.page == pno and r.engine == "objects"), None)
            if prev is None or not prev.enabled:
                raise SessionError("not_found", f"no split picture {edit_id!r} on page {pno + 1}")
            split = dict(prev.raster or {})
            kind, index = part[:1], part[1:]
            items = split.get("blocks" if kind == "b" else "rules" if kind == "r" else "", ())
            if not index.isdigit() or int(index) >= len(items) or part in (split.get("removed") or ()):
                raise SessionError("not_found", f"no object {part!r} in this split picture")
            if remove:
                split["removed"] = sorted({*(split.get("removed") or ()), part})
            else:
                if not (math.isfinite(dx) and math.isfinite(dy)) or (dx == 0 and dy == 0):
                    raise SessionError("unsupported", "an object is moved by a finite distance")
                moved = dict(split.get("moved") or {})
                ox, oy = moved.get(part) or (0, 0)
                moved[part] = [round(float(ox) + dx, 3), round(float(oy) + dy, 3)]
                split["moved"] = moved
            new = replace(prev, raster=_plain(split), timestamp=_now())
            cmd = _Cmd("replace", prev, new)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({pno})
            return {"status": "ok", "edit_id": edit_id}, report

    def added_at(self, pno: int, x: float, y: float) -> dict | None:
        """The added text under user-space point (x, y), the topmost first."""
        if self.is_image:
            return None
        with self._open():
            return next((a for a in reversed(self._added_on(pno))
                         if a["rect"][0] <= x <= a["rect"][2] and a["rect"][1] <= y <= a["rect"][3]), None)

    def text_looks(self, pno: int) -> list[dict]:
        """The pieces of text of a native page: box of the letters (user space), baseline
        start, font, size and colour, for a text added beside them."""
        if self.is_image or self.page_is_scan(pno):
            return []
        with self._open():
            m = self.editor.page_model(pno)
            if m.problem:
                return []
            look = {id(g): s for g, s in zip(m.glyphs, m.span_of)}
            out = []
            for run in self.editor.runs(pno):
                inked = [g for g in run.glyphs if g.painted and not g.char.isspace() and not g.wmode]
                if not inked:
                    continue
                _si, font, size, color = look[id(inked[0])]
                base = inked[0].origin
                box = (min(g.bbox[0] for g in inked), base[1] - 0.8 * size, max(g.bbox[2] for g in inked), base[1] + 0.1 * size)
                out.append({"rect": self._rect_to_user(pno, box), "font": font.split("+")[-1], "size": size,
                            "color": [color[0]] * 3 if len(color) == 1 else list(color) if len(color) == 3 else [0.0] * 3,
                            "base": self._rect_to_user(pno, (*base, *base))[:2]})
            return out

    @staticmethod
    def _added_text(text: str) -> str:
        """The characters to draw: blanks a font need not have become plain ones."""
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u3000", "  ")
        text = "".join(" " if c.isspace() and c != "\n" else c for c in text if c == "\n" or c.isprintable() or c.isspace())
        if len(text) > MAX_CHARS:
            raise SessionError("invalid_params", f"an added text holds at most {MAX_CHARS} characters")
        return text.rstrip()

    def _added_check(self, pno: int, box: dict, text: str) -> tuple[AddedText, str]:
        if self.is_image:
            raise SessionError("unsupported", "text can be added to PDF pages only, not to image files yet")
        if not 0 <= pno < self.doc.page_count:
            raise SessionError("invalid_params", f"page {pno} out of range")
        try:
            at = AddedText.of(box)
        except ValueError as e:
            raise SessionError("invalid_params", str(e)) from e
        if self.editor.fallback is None:
            raise SessionError("unsupported", "no fonts are installed to draw the text with")
        return at, self._added_text(text)

    def _draw_added(self, editor: PdfEditor, pno: int, records, under: bytes = b"") -> dict[str, Drawn]:
        """Draw the page's added texts anew; what became of each."""
        out = {}
        for r in records:
            try:
                at = AddedText.of(r.box)
                out[r.id] = d = draw(editor.doc[pno], editor.fallback, at, r.new_text,
                                     self.plugins.get("formula") if at.formula else None)
            except ValueError:  # a damaged project
                out[r.id] = Drawn(EditStatus.CONFLICT.value)
                continue
            if d.status == "ok" and at.hide:
                was = self._hidden.get((id(editor), pno, at.hide)) or hide_picture(
                    editor.doc, pno, at.hide, lambda x, k: editor.keep_key(pno, x, k))
                if was is None:
                    out[r.id] = Drawn(EditStatus.CONFLICT.value, "the picture is no longer there")
                    continue
                self._hidden[(id(editor), pno, at.hide)] = was
                d.area = tuple(pymupdf.Rect(d.area) | pymupdf.Rect(was))
        editor.added.set(pno, b"\n".join([under] * bool(under) + [d.data for d in out.values() if d.data]))
        return out

    def _layout_plugin_dir(self) -> Path | None:
        """Where the layout plugin keeps its model (Windows), if it is installed and on."""
        try:
            plugin = self.plugins.get("layout")
        except Exception:  # noqa: BLE001 - a broken plugin only means no layout model
            return None
        return Path(plugin.model_dir) if plugin is not None and getattr(plugin, "model_dir", None) else None

    def _objects_on(self, editor: PdfEditor, pno: int, im, split: dict) -> bytes:
        """The operators that draw a split picture's objects (ADR 0015): each block a
        picture of its own with its paper transparent, each rule a vector line."""
        from ..document.pdf.added_text import put_xobject
        from ..render.objects import Block, cut, paper_colour

        pixels = im.pixels
        paper = paper_colour(pixels)
        inv = ~to_mupdf(editor.doc[pno])  # page space -> the content's own

        def at(x: float, y: float) -> pymupdf.Point:
            return pymupdf.Point(x, y) * im.to_page * inv

        def n(v: float) -> str:
            return f"{v:.3f}".rstrip("0").rstrip(".")

        moved, removed = split.get("moved") or {}, set(split.get("removed") or ())

        def by(part: str) -> pymupdf.Point:  # how far the user moved this object (user space)
            dx, dy = moved.get(part) or (0, 0)
            return pymupdf.Point(float(dx), float(dy))

        ops = []
        for i, box in enumerate(split.get("blocks", ())):
            x0, y0, x1, y1 = (int(v) for v in box)
            if x1 <= x0 or y1 <= y0 or f"b{i}" in removed:
                continue
            rgb, alpha = cut(pixels, Block((x0, y0, x1, y1)), paper)
            xref = self._object_image(editor.doc, rgb, alpha, im.jpeg)
            name = f"RgOb{xref}"
            put_xobject(editor.doc, pno, name, xref, lambda h, k: editor.keep_key(pno, h, k))
            d = by(f"b{i}")
            tl, tr, bl = at(x0, y0) + d, at(x1, y0) + d, at(x0, y1) + d
            m = (tr.x - tl.x, tr.y - tl.y, tl.x - bl.x, tl.y - bl.y, bl.x, bl.y)
            ops.append(f"q {' '.join(n(v) for v in m)} cm /{name} Do Q")
        unit = abs(at(1, 0) - at(0, 0))  # points per pixel
        for i, (sx, sy, ex, ey, w, r, g, b) in enumerate(split.get("rules", ())):
            if f"r{i}" in removed:
                continue
            d = by(f"r{i}")
            s, e = at(sx, sy) + d, at(ex, ey) + d
            ops.append(f"q {n(r)} {n(g)} {n(b)} RG {n(w * unit)} w 0 J {n(s.x)} {n(s.y)} m {n(e.x)} {n(e.y)} l S Q")
        return "\n".join(ops).encode("ascii")

    def _apply_drops(self, editor: PdfEditor, pno: int) -> dict[str, str]:
        """Annotations taken off the page and forms made to draw nothing (``session.clipboard``)."""
        from .clipboard import drop_objects, hide_lines

        statuses = {}
        for r in self.records:
            if r.page != pno or not r.enabled or r.engine != "drop" or self.is_image:
                continue
            raster = r.raster or {}
            n = drop_objects(editor.doc, pno, raster.get("annots", ()), raster.get("forms", ()),
                             lambda x, k: editor.keep_key(pno, x, k), self.__dict__.setdefault("_empty_forms", {}))
            if raster.get("lines"):  # the lines and shapes wholly in the part draw nothing
                try:
                    n += hide_lines(editor.doc, pno, pymupdf.Rect(raster["lines"]), lambda x: editor.keep_stream(pno, x),
                                    only=raster.get("shapes"))
                except (TypeError, ValueError):
                    pass
            editor.invalidate(pno)
            statuses[r.id] = EditStatus.OK.value if n else EditStatus.CONFLICT.value
            if editor is self.editor and n and raster.get("rect"):
                self.areas[r.id] = tuple(raster["rect"])
        return statuses

    def _pastes_on(self, editor: PdfEditor, pno: int, statuses: dict) -> bytes:
        """The operators that draw the parts pasted on the page (``session.clipboard``):
        each an image with its paper transparent, over the page's own content."""
        from ..document.pdf.added_text import put_xobject
        from ..render.objects import Block, cut, paper_colour
        from .clipboard import unpng

        inv = ~to_mupdf(editor.doc[pno])  # page space -> the content's own

        def n(v: float) -> str:
            return f"{v:.3f}".rstrip("0").rstrip(".")

        def form(part: dict) -> str | None:
            """The operators that draw a pasted PDF part (a form), or None when it cannot be read."""
            try:
                xref = self._pasted_form(editor.doc, part["pdf"])
                mx = [float(v) for v in part["matrix"]]
                cx0, cy0, cx1, cy1 = (float(v) for v in part["clip"])
            except (KeyError, TypeError, ValueError, RuntimeError):
                return None
            name = f"RgPf{xref}"
            put_xobject(editor.doc, pno, name, xref, lambda hold, k: editor.keep_key(pno, hold, k))
            return (f"q {' '.join(f'{v:.6f}'.rstrip('0').rstrip('.') for v in mx)} cm "
                    f"{n(cx0)} {n(cy0)} {n(cx1 - cx0)} {n(cy1 - cy0)} re W n /{name} Do Q")

        ops = []
        for r in self.records:
            if r.page != pno or not r.enabled or r.engine not in ("paste", "raster"):
                continue
            for key in ("hidden", "over"):  # what goes over a part pasted as pixels (its invisible text,
                part = (r.raster or {}).get(key)  # or all that is drawn over a scan): whatever the picture's status
                op = form(part) if part else None
                if op:
                    ops.append(op)
            if r.engine != "paste":
                continue
            if "pdf" in (r.raster or {}):  # the part's own text, lines and pictures, in a form
                op = form(r.raster)
                try:
                    x0, y0, x1, y1 = r.raster["rect"]
                except (KeyError, TypeError, ValueError):
                    op = None
                if op is None:
                    statuses[r.id] = EditStatus.CONFLICT.value
                    continue
                ops.append(op)
                statuses[r.id] = EditStatus.OK.value
                if editor is self.editor:
                    self.areas[r.id] = (x0, y0, x1, y1)
                continue
            try:
                pixels = unpng((r.raster or {})["png"])
                x0, y0, x1, y1 = (r.raster or {})["rect"]
            except (KeyError, TypeError, ValueError):
                statuses[r.id] = EditStatus.CONFLICT.value
                continue
            h, w = pixels.shape[:2]
            rgb, alpha = cut(pixels, Block((0, 0, w, h)), paper_colour(pixels))
            xref = self._object_image(editor.doc, rgb, alpha, False)
            name = f"RgPs{xref}"
            put_xobject(editor.doc, pno, name, xref, lambda hold, k: editor.keep_key(pno, hold, k))
            # the picture stands upright as the page is shown: its corners there, back to the content's space
            page = editor.doc[pno]
            seen = pymupdf.Rect(pymupdf.Rect(x0, y0, x1, y1) * page.rotation_matrix).normalize()
            tl, tr, bl = (pymupdf.Point(x, y) * page.derotation_matrix * inv
                          for x, y in ((seen.x0, seen.y0), (seen.x1, seen.y0), (seen.x0, seen.y1)))
            m = (tr.x - tl.x, tr.y - tl.y, tl.x - bl.x, tl.y - bl.y, bl.x, bl.y)
            ops.append(f"q {' '.join(n(v) for v in m)} cm /{name} Do Q")
            statuses[r.id] = EditStatus.OK.value
            if editor is self.editor:
                self.areas[r.id] = (x0, y0, x1, y1)
        return ("\n" + "\n".join(ops)).encode("ascii") if ops else b""  # after a split picture's objects

    def _pasted_form(self, doc: pymupdf.Document, data: str) -> int:
        """A form in ``doc`` that draws the page of a pasted PDF (base64); the same in the
        same document reuses the one made before, so replaying adds nothing."""
        import base64

        from pymupdf import mupdf

        key = (id(doc), hashlib.sha1(data.encode("ascii")).hexdigest())
        cache = self.__dict__.setdefault("_pasted_forms", {})
        if key not in cache:
            with pymupdf.open("pdf", base64.b64decode(data, validate=True)) as part:
                if part.page_count != 1:
                    raise ValueError("a pasted part that cannot be read")
                out = pymupdf._as_pdf_document(doc)
                obj = pymupdf.JM_xobject_from_page(out, part[0], 0, mupdf.PdfGraftMap(out))
                cache[key] = mupdf.pdf_to_num(obj)
        return cache[key]

    def _object_image(self, doc: pymupdf.Document, rgb, alpha, jpeg: bool) -> int:
        """An image object (with its soft mask) for one block, JPEG when the scan was;
        the same pixels in the same document reuse the one made before, so replaying adds
        nothing."""
        import cv2

        key = (id(doc), jpeg, hashlib.sha1(rgb.tobytes() + alpha.tobytes() + repr(rgb.shape).encode()).hexdigest())
        cache = self.__dict__.setdefault("_object_xrefs", {})
        if key in cache:
            return cache[key]
        h, w = alpha.shape
        mask = doc.get_new_xref()
        doc.update_object(mask, f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
                                f"/ColorSpace /DeviceGray /BitsPerComponent 8 >>")
        doc.update_stream(mask, alpha.tobytes(), compress=True)
        xref = doc.get_new_xref()
        head = (f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
                f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /SMask {mask} 0 R")
        ok, buf = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90]) \
            if jpeg else (False, None)
        if ok:
            from ..document.raster import _put_stored

            _put_stored(doc, xref, head + " /Filter /DCTDecode >>", buf.tobytes())
        else:
            doc.update_object(xref, head + " >>")
            doc.update_stream(xref, rgb.tobytes(), compress=True)
        cache[key] = xref
        return xref

    def _apply_added(self, editor: PdfEditor, pno: int, under: bytes = b"") -> dict[str, str]:
        """The page's added texts, drawn over ``under`` (a split picture's objects)."""
        recs = [r for r in self.records if r.page == pno and r.enabled and r.engine == "insert"]
        self._hidden = {k: v for k, v in self._hidden.items() if k[:2] != (id(editor), pno)}  # (the page was restored)
        if not recs or self.is_image or editor.fallback is None:
            if under:
                editor.added.set(pno, under)
            return {r.id: EditStatus.CONFLICT.value for r in recs}
        drawn = self._draw_added(editor, pno, recs, under)
        if editor is self.editor:
            for k, d in drawn.items():
                self._added_plain[k] = d.plain
                if d.area:
                    self.areas[k] = d.area
                else:
                    self.areas.pop(k, None)
        return {k: d.status for k, d in drawn.items()}

    @staticmethod
    def _drawn_dict(d: Drawn, text: str) -> dict:
        return {"status": d.status, "detail": d.detail, "text": text, "font": d.font, "missing": list(d.missing),
                "lines": d.lines, "latex": d.latex}

    def _show_picture(self, pno: int, xref: int) -> None:
        """Undo ``hide_picture`` for one picture of the page."""
        if self._hidden.pop((id(self.editor), pno, xref), None) is None:
            return
        for (holder, key), (kind, value) in list(self.editor._keys.get(pno, {}).items()):
            if kind == "xref" and int(value.split()[0]) == xref:
                self.doc.xref_set_key(holder, key, value)
                del self.editor._keys[pno][(holder, key)]

    def formula_for_picture(self, pno: int, quad_user, text: str) -> dict:
        """A formula to take the place of a picture that shows one line, read as ``text``:
        a draft of its source, where it stands and how large. SessionError says why not."""
        plugin = self.plugins.get("formula")
        if plugin is None:
            raise SessionError("unsupported", "the formula plugin is not installed, or is turned off")
        if self.is_image or self.page_is_scan(pno):
            raise SessionError("unsupported", "only a picture of its own can be replaced by a formula")
        from ..plugins import FormulaError

        xref = self.picture_at(pno, quad_user)
        with self._open(), self._own_content(pno):
            shown = [i for i in self.doc[pno].get_image_info(xrefs=True) if i["xref"] == xref]
            if len(shown) != 1 or picture_name(self.doc, pno, xref) is None:
                raise SessionError("unsupported", "only a picture of its own can be replaced by a formula")
            pic = pymupdf.Rect(shown[0]["bbox"])
            line = pymupdf.Rect(self._user_rect_to_mu(pno, (min(p[0] for p in quad_user), min(p[1] for p in quad_user),
                                                            max(p[0] for p in quad_user), max(p[1] for p in quad_user))))
            if line.height < 0.4 * pic.height or line.width < 0.5 * pic.width:
                raise SessionError("unsupported", "only a picture that shows a single formula can be replaced by one")
            if self.doc[pno].rotation:
                raise SessionError("unsupported", "a picture on a turned page cannot be replaced by a formula yet")
            source, notation = plugin.guess(text)
            size = line.height / 0.95
            up = 0.75
            try:
                d = plugin.draw(source, notation)
                size = min(1.5 * size, max(0.6 * size, line.width / d.width))
                up = line.height - d.descent * size if d.descent * size < 0.5 * line.height else d.ascent * size
            except FormulaError:  # a draft to be put right first
                up = 0.75 * line.height
            x, y, _, _ = self._rect_to_user(pno, (line.x0, line.y0 + up, line.x0, line.y0 + up))
            return {"text": source, "box": AddedText(round(x, 2), round(y, 2), round(size * 2) / 2, formula=notation,
                                                     hide=xref).plain(), "rect": self._rect_to_user(pno, pic)}

    def insert_preview(self, pno: int, box: dict, text: str, scale: float, out_dir: Path,
                       edit_id: str | None = None) -> dict:
        """Render the area of a text to add (or of ``edit_id`` changed), without keeping it."""
        at, text = self._added_check(pno, box, text)
        with self._open():
            now = [r for r in self.records if r.page == pno and r.enabled and r.engine == "insert"]
            new = EditRecord("preview", "", pno, -1, 0, 0, "", text, Layout.ALIGN_LEFT.value, engine="insert",
                             box=at.plain())
            try:
                d = self._draw_added(self.editor, pno, [*(r for r in now if r.id != edit_id), new])["preview"]
                res = self._drawn_dict(d, text)
                if d.status != "ok":
                    return res
                page = self.doc[pno]
                area = pymupdf.Rect(d.area)
                sheet = page.rect * page.derotation_matrix
                res["off_page"] = not (sheet + (-1, -1, 1, 1)).contains(area)
                if edit_id in self.areas:
                    area |= pymupdf.Rect(self.areas[edit_id])
                area = (area + (-2, -2, 2, 2)) & (page.rect * page.derotation_matrix)
                if area.is_empty:
                    return res
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=area * page.rotation_matrix, alpha=False)
            finally:
                if at.hide and not any((r.box or {}).get("hide") == at.hide for r in now):
                    self._show_picture(pno, at.hide)
                self._draw_added(self.editor, pno, now)
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
            f.write_bytes(pix.tobytes("png"))
            if at.formula:
                alone = out_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
                alone.write_bytes(formula_image(self.plugins.get("formula"), at, text))
                res["formula_file"] = str(alone)
            return dict(res, file=str(f), rect=self._rect_to_user(pno, area), w=pix.width, h=pix.height,
                        text_rect=self._rect_to_user(pno, d.area))

    def insert_commit(self, pno: int, box: dict, text: str, edit_id: str | None = None,
                      whole_page: bool = False) -> tuple[dict, ApplyReport]:
        """Add a text, or change the added text ``edit_id``; ``whole_page``: the other added
        texts of the page take its font too (those the font cannot draw keep theirs). One
        edit either way, undone at once."""
        at, text = self._added_check(pno, box, text)
        if not text.strip():
            raise SessionError("invalid_params", "there is no text to add")
        with self._open():
            prev = None
            if edit_id is not None:
                prev = next((r for r in self.records if r.id == edit_id and r.engine == "insert" and r.page == pno), None)
                if prev is None:
                    raise SessionError("not_found", f"unknown edit {edit_id}")
            d = draw(self.doc[pno], self.editor.fallback, at, text, self.plugins.get("formula") if at.formula else None)
            if d.status != "ok":
                return self._drawn_dict(d, text), ApplyReport()
            if prev is not None:
                new = replace(prev, new_text=text, box=at.plain(), timestamp=_now(), enabled=True)
                cmd = _Cmd("replace", prev, new)
            else:
                new = EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, 0, "", text, Layout.ALIGN_LEFT.value,
                                 engine="insert", box=at.plain())
                cmd = _Cmd("add", None, new)
            restyled = 0
            if whole_page and prev is not None and not at.formula:
                befores, afters = [prev], [new]
                for r in self.records:
                    if r.page != pno or r.engine != "insert" or not r.enabled or r.id == prev.id:
                        continue
                    other = AddedText.of(r.box)
                    if other.formula or other.font == at.font:
                        continue
                    moved = replace(other, font=at.font)
                    got = draw(self.doc[pno], self.editor.fallback, moved, r.new_text)
                    if got.status != "ok" or got.font != at.font:
                        continue  # the font lacks some of its letters (another would stand in): it keeps its own
                    befores.append(r)
                    afters.append(replace(r, box=moved.plain(), timestamp=_now()))
                restyled = len(afters) - 1
                if restyled:
                    cmd = _Cmd("many", None, None, afters, befores)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({pno})
            return dict(self._drawn_dict(d, text), status=report.statuses.get(new.id, "ok"), edit_id=new.id,
                        restyled=restyled), report

    # ------------------------------------------------------------ history

    def _do(self, cmd: _Cmd) -> None:
        if cmd.kind == "batch":
            self.records.extend(cmd.batch)
            return
        if cmd.kind == "many":
            new = {r.id: r for r in cmd.batch}
            self.records = [new.get(r.id, r) for r in self.records]
            return
        if cmd.kind == "add":
            self.records.append(cmd.after)
        else:
            i = next(i for i, r in enumerate(self.records) if r.id == cmd.before.id)
            self.records[i] = cmd.after

    def _undo_cmd(self, cmd: _Cmd) -> None:
        if cmd.kind == "batch":
            ids = {r.id for r in cmd.batch}
            self.records = [r for r in self.records if r.id not in ids]
            return
        if cmd.kind == "many":
            old = {r.id: r for r in cmd.befores}
            self.records = [old.get(r.id, r) for r in self.records]
            return
        if cmd.kind == "add":
            self.records = [r for r in self.records if r.id != cmd.after.id]
        else:
            i = next(i for i, r in enumerate(self.records) if r.id == cmd.after.id)
            self.records[i] = cmd.before

    def undo(self) -> ApplyReport:
        with self._open():
            if not self._undo:
                return ApplyReport()
            cmd = self._undo.pop()
            self._undo_cmd(cmd)
            self._redo.append(cmd)
            return self._replay(self._cmd_pages(cmd))

    def redo(self) -> ApplyReport:
        with self._open():
            if not self._redo:
                return ApplyReport()
            cmd = self._redo.pop()
            self._do(cmd)
            self._undo.append(cmd)
            return self._replay(self._cmd_pages(cmd))

    @staticmethod
    def _cmd_pages(cmd: _Cmd) -> set[int]:
        if cmd.kind in ("batch", "many"):
            return {r.page for r in cmd.batch}
        return {(cmd.after or cmd.before).page}

    # ------------------------------------------------------------ send behind text

    def _covers(self, pno: int) -> list:
        """The page's drawings that hide text (zorder covers), kept per page revision."""
        from ..document.pdf import zorder

        rev = self.page_rev.get(pno, 0)
        hit = self._cover_cache.get(pno)
        if hit is None or hit[0] != rev:
            self.editor.prepare(pno)
            with self._own_content(pno):
                hit = (rev, zorder.find_covers(self.doc, pno))
            self._cover_cache[pno] = hit
        return hit[1]

    def _cover_dict(self, pno: int, c) -> dict:
        text = pymupdf.Rect(c.char_rects[0])
        for r in c.char_rects[1:]:
            text |= r
        return {"target": json.dumps(c.target, separators=(",", ":")), "kind": c.kind,
                "colour": list(c.colour) if c.colour else None, "rect": self._rect_to_user(pno, c.area),
                "text_rect": self._rect_to_user(pno, text), "text": c.text, "movable": not c.reason,
                "reason": c.reason, "notes": list(dict.fromkeys(c.notes))}

    @staticmethod
    def _target(target) -> dict:
        if isinstance(target, dict):
            return target
        try:
            t = json.loads(target)
        except (TypeError, ValueError, RecursionError) as e:
            raise SessionError("invalid_params", "target is not one that covers_at gave") from e
        if not isinstance(t, dict):
            raise SessionError("invalid_params", "target is not one that covers_at gave")
        return t

    def covers_on(self, pno: int) -> list[dict]:
        """Every drawing on the page that hides text (images, shapes and lines in
        drawing order, then annotations), as ``covers_at`` gives them."""
        if self.is_image:
            return []
        with self._open():
            if not 0 <= pno < self.doc.page_count:
                raise SessionError("invalid_params", f"page {pno} out of range")
            return [self._cover_dict(pno, c) for c in self._covers(pno)]

    def covers_at(self, pno: int, x: float, y: float) -> list[dict]:
        """Drawings (an image, or an opaque shape) drawn after the text under
        user-space point (x, y) and hiding it, each with what ``send_behind``
        needs and, if it cannot be moved, why."""
        if self.is_image:
            return []
        with self._open():
            if not 0 <= pno < self.doc.page_count:
                raise SessionError("invalid_params", f"page {pno} out of range")
            pt = pymupdf.Point(*self._to_mu(pno, x, y))
            return [self._cover_dict(pno, c) for c in self._covers(pno)
                    if any(pt in pymupdf.Rect(r) + (-1, -1, 1, 1) for r in c.char_rects)]

    def send_behind_preview(self, pno: int, target, scale: float, out_dir: Path) -> dict:
        """Render the area a send_behind edit would change, without keeping it."""
        from ..document.pdf import zorder

        t = self._target(target)
        with self._open():
            if not 0 <= pno < self.doc.page_count:
                raise SessionError("invalid_params", f"page {pno} out of range")
            saved: dict[int, bytes] = {}
            keys: dict[tuple[int, str], tuple[str, str]] = {}
            try:
                with self._own_content(pno):
                    o = zorder.send_behind(
                        self.doc, pno, t, keep=lambda x: saved.setdefault(x, self.doc.xref_stream(x)),
                        keep_key=lambda x, k: keys.setdefault((x, k), self.doc.xref_get_key(x, k)))
                if o.status != "ok":
                    return {"status": o.status, "detail": o.detail}
                page = self.doc[pno]
                area = (pymupdf.Rect(o.area) + (-2, -2, 2, 2)) & (page.rect * page.derotation_matrix)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=area * page.rotation_matrix, alpha=False)
            finally:
                for x, data in saved.items():
                    self.doc.update_stream(x, data)
                for (x, k), (kt, kv) in keys.items():
                    self.doc.xref_set_key(x, k, "null" if kt == "null" else kv)
                self.editor.invalidate(pno)
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
            f.write_bytes(pix.tobytes("png"))
            return {"status": "ok", "detail": "", "file": str(f), "rect": self._rect_to_user(pno, area),
                    "w": pix.width, "h": pix.height}

    def send_behind(self, pno: int, target) -> tuple[dict, ApplyReport]:
        """Move a drawing that hides text behind that text, as an edit of its own."""
        from ..document.pdf import zorder

        t = self._target(target)
        with self._open():
            if not 0 <= pno < self.doc.page_count:
                raise SessionError("invalid_params", f"page {pno} out of range")
            c = zorder.match(self._covers(pno), t)
            if c is None:
                return {"status": "conflict", "detail": "the drawing is not on the page, or hides no text now",
                        "edit_id": None}, ApplyReport()
            if c.reason:
                return {"status": "unsupported", "detail": c.reason, "edit_id": None}, ApplyReport()
            rec = EditRecord(uuid.uuid4().hex[:12], _now(), pno, -1, 0, 0, c.text, c.text,
                             Layout.ALIGN_LEFT.value, False, True, c.kind, engine="send_behind",
                             target=dict(c.target, colour=list(c.colour) if c.colour else None))
            cmd = _Cmd("add", None, rec)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({pno})
            status = report.statuses.get(rec.id, "ok")
            return {"status": status, "detail": "" if status == "ok" else "the move could not be replayed",
                    "edit_id": rec.id}, report

    # ------------------------------------------------------------ search and replace (phase 7)

    def find(self, query: str, case_sensitive: bool = False, pages: list[int] | None = None,
             limit: int = 2000, cancelled=None, regex: bool = False,
             replacement: str | None = None, convert: str | None = None) -> tuple[list[Match], bool]:
        """Native text only (plan section 12). A match lies inside one run of
        text-show operators that go on from each other (``editor.Run``); text that
        is further apart is not found as one (same limit as editing).

        With ``regex`` the query is a regular expression (``text.pattern``);
        matches of no characters are skipped. A ``replacement`` template is then
        expanded for each match (``Match.replacement``), its groups taken from
        the original text. An invalid pattern or template raises SessionError
        ``invalid_params``, and so does a pattern that runs longer than
        ``regex_worker.TIMEOUT_S`` (the search runs in a child process).

        ``convert`` (a mode of ``text.conversion``) finds what that conversion
        between Traditional and Simplified would change instead of ``query``,
        each match with its new form in ``Match.replacement``."""
        from ..document.pdf.editor import SUBSET_TAG
        from ..text import conversion, regex_worker
        from ..text.normalize import for_matching
        from ..text.pattern import PatternError, check_template, compile_pattern, expand_spans

        if not query and not convert:
            return [], False
        if convert:
            regex = False
        if regex:  # checked first, so an image document reports a bad pattern too
            try:
                rx = compile_pattern(query, case_sensitive)
                if replacement is not None:
                    check_template(replacement, rx)
            except PatternError as e:
                raise SessionError("invalid_params", str(e)) from None
        if self.is_image:
            return [], False
        q = None if regex else for_matching(query, case_sensitive)

        out: list[Match] = []
        copies: dict[tuple, list] = {}  # what was found where: text drawn twice is one match
        with self._open():
            # the runs to search, in page order: (page, model, run, its text)
            todo = []
            for pno in (pages if pages is not None else range(self.doc.page_count)):
                if cancelled and cancelled():
                    break
                m = self.editor.page_model(pno)
                if m.problem:
                    continue
                todo += [(pno, m, run, run.text) for run in self.editor.runs(pno)]
            if regex:
                # in a child process with a time limit: a pattern that backtracks
                # without end must not freeze the core
                try:
                    found, truncated = regex_worker.search(
                        rx.pattern, rx.flags, [for_matching(t, True) for *_, t in todo], limit, cancelled=cancelled)
                except regex_worker.RegexTimeout:
                    raise SessionError("invalid_params", "the regular expression takes too long on this document; "
                                       "make it more specific") from None
                except regex_worker.RegexCancelled:
                    return [], False
                except ValueError as e:
                    raise SessionError("invalid_params", f"invalid regular expression: {e}") from None
                hits = [(i, spans[0][0], spans[0][1],
                         expand_spans(replacement, rx, spans, todo[i][3]) if replacement is not None else None)
                        for i, spans in found]
            elif convert:
                hits = [(i, *c) for i, (*_, text) in enumerate(todo) for c in conversion.changes(text, convert)]
                truncated = False
            else:
                hits, truncated = [], False
                for i, (*_, text) in enumerate(todo):
                    norm = for_matching(text, case_sensitive)
                    k = norm.find(q)
                    while k >= 0:
                        hits.append((i, k, k + len(q), None))
                        k = norm.find(q, k + max(1, len(q)))
            for i, a, b, new in hits:
                pno, m, run, text = todo[i]
                glyphs = run.glyphs[a:b]
                at = self.editor.anchor_in(pno, run, a, b)
                op = m.ops[at.op]
                rect = (min(g.bbox[0] for g in glyphs), min(g.bbox[1] for g in glyphs),
                        max(g.bbox[2] for g in glyphs), max(g.bbox[3] for g in glyphs))
                codec = self.editor.codec_for(pno, op)
                hidden = self._hidden_reason(pno, glyphs)
                inked = [g for g in glyphs if not g.char.isspace()]
                seen = copies.setdefault((pno, text[a:b]), [])
                same = next((c for c in seen if inked and same_place(c[0], inked, m.size_of(inked[0]))), None)
                if same is not None and (same[1] or not inked[0].painted):
                    continue
                sel = Selection(pno, at.op, at.start, at.end, text[a:b], "text",
                                self._rect_to_user(pno, rect), SUBSET_TAG.sub("", codec.base_font),
                                m.size_of(inked[0]) if inked else op.state.size, codec.program_kind != "",
                                not hidden, hidden,
                                end_op=at.end_op)
                if same is not None:  # the copy that shows stands for the one that does not
                    out[same[2]] = Match(sel, text, new, a)
                    same[1] = True
                    continue
                seen.append([inked, bool(inked and inked[0].painted), len(out)])
                out.append(Match(sel, text, new, a))
                if len(out) >= limit:
                    return out, True
        return out, truncated

    def replace_all(self, selections: list[Selection], new_text: str, layout: str | None = None,
                    allow_overflow: bool = False, dry_run: bool = False,
                    preferred_font: str | None = None,
                    texts: list[str] | None = None, progress=None) -> tuple[list[dict], ApplyReport]:
        """Batch replace (plan section 12, with batch preview). ``dry_run`` checks
        every match without changing anything; otherwise the ones that pass are
        applied together as one undo step. ``texts`` gives each selection its own
        new text (a regex replacement expanded per match) instead of ``new_text``.
        ``progress(done, total)`` hears of each match checked, and then, up to twice as
        many, of the edits made; it may raise to stop while nothing has changed yet
        (``done`` below the number of matches)."""
        if texts is not None and len(texts) != len(selections):
            raise SessionError("invalid_params", "texts must give one new text per selection")

        def new_for(k: int) -> str:
            return texts[k] if texts is not None else new_text

        results, ok = [], []
        with self._open():
            # from the end of the page: an edit moves only the anchors after it (a match
            # may reach into the operator the next one starts in)
            def place(k: int):
                return selections[k].page, -selections[k].op, -selections[k].start

            order = sorted(range(len(selections)), key=place)
            checks: dict[int, dict] = {}
            count = len(selections)
            for n, k in enumerate(order):
                if progress is not None:
                    progress(n, count if dry_run else 2 * count)
                sel = selections[k]
                refused = self._refuse_hidden(sel)
                if refused is not None:
                    checks[k] = dict(refused, text=new_for(k))
                    continue
                lay = Layout(layout or sel.default_layout)
                o = self.editor.replace(sel.anchor, new_for(k), lay,
                                        allow_overflow, dry_run=True, preferred_font=preferred_font)
                checks[k] = self._outcome_dict(o, new_for(k))
                if o.status == EditStatus.OK:
                    ok.append(k)
            results = [dict(checks[k], index=k) for k in range(len(selections))]
            if dry_run or not ok:
                return results, ApplyReport()
            recs = []
            for k in sorted(ok, key=place):
                sel = selections[k]
                recs.append(EditRecord(uuid.uuid4().hex[:12], _now(), sel.page, sel.op, sel.start, sel.end,
                                       sel.text, new_for(k), (layout or sel.default_layout), allow_overflow, True,
                                       "text", preferred_font=preferred_font, end_op=sel.end_op, also=self._also(sel)))
            cmd = _Cmd("batch", None, None, recs)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            pages = {r.page for r in recs}
            if progress is not None:
                of, made = sum(r.enabled and r.engine == "pdf_text" and r.page in pages for r in self.records), 0

                def tick():
                    nonlocal made
                    made = min(made + 1, of)
                    progress(count + made * count // of, 2 * count)

                self._tick = tick
            try:
                report = self._replay(pages)
            finally:
                self._tick = None
            for k, r in zip(sorted(ok, key=place),
                            recs):
                results[k]["status"] = report.statuses.get(r.id, results[k]["status"])
                results[k]["edit_id"] = r.id
            return results, report

    def set_enabled(self, edit_id: str, enabled: bool) -> ApplyReport:
        with self._open():
            rec = next((r for r in self.records if r.id == edit_id), None)
            if rec is None:
                raise SessionError("not_found", f"unknown edit {edit_id}")
            if rec.enabled == enabled:
                return ApplyReport()
            after = replace(rec, enabled=enabled)
            if _lifted(rec):  # what was taken off together goes back together
                befores = [r for r in self._lift_of(rec) if r.enabled != enabled]
                afters = []
                for r in befores:
                    under = [] if enabled else self._made_under(r)
                    if under and any(x.raster.get("seal") for x in befores):  # LOCKED: see render/locked.py
                        raise SessionError("invalid_params", locked.SEAL_BACK)
                    afters.append(replace(r, enabled=enabled, raster={**r.raster, "under": under}))
                return self._change_many(befores, afters)
            if enabled and self._under_seal(rec):  # LOCKED: see render/locked.py
                raise SessionError("invalid_params", locked.SEAL_BACK)
            cmd = _Cmd("toggle", rec, after)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            return self._replay({rec.page})

    def set_seal(self, edit_id: str, seal: bool) -> ApplyReport:
        """The user's word on whether what an edit took off the page is a seal: a watermark,
        a logo or a picture may go back over what was changed meanwhile, a seal may not."""
        with self._open():
            rec = next((r for r in self.records if r.id == edit_id), None)
            if rec is None or not _lifted(rec):
                raise SessionError("not_found", f"unknown edit {edit_id}")
            befores = [r for r in self._lift_of(rec) if bool(r.raster.get("seal")) != seal]
            if not befores:
                return ApplyReport()
            if seal and any(not r.enabled and self._made_under(r) for r in befores):  # LOCKED: see render/locked.py
                raise SessionError("invalid_params", locked.SEAL_BACK)
            return self._change_many(befores, [replace(r, raster={**r.raster, "seal": seal}) for r in befores])

    def _change_many(self, befores: list[EditRecord], afters: list[EditRecord]) -> ApplyReport:
        cmd = _Cmd("many", None, None, afters, befores)
        self._do(cmd)
        self._undo.append(cmd)
        self._redo.clear()
        return self._replay({r.page for r in afters})

    def _lift_of(self, rec: EditRecord) -> list[EditRecord]:
        """``rec`` and what else was taken off the page in the same step (a drawn seal's ring
        and its words): one mark, so one seal or none, and on or off the page as one."""
        one = (rec.raster or {}).get("lift")
        return [r for r in self.records if r.id == rec.id or one and _lifted(r) and r.raster.get("lift") == one]

    def _under_seal(self, rec: EditRecord) -> bool:
        """Whether an edit that is off changed the page where a seal, taken off before it, is back."""
        for r in self.records[:self.records.index(rec)]:
            if r.page == rec.page and not r.enabled and _lifted(r) and r.raster.get("seal"):
                a, b = self._changed_area(r), self._changed_area(rec)
                if a is None or b is None or a.intersects(b):
                    return True
        return False

    def _made_under(self, rec: EditRecord) -> list[str]:
        """The edits in force that changed the page, after ``rec`` took something off it, where
        that stood."""
        same = {r.id for r in self._lift_of(rec)}
        later = [r for r in self.records[self.records.index(rec) + 1:] if r.id not in same]
        if not rec.enabled:  # put back: those made meanwhile, not those made since
            known = set(rec.raster.get("under", ()))
            return [r.id for r in later if r.enabled and r.id in known]
        area = self._changed_area(rec)
        return [r.id for r in later if r.enabled and r.page == rec.page
                and (area is None or (b := self._changed_area(r)) is None or b.intersects(area))]

    def _changed_area(self, r: EditRecord) -> pymupdf.Rect | None:
        """About where an edit changes its page (MuPDF page space); None: not known."""
        raster = r.raster or {}
        if r.engine != "raster":
            box = raster.get("rect") if r.engine == "drop" else self.areas.get(r.id)
            return pymupdf.Rect(box) if box else None
        clip = raster.get("clip")
        if clip and (clip.get("erase") or clip.get("upper")):
            x0, y0, x1, y1 = clip["src"]
            pts = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
        elif raster.get("quad") and not raster.get("transform") and not raster.get("reflow"):
            (x0, y0), (x1, y1) = (tuple(f(p[k] for p in raster["quad"]) for k in (0, 1)) for f in (min, max))
            # a longer text runs on past its line, on either side
            more = (x1 - x0) * max(0.0, len(r.new_text) / max(1, len(r.old_text)) - 1) + (y1 - y0)
            pts = [(x0 - more, y0), (x1 + more, y0), (x0 - more, y1), (x1 + more, y1)]
        else:
            return None
        to_page = self.page_image(r.page, xref=_xref(r)).to_page
        ps = [pymupdf.Point(*p) * to_page for p in pts]
        return pymupdf.Rect(min(p.x for p in ps), min(p.y for p in ps), max(p.x for p in ps), max(p.y for p in ps))

    def history(self) -> dict:
        return {"edits": [dict(asdict(r), status=self.statuses.get(r.id, "ok" if r.enabled else "disabled"),
                               colour=(r.target or {}).get("colour"),
                               lifted=_lifted(r), seal=bool(_lifted(r) and r.raster.get("seal")),
                               rebuilt=bool(r.raster and r.raster.get("erase_lines"))) for r in self.records],
                "can_undo": bool(self._undo), "can_redo": bool(self._redo)}

    # ------------------------------------------------------------ replay

    def _apply_records(self, editor: PdfEditor, pages: set[int], images: dict | None = None) -> dict[str, str]:
        from ..document import raster

        images = self._images if images is None else images
        statuses = {}
        if editor.fallback is not None:
            editor.fallback.ahead = {c for r in self.records if r.enabled and r.engine == "pdf_text" and r.page in pages
                                     for c in r.new_text}
        for pno in sorted(pages):
            if not self.is_image:
                editor.restore_page(pno)
            # the page's images with raster edits (enabled or not) or already
            # loaded: 0 for a scan's image, an image object for a picture
            edited = {_xref(r) for r in self.records if r.page == pno and r.engine == "raster"}
            loaded = {0 if k == pno else k[1] for k in images if k == pno or (isinstance(k, tuple) and k[0] == pno)}
            ims = {}
            for xref in sorted(edited | loaded):
                recs = self._raster_steps(pno, xref)
                try:
                    im = self.page_image(pno, editor.doc, images, xref)
                except SessionError:
                    if not xref:
                        raise
                    # a picture that can no longer be edited in place (a project
                    # opened on a file it was not made for): its edits are not applied
                    statuses.update({r.id: EditStatus.CONFLICT.value for r in recs if isinstance(r, EditRecord)})
                    continue
                raster.restore(editor.doc, pno, im)
                ims[xref] = im
                if recs:
                    statuses.update(self._replay_raster(pno, im, recs, xref))
            for r in self.records:
                if r.page != pno:
                    continue
                if not r.enabled:
                    statuses[r.id] = "disabled"
                    continue
                if r.engine == "raster":
                    # the pixels are done above; keep the page's invisible text layer in step
                    one = (r.raster or {}).get("text_layer")
                    for tl in [*([one] if one else []), *(r.raster or {}).get("text_layers", ())]:
                        for d in reversed(tl.get("also", ())):  # the words after it, drawn by themselves
                            editor.replace(Anchor(pno, d["op"], d["start"], d["end"], d["old"]), d["new"],
                                           Layout.ALIGN_LEFT, allow_overflow=True)
                        o = editor.replace(Anchor(pno, tl["op"], tl["start"], tl["end"], tl["old"]), tl["new"],
                                           Layout.ALIGN_LEFT, allow_overflow=True)
                        if editor is self.editor:
                            self.layer_statuses[r.id] = o.status.value
                    # a part cut or erased from a scan: its invisible text goes too (the last first)
                    for d in (r.raster or {}).get("hidden_drop", ()):
                        editor.replace(Anchor(pno, d["op"], d["start"], d["end"], d["old"]), "", Layout.ALIGN_LEFT,
                                       allow_overflow=True)
                    continue
                if r.engine in ("send_behind", "insert", "objects", "paste", "drop"):
                    continue  # done below
                if r.engine == "outline":
                    statuses[r.id] = self._replay_outline(editor, pno, r)
                    continue
                else:
                    for at in r.anchors:
                        done = editor.replace(at, r.new_text, Layout(r.layout), allow_overflow=True,
                                              preferred_font=r.preferred_font, style=TextStyle.of(r.style))
                        if at == r.anchor:
                            o = done
                    if self._tick is not None:
                        self._tick()
                    statuses[r.id] = o.status.value
                    if editor is self.editor:
                        if o.status == EditStatus.OK and o.rect_mu:
                            self.areas[r.id] = tuple(o.rect_mu)
                        else:
                            self.areas.pop(r.id, None)
            statuses.update(self._apply_drops(editor, pno))
            drawn, blank = b"", set()
            if not self.is_image:
                for r in self.records:
                    if r.page != pno or not r.enabled or r.engine != "objects":
                        continue
                    im = ims.get(_xref(r))
                    if im is None:
                        statuses[r.id] = EditStatus.CONFLICT.value
                        continue
                    drawn += self._objects_on(editor, pno, im, r.raster or {})
                    statuses[r.id] = EditStatus.OK.value
                    blank.add(_xref(r))
                drawn += self._pastes_on(editor, pno, statuses)
                for xref, im in ims.items():
                    if xref in blank:  # the objects now show what the picture did: its paper is left white
                        raster.write_back(editor.doc, pno, replace(im, pixels=im.pixels * 0 + 255))
                    elif xref in edited:
                        raster.write_back(editor.doc, pno, im)
            statuses.update(self._apply_send_behind(editor, pno))
            statuses.update(self._apply_added(editor, pno, drawn))
        return statuses

    def _replay_outline(self, editor: PdfEditor, pno: int, r: EditRecord) -> str:
        from ..document.pdf.outline_text import OutlineError

        self.areas.pop(r.id, None) if editor is self.editor else None
        try:
            o, xrefs, streams, patches = self._outline_edit(editor, pno, r.raster or {}, r.new_text, r.layout, True,
                                                            r.style)
        except (OutlineError, KeyError, TypeError, ValueError):
            return EditStatus.CONFLICT.value  # the shapes are no longer there, or a damaged project
        self._outline_write(editor, pno, xrefs, streams, patches)
        if editor is self.editor:
            self.areas[r.id] = self._user_box_to_mu(pno, o.rect)
        return EditStatus.OK.value

    def _apply_send_behind(self, editor: PdfEditor, pno: int) -> dict[str, str]:
        """Move the drawings of the page's send_behind edits, in order, after its
        text edits (a move adds no text operator, so text anchors stay valid)."""
        from ..document.pdf import zorder

        statuses = {}
        for r in self.records:
            if r.page != pno or not r.enabled or r.engine != "send_behind":
                continue
            o = zorder.send_behind(editor.doc, pno, r.target or {}, keep=lambda x: editor.keep_stream(pno, x),
                                   keep_key=lambda x, k: editor.keep_key(pno, x, k))
            editor.invalidate(pno)
            statuses[r.id] = o.status
            if editor is self.editor:
                if o.status == "ok" and o.area is not None:
                    self.areas[r.id] = tuple(o.area)
                else:
                    self.areas.pop(r.id, None)
        return statuses

    def _chain(self, pno: int, recs, xref: int = 0) -> list[str]:
        """Cache keys of the page image (or picture ``xref``) after each raster
        edit in ``recs``: a hash of the image and every edit up to it (content,
        not ids), so equal chains of edits share results whatever path led to them."""
        h = _chain_seed(self.source_sha256, pno, xref)
        keys = []
        for r in recs:
            step = r.key if isinstance(r, _Put) else _raster_step(r.raster, r.old_text, r.new_text, r.layout)
            h = hashlib.sha1((h + step).encode()).hexdigest()
            keys.append(h)
        return keys

    def _raster_steps(self, pno: int, xref: int = 0) -> list:
        """What is done to one image of the page, in order: its enabled raster edits, and
        for something taken off it and put back (``put_back``) a ``_Put`` where it came off
        and one after the last edit made meanwhile, where it goes on again."""
        steps, back = [], {}
        for r in self.records:
            if r.page != pno or r.engine != "raster" or _xref(r) != xref:
                continue
            if r.enabled:
                steps.append(r)
            elif _lifted(r) and not r.raster.get("seal"):
                under = [e.id for e in self.records if e.enabled and e.id in set(r.raster.get("under", ()))]
                if under:
                    steps.append(_Put(r, False))
                    back.setdefault(under[-1], []).insert(0, r)  # the last taken off goes on first
            for lifted in back.pop(r.id, ()):
                steps.append(_Put(lifted, True))
        return steps

    def _replay_raster(self, pno: int, im, recs, xref: int = 0) -> dict[str, str]:
        """Apply the enabled raster edits of one image of the page in order,
        starting from the longest prefix already computed (the result never
        depends on it: the same chain always gives the same pixels)."""
        keys = self._chain(pno, recs, xref)
        start = 0
        for i in range(len(keys) - 1, -1, -1):
            if any(isinstance(r, _Put) and not r.on for r in recs[:i + 1]) and i < len(keys) - 1:
                continue  # (what was taken off is needed to put it back)
            hit = self.raster_cache.get(keys[i])
            if hit is not None:
                im.pixels = hit[0]
                start = i + 1
                break
        statuses = {}
        off: dict[str, tuple] = {}  # taken off for now: the pixels with it and without
        for i, r in enumerate(recs):
            if isinstance(r, _Put):
                if i < start:
                    continue
                if r.on:
                    if r.rec.id in off:
                        from ..render.lift import put_back

                        im.pixels = put_back(im.pixels, *off.pop(r.rec.id))
                else:
                    o, pix = self._raster_apply(im, r.rec.raster, "", "", r.rec.layout, True)
                    if pix is not None:
                        off[r.rec.id] = (im.pixels, pix)
                        im.pixels = pix
                self.raster_cache.put(keys[i], im.pixels, "ok")
                continue
            if i < start:
                statuses[r.id] = self.raster_cache.statuses[keys[i]]
                continue
            o, pix = self._raster_apply(im, r.raster, r.old_text, r.new_text, r.layout, True)
            if pix is not None:
                im.pixels = pix
            statuses[r.id] = o.status
            self.raster_cache.put(keys[i], im.pixels, o.status)
        return statuses

    def _replay(self, pages: set[int]) -> ApplyReport:
        statuses = self._apply_records(self.editor, pages)
        self.statuses.update(statuses)
        for pno in pages:
            self.page_rev[pno] = self.page_rev.get(pno, 0) + 1
        self._write_working_copy()
        self._autosave()
        return ApplyReport(statuses, {p: self.page_rev[p] for p in pages})

    def _autosave(self) -> None:
        if self.recovery_path is None:
            return
        try:
            if self.records:
                self.recovery_path.parent.mkdir(parents=True, exist_ok=True)
                self.save_project(self.recovery_path)
            else:
                self.recovery_path.unlink(missing_ok=True)
        except OSError as e:  # recovery is best effort; never block an edit
            import sys

            print(f"[core] recovery autosave failed: {e}", file=sys.stderr, flush=True)

    def discard_recovery(self) -> None:
        if self.recovery_path is not None:
            self.recovery_path.unlink(missing_ok=True)

    def _write_working_copy(self) -> None:
        self._work_seq += 1
        if self.is_image:
            path = self.work_dir / f"{self._prefix()}{self._work_seq}.png"
            self._image_pixmap().save(str(path))
        else:
            path = self.work_dir / f"{self._prefix()}{self._work_seq}.pdf"
            self.doc.save(str(path), garbage=0, deflate=False)
        old = self.work_path
        self.work_path = path
        # keep the previous copy: workers may still be rendering from it (and hold older ones open)
        for p in self.work_dir.glob(f"{self._prefix()}*"):
            if p not in (path, old):
                remove_scratch(p)

    def _image_pixmap(self) -> pymupdf.Pixmap:
        """The edited image of an image document, with the original resolution (dpi)."""
        import cv2

        im = self.page_image(0)
        arr = cv2.cvtColor(im.pixels, cv2.COLOR_BGR2GRAY) if im.gray else cv2.cvtColor(im.pixels, cv2.COLOR_BGR2RGB)
        cs = pymupdf.csGRAY if im.gray else pymupdf.csRGB
        pix = pymupdf.Pixmap(cs, arr.shape[1], arr.shape[0], arr.tobytes(), False)
        r = self.doc[0].rect
        pix.set_dpi(round(arr.shape[1] * 72 / r.width), round(arr.shape[0] * 72 / r.height))
        return pix

    # ------------------------------------------------------------ export

    def save_as(self, out: Path, xmp: bool = True, text_lines: list | None = None) -> dict:
        """Write the edited document to ``out``. ``text_lines`` (an image saved as a
        PDF): what OCR read, added as invisible text so the PDF can be searched."""
        out = Path(out).expanduser().resolve()
        for src in (self.source, self.shown):
            if src and (out == src or (out.exists() and src.exists() and os.path.samefile(out, src))):
                raise SessionError("refused", "ReGlyph never overwrites the original file; choose another name")
        if out.parent == self.work_dir.resolve():
            raise SessionError("refused", "choose a location outside the ReGlyph cache")
        enabled = [r for r in self.records if r.enabled]
        tmp = out.with_name(f".{out.name}.reglyph-tmp")
        t0 = time.perf_counter()
        if self.is_image:
            return self._save_image_as(out, tmp, enabled, xmp, t0, text_lines)
        with self._open():
            if self.is_signed and not self.password:  # an unlocked copy's signature is broken already
                # Keep the signed revision byte-for-byte; append the edits as an
                # incremental update (plan section 4, step 7).
                shutil.copyfile(self.source, tmp)
                d = pymupdf.open(str(tmp))
                ed = PdfEditor(d, self._fallbacks(d))
                statuses = self._apply_records(ed, {r.page for r in enabled}, images={})
                unmark(d, ed.added.pages())
                if xmp:
                    d.set_xml_metadata(add_edit_record(d.get_xml_metadata(), __version__, len(enabled), _now()))
                d.save(str(tmp), incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
                d.close()
                incremental = True
            else:
                statuses = dict(self.statuses)
                # Never garbage-collect the live document: that renumbers objects in
                # memory and every cached object number (original streams, fallback
                # fonts, page images) would go stale. Write a plain copy, then tidy
                # and stamp the copy.
                plain = tmp.with_name(tmp.name + ".plain")
                self.doc.save(str(plain), garbage=0, deflate=False)
                d = pymupdf.open(str(plain))
                unmark(d, self.editor.added.pages())
                if xmp:
                    d.set_xml_metadata(add_edit_record(d.get_xml_metadata(), __version__, len(enabled), _now()))
                d.save(str(tmp), garbage=3, deflate=True, **self._encryption())
                d.close()
                plain.unlink(missing_ok=True)
                incremental = False
        os.replace(tmp, out)
        with self._open():
            self._save_plans[str(out)] = self._verify_plan()
        self.discard_recovery()  # the edits are safe in the exported file now
        conflicts = [r.id for r in enabled if statuses.get(r.id) not in (None, "ok")]
        return {"path": str(out), "edits": len(enabled) - len(conflicts), "conflicts": conflicts,
                "overflow": [r.id for r in enabled if r.allow_overflow],
                "incremental": incremental, "xmp": xmp, "is_signed": self.is_signed,
                "encrypted": bool(self.password), "ms": round((time.perf_counter() - t0) * 1000, 1)}

    def _encryption(self) -> dict:
        """Save arguments that encrypt a copy as its original was: AES-256, the
        password the user typed for both opening and owning it (the owner's own
        password is not known), and the original's permissions."""
        if not self.password:
            return {}
        return {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": self.password, "owner_pw": self.password,
                "permissions": self.permissions if self.permissions >= 0 else -1}

    def _verify_plan(self) -> tuple[list, list, int, list]:
        """What a copy written now should show (call with the document lock held):
        the areas of the applied edits, the text checks of PDF text edits, how
        many edits were applied, and the text the pasted parts brought."""
        from .clipboard import unpng
        from .verify import Band, TextCheck

        applied = [r for r in self.records if r.enabled and self.statuses.get(r.id, "ok") == "ok"]
        bands, texts = [], []
        for r in applied:
            if r.engine == "raster" and r.raster and r.raster.get("erase_lines"):
                to_page = self.page_image(r.page, xref=_xref(r)).to_page
                for q in r.raster["erase_lines"]:
                    pts = [pymupdf.Point(*pt) * to_page for pt in q]
                    pad = 0.6 * (max(p.y for p in pts) - min(p.y for p in pts))
                    bands.append(Band(r.page, min(p.x for p in pts) - pad, min(p.y for p in pts) - pad,
                                      max(p.x for p in pts) + pad, max(p.y for p in pts) + pad))
            elif r.engine == "raster" and r.raster and r.raster.get("glyphs"):
                to_page = self.page_image(r.page, xref=_xref(r)).to_page
                g = r.raster["glyphs"]
                lands = [tuple(b) for b in g["erase"]] + [
                    (p["to"][0], p["to"][1], p["to"][0] + p["src"][2] - p["src"][0], p["to"][1] + p["src"][3] - p["src"][1])
                    for p in g["paste"]]
                for bx0, by0, bx1, by1 in lands:
                    pts = [pymupdf.Point(x, y) * to_page for x, y in ((bx0, by0), (bx1, by0), (bx0, by1), (bx1, by1))]
                    bands.append(Band(r.page, min(p.x for p in pts), min(p.y for p in pts),
                                      max(p.x for p in pts), max(p.y for p in pts)))
                tl = r.raster.get("text_layer")
                if tl and self.layer_statuses.get(r.id) == "ok":
                    texts += [TextCheck(r.page, d["old"], d["new"]) for d in (tl, *tl.get("also", ()))]
            elif r.engine == "raster" and r.raster and r.raster.get("reflow"):
                # (its invisible text is not checked: what left one line is on the next, not gone)
                to_page = self.page_image(r.page, xref=_xref(r)).to_page
                for x0, y0, x1, y1 in r.raster.get("areas") or ():
                    wide, high = x1 - x0, y1 - y0
                    n = max(1, round(high / max(1.0, wide)))  # a column in pieces as high as wide, as below
                    for k in range(n):
                        pts = [pymupdf.Point(x, y) * to_page for x in (x0, x1)
                               for y in (y0 + high * k / n, y0 + high * (k + 1) / n)]
                        bands.append(Band(r.page, min(p.x for p in pts), min(p.y for p in pts),
                                          max(p.x for p in pts), max(p.y for p in pts)))
            elif r.engine == "raster" and r.raster and r.raster.get("piece"):
                to_page = self.page_image(r.page, xref=_xref(r)).to_page
                p = r.raster["piece"]
                h, w = unpng(p["png"]).shape[:2]
                pts = [pymupdf.Point(x, y) * to_page for x, y in ((p["at"][0], p["at"][1]), (p["at"][0] + w, p["at"][1] + h))]
                bands.append(Band(r.page, min(q.x for q in pts), min(q.y for q in pts),
                                  max(q.x for q in pts), max(q.y for q in pts)))
            elif r.engine == "raster" and r.raster and r.raster.get("clip"):
                to_page = self.page_image(r.page, xref=_xref(r)).to_page
                c = r.raster["clip"]
                x0, y0, x1, y1 = c["src"]
                dx, dy = c["dst"][:2]
                land = tuple(c["dst"]) if len(c["dst"]) == 4 else (dx, dy, dx + x1 - x0, dy + y1 - y0)
                if c.get("erase"):  # nothing pasted: only its own place changed
                    land = (x0, y0, x1, y1)
                if c.get("replace"):  # the new character sits on the old one's bottom, centred on it
                    w, h = x1 - x0, y1 - y0
                    sx, sy = (abs(v) for v in c.get("shift", (0.0, 0.0)))
                    land = (min(land[0], land[2]) - w - sx, min(land[1], land[3]) - h - sy,
                            max(land[0], land[2]) + w + sx, max(land[1], land[3]) + h + sy)
                for bx0, by0, bx1, by1 in [land] + ([(x0, y0, x1, y1)] if c.get("cut") and not c.get("erase") else []):
                    pts = [pymupdf.Point(x, y) * to_page for x, y in ((bx0, by0), (bx1, by0), (bx0, by1), (bx1, by1))]
                    bands.append(Band(r.page, min(p.x for p in pts), min(p.y for p in pts),
                                      max(p.x for p in pts), max(p.y for p in pts)))
            elif r.engine == "raster" and r.raster:
                to_page = self.page_image(r.page, xref=_xref(r)).to_page
                if r.raster.get("column"):  # in pieces as high as wide: a band's margins go by its height
                    from ..render.column_edit import new_quad

                    qs = [r.raster["quad"], new_quad(r.raster, r.old_text, r.new_text)]
                    x0, x1 = min(x for q in qs for x, _ in q), max(x for q in qs for x, _ in q)
                    y0, y1 = min(y for q in qs for _, y in q), max(y for q in qs for _, y in q)
                    n = max(1, round((y1 - y0) / max(1.0, x1 - x0)))
                    for k in range(n):
                        ends = y0 + (y1 - y0) * k / n, y0 + (y1 - y0) * (k + 1) / n
                        pts = [pymupdf.Point(x, y) * to_page for x in (x0, x1) for y in ends]
                        bands.append(Band(r.page, min(p.x for p in pts), min(p.y for p in pts),
                                          max(p.x for p in pts), max(p.y for p in pts)))
                pts = [pymupdf.Point(*pt) * to_page for pt in r.raster["quad"]]
                if not r.raster.get("column"):
                    # a longer text runs on past where the line ended, on the side its layout leaves free
                    more = max(0.0, _wide(r.new_text) / max(0.5, _wide(r.old_text)) - 1)
                    left, right = {"align_left": (0.0, more), "align_right": (more, 0.0),
                                   "align_decimal": (more, more)}.get(r.layout, (more / 2, more / 2))
                    q = r.raster["quad"]
                    # ... counted by characters, or as the font draws them when that is more: W for i, 件 for 」
                    past, long = _past_ends(r.raster, r.old_text, r.new_text, r.layout), max(1.0, math.dist(q[0], q[1]))
                    left, right = max(left, past[0] / long), max(right, past[1] / long)
                    pts += [pymupdf.Point(a[0] + (a[0] - b[0]) * k, a[1] + (a[1] - b[1]) * k) * to_page
                            for a, b, k in ((q[0], q[1], left), (q[3], q[2], left), (q[1], q[0], right),
                                            (q[2], q[3], right)) if k]
                    bands.append(Band(r.page, min(p.x for p in pts), min(p.y for p in pts),
                                  max(p.x for p in pts), max(p.y for p in pts)))
                if r.raster.get("transform"):  # where the line is now
                    t, q = r.raster["transform"], r.raster["quad"]
                    ax, ay = min(x for x, _ in q), max(y for _, y in q)
                    pts = [pymupdf.Point(ax + (x - ax) * t["width"] + t["dx"], ay + (y - ay) * t["height"] + t["dy"])
                           * to_page for x, y in q]
                    past = [] if r.raster.get("column") else _past_ends(r.raster, r.old_text, r.new_text, r.layout)
                    for x, more in zip((ax, max(x for x, _ in q)), past):
                        x += -more if x == ax else more
                        pts.append(pymupdf.Point(ax + (x - ax) * t["width"] + t["dx"], ay + t["dy"]) * to_page)
                    grown = max(1.0, len(r.new_text) / max(1, len(r.old_text)))
                    x0, x1 = min(p.x for p in pts), max(p.x for p in pts)
                    bands.append(Band(r.page, x0, min(p.y for p in pts), x0 + (x1 - x0) * grown,
                                      max(p.y for p in pts)))
                tl = r.raster.get("text_layer")
                if tl and self.layer_statuses.get(r.id) == "ok":
                    texts += [TextCheck(r.page, d["old"], d["new"]) for d in (tl, *tl.get("also", ()))]
            elif not self.is_image:
                area = self.areas.get(r.id)
                if area:
                    bands.append(Band(r.page, *area, r.engine != "insert"))
                if r.engine == "insert":
                    if self._added_plain.get(r.id):
                        texts.append(TextCheck(r.page, "", self._added_plain[r.id], True))
                elif r.engine not in ("send_behind", "outline", "paste", "drop"):  # they hold no characters to check
                    boxed = "\n" in r.new_text or TextStyle.of(r.style).box_width_pt is not None
                    texts.append(TextCheck(r.page, r.old_text, r.new_text, boxed))
        return bands, texts, len(applied), self._brought(applied)

    def _brought(self, applied) -> list:
        """The text in the PDF parts pasted by the edits ``applied``."""
        import base64

        from .verify import Brought

        out = []
        for r in applied:
            data = r.raster or {} if r.engine in ("paste", "raster") else {}
            for part in (data, data.get("hidden"), data.get("over")):
                if not part or "pdf" not in part:
                    continue
                try:
                    with pymupdf.open("pdf", base64.b64decode(part["pdf"])) as d:
                        clip = (pymupdf.Rect(part["clip"]) * to_mupdf(d[0])).normalize()
                        out.append(Brought(r.page, d[0].get_text(clip=clip)))
                except (KeyError, IndexError, TypeError, ValueError, RuntimeError):
                    continue  # a part that cannot be read is not drawn either
        return out

    def verify_saved(self, saved: Path, cancelled=None) -> dict:
        """Compare a file written by ``save_as`` with the original (``session.verify``):
        changes outside the areas of the applied edits, and edited PDF text whose
        old form is still extractable or whose new form is not. The edits are
        those applied when the copy was written. Rectangles are in user space.

        The document lock is held only to read the edits and convert the
        result: rendering both files can take a while, and the document stays
        usable meanwhile."""
        from .verify import compare

        target = Path(saved).expanduser().resolve()
        with self._open():
            plan = self._save_plans.get(str(target)) or self._verify_plan()
        bands, texts, n, brought = plan
        rep = compare(self.source, target, bands, texts, cancelled, self.password, brought)
        with self._open():
            outside = [{"page": o["page"], "rect": self._rect_to_user(o["page"], o["rect"])} for o in rep.outside]
        return {"ok": rep.ok, "pages": rep.pages, "changed_pages": rep.changed_pages, "outside": outside,
                "text": rep.text, "mismatch": rep.mismatch, "unchecked": rep.unchecked,
                "cancelled": rep.cancelled, "edits": n}

    def _save_image_as(self, out: Path, tmp: Path, enabled, xmp: bool, t0: float,
                       text_lines: list | None = None) -> dict:
        """Image documents: PNG / JPEG (with the original dpi), TIFF / WebP / BMP, or PDF."""
        import cv2

        ext = out.suffix.lower()
        written = 0
        with self._open():
            pix = self._image_pixmap()
            if ext == ".png":
                pix.save(str(tmp), output="png")
            elif ext in (".jpg", ".jpeg"):
                pix.save(str(tmp), output="jpg", jpg_quality=95)
            elif ext in (".tif", ".tiff", ".webp", ".bmp"):
                if not imwrite(tmp.with_suffix(ext), self.page_image(0).pixels):
                    raise SessionError("unsupported", f"cannot write {ext} files")
                tmp = tmp.with_suffix(ext)
            elif ext == ".pdf":
                d = pymupdf.open()
                r = self.doc[0].rect
                page = d.new_page(width=r.width, height=r.height)
                page.insert_image(page.rect, stream=pix.tobytes("png"))
                if text_lines:
                    from ..render.text_layer import add_text_layer

                    written = add_text_layer(d, page, text_lines)
                if xmp:
                    d.set_xml_metadata(add_edit_record("", __version__, len(enabled), _now()))
                d.save(str(tmp), garbage=3, deflate=True)
                d.close()
            else:
                raise SessionError("unsupported", f"cannot save images as {ext or 'a file without extension'}")
        os.replace(tmp, out)
        with self._open():
            self._save_plans[str(out)] = self._verify_plan()
        self.discard_recovery()
        conflicts = [r.id for r in enabled if self.statuses.get(r.id) not in (None, "ok")]
        return {"path": str(out), "edits": len(enabled) - len(conflicts), "conflicts": conflicts,
                "overflow": [r.id for r in enabled if r.allow_overflow], "incremental": False,
                "xmp": xmp and ext == ".pdf", "is_signed": False, "text_lines": written,
                "ms": round((time.perf_counter() - t0) * 1000, 1)}

    # ------------------------------------------------------------ project file

    def save_project(self, path: Path) -> str:
        path = Path(path).expanduser().resolve()
        if path.suffix != PROJECT_SUFFIX:
            path = path.with_suffix(PROJECT_SUFFIX)
        # The source is named relative to the project file, so a shared project
        # does not reveal the folders of the machine it was made on, and a
        # project moved together with its source still opens.
        # an older version would drop a size or box it does not know and write the
        # text another way: it must refuse the project instead
        sized = any(r.style or (r.engine == "pdf_text" and "\n" in r.new_text) for r in self.records)
        moved = any(r.raster and r.raster.get("transform") for r in self.records)
        runs = any(r.end_op is not None for r in self.records)
        shapes = any(r.engine == "outline" for r in self.records)
        aligned = any((r.style or {}).get("align") for r in self.records)
        added = any(r.engine == "insert" for r in self.records)
        split = any(r.engine == "objects" for r in self.records)
        object_edits = any(r.engine == "objects" and ((r.raster or {}).get("moved") or (r.raster or {}).get("removed"))
                           for r in self.records)
        lifted = any(_lifted(r) or r.also or (isinstance(r.raster, dict) and r.raster.get("force")) for r in self.records)
        manifest = {"format_version": (PROJECT_FORMAT_LIFTED if lifted else PROJECT_FORMAT_OBJECT_EDITS if object_edits else PROJECT_FORMAT_OBJECTS if split else PROJECT_FORMAT_ADDED if added else PROJECT_FORMAT_ALIGN if aligned else PROJECT_FORMAT_OUTLINE if shapes else PROJECT_FORMAT_RUNS if runs else PROJECT_FORMAT_MOVED if moved else
                                       PROJECT_FORMAT_STYLED if sized else PROJECT_FORMAT), "app": f"ReGlyph {__version__}", "saved": _now(),
                    "source_path": project_source_ref(self.shown or self.source, path.parent),
                    "source_sha256": self.project_sha256,
                    "signature_warning_acknowledged": self.signature_warning_acknowledged}
        tmp = path.with_name(f".{path.name}.tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
            z.writestr("edits.jsonl", "".join(json.dumps(asdict(r), ensure_ascii=False) + "\n"
                                              for r in self.records))
        os.replace(tmp, path)
        return str(path)

    @staticmethod
    def project_source(project: Path, manifest: dict) -> Path:
        """The source file a project names: relative to the project's folder
        (absolute in projects saved before 0.1.6, which join unchanged)."""
        return (Path(project).expanduser().resolve().parent / Path(manifest["source_path"]).expanduser()).resolve()

    @staticmethod
    def read_project(path: Path) -> tuple[dict, list[EditRecord]]:
        try:
            with zipfile.ZipFile(path) as z:
                manifest = json.loads(_read_member(z, "manifest.json", MAX_MANIFEST_BYTES))
                lines = _read_member(z, "edits.jsonl", MAX_EDITS_BYTES).decode("utf-8").splitlines()
        # RuntimeError: an encrypted member; NotImplementedError: a compression zipfile does not know
        except (zipfile.BadZipFile, KeyError, ValueError, RecursionError, OSError, RuntimeError,
                NotImplementedError) as e:
            raise SessionError("unsupported", f"not a ReGlyph project: {type(e).__name__}: {e}") from e
        if not isinstance(manifest, dict):
            raise SessionError("unsupported", "not a ReGlyph project: the manifest is not an object")
        if manifest.get("format_version") not in (PROJECT_FORMAT, PROJECT_FORMAT_STYLED, PROJECT_FORMAT_MOVED,
                                                  PROJECT_FORMAT_RUNS, PROJECT_FORMAT_OUTLINE,
                                                  PROJECT_FORMAT_ALIGN, PROJECT_FORMAT_ADDED, PROJECT_FORMAT_OBJECTS,
                                                  PROJECT_FORMAT_OBJECT_EDITS, PROJECT_FORMAT_LIFTED):
            raise SessionError("unsupported", f"project format {manifest.get('format_version')} is not supported")
        # The hash is what proves the project belongs to the file it names: a missing,
        # empty or malformed one must never read as "matches" (an empty prefix matches
        # every file), or a shared project could be pointed at any other document.
        sha, src = manifest.get("source_sha256"), manifest.get("source_path")
        if not isinstance(sha, str) or not _SHA256_HEX.fullmatch(sha):
            raise SessionError("unsupported", "not a ReGlyph project: source_sha256 is missing or malformed")
        if not isinstance(src, str) or not src or "\0" in src:
            raise SessionError("unsupported", "not a ReGlyph project: source_path is missing or malformed")
        fields = set(EditRecord.__dataclass_fields__)
        records = []
        for n, ln in enumerate(lines, 1):
            if not ln:
                continue
            try:
                row = json.loads(ln)
                records.append(EditRecord(**{k: v for k, v in row.items() if k in fields}))
                TextStyle.of(records[-1].style)  # refuses sizes no edit can have
                if records[-1].engine == "insert":
                    AddedText.of(records[-1].box)
                if type(records[-1].end_op) not in (int, type(None)):
                    raise TypeError("end_op is not a number")
                records[-1].anchors  # refuses copies of a text that are not places
                if isinstance(records[-1].raster, dict) and records[-1].raster.get("transform"):
                    from ..render.raster_move import Transform

                    Transform.of(records[-1].raster["transform"])
            except (ValueError, RecursionError, TypeError, AttributeError) as e:
                raise SessionError("unsupported", f"not a ReGlyph project: edit record {n} is malformed "
                                                  f"({type(e).__name__})") from e
        return manifest, records

    def load_records(self, records: list[EditRecord], acknowledged: bool = False) -> ApplyReport:
        with self._open():
            self.records = list(records)
            self._undo.clear()
            self._redo.clear()
            self.signature_warning_acknowledged = acknowledged
            pages = {r.page for r in records}
            return self._replay(pages) if pages else ApplyReport()
