"""Spike D: take a scanned page apart into objects and rebuild it.

    uv run --project core python core/bench/spike_d_rebuild.py IMAGE OUT_DIR [--dpi 300] [--truth X.json]

1. Objects. OCR finds the text lines; spaces the recogniser dropped at
   script boundaries are put back and lines are cut at very wide gaps
   (``runs``). Each run is fitted with the product's own font matching and
   inverse rendering (font, size, width, tracking, tilt, colour), as when a
   scan is edited, on the image with seal ink made transparent. Seals are
   found by colour (``ocr.seals``).
2. Background. Every line's ink is erased with the product's inpainting
   (``render.inpaint``); rules, figures and paper stay. A seal that lies over
   text stays in the background together with the text under it (separating
   the two would mean repainting one of them).
3. Each text run becomes an object in two forms:
   * pixels: the line cut from the scan with an alpha channel computed
     against the erased background, so background + object gives the scan
     back exactly (``a * C + (1 - a) * bg = scan``);
   * font: the fitted text, drawn with the fitted installed font.
4. Outputs:
   * ``<name>-pixels.pdf``: background + pixel objects + invisible text
     (searchable, copyable);
   * ``<name>-font.pdf``: background + real text with the fitted fonts
     embedded as subsets (editable in a PDF editor);
   * ``<name>.svg``: Inkscape layers background / seals / text (pixels) /
     text (font, hidden); text is ``<text>`` with the subset font embedded.
5. Report (``<name>-report.json``): how close each rebuilt page renders to
   the scan, whether the text reads back (PDF text and a second OCR pass),
   font choices against ``--truth`` (from ``tools/gen_testset/gen_spike_d.py``).
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from reglyph_core.fonts import embed
from reglyph_core.fonts.embed import FallbackError, FallbackFonts
from reglyph_core.fonts.index import FontFace, FontIndex
from reglyph_core.fonts.match import CharBox, _binarize, _snap_to_gaps, match, trim_to_text
from reglyph_core.fonts.substitute import usual_faces
from reglyph_core.ocr import seals
from reglyph_core.ocr.models import find_models
from reglyph_core.ocr.pipeline import OcrPipeline
from reglyph_core.render import inpaint
from reglyph_core.render.inverse import rerank
from reglyph_core.render.raster_edit import _ink
from reglyph_core.render.text_renderer import RenderParams, render
from reglyph_core.rpc.server import default_cache_dir
from reglyph_core.text.script import detect


_subsets: dict = {}


def _subset(face: FontFace, chars: set[str]):
    """``embed._subset``, remembered: each call loads the whole font file
    (seconds for a large CJK OpenType font)."""
    key = (face.id, frozenset(chars))
    if key not in _subsets:
        _subsets[key] = _orig_subset(face, chars)
    return _subsets[key]


_orig_subset = embed._subset
embed._subset = _subset  # FallbackFonts looks it up in its module


@dataclass
class TextObject:
    text: str
    quad: list  # trimmed line quad, image px (tl, tr, br, bl)
    face: FontFace
    params: RenderParams
    origin: tuple[float, float]  # baseline start, image px
    residual: float
    alternatives: list[str]
    under_seal: bool = False
    box: tuple[int, int, int, int] | None = None  # pixel object's box (x0, y0, x1, y1)
    rgba: np.ndarray | None = None
    char_x: list[float] = field(default_factory=list)
    advance: float = 0.0


@dataclass
class SealObject:
    box: tuple[int, int, int, int]
    color: str
    separate: bool  # False: over text, left in the background
    rgba: np.ndarray | None = None


def _box(q) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in q], [p[1] for p in q]
    return min(xs), min(ys), max(xs), max(ys)


def _overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# ---------------------------------------------------------------- analysis


@dataclass
class Run:
    text: str
    quad: list
    chars: list  # (char, (x0, y0, x1, y1)) image px


SPACE_GAP = 0.26  # blank ink columns, in line heights, that make a space at a script boundary
SPLIT_GAP = 0.9  # ... that make two objects


def _punct(c: str) -> bool:
    import unicodedata

    return unicodedata.category(c)[0] in "PS"


def runs(gray: np.ndarray, line) -> list[Run]:
    """The OCR line with the spaces it dropped at script boundaries put back
    (``戶號 0912`` is read as ``戶號0912``; fitted without the space, the font
    flow squeezes the whole line to cover the gap), cut into separate runs at
    very wide gaps (a full-width space, a tab stop). Spaces are measured from
    blank ink columns between characters; the recogniser's own spaces stay."""
    from reglyph_core.ocr.pipeline import sub_quad

    quad = np.array(line.quad, np.float32)
    qx0, qy0, qx1, qy1 = _box(line.quad)
    lh = max(1.0, qy1 - qy0)
    x0, y0, x1, y1 = int(max(0, qx0)), int(max(0, qy0)), int(qx1) + 1, int(qy1) + 1
    cols = _binarize(gray[y0:y1, x0:x1]).any(axis=0)
    chars = [(c.char, _box(c.quad)) for c in line.chars]
    out: list[list] = [[]]
    prev = None  # last non-space character and its box
    spaced = False  # an OCR space since ``prev``
    for ch, box in chars:
        if ch.isspace():
            spaced = True
            out[-1].append((ch, box))
            continue
        if prev is not None:
            pa, pb = prev
            lo, hi = int((pb[0] + pb[2]) / 2 - x0), int((box[0] + box[2]) / 2 - x0)
            seg = cols[max(0, lo):max(0, hi)]
            best = run = end = 0
            for k, ink in enumerate(seg):
                run = 0 if ink else run + 1
                if run > best:
                    best, end = run, k + 1
            gap = best / lh
            if gap >= SPLIT_GAP:
                out.append([])
            elif (not spaced and gap >= SPACE_GAP and _wide(pa) != _wide(ch)
                  and not _punct(pa) and not _punct(ch)):
                g0 = x0 + max(0, lo) + end - best
                out[-1].append((" ", (g0, qy0, g0 + best, qy1)))
        out[-1].append((ch, box))
        prev, spaced = (ch, box), False
    res = []
    span = max(1.0, qx1 - qx0)
    for piece in out:
        while piece and piece[0][0].isspace():
            piece.pop(0)
        while piece and piece[-1][0].isspace():
            piece.pop()
        if not piece:
            continue
        u0 = max(0.0, (piece[0][1][0] - qx0) / span)
        u1 = min(1.0, (piece[-1][1][2] - qx0) / span)
        q = sub_quad(quad, u0, u1, 0.0, 1.0) if len(out) > 1 else line.quad
        res.append(Run("".join(c for c, _ in piece), [list(p) for p in q], piece))
    return res


def _wide(c: str) -> bool:
    import unicodedata

    return unicodedata.east_asian_width(c) in ("W", "F")


def fit_line(img: np.ndarray, gray: np.ndarray, line: Run, index: FontIndex, script: str) -> TextObject | None:
    """Font and render parameters of one run of text (as rpc ``_raster_fit`` does)."""
    H, W = img.shape[:2]
    chars = list(line.chars)
    quad = trim_to_text(gray, [list(p) for p in line.quad], [CharBox(c, b) for c, b in chars])
    x0q, y0q, x1q, y1q = _box(quad)
    lh = y1q - y0q
    x0, y0 = int(max(0, x0q - 0.3 * lh)), int(max(0, y0q - 0.3 * lh))
    x1, y1 = int(min(W, x1q + 0.3 * lh)), int(min(H, y1q + 0.3 * lh))
    crop, gcrop = img[y0:y1, x0:x1], gray[y0:y1, x0:x1]
    rel = [(c, (b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0)) for c, b in chars]
    snapped = _snap_to_gaps(_binarize(gcrop), [CharBox(c, b) for c, b in rel])
    rel = [(c, b) for (c, _), b in zip(rel, snapped)]
    m = match(index, cv2.GaussianBlur(gcrop, (3, 3), 0), [CharBox(c, b) for c, b in rel], script, snap_boxes=True)
    faces = [c.face for c in m.candidates[:3]]
    faces += [f for f in usual_faces(index, line.text) if f.id not in {x.id for x in faces}]
    if not faces:
        return None
    ranked = rerank(crop, line.text, rel, faces, index, top=len(faces))[:3]
    best = ranked[0].result
    by_id = {f.id: f for f in faces}
    face = by_id.get(ranked[0].face_id) or next(f for f in index.faces() if f.id == ranked[0].face_id)
    names = [next((f.postscript_name for f in index.faces() if f.id == r.face_id), "?") for r in ranked]
    r = render(line.text, best.params)
    return TextObject(line.text, quad, face, best.params, (best.origin[0] + x0, best.origin[1] + y0),
                      best.residual, names, char_x=list(r.char_x), advance=r.advance)


def erase_line(bg: np.ndarray, quad, seed: int) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """Erase one line's ink from ``bg`` (in place) the way a raster edit does.
    Returns the mask of what was replaced and its box."""
    H, W = bg.shape[:2]
    q = np.array(quad, np.float32)
    lh = float(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    x0, x1 = int(max(0, q[:, 0].min() - 2 * lh)), int(min(W, q[:, 0].max() + 2 * lh))
    y0, y1 = int(max(0, q[:, 1].min() - 2 * lh)), int(min(H, q[:, 1].max() + 2 * lh))
    crop = bg[y0:y1, x0:x1].copy()
    inner = slice(int(max(0, q[:, 1].min() - lh - y0)), int(min(y1, q[:, 1].max() + lh) - y0))
    ink = _ink(crop, inner)
    region = np.zeros(crop.shape[:2], np.uint8)
    # a little taller than the OCR quad: descenders and accents reach past it
    grow = q.mean(axis=0) + (q - q.mean(axis=0)) * np.array([1.0, 1.25], np.float32)
    cv2.fillPoly(region, [np.round(grow - (x0, y0)).astype(np.int32)], 255)
    out = inpaint.erase(crop, region, ink, lh, seed)
    changed = np.any(out != crop, axis=2)
    bg[y0:y1, x0:x1] = out
    mask = np.zeros((H, W), bool)
    mask[y0:y1, x0:x1] = changed
    return mask, (x0, y0, x1, y1)


def cutout(scan: np.ndarray, bg: np.ndarray, mask: np.ndarray, contrast: float) -> tuple[tuple, np.ndarray]:
    """The scan's pixels where ``mask`` is set, as RGBA over ``bg``: alpha from
    how far each pixel is from the background, colour un-premultiplied, so
    compositing over ``bg`` gives the scan back."""
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return (0, 0, 0, 0), np.zeros((0, 0, 4), np.uint8)
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    s = scan[y0:y1, x0:x1].astype(np.float32)
    b = bg[y0:y1, x0:x1].astype(np.float32)
    m = mask[y0:y1, x0:x1]
    d = np.linalg.norm(s - b, axis=2)
    a = np.clip(d / max(contrast, 1.0), 0, 1) * m
    # where the pixel is further from the paper than the ink is: fully opaque
    a = np.where(a > 0.98, 1.0, a)
    with np.errstate(divide="ignore", invalid="ignore"):
        c = np.where(a[..., None] > 1e-3, (s - (1 - a[..., None]) * b) / a[..., None], s)
    rgba = np.dstack([np.clip(c, 0, 255), a * 255]).round().astype(np.uint8)
    return (x0, y0, x1, y1), rgba


def analyse(img: np.ndarray, index: FontIndex, pipe: OcrPipeline, timing: dict):
    t = time.perf_counter()
    lines = [ln for ln in pipe.run(img) if ln.orientation == 0 and ln.text.strip()]
    timing["ocr_s"] = round(time.perf_counter() - t, 2)
    # fit on the image the OCR read: seal ink made transparent, so a seal over
    # a line does not pass for part of its glyphs
    clean = pipe.prepare(img)
    gray = cv2.cvtColor(clean, cv2.COLOR_BGR2GRAY)
    script = detect([ln.text for ln in lines])
    t = time.perf_counter()
    pieces = [r for ln in lines for r in runs(gray, ln)]
    objs = [o for o in (fit_line(clean, gray, r, index, script) for r in pieces) if o is not None]
    timing["fit_s"] = round(time.perf_counter() - t, 2)
    found = seals.find(img)
    seal_objs = []
    for s, smask in found:
        over = [o for o in objs if _overlap(_box(o.quad), s.box)]
        for o in over:
            o.under_seal = True
        seal_objs.append((SealObject(s.box, s.color, not over), smask))
    t = time.perf_counter()
    bg = img.copy()
    for i, o in enumerate(objs):
        if o.under_seal:
            continue
        mask, _ = erase_line(bg, o.quad, seed=1000 + i)
        contrast = float(np.linalg.norm(np.array(o.params.color, np.float32) -
                                        np.median(bg[mask], axis=0) if mask.any() else 255))
        o.box, o.rgba = cutout(img, bg, mask, contrast)
    for k, (so, smask) in enumerate(seal_objs):
        if not so.separate:
            continue
        x0, y0, x1, y1 = so.box
        lh = max(8.0, (y1 - y0) / 12)
        region = cv2.dilate(smask.astype(np.uint8) * 255, np.ones((5, 5), np.uint8))
        out = inpaint.erase(bg, region, region, lh, seed=5000 + k)
        changed = np.any(out != bg, axis=2)
        bg = out
        so.box, so.rgba = cutout(img, bg, changed, 160.0)
    timing["erase_s"] = round(time.perf_counter() - t, 2)
    return objs, [so for so, _ in seal_objs], bg


# ---------------------------------------------------------------- writers


def _png(a: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", a)
    assert ok
    return buf.tobytes()


def _rgba_png(rgba: np.ndarray) -> bytes:  # BGRA in, PNG (cv2 writes BGRA as RGBA)
    return _png(rgba)


def _text_matrix(o: TextObject, s: float, H_pt: float) -> tuple[float, ...]:
    a = math.radians(o.params.rotation_deg)
    k = math.tan(math.radians(o.params.skew_deg))
    ca, sa = math.cos(a), math.sin(a)
    return (ca, sa, k * ca - sa, k * sa + ca, o.origin[0] / s, H_pt - o.origin[1] / s)


def text_op(o: TextObject, fb, res: str, s: float, H_pt: float, invisible: bool) -> bytes:
    """BT…ET drawing ``o`` with the embedded font, every character at the
    position the renderer gave it (TJ adjustments), so the PDF matches the fit."""
    fs = o.params.size_px / s
    th = o.params.h_scale
    b, g, r = (v / 255 for v in o.params.color)
    parts = []
    for i, ch in enumerate(o.text):
        code = fb.codes.get(ch)
        if code is None:
            continue
        parts.append(f"<{code:04X}>")
        if i + 1 < len(o.text):
            natural = fb.widths.get(code, 1000) / 1000 * fs * th  # pt
            want = (o.char_x[i + 1] - o.char_x[i]) / s
            adj = (natural - want) * 1000 / (fs * th)
            if abs(adj) > 0.05:
                parts.append(f"{adj:.2f}")
    m = " ".join(f"{v:.4f}" for v in _text_matrix(o, s, H_pt))
    mode = "3 Tr" if invisible else "0 Tr"
    return (f"q BT /{res} {fs:.3f} Tf {r:.3f} {g:.3f} {b:.3f} rg {mode} {th * 100:.2f} Tz "
            f"{m} Tm [{' '.join(parts)}] TJ ET Q\n").encode("ascii")


def write_pdf(path: Path, bg: np.ndarray, objs, seal_objs, index: FontIndex, s: float, mode: str) -> dict:
    """``mode`` "pixels": pixel objects + invisible text; "font": visible fitted text.

    Placements are written with 12 significant digits. A renderer still
    resamples a small image a little differently from the same pixels inside
    the page-sized background (MuPDF at any zoom, even 1:1), so the report
    has a control: the scan's own crops laid over the scan, unchanged."""
    H, W = bg.shape[:2]
    u = 1 / s
    doc = pymupdf.open()
    page = doc.new_page(width=W * u, height=H * u)
    placed: list[tuple[int, tuple[int, int, int, int]]] = []  # image xref, pixel box

    def put(box, data):
        x0, y0, x1, y1 = box
        placed.append((page.insert_image(pymupdf.Rect(x0 * u, y0 * u, x1 * u, y1 * u), stream=data), box))

    put((0, 0, W, H), _png(bg))
    for so in seal_objs:
        if so.separate and so.rgba is not None and so.rgba.size:
            put(so.box, _rgba_png(so.rgba))
    fonts = FallbackFonts(doc, index)
    # every character a face draws on the page, subset once (each growth of a
    # subset reloads the whole font file)
    per_face: dict[int, tuple[FontFace, str]] = {}
    for o in objs:
        f, t = per_face.get(o.face.id, (o.face, ""))
        per_face[o.face.id] = (f, t + o.text)
    for f, t in per_face.values():
        try:
            fonts.prepare(page, f, t)
        except FallbackError:
            pass  # reported per line below
    ops, refused = [], []
    for o in objs:
        if o.under_seal:
            invisible = True  # the pixels are in the background
        else:
            invisible = mode == "pixels"
            if mode == "pixels" and o.rgba is not None and o.rgba.size:
                put(o.box, _rgba_png(o.rgba))
        try:
            fb = fonts.prepare(page, o.face, o.text)
        except FallbackError as e:
            refused.append({"text": o.text, "why": str(e)})
            if mode == "font" and not o.under_seal and o.rgba is not None and o.rgba.size:
                put(o.box, _rgba_png(o.rgba))  # keep the pixels instead
            continue
        ops.append(text_op(o, fb, fb.resources[page.xref], s, page.rect.height, invisible))
    names = {im[0]: im[7] for im in page.get_images(full=True)}
    body = [f"q {W * u:.12g} 0 0 {H * u:.12g} 0 0 cm /{names[placed[0][0]]} Do Q"]
    for xref, (x0, y0, x1, y1) in placed[1:]:
        body.append(f"q {(x1 - x0) * u:.12g} 0 0 {(y1 - y0) * u:.12g} {x0 * u:.12g} {(H - y1) * u:.12g} cm "
                    f"/{names[xref]} Do Q")
    data = ("\n".join(body) + "\n").encode("ascii") + b"".join(ops)
    x = doc.get_new_xref()
    doc.update_object(x, "<<>>")
    doc.update_stream(x, data)
    doc.xref_set_key(page.xref, "Contents", f"{x} 0 R")  # replaces what insert_image wrote
    doc.save(path, garbage=3, deflate=True)
    doc.close()
    return {"file": path.name, "bytes": path.stat().st_size, "fonts_refused": refused}


def _esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def write_svg(path: Path, bg: np.ndarray, objs, seal_objs) -> dict:
    H, W = bg.shape[:2]

    def img_tag(box, data, extra=""):
        x0, y0, x1, y1 = box
        return (f'<image x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" {extra}'
                f'href="data:image/png;base64,{base64.b64encode(data).decode()}"/>')

    faces: dict[int, tuple[FontFace, set[str]]] = {}
    for o in objs:
        faces.setdefault(o.face.id, (o.face, set()))[1].update(o.text)
    css, family, refused = [], {}, []
    for fid, (face, chars) in faces.items():
        family[fid] = f"RG{fid}"
        if not face.embeddable:
            family[fid] = face.family  # installed copy only; licence forbids embedding
            refused.append(face.postscript_name)
            continue
        data, *_ = _subset(face, chars)
        fmt, mime = ("opentype", "font/otf") if face.is_cff else ("truetype", "font/ttf")
        css.append(f"@font-face{{font-family:'RG{fid}';src:url(data:{mime};base64,"
                   f"{base64.b64encode(data).decode()}) format('{fmt}');}}")
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
           f'width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
           f"<style>{''.join(css)}</style>",
           '<g id="background" inkscape:groupmode="layer" inkscape:label="Background">',
           img_tag((0, 0, W, H), _png(bg)), "</g>",
           '<g id="seals" inkscape:groupmode="layer" inkscape:label="Seals">']
    out += [img_tag(so.box, _rgba_png(so.rgba)) for so in seal_objs if so.separate and so.rgba is not None
            and so.rgba.size]
    out += ["</g>", '<g id="text-pixels" inkscape:groupmode="layer" inkscape:label="Text (pixels)">']
    out += [img_tag(o.box, _rgba_png(o.rgba), f'data-text="{_esc(o.text)}" ') for o in objs
            if not o.under_seal and o.rgba is not None and o.rgba.size]
    out += ["</g>", '<g id="text-font" inkscape:groupmode="layer" inkscape:label="Text (font)" '
            'style="display:none">']
    for o in objs:
        if o.under_seal:
            continue
        p = o.params
        b, g, r = p.color
        xs = " ".join(f"{x / p.h_scale:.2f}" for x in o.char_x)
        tf = (f"translate({o.origin[0]:.2f},{o.origin[1]:.2f}) rotate({-p.rotation_deg:.3f}) "
              f"skewX({-p.skew_deg:.3f}) scale({p.h_scale:.4f},1)")
        out.append(f'<text transform="{tf}" x="{xs}" y="0" xml:space="preserve" '
                   f"font-family=\"'{family[o.face.id]}'\" font-size=\"{p.size_px:.2f}\" "
                   f'fill="#{r:02x}{g:02x}{b:02x}">{_esc(o.text)}</text>')
    out += ["</g>", "</svg>"]
    path.write_text("\n".join(out), encoding="utf-8")
    return {"file": path.name, "bytes": path.stat().st_size, "fonts_not_embedded": refused}


# ---------------------------------------------------------------- measurements


def render_pdf(path: Path, s: float, shape) -> np.ndarray:
    with pymupdf.open(path) as d:
        pix = d[0].get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False)
        a = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)
    a = cv2.cvtColor(a, cv2.COLOR_RGB2BGR)
    if shape is None:
        return a
    H, W = shape[:2]
    return cv2.resize(a, (W, H), interpolation=cv2.INTER_AREA) if a.shape[:2] != (H, W) else a


def compare(scan: np.ndarray, out: np.ndarray, text_mask: np.ndarray) -> dict:
    d = np.abs(scan.astype(np.int16) - out.astype(np.int16)).max(axis=2)
    mse = float(((scan.astype(np.float32) - out.astype(np.float32)) ** 2).mean())
    return {"mae": round(float(d.mean()), 3), "psnr_db": round(10 * math.log10(255 ** 2 / mse), 2) if mse else 99.0,
            "mae_text": round(float(d[text_mask].mean()), 2) if text_mask.any() else 0.0,
            "mae_rest": round(float(d[~text_mask].mean()), 3),
            "pixels_off_by_32_pct": round(100 * float((d > 32).mean()), 3)}


def composite_objects(bg: np.ndarray, objs, seal_objs) -> np.ndarray:
    """Background + pixel objects, composited here (no PDF renderer in between)."""
    out = bg.astype(np.float32)
    for box, rgba in [(o.box, o.rgba) for o in objs] + [(so.box, so.rgba) for so in seal_objs]:
        if rgba is None or not rgba.size:
            continue
        x0, y0, x1, y1 = box
        a = rgba[..., 3:].astype(np.float32) / 255
        out[y0:y1, x0:x1] = a * rgba[..., :3] + (1 - a) * out[y0:y1, x0:x1]
    return np.clip(out.round(), 0, 255).astype(np.uint8)


def cer(a: str, b: str) -> float:
    a, b = a.replace(" ", ""), b.replace(" ", "")
    if not a:
        return 0.0 if not b else 1.0
    sm = SequenceMatcher(None, a, b, autojunk=False)
    return round(1 - sum(m.size for m in sm.get_matching_blocks()) / max(len(a), len(b)), 4)


def heat(scan: np.ndarray, out: np.ndarray) -> np.ndarray:
    d = np.abs(scan.astype(np.int16) - out.astype(np.int16)).max(axis=2).astype(np.float32)
    d = np.clip(d * 4, 0, 255).astype(np.uint8)
    return cv2.addWeighted(cv2.cvtColor(cv2.cvtColor(scan, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR), 0.35,
                           cv2.applyColorMap(d, cv2.COLORMAP_INFERNO), 0.65, 0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("image", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--dpi", type=float, default=300)
    ap.add_argument("--truth", type=Path)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    name = a.image.stem
    scan = cv2.imread(str(a.image), cv2.IMREAD_COLOR)
    s = a.dpi / 72
    index = FontIndex(default_cache_dir().parent / "fonts.sqlite")
    pipe = OcrPipeline(find_models())
    timing: dict = {}
    t0 = time.perf_counter()
    objs, seal_objs, bg = analyse(scan, index, pipe, timing)
    cv2.imwrite(str(a.out / f"{name}-background.png"), bg)
    t = time.perf_counter()
    outs = {"pixels": write_pdf(a.out / f"{name}-pixels.pdf", bg, objs, seal_objs, index, s, "pixels"),
            "font": write_pdf(a.out / f"{name}-font.pdf", bg, objs, seal_objs, index, s, "font"),
            "svg": write_svg(a.out / f"{name}.svg", bg, objs, seal_objs)}
    timing["write_s"] = round(time.perf_counter() - t, 2)
    timing["total_s"] = round(time.perf_counter() - t0, 2)
    text_mask = np.zeros(scan.shape[:2], bool)
    for o in objs:
        poly = np.array(o.quad, np.float32)
        poly = poly.mean(axis=0) + (poly - poly.mean(axis=0)) * np.array([1.0, 1.25], np.float32)
        m = np.zeros(scan.shape[:2], np.uint8)
        cv2.fillPoly(m, [np.round(poly).astype(np.int32)], 1)
        text_mask |= m.astype(bool)
    ocr_text = "\n".join(o.text for o in objs)
    # what a viewer shows: the scan as a one-image PDF and each rebuild,
    # rendered by the same renderer at the same zoom
    scan_pdf = a.out / f"{name}-scan.pdf"
    with pymupdf.open() as d:
        pg = d.new_page(width=scan.shape[1] / s, height=scan.shape[0] / s)
        pg.insert_image(pg.rect, stream=_png(scan))
        d.save(scan_pdf, deflate=True)
    control = a.out / f"{name}-control.pdf"
    with pymupdf.open() as d:  # the scan, with its own crops at the objects' boxes laid over it
        pg = d.new_page(width=scan.shape[1] / s, height=scan.shape[0] / s)
        pg.insert_image(pg.rect, stream=_png(scan))
        for box in [o.box for o in objs if o.box] + [so.box for so in seal_objs if so.separate]:
            x0, y0, x1, y1 = box
            if x1 > x0 and y1 > y0:
                pg.insert_image(pymupdf.Rect(x0 / s, y0 / s, x1 / s, y1 / s), stream=_png(scan[y0:y1, x0:x1]))
        d.save(control, deflate=True)
    outs["control_tiles_vs_scan_pdf"] = {}
    for zoom in (1.0, 2.0, s):
        ref, got = render_pdf(scan_pdf, zoom, None), render_pdf(control, zoom, None)
        tm = cv2.resize(text_mask.astype(np.uint8), ref.shape[1::-1], interpolation=cv2.INTER_NEAREST) > 0
        outs["control_tiles_vs_scan_pdf"][f"{zoom * 72:.0f}dpi"] = compare(ref, got, tm)
    for mode in ("pixels", "font"):
        f = a.out / f"{name}-{mode}.pdf"
        outs[mode]["vs_scan_pdf"] = {}
        for zoom in (1.0, 2.0, s):  # 72 dpi, 144 dpi, the scan's own
            ref = render_pdf(scan_pdf, zoom, None)
            got = render_pdf(f, zoom, None)
            tm = cv2.resize(text_mask.astype(np.uint8), ref.shape[1::-1], interpolation=cv2.INTER_NEAREST) > 0
            outs[mode]["vs_scan_pdf"][f"{zoom * 72:.0f}dpi"] = compare(ref, got, tm)
    for mode in ("pixels", "font"):
        f = a.out / f"{name}-{mode}.pdf"
        rendered = render_pdf(f, s, scan.shape)
        cv2.imwrite(str(a.out / f"{name}-{mode}-diff.png"), heat(scan, rendered))
        outs[mode]["fidelity"] = compare(scan, rendered, text_mask)
        with pymupdf.open(f) as d:
            pdf_text = d[0].get_text()
        outs[mode]["pdf_text_cer"] = cer(ocr_text.replace("\n", ""), pdf_text.replace("\n", ""))
        reread = "".join(ln.text for ln in pipe.run(rendered))
        outs[mode]["reocr_cer"] = cer(ocr_text.replace("\n", ""), reread)
    outs["background_only"] = compare(scan, bg, text_mask)
    outs["pixels"]["composite_in_numpy"] = compare(scan, composite_objects(bg, objs, seal_objs), text_mask)
    truth = json.loads(a.truth.read_text(encoding="utf-8")) if a.truth else None
    rows = []
    for o in objs:
        row = {"text": o.text, "font": o.face.postscript_name, "embeddable": o.face.embeddable,
               "size_pt": round(o.params.size_px / s, 2), "h_scale": round(o.params.h_scale, 3),
               "tracking_pt": round(o.params.tracking_px / s, 3), "rotation_deg": round(o.params.rotation_deg, 2),
               "color": "#%02x%02x%02x" % o.params.color[::-1], "residual": round(o.residual, 4),
               "ranked": o.alternatives, "under_seal": o.under_seal}
        if truth:
            best = max(truth["lines"], key=lambda t_: SequenceMatcher(None, t_["text"], o.text).ratio())
            row.update(true_text=best["text"], text_cer=cer(best["text"], o.text), true_font=best["font"],
                       true_size_pt=best["size_pt"])
        rows.append(row)
    report = {"image": a.image.name, "size_px": [int(v) for v in scan.shape[1::-1]], "dpi": a.dpi, "timing": timing,
              "lines": rows, "seals": [{"box": [int(v) for v in so.box], "color": so.color, "separate": so.separate}
                                       for so in seal_objs], "outputs": outs}
    if truth:
        found = {o.text for o in objs}
        report["truth_lines"] = len(truth["lines"])
        report["truth_lines_missed"] = [t_["text"] for t_ in truth["lines"]
                                        if max((SequenceMatcher(None, t_["text"], f).ratio() for f in found),
                                               default=0) < 0.6]
    (a.out / f"{name}-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("timing",)}, ensure_ascii=False))
    print("control", {z: (v["psnr_db"], v["mae_text"]) for z, v in outs["control_tiles_vs_scan_pdf"].items()})
    for k in ("pixels", "font"):
        print(k, "vs scan pdf", {z: (v["psnr_db"], v["mae_text"]) for z, v in outs[k]["vs_scan_pdf"].items()})
        print(k, outs[k]["fidelity"], "pdf_text_cer", outs[k]["pdf_text_cer"], "reocr_cer", outs[k]["reocr_cer"],
              "bytes", outs[k]["bytes"])
    print("svg bytes", outs["svg"]["bytes"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
