"""Changing text in a picture by copying the page's own letters, one character cell at
a time, instead of drawing them with a font.

Small print on a fax or a 150 dpi scan is a typewriter's or a printer's: no installed
font drawn that small matches its shapes, weight and grey, so redrawn digits looked
thinner and fainter than the ones beside them. Here every character that changes is
the pixels of the same character elsewhere: on the line itself first, else one the
user framed, else on another line of the page of about the same height, else, when
the user keeps one, from the glyph library (``render.glyph_library``: letters of other
pages printed the same way, carried in the edit as pictures). The line is
taken as monospaced (typewriters and the printers of faxes are): characters sit on
cells one pitch apart, numbers anchored on the right, text on the left.

``plan`` measures the line and picks the sources; ``apply_ops`` replays the result
(copies the pieces first, then erases, then lays them on, darker wins), so a commit
and every later replay give the same pixels.
"""

from __future__ import annotations

import statistics

import numpy as np

from .raster_edit import RasterOutcome, _erase_box, _ink_box, inpaint

DIGITISH = set("0123456789,.-+$¥￥€£%")


class MissingGlyphs(ValueError):
    def __init__(self, chars: str):
        super().__init__(f"the page has no {chars} to copy: frame one with Take from the page")
        self.chars = chars

    def library_hint(self) -> str:
        """The message when the user keeps no glyph library: turning it on may find them later."""
        chars = self.chars
        return f"the page has no {chars} to copy: frame one with Take from the page, or turn on the glyph library in Plugins"


def _b64(a: bytes) -> str:
    import base64

    return base64.b64encode(a).decode("ascii")


def _centre(box) -> float:
    return (box[0] + box[2]) / 2


def _baseline(pixels, lchars, centres, pitch, lt, lb) -> float | None:
    """The line's baseline: the median bottom of the ink of its letters and digits."""
    bottoms = []
    for (c, _b, _f), cx in zip(lchars, centres):
        if c.isalnum() and c not in "gjpqy":
            box = _ink_box(pixels, (cx - pitch / 2, lt - 1, cx + pitch / 2, lb + 1))
            if box is not None:
                bottoms.append(box[3])
        if len(bottoms) >= 9:
            break
    return float(statistics.median(bottoms)) if bottoms else None


def _grid(pixels, chars, centres, pitch, top, bottom) -> list[float]:
    """The cells' centres on an even grid fitted to the ink of the characters: OCR's
    boxes are approximate, typewriter cells are not. A wide gap (two columns read as
    one line) starts another grid."""
    groups, start = [], 0
    for i in range(1, len(centres) + 1):
        if i == len(centres) or centres[i] - centres[i - 1] > 1.6 * pitch:
            groups.append((start, i))
            start = i
    out = list(centres)
    for a, b in groups:
        pts = []
        for i in range(a, b):
            if not chars[i][0].strip():
                continue
            box = _ink_box(pixels, (centres[i] - pitch / 2, top - 1, centres[i] + pitch / 2, bottom + 1))
            if box is not None and chars[i][0] not in ".,'-":  # marks do not fill their cell's middle
                pts.append((i - a, (box[0] + box[2]) / 2))
        if len(pts) >= 2:
            xs = np.array([k for k, _ in pts], np.float64)
            ys = np.array([c for _, c in pts], np.float64)
            step, first = np.polyfit(xs, ys, 1)
            if 0.6 * pitch < step < 1.5 * pitch:
                out[a:b] = [float(first + k * step) for k in range(b - a)]
    return out


def plan(pixels: np.ndarray, quad, chars, old_text: str, new_text: str, anchor: str | None = None,
         picked: dict | None = None, page_lines=(), library=None) -> dict:
    """``quad``/``chars``: the line in the picture's pixels (chars as (char, box, conf));
    ``picked``: char -> box the user framed; ``page_lines``: other lines as (quad, chars);
    ``library``: (chars, Style, line glyphs) -> char -> sample, the glyph library's ``lookup``, asked
    last. Gives the operations, or raises MissingGlyphs naming the characters found nowhere."""
    if len(chars) != len(old_text) or len(chars) < 2:
        raise ValueError("the line's characters were not read one by one: change it as text instead")
    q = np.array(quad, np.float32)
    top, bottom = float(q[:, 1].min()), float(q[:, 1].max())
    centres = [_centre(b) for _c, b, _f in chars]
    steps = [b - a for a, b in zip(centres, centres[1:]) if b > a]
    pitch = statistics.median(steps) if steps else (bottom - top) * 0.6
    centres = _grid(pixels, chars, centres, pitch, top, bottom)
    base = _baseline(pixels, chars, centres, pitch, top, bottom) or bottom
    if anchor not in ("left", "right"):
        changed = {c for c in new_text} ^ {c for c in old_text}
        anchor = "right" if changed and changed <= DIGITISH | {" "} else "left"
    shift = len(new_text) - len(old_text)

    def old_index(j: int) -> int:  # the old cell under new character j
        return j - shift if anchor == "right" else j

    def centre_of(j: int) -> float:
        i = old_index(j)
        if 0 <= i < len(centres):
            return centres[i]
        return centres[0] + i * pitch if i < 0 else centres[-1] + (i - len(centres) + 1) * pitch

    def frame(cx: float, b_top: float = top, b_bottom: float = bottom):
        return (cx - pitch / 2, b_top - 1, cx + pitch / 2, b_bottom + 1)

    # cells that change: an old character with another (or none) over it
    keep = {old_index(j) for j, c in enumerate(new_text) if 0 <= old_index(j) < len(old_text)
            and old_text[old_index(j)] == c}
    erase = []
    for i, (c, b, _f) in enumerate(chars):
        if i in keep or not c.strip():
            continue
        box = _ink_box(pixels, frame(centres[i]))
        if box is not None:
            erase.append([box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1])

    # where each character to draw comes from: (ink box, the bottom of its line)
    def own(c: str):
        for i, (oc, b, f) in enumerate(chars):
            if oc == c and f >= 0.5:
                box = _ink_box(pixels, frame(centres[i]))
                if box is not None:
                    return box, base
        return None

    def elsewhere(c: str):
        h = bottom - top
        for lq, lchars in page_lines:
            lq = np.array(lq, np.float32)
            lt, lb = float(lq[:, 1].min()), float(lq[:, 1].max())
            if abs((lb - lt) - h) > 0.3 * h:
                continue
            lc = [_centre(b) for _c, b, _f in lchars]
            ls = [b - a for a, b in zip(lc, lc[1:]) if b > a]
            lp = statistics.median(ls) if ls else pitch
            for (oc, b, f), cx in zip(lchars, lc):
                if oc == c and f >= 0.8:
                    box = _ink_box(pixels, (cx - lp / 2, lt - 1, cx + lp / 2, lb + 1))
                    if box is not None:
                        return box, _baseline(pixels, lchars, lc, lp, lt, lb) or lb
        return None

    sources, missing = {}, []
    for c in dict.fromkeys(ch for j, ch in enumerate(new_text) if ch.strip() and old_index(j) not in keep):
        found = None
        if picked and c in picked:
            box = _ink_box(pixels, picked[c][:4])
            if box is not None:  # a letter or digit sits on its baseline: its own ink's bottom
                found = (box, box[3] if c.isalnum() else max(picked[c][1], picked[c][3]))
        found = found or own(c) or elsewhere(c)
        if found is None:
            missing.append(c)
        else:
            sources[c] = found
    lib = {}
    if missing and library is not None:
        from .glyph_library import line_glyphs, line_ink, line_style

        style = line_style(pixels, quad, chars)
        glyphs = line_glyphs(pixels, quad, chars)
        if style is not None and glyphs:
            lib = library("".join(missing), style, glyphs)
        missing = [c for c in missing if c not in lib]
    if missing:
        raise MissingGlyphs("".join(missing))
    ink = line_ink(pixels, quad) if lib else None

    pastes = []
    for j, c in enumerate(new_text):
        if not c.strip() or old_index(j) in keep:
            continue
        if c in lib:  # a letter of another page: its picture, at this line's size, on this line's baseline
            import cv2

            from .glyph_library import scaled_piece

            a, (ix0, _iy0, ix1, iy1) = scaled_piece(lib[c])  # as big as this line's letters
            ok, buf = cv2.imencode(".png", np.round(a * 255).astype(np.uint8))
            if not ok:
                raise MissingGlyphs(c)
            x = centre_of(j) - (ix0 + ix1) / 2
            y = lib[c]["bottom"] - iy1  # on this line's baseline
            pastes.append({"png": _b64(buf.tobytes()), "to": [round(x, 2), round(y, 2)], "ink": ink})
            continue
        (x0, y0, x1, y1), src_bottom = sources[c]
        cx = centre_of(j)
        dx = cx - (x0 + x1) / 2
        dy = base - src_bottom
        pastes.append({"src": [x0 - 1, y0 - 1, x1 + 1, y1 + 1], "to": [round(x0 - 1 + dx, 2), round(y0 - 1 + dy, 2)]})
    out = {"erase": erase, "paste": pastes, "anchor": anchor, "pitch": round(pitch, 3)}
    if lib:
        out["library"] = "".join(lib)
    return out


def apply_ops(pixels: np.ndarray, ops: dict, dry_run: bool = False) -> tuple[RasterOutcome, np.ndarray | None]:
    """Copy the pieces, erase the old characters, lay the pieces on (darker wins)."""
    import zlib

    H, W = pixels.shape[:2]
    pieces = []
    for p in ops["paste"]:
        if "png" in p:  # from the glyph library: alpha laid on in the line's ink
            import base64

            import cv2

            a = cv2.imdecode(np.frombuffer(base64.b64decode(p["png"]), np.uint8), cv2.IMREAD_GRAYSCALE)
            if a is None:
                continue
            a = a.astype(np.float32)[..., None] / 255.0
            ink = np.array(p.get("ink") or [0, 0, 0], np.float32)
            piece = np.clip(np.round(255.0 - a * (255.0 - ink)), 0, 255).astype(np.uint8)
            if pixels.ndim == 2:
                piece = piece[..., 0]
            pieces.append((piece, int(round(p["to"][0])), int(round(p["to"][1]))))
            continue
        x0, y0, x1, y1 = (int(round(v)) for v in p["src"])
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if x1 - x0 >= 1 and y1 - y0 >= 1:
            pieces.append((pixels[y0:y1, x0:x1].copy(), int(round(p["to"][0])), int(round(p["to"][1]))))
    out = pixels.copy()
    boxes = []
    try:
        for k, b in enumerate(ops["erase"]):
            box = (max(0, int(b[0])), max(0, int(b[1])), min(W, int(b[2])), min(H, int(b[3])))
            _erase_box(out, box, zlib.crc32(f"glyphs|{k}|{box}".encode()), ink_only=False)
            boxes.append(box)
    except inpaint.ComplexBackground as e:
        return RasterOutcome("complex_background", str(e)), None
    for piece, dx, dy in pieces:
        px0, py0 = max(0, dx), max(0, dy)
        px1, py1 = min(W, dx + piece.shape[1]), min(H, dy + piece.shape[0])
        if px1 <= px0 or py1 <= py0:
            continue
        part = piece[py0 - dy:py1 - dy, px0 - dx:px1 - dx]
        out[py0:py1, px0:px1] = np.minimum(out[py0:py1, px0:px1], part)
        boxes.append((px0, py0, px1, py1))
    if not boxes:
        return RasterOutcome("ok", bbox=None), (None if dry_run else out)
    bbox = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
    return RasterOutcome("ok", bbox=bbox), (None if dry_run else out)
