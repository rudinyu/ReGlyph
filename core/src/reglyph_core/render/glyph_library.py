"""The glyph library (plan B1, ADR 0019): letters printed on the user's own pages,
kept so that a character a page lacks can be copied from another page or document
printed the same way.

Changing text by copying the page's own letters (``render.glyph_copy``) fails when
the new text has a character the page does not: a fax of an invoice may hold no 7.
The fax machine that printed it printed many others, and each page of theirs that
ReGlyph reads holds sure readings of its letters.

* **Collected** only when the user turned the library on, from pages read by OCR as
  they were opened (never from pixels ReGlyph changed), in the background. A letter
  is kept when OCR is sure of it (``SURE``), it stands apart from its neighbours and
  its ink stands out from the paper (``raster_edit.donor_glyphs`` cuts it, as for
  letters lent by other lines of a page). It is kept as alpha (0 paper, 255 the
  line's darkest ink), with its line's height and where its ink sits on the
  baseline.
* **Grouped by style**: each line is measured (``Style``: its height, the width of
  its strokes, its character pitch) and goes to the group whose style is close
  (``HEIGHT_TOL``, ``STROKE_TOL``, ``PITCH_TOL``), else starts one: the letters of
  one fax machine or one typeface at one size end up together. At most
  ``PER_CHAR`` samples of a character per group, the surest; at most
  ``LIMIT_BYTES`` in all, the group used longest ago goes first.
* **Used** (``lookup``) for the characters neither the line, the user's picks nor
  the page's other lines have, from the closest group (one group for as many of
  them as it can, so that the new letters agree with each other).

Everything stays in ``glyphs/`` in ReGlyph's data folder (or a folder the batch
tool names, ``tools/glyph-library/``); nothing is sent anywhere.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import statistics
import threading
import time
import uuid
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import cv2
import numpy as np

SURE = 0.95  # OCR's certainty of a letter before it is kept
PER_CHAR = 5  # samples of one character in one group
LIMIT_BYTES = 100 << 20
HEIGHT_TOL = 0.10  # line heights within 10%: the same size
STROKE_TOL = 0.15  # stroke widths (at the same height) within 15%: the same weight
STROKE_TOL_PX = 0.75  # ... or within this many pixels: small print's strokes are one or two pixels
PITCH_TOL = 0.15  # character pitch (to the height) within 15%: the same typeface
MONO_SPREAD = 0.15  # steps between characters this even (interquartile range / median): a monospaced line
SOFT_TOL = 0.15  # glyph edges this much softer or sharper (``softness``): another print or scan
SHAPE_MIN = 0.8  # characters both have, alike at least this much (``similarity``, median): the same typeface
MIN_LINE_PX = 12  # lines shorter than this hold too few pixels per letter
MIN_SAMPLES = 3  # letters a line must lend before its style is trusted
SEEN_MAX = 20000  # pages remembered as collected
STYLE_WEIGHT_MAX = 20  # a group's style follows its newest lines this much
FORMAT = 1
SAMPLE_KEYS = ("ink_h", "line_h", "ref", "ref_h", "drop", "conf")


def page_key(doc_key: str, page: int) -> str:
    """The name a page is remembered by once collected: the document's content key
    (``document.opener.content_key`` + the edit version, as the core opens it) and
    the page, so the app and the batch tool do not collect one page twice."""
    import hashlib

    return hashlib.sha1(f"{doc_key}|{page}".encode()).hexdigest()[:20]


# ------------------------------------------------------------------ style

@dataclass(frozen=True)
class Style:
    line_h: float  # the line's height in pixels (OCR's box)
    stroke: float  # typical stroke width in pixels
    pitch: float | None  # monospaced lines: the distance between character centres, pixels (else None)
    soft: float | None = None  # how soft the glyphs' edges are (``softness``, median)

    def distance(self, other: Style) -> float | None:
        """How far ``self`` (a line) is from ``other`` (a group), or None when it is
        another style: another size, weight or typeface."""
        dh = abs(self.line_h - other.line_h) / max(other.line_h, 1e-6)
        if dh > HEIGHT_TOL:
            return None
        s = self.stroke * other.line_h / max(self.line_h, 1e-6)  # at the group's height
        if abs(s - other.stroke) > max(STROKE_TOL * other.stroke, STROKE_TOL_PX):
            return None
        ds = abs(s - other.stroke) / max(other.stroke, 1e-6)
        dp = 0.0
        if self.pitch and other.pitch:
            a, b = self.pitch / self.line_h, other.pitch / other.line_h
            dp = abs(a - b) / max(b, 1e-6)
            if dp > PITCH_TOL:
                return None
        dsoft = 0.0
        if self.soft is not None and other.soft is not None:
            dsoft = abs(self.soft - other.soft)
            if dsoft > SOFT_TOL:
                return None
        return dh + ds + dp + dsoft


def _alpha(gray: np.ndarray) -> np.ndarray:
    paper, dark = float(np.percentile(gray, 90)), float(np.percentile(gray, 2))
    if paper - dark < 40:
        return np.zeros_like(gray, np.float32)
    return np.clip((paper - gray.astype(np.float32)) / (paper - dark), 0, 1)


def _region(pixels: np.ndarray, quad) -> tuple[np.ndarray, int, int]:
    q = np.array(quad, np.float32)
    H, W = pixels.shape[:2]
    x0, y0 = int(max(0, q[:, 0].min())), int(max(0, q[:, 1].min()))
    x1, y1 = int(min(W, np.ceil(q[:, 0].max()))), int(min(H, np.ceil(q[:, 1].max())))
    return pixels[y0:y1, x0:x1], x0, y0


def line_style(pixels: np.ndarray, quad, chars) -> Style | None:
    """The style of a line in ``pixels`` (BGR): ``quad`` its corners, ``chars`` as
    (char, box, conf) in the same pixels. None when the line holds no ink."""
    from .raster_edit import _ink_gray, _stroke_width

    q = np.array(quad, np.float32)
    line_h = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    region, _x, _y = _region(pixels, quad)
    if line_h < 2 or region.size == 0:
        return None
    mask = _alpha(_ink_gray(region)) > 0.5
    stroke = _stroke_width(mask)
    if stroke <= 0:
        return None
    # the pitch tells typewriters and fax printers apart; in proportional print it
    # depends on the letters, so it is left out
    centres = [(b[0] + b[2]) / 2 for _c, b, _f in chars]
    steps = sorted(b - a for a, b in zip(centres, centres[1:]) if b > a)
    pitch = None
    if len(steps) >= 4:
        med = float(statistics.median(steps))
        q1, q3 = steps[len(steps) // 4], steps[(3 * len(steps)) // 4]
        if med > 0 and (q3 - q1) / med <= MONO_SPREAD:
            pitch = med
    return Style(round(line_h, 2), round(stroke, 3), round(pitch, 2) if pitch else None)


def line_ink(pixels: np.ndarray, quad) -> list[int]:
    """The colour of a line's ink (BGR): the median of its darkest pixels."""
    from .raster_edit import _ink_gray

    region, _x, _y = _region(pixels, quad)
    if region.size == 0:
        return [0, 0, 0]
    a = _alpha(_ink_gray(region))
    on = a > 0.7
    if not on.any():
        return [0, 0, 0]
    px = region[on] if region.ndim == 3 else np.repeat(region[on][:, None], 3, axis=1)
    return [int(v) for v in np.median(px, axis=0)]


# ------------------------------------------------------------------ shapes

SHAPE_H = 24  # glyphs are compared at this ink height


def _decode(png: bytes | str) -> np.ndarray:
    if isinstance(png, str):
        png = base64.b64decode(png)
    return cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255.0


def _ink(a: np.ndarray) -> np.ndarray | None:
    on = a > 0.3
    rows, cols = np.nonzero(on.any(axis=1))[0], np.nonzero(on.any(axis=0))[0]
    if not len(rows):
        return None
    return a[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]


def softness(a: np.ndarray) -> float:
    """How soft a glyph's edges are: the share of its ink that is half-tone (a blurred
    fax or a low-resolution scan) rather than solid."""
    ink = a > 0.15
    return float(((a > 0.15) & (a < 0.75)).sum() / max(1, ink.sum()))


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    """How alike two glyphs (alpha) are in shape: their inks, at the same height,
    correlated (1: the same shape; a serif 2 and a sans 2 score low). Widths that
    differ by more than a quarter are other shapes (0)."""
    a, b = _ink(a), _ink(b)
    if a is None or b is None:
        return 0.0
    ra, rb = a.shape[1] / a.shape[0], b.shape[1] / b.shape[0]
    if abs(ra - rb) > 0.25 * max(ra, rb) and max(a.shape[1], b.shape[1]) > 0.3 * max(a.shape[0], b.shape[0]):
        return 0.0  # (thin marks, 1 and l, are compared by shape alone)
    w = max(3, int(round(SHAPE_H * (ra + rb) / 2)))
    x = cv2.GaussianBlur(cv2.resize(a, (w, SHAPE_H), interpolation=cv2.INTER_AREA), (0, 0), 1.0)
    y = cv2.GaussianBlur(cv2.resize(b, (w, SHAPE_H), interpolation=cv2.INTER_AREA), (0, 0), 1.0)
    x, y = x - x.mean(), y - y.mean()
    d = float(np.sqrt((x * x).sum() * (y * y).sum()))
    return float((x * y).sum() / d) if d > 0 else 0.0


# ------------------------------------------------------------------ cutting

def _upright(quad) -> bool:
    q = np.array(quad, np.float32)
    w = float(np.linalg.norm(q[1] - q[0]))
    h = float(np.linalg.norm(q[3] - q[0]))
    return w > h and abs(float(q[1][1] - q[0][1])) < 0.1 * h


def kind(c: str) -> str:
    """Which letters a character is measured against: "H" for Han characters (and
    other full-width ones), "A" for the rest, whose measure is the height of digits
    and capitals."""
    import unicodedata

    return "H" if unicodedata.east_asian_width(c) in ("W", "F") else "A"


def _is_ref(c: str) -> bool:
    """Characters whose ink sets a line's measure: digits and capitals (one height,
    on the baseline) and Han characters."""
    return (c.isascii() and (c.isdigit() or c.isupper())) or (kind(c) == "H" and c.isalnum())


def references(glyphs: dict[str, dict]) -> dict[str, tuple[float, float]]:
    """A line's measures from its letters (char -> {"ink_h", "bottom"}): for "A"
    (digits and capitals) and "H" (Han characters), the median ink height and the
    median ink bottom (the baseline). A kind the line has none of is left out."""
    out = {}
    for k in ("A", "H"):
        hs = [(g["ink_h"], g["bottom"]) for c, g in glyphs.items() if _is_ref(c) and kind(c) == k and g["ink_h"] >= 3]
        if hs:
            bottoms = [b for c, g in glyphs.items() if _is_ref(c) and kind(c) == k and c not in "QJ" and g["ink_h"] >= 3
                       for b in (g["bottom"],)] or [b for _h, b in hs]
            out[k] = (float(statistics.median(h for h, _b in hs)), float(statistics.median(bottoms)))
    return out


def _touches(alpha_strip: np.ndarray, x0_strip: int, box) -> bool:
    """Whether ink runs into a glyph's ink box from beside it: the columns just left
    and right of the box hold ink at its height (a letter joined to its neighbour)."""
    x0, y0, x1, y1 = box
    h, w = alpha_strip.shape
    a, b = max(0, y0), min(h, y1)
    for x in (x0 - x0_strip - 1, x1 - x0_strip):
        if 0 <= x < w and b > a and (alpha_strip[a:b, x] > 0.5).any():
            return True
    return False


def cut_samples(pixels: np.ndarray, lines) -> list[tuple[Style, list[dict]]]:
    """The letters worth keeping from ``lines`` of ``pixels`` (BGR, as opened): for
    each line that lends at least ``MIN_SAMPLES``, its style and the samples, as
    {"char", "png" (bytes, alpha), "ink_h", "line_h", "ref", "ref_h", "drop", "conf"}.
    A letter is measured against its line's digits and capitals, a Han character
    against its Han characters (``ref`` "A" or "H"): ``ref_h`` is their ink height and
    ``drop`` where its ink's bottom is from their baseline, in ``ref_h`` (below > 0).
    Letters joined to a neighbour, or whose ink is not as tall as the line's other
    digits and capitals, are not kept. ``lines``: (quad, chars) with chars as (char,
    box, conf), pixels."""
    from .raster_edit import _ink_gray, donor_glyphs

    out = []
    H = pixels.shape[0]
    for quad, chars in lines:
        if not chars or not all(len(c) == 1 for c, _b, _f in chars) or not _upright(quad):
            continue
        q = np.array(quad, np.float32)
        lh = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
        if lh < MIN_LINE_PX:
            continue
        region, rx, ry = _region(pixels, quad)
        if region.size == 0 or float(np.median(region)) < 128:
            continue  # light print on a dark ground: not cut as dark ink on paper
        wanted = {c for c, _b, f in chars if c.strip() and f >= SURE}
        if len(wanted) < MIN_SAMPLES:
            continue
        got = donor_glyphs(pixels, [(quad, chars)], wanted, min_conf=SURE, ink_box=True)
        if len(got) < MIN_SAMPLES:
            continue
        style = line_style(pixels, quad, chars)
        if style is None:
            continue
        # the strip the glyphs were cut from, a little taller than the line's box
        t0, t1 = int(max(0, q[:, 1].min() - 0.15 * lh)), int(min(H, q[:, 1].max() + 0.15 * lh))
        strip_px = pixels[t0:t1, rx:rx + region.shape[1]]
        strip = _alpha(_ink_gray(strip_px)) if strip_px.size else None
        glyphs = {c: {"ink_h": g["ink_h"], "bottom": g["ink_box"][3]} for c, g in got.items()}
        refs = references(glyphs)
        samples = []
        for c, g in got.items():
            box = g["ink_box"]
            if strip is not None and _touches(strip, rx, (box[0], box[1] - t0, box[2], box[3] - t0)):
                continue
            k = kind(c) if kind(c) in refs else next(iter(refs), None)
            if k is None:
                continue
            ref_h, base = refs[k]
            if _is_ref(c) and kind(c) == "A" and abs(g["ink_h"] - ref_h) > 0.25 * ref_h:
                continue  # a digit or capital not as tall as the others: cut with something else
            samples.append({"char": c, "png": base64.b64decode(g["png"]), "ink_h": g["ink_h"], "line_h": round(lh, 2),
                            "ref": k, "ref_h": round(ref_h, 2), "drop": round((box[3] - base) / ref_h, 4),
                            "conf": g["conf"]})
        if len(samples) < MIN_SAMPLES:
            continue
        style = replace(style, soft=round(statistics.median(softness(_decode(sm["png"])) for sm in samples), 3))
        out.append((style, samples))
    return out


def line_glyphs(pixels: np.ndarray, quad, chars, min_conf: float = 0.5) -> dict[str, dict]:
    """The letters of the line being changed, to tell which groups of the library
    look like it and how big and where their letters go: char -> {"alpha", "ink_h",
    "bottom"} (pixels)."""
    from .raster_edit import donor_glyphs

    wanted = {c for c, _b, _f in chars if c.isalnum()}
    if not wanted or not all(len(c) == 1 for c, _b, _f in chars):
        return {}
    got = donor_glyphs(pixels, [(quad, chars)], wanted, min_conf=min_conf, ink_box=True)
    return {c: {"alpha": _decode(g["png"]), "ink_h": g["ink_h"], "bottom": g["ink_box"][3]} for c, g in got.items()}


def lines_in_pixels(path: str, pno: int, ocr_lines) -> tuple[np.ndarray, list] | None:
    """A page's image as opened and OCR's lines (PDF user space, as the OCR worker
    gives them) in its pixels; None when the page is not one image (a native page)."""
    import pymupdf

    from ..document.pdf.page_space import to_mupdf

    from ..document import raster

    try:
        doc = pymupdf.open(path)
    except Exception:  # noqa: BLE001  an unreadable file lends nothing
        return None
    try:
        try:
            im = raster.load(doc, pno, None if doc.is_pdf else path, 0)
        except raster.RasterError:
            return None
        m = to_mupdf(doc[pno]) * im.to_pixel

        def px(pts):
            return [((pymupdf.Point(x, y) * m).x, (pymupdf.Point(x, y) * m).y) for x, y in pts]

        H, W = im.original.shape[:2]
        lines = []
        for ln in ocr_lines:
            if not ln.get("chars") or ln.get("orientation"):  # (a column's cells are no line's characters)
                continue
            quad = [list(p) for p in px(ln["quad"])]
            if not all(-1 <= x <= W + 1 and -1 <= y <= H + 1 for x, y in quad):
                continue
            chars = []
            for c in ln["chars"]:
                pts = px(c["quad"])
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                chars.append((c["char"], [min(xs), min(ys), max(xs), max(ys)], float(c["confidence"])))
            lines.append((quad, chars))
        return im.original, lines
    finally:
        doc.close()


# ------------------------------------------------------------------ the library

class GlyphLibrary:
    """``glyphs/`` in ``folder``: ``settings.json`` (on or off), ``index.json``
    (groups, their styles and samples, pages collected) and a folder of PNGs per
    group. Safe to use from several threads."""

    def __init__(self, folder: Path):
        self.root = Path(folder) / "glyphs"
        self._lock = threading.RLock()
        self._index: dict | None = None
        self._stamp: tuple | None = None  # index.json as last read or written

    # -- settings
    def settings(self) -> dict:
        try:
            s = json.loads((self.root / "settings.json").read_text("utf-8"))
        except (OSError, ValueError):
            s = {}
        folders = s.get("folders", [])
        return {"enabled": bool(s.get("enabled", False)),
                "folders": [str(f) for f in folders if isinstance(f, str)] if isinstance(folders, list) else []}

    @property
    def enabled(self) -> bool:
        return self.settings()["enabled"]

    def set_enabled(self, on: bool) -> None:
        self._set(enabled=bool(on))

    def set_folders(self, folders: list[str]) -> None:
        """The folders to read old documents from (the Plugins panel's list, which
        the batch tool reads too); kept in order, each once."""
        self._set(folders=list(dict.fromkeys(str(f) for f in folders if str(f).strip())))

    def _set(self, **changes) -> None:
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            self._write(self.root / "settings.json", {**self.settings(), **changes})

    # -- index
    def _file_stamp(self) -> tuple | None:
        try:
            st = (self.root / "index.json").stat()
            return st.st_mtime_ns, st.st_size
        except OSError:
            return None

    def _load(self) -> dict:
        if self._index is not None and self._file_stamp() != self._stamp:
            self._index = None  # changed by another program (the batch tool): read again
        if self._index is None:
            self._stamp = self._file_stamp()
            try:
                ix = json.loads((self.root / "index.json").read_text("utf-8"))
                if ix.get("format") != FORMAT:
                    raise ValueError
            except (OSError, ValueError):
                ix = {"format": FORMAT, "groups": {}, "seen": []}
            self._index = ix
        return self._index

    def _save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self._write(self.root / "index.json", self._load())
        self._stamp = self._file_stamp()

    @staticmethod
    def _write(path: Path, data) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
        os.replace(tmp, path)

    def info(self) -> dict:
        with self._lock:
            ix = self._load()
            groups = ix["groups"]
            samples = sum(len(v) for g in groups.values() for v in g["chars"].values())
            chars = len({c for g in groups.values() for c in g["chars"]})
            return {"enabled": self.enabled, "groups": len(groups), "chars": chars, "samples": samples,
                    "bytes": sum(g.get("bytes", 0) for g in groups.values()), "pages": len(ix["seen"]),
                    "folder": str(self.root), "folders": self.settings()["folders"]}

    def groups(self) -> list[dict]:
        """Each group's id, style, lines, characters (most samples first) and size."""
        with self._lock:
            out = []
            for gid, g in self._load()["groups"].items():
                chars = sorted(g["chars"], key=lambda c: (-len(g["chars"][c]), c))
                out.append({"id": gid, "style": dict(g["style"]), "lines": g["lines"], "chars": "".join(chars),
                            "samples": sum(len(v) for v in g["chars"].values()), "bytes": g.get("bytes", 0),
                            "used": g.get("used", 0)})
            return sorted(out, key=lambda g: -g["samples"])

    def samples_of(self, gid: str) -> dict | None:
        """One group's style and samples: {"style", "chars": char -> [(alpha 0..1,
        index entry)]}, or None when there is no such group."""
        with self._lock:
            g = self._load()["groups"].get(gid)
            if g is None:
                return None
            chars = {}
            for c, have in g["chars"].items():
                got = [(a, dict(e)) for e in have if (a := self._alpha_of(gid, e)) is not None]
                if got:
                    chars[c] = got
            return {"style": dict(g["style"]), "chars": chars}

    def clear(self) -> None:
        """Delete every group and sample (the settings stay)."""
        with self._lock:
            for p in self.root.iterdir() if self.root.exists() else ():
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
            (self.root / "index.json").unlink(missing_ok=True)
            self._index = None
            self._stamp = None

    # -- collecting
    def seen(self, key: str) -> bool:
        with self._lock:
            return key in self._load()["seen"]

    def add(self, key: str | None, lines: list[tuple[Style, list[dict]]]) -> int:
        """Keep the samples ``cut_samples`` found on a page (``key`` names it: a page
        is collected once). Returns how many were kept."""
        with self._lock:
            ix = self._load()
            if key is not None:
                if key in ix["seen"]:
                    return 0
                ix["seen"] = (ix["seen"] + [key])[-SEEN_MAX:]
            kept, page = 0, []
            for style, samples in lines:
                gid = self._group_for(style, samples, page)
                page.append(gid)
                for s in samples:
                    kept += self._keep(gid, s)
            self._trim()
            self._save()
            return kept

    def _best(self, gid: str, c: str) -> dict | None:
        have = self._load()["groups"][gid]["chars"].get(c)
        return max(have, key=lambda e: e["conf"]) if have else None

    def _alpha_of(self, gid: str, e: dict) -> np.ndarray | None:
        try:
            return _decode((self.root / gid / e["file"]).read_bytes())
        except (OSError, cv2.error, AttributeError):
            return None

    def _measure(self, gid: str, glyphs: dict[str, dict]) -> tuple[float, float] | None:
        """How a group's letters compare with a line's (``glyphs``: char -> {"alpha",
        "ink_h"}), on the letters and digits both have: (median similarity, how much
        bigger the line's are). None when they share none or look like another
        typeface."""
        sims, ratios = [], []
        for c, g in glyphs.items():
            if not c.isalnum():
                continue
            e = self._best(gid, c)
            b = self._alpha_of(gid, e) if e else None
            if b is None:
                continue
            sims.append(similarity(g["alpha"], b))
            if e["ink_h"] >= 3 and g["ink_h"] >= 3:
                ratios.append(g["ink_h"] / e["ink_h"])
        if not sims or not ratios:
            return None
        sim = float(statistics.median(sims))
        return (sim, float(statistics.median(ratios))) if sim >= SHAPE_MIN else None

    def _group_for(self, style: Style, samples: list[dict] = (), page: list[str] = ()) -> str:
        """The group a line's samples join: the closest whose letters look like its
        own, else one that another line of the same page joined and whose style is
        close (lines of one page that share no letter are still one print), else a
        new one."""
        groups = self._load()["groups"]
        glyphs = {s["char"]: {"alpha": _decode(s["png"]), "ink_h": s["ink_h"]} for s in samples if s["char"].isalnum()}
        best, best_d = None, None
        for gid, g in groups.items():
            # its letters look like this line's, and are as big, as heavy and as soft
            m = self._measure(gid, glyphs)
            if m is None:
                continue
            d = replace(style, line_h=g["style"]["line_h"] * m[1]).distance(Style(**g["style"]))
            if d is None or (best_d is not None and d >= best_d):
                continue
            best, best_d = gid, d
        if best is None:
            for gid in dict.fromkeys(page):
                d = style.distance(Style(**groups[gid]["style"]))
                if d is not None and (best_d is None or d < best_d):
                    best, best_d = gid, d
        now = int(time.time())
        if best is None:
            best = uuid.uuid4().hex[:8]
            groups[best] = {"style": asdict(style), "lines": 1, "chars": {}, "bytes": 0, "used": now}
            return best
        g = groups[best]
        w = min(g["lines"], STYLE_WEIGHT_MAX)
        old = g["style"]

        def mix(a, b):
            return round((a * w + b) / (w + 1), 3)

        pitch = mix(old["pitch"], style.pitch) if old["pitch"] and style.pitch else (old["pitch"] or style.pitch)
        soft = old.get("soft")
        soft = mix(soft, style.soft) if soft is not None and style.soft is not None else (
            style.soft if soft is None else soft)
        g["style"] = {"line_h": mix(old["line_h"], style.line_h), "stroke": mix(old["stroke"], style.stroke),
                      "pitch": pitch, "soft": soft}
        g["lines"] += 1
        g["used"] = now
        return best

    def _keep(self, gid: str, s: dict) -> int:
        g = self._load()["groups"][gid]
        have = g["chars"].setdefault(s["char"], [])
        if len(have) >= PER_CHAR:
            worst = min(range(len(have)), key=lambda i: have[i]["conf"])
            if have[worst]["conf"] >= s["conf"]:
                return 0
            self._drop_file(gid, have.pop(worst))
        name = f"{uuid.uuid4().hex[:12]}.png"
        folder = self.root / gid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(s["png"])
        have.append({"file": name, **{k: s[k] for k in SAMPLE_KEYS}, "size": len(s["png"])})
        g["bytes"] = g.get("bytes", 0) + len(s["png"])
        return 1

    def _drop_file(self, gid: str, e: dict) -> None:
        (self.root / gid / e["file"]).unlink(missing_ok=True)
        g = self._load()["groups"][gid]
        g["bytes"] = max(0, g.get("bytes", 0) - e.get("size", 0))

    def _trim(self) -> None:
        groups = self._load()["groups"]
        while groups and sum(g.get("bytes", 0) for g in groups.values()) > LIMIT_BYTES:
            gid = min(groups, key=lambda k: groups[k].get("used", 0))
            shutil.rmtree(self.root / gid, ignore_errors=True)
            del groups[gid]

    def merge(self, other: GlyphLibrary) -> int:
        """Take in the groups of a library made on another computer (the batch
        tool's folder): each of its lines' styles joins the closest group here.
        Returns the samples kept."""
        kept = 0
        with self._lock:
            for gid, g in other._load()["groups"].items():
                style = Style(**g["style"])
                samples = []
                for c, have in g["chars"].items():
                    for e in have:
                        try:
                            png = (other.root / gid / e["file"]).read_bytes()
                        except OSError:
                            continue
                        samples.append({"char": c, "png": png, **{k: e[k] for k in SAMPLE_KEYS}})
                if samples:
                    kept += self.add(None, [(style, samples)])
            ix = self._load()
            ix["seen"] = list(dict.fromkeys(ix["seen"] + other._load()["seen"]))[-SEEN_MAX:]
            self._save()
        return kept

    # -- using
    def lookup(self, chars: str, style: Style, glyphs: dict[str, dict]) -> dict[str, dict]:
        """Samples for ``chars`` for the line ``glyphs`` (``line_glyphs``) are of:
        only from groups of its style whose letters look like the line's own (they
        must share one at least: a group nothing can be compared with is not used),
        the group that has the most of ``chars`` first, so the new letters agree.

        Returns char -> {"png" (bytes, alpha), "group", "scale", "bottom"}: the sample
        is scaled by ``scale`` and its ink's bottom goes to ``bottom`` (pixels), so it
        is as big as the line's own digits and capitals (or Han characters) and sits
        on their baseline. A character the line has nothing to measure it by (a Han
        character on a line without any) is not given."""
        softs = [softness(g["alpha"]) for c, g in glyphs.items() if c.isalnum()]
        glyphs = {c: g for c, g in glyphs.items() if g.get("bottom") is not None}
        if softs:
            style = replace(style, soft=float(statistics.median(softs)))
        refs = references(glyphs)
        with self._lock:
            groups = self._load()["groups"]
            near = []
            for gid, g in groups.items():
                m = self._measure(gid, glyphs)
                if m is None:
                    continue
                sim, ratio = m
                # the line's letters (not its box: Han characters make it taller) as big as the group's
                if replace(style, line_h=g["style"]["line_h"] * ratio).distance(Style(**g["style"])) is None:
                    continue
                cover = sum(c in g["chars"] for c in set(chars))
                if cover:
                    near.append((-cover, -sim, gid))
            out: dict[str, dict] = {}
            used = set()
            for _n, _s, gid in sorted(near):
                for c in chars:
                    if c in out:
                        continue
                    e = self._best(gid, c)
                    if e is None or e.get("ref") not in refs:
                        continue
                    try:
                        png = (self.root / gid / e["file"]).read_bytes()
                    except OSError:
                        continue
                    ref_h, base = refs[e["ref"]]
                    out[c] = {"png": png, "group": gid, "scale": round(ref_h / e["ref_h"], 4),
                              "bottom": round(base + e["drop"] * ref_h, 2)}
                    used.add(gid)
            if used:
                now = int(time.time())
                for gid in used:
                    groups[gid]["used"] = now
                try:
                    self._save()
                except OSError:
                    pass
            return out


def collect_page(lib: GlyphLibrary, key: str, path: str, pno: int, ocr_lines) -> int:
    """Collect the sure letters of one page (OCR's lines of the page as opened)."""
    if lib.seen(key):
        return 0
    got = lines_in_pixels(path, pno, ocr_lines)
    if got is None:
        lib.add(key, [])
        return 0
    pixels, lines = got
    return lib.add(key, cut_samples(pixels, lines))


# ------------------------------------------------------------------ folders

SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}
MIN_IMAGE_PX = 600  # pictures smaller than this (icons, small screenshots) hold no page of print


def _walk(folders) -> list[Path]:
    """The PDFs and pictures in ``folders`` (or files named), subfolders included;
    hidden folders, app bundles and glyph libraries are passed over."""
    out, seen = [], set()
    for f in folders:
        f = Path(f).expanduser()
        if f.is_file():
            items = [f]
        else:
            items = []
            for root, dirs, names in os.walk(f):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "glyphs"
                                 and not d.endswith((".app", ".bundle", ".framework", ".rgplugin")))
                items += [Path(root) / n for n in sorted(names) if not n.startswith(".")]
        for p in items:
            if p.suffix.lower() in SUFFIXES and p.resolve() not in seen:
                seen.add(p.resolve())
                out.append(p)
    return out


def scanned_pages(path: Path) -> list[int] | str:
    """The pages of a file whose letters are print (scanned pages, pictures), or why
    it lends none: "locked" (needs a password), "native" (a PDF of text), "small" (a
    picture too small to be a page), "unreadable"."""
    import pymupdf

    from ..document.opener import page_is_scan

    try:
        doc = pymupdf.open(str(path))
    except Exception:  # noqa: BLE001
        return "unreadable"
    try:
        if doc.needs_pass:
            return "locked"
        if not doc.is_pdf:
            try:  # the picture's own pixels, not its size at its stated resolution
                pix = pymupdf.Pixmap(str(path))
                w, h = pix.width, pix.height
            except Exception:  # noqa: BLE001
                w, h = doc[0].rect.width, doc[0].rect.height
            return list(range(doc.page_count)) if min(w, h) >= MIN_IMAGE_PX else "small"
        pages = [i for i in range(doc.page_count) if page_is_scan(doc[i])]
        return pages or "native"
    except Exception:  # noqa: BLE001
        return "unreadable"
    finally:
        doc.close()


def doc_key(path: Path) -> str:
    """A file's key as the core opens it (content hash and edit version)."""
    from ..document.opener import content_key

    return content_key(Path(path)) + "_v0"


def find_documents(lib: GlyphLibrary | None, folders, progress=None, cancelled=None) -> dict:
    """The files in ``folders`` whose pages can lend letters: {"files": [{"path",
    "pages" (scanned pages), "new" (not collected yet)}], "skipped": {reason: count}}.
    ``progress(done, total)`` after each file; ``cancelled()`` stops the search."""
    paths = _walk(folders)
    files, skipped = [], {"native": 0, "locked": 0, "small": 0, "unreadable": 0}
    for n, p in enumerate(paths, 1):
        if cancelled and cancelled():
            break
        pages = scanned_pages(p)
        if isinstance(pages, str):
            skipped[pages] += 1
        else:
            new = len(pages)
            if lib is not None:
                try:
                    key = doc_key(p)
                    new = sum(not lib.seen(page_key(key, i)) for i in pages)
                except OSError:
                    skipped["unreadable"] += 1
                    continue
            files.append({"path": str(p), "pages": len(pages), "new": new})
        if progress:
            progress(n, len(paths))
    return {"files": files, "skipped": skipped}


def collect_documents(lib: GlyphLibrary, paths, read, progress=None, cancelled=None) -> dict:
    """Read the scanned pages of ``paths`` not collected yet and keep their letters.
    ``read(path, page)`` gives OCR's result of a page (the core's OCR, as for any
    page); ``progress(done, total, name)`` after each page; ``cancelled()`` stops
    between pages (what was kept stays). Returns {"pages", "kept", "files", "failed"}."""
    todo = []
    for p in paths:
        pages = scanned_pages(Path(p))
        if isinstance(pages, str):
            continue
        try:
            key = doc_key(Path(p))
        except OSError:
            continue
        todo += [(str(p), i, page_key(key, i)) for i in pages if not lib.seen(page_key(key, i))]
    out = {"pages": 0, "kept": 0, "files": len({p for p, _i, _k in todo}), "failed": 0, "total": len(todo)}
    for n, (p, i, key) in enumerate(todo, 1):
        if cancelled and cancelled():
            break
        try:
            res = read(p, i)
            out["kept"] += collect_page(lib, key, p, i, res["lines"])
            out["pages"] += 1
        except Exception as e:  # noqa: BLE001  one bad page does not stop the rest
            if type(e).__name__ in ("RpcFailure", "InterruptedError"):
                raise
            out["failed"] += 1
        if progress:
            progress(n, len(todo), Path(p).name)
    return out


def scaled_piece(sample: dict) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """A sample's alpha (0..1) scaled by its ``scale`` (``lookup``), and its ink box
    (left, top, right, bottom) in the scaled array."""
    a = _decode(sample["png"])
    k = sample["scale"]
    if abs(k - 1) > 0.02:
        size = max(1, int(round(a.shape[1] * k))), max(1, int(round(a.shape[0] * k)))
        a = np.clip(cv2.resize(a, size, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC), 0, 1)
    on = a > 0.3
    rows, cols = np.nonzero(on.any(axis=1))[0], np.nonzero(on.any(axis=0))[0]
    if not len(rows):
        return a, (0, 0, a.shape[1], a.shape[0])
    return a, (int(cols[0]), int(rows[0]), int(cols[-1] + 1), int(rows[-1] + 1))
