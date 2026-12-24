"""Pixel access to the image behind a page (phase 6).

Three kinds of picture carry text as pixels:
* an image document (PNG, JPEG, TIFF, WebP, BMP): the page is the image;
* a scanned PDF page: an image XObject covering (most of) the page;
* a picture on an ordinary PDF page (a logo in a web page printed to PDF):
  one image XObject, found under the line clicked (``find_picture``).

Edits work at the image's own resolution, never on a re-rendered copy, so
the untouched pixels stay exactly as they were. For PDFs the original image
object (dictionary and encoded bytes) is kept, so restoring a page puts back
the very same bytes.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
import pymupdf


class RasterError(Exception):
    pass


@dataclass
class Picture:
    """What writing a picture of a native page back needs, beyond its pixels:
    its samples as stored (so pixels the edit did not touch are written back
    exactly, whatever the colour space), and its soft mask."""

    native: np.ndarray  # decoded samples (h, w, n), n = 1, 3 or 4, in the image's own colour space
    bpc: int  # bits per component to write
    colorspace: str | None  # /ColorSpace to write instead of the original's (an expanded palette), or None
    alpha: np.ndarray | None = None  # soft mask (h, w) as loaded, or None
    colour: np.ndarray | None = None  # transparent pictures: their colour (BGR) before compositing
    under: np.ndarray | None = None  # transparent pictures: what lies under them on the page (BGR)
    smask_xref: int = 0
    smask_bpc: int = 8
    smask_object: str = ""
    smask_stream: bytes = b""


@dataclass
class PageImage:
    """The image behind one page and how its pixels map to the page."""

    pixels: np.ndarray  # BGR uint8, the current (possibly edited) state
    original: np.ndarray  # BGR uint8 as loaded
    gray: bool  # the source was single-channel
    to_page: pymupdf.Matrix  # image pixel (x, y) -> MuPDF page space
    xref: int = 0  # PDF image object (0 for image documents)
    jpeg: bool = False  # PDF image was DCT-encoded
    orig_object: str = ""  # PDF image dictionary, for restoring
    orig_stream: bytes = b""  # PDF image stream as stored (encoded)
    picture: Picture | None = None  # a picture on a native page (not the whole page)
    turns: int = 0  # quarter turns (counter-clockwise, np.rot90) made to the stored pixels so text stands upright

    @property
    def to_pixel(self) -> pymupdf.Matrix:
        return ~self.to_page


def _to_bgr(pix: pymupdf.Pixmap) -> tuple[np.ndarray, bool]:
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    if pix.colorspace and pix.colorspace.n not in (1, 3):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)
    if pix.n == 1:
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR), True
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), False


def _upright_turns(to_page: pymupdf.Matrix, page: pymupdf.Page) -> int:
    """How many quarter turns (np.rot90) make an image's pixels stand as the page
    shows them. A scanner often stores a landscape page as a portrait image and
    turns the page (/Rotate) or the image's placement: the text then runs down
    the stored pixels, and every edit (fitting, erasing, drawing) expects lines
    that run across."""
    d = to_page * page.rotation_matrix  # stored pixel -> the page as shown
    for k in range(4):
        m = _turned(k, 1.0, 1.0) * d
        if m.a > 0 and m.d > 0 and abs(m.b) < 0.5 * m.a and abs(m.c) < 0.5 * m.d:
            return k
    return 0  # skewed, mirrored or sheared: left as stored


def _turned(k: int, w: float, h: float) -> pymupdf.Matrix:
    """Upright pixel -> stored pixel, for an image of w x h stored pixels turned
    ``k`` quarter turns counter-clockwise (np.rot90(stored, k))."""
    k %= 4
    if k == 1:
        return pymupdf.Matrix(0, 1, -1, 0, w, 0)
    if k == 2:
        return pymupdf.Matrix(-1, 0, 0, -1, w, h)
    if k == 3:
        return pymupdf.Matrix(0, -1, 1, 0, 0, h)
    return pymupdf.Matrix(1, 0, 0, 1, 0, 0)


def load(doc: pymupdf.Document, pno: int, source_path: str | None = None, xref: int = 0) -> PageImage:
    """The image behind a page; with ``xref``, that picture of a native page."""
    if xref:
        return load_picture(doc, pno, xref)
    page = doc[pno]
    if not doc.is_pdf:
        # image document: decode the file itself (full quality), the page is the image
        data = np.fromfile(source_path, np.uint8) if source_path else None
        img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if data is not None else None
        if img is not None and img.dtype == np.uint8 and (img.ndim == 2 or img.shape[2] == 3):
            # as the page shows it: a phone's JPEG has a mark that it is to be turned
            img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE if img.ndim == 2 else cv2.IMREAD_COLOR)
        if img is None:
            img, gray = _to_bgr(page.get_pixmap(alpha=False))
        else:
            gray = img.ndim == 2
            if img.ndim == 2:
                img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
            elif img.shape[2] == 4:
                img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
            if img.dtype != np.uint8:
                img = cv2.convertScaleAbs(img, alpha=255.0 / max(1, int(img.max())))
        h, w = img.shape[:2]
        m = pymupdf.Matrix(page.rect.width / w, 0, 0, page.rect.height / h, page.rect.x0, page.rect.y0)
        return PageImage(img, img.copy(), gray, m)
    infos = [i for i in page.get_image_info(xrefs=True) if i.get("xref")]
    if not infos:
        raise RasterError("this page has no image to edit")
    # the images' boxes are in the page's own (unturned) space: so is what they are measured against
    shown = page.rect * page.derotation_matrix
    shown.normalize()
    area = abs(shown)
    best = max(infos, key=lambda i: abs(pymupdf.Rect(i["bbox"]) & shown))
    if abs(pymupdf.Rect(best["bbox"]) & shown) < 0.5 * area:
        raise RasterError("only pages that are one scanned image can be edited in this version")
    xref = best["xref"]
    pix = pymupdf.Pixmap(doc, xref)
    img, gray = _to_bgr(pix)
    h, w = img.shape[:2]
    # image space: unit square -> page via the placement transform; pixel (x, y) -> (x / w, y / h)
    t = pymupdf.Matrix(best["transform"])
    m = pymupdf.Matrix(1 / w, 0, 0, 1 / h, 0, 0) * t
    jpeg = "DCTDecode" in doc.xref_get_key(xref, "Filter")[1]
    k = _upright_turns(m, page)
    if k:
        m = _turned(k, w, h) * m
        img = np.ascontiguousarray(np.rot90(img, k))
    return PageImage(img, img.copy(), gray, m, xref, jpeg, doc.xref_object(xref), doc.xref_stream_raw(xref),
                     turns=k)


def _put_stored(doc: pymupdf.Document, xref: int, obj: str, stream: bytes) -> None:
    """Put back an object and its stream exactly as stored (encoded). MuPDF
    drops /Filter and /DecodeParms when it is given a stream it is not to
    compress, so they are put back after it."""
    doc.update_object(xref, obj)
    keep = [(k, doc.xref_get_key(xref, k)) for k in ("Filter", "DecodeParms")]
    doc.update_stream(xref, stream, compress=False)
    for k, (kind, val) in keep:
        if kind != "null":
            doc.xref_set_key(xref, k, val)


def encode_jpeg(pixels: np.ndarray, quality: int = 95) -> bytes:
    """Pixels (BGR or gray) as JPEG with colour at full resolution. With the halved
    colour resolution OpenCV writes by default, coloured stamps and signatures anywhere on
    the page came out a little different, and more so each time the copy was edited again."""
    ok, buf = cv2.imencode(".jpg", pixels, [cv2.IMWRITE_JPEG_QUALITY, quality, cv2.IMWRITE_JPEG_SAMPLING_FACTOR,
                                            cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444])
    if not ok:
        raise RasterError("JPEG encoding failed")
    return buf.tobytes()


def write_back(doc: pymupdf.Document, pno: int, im: PageImage) -> None:
    """Store the edited pixels in the page's image object, in place (same xref,
    so restoring and replaying never chase a moving object). JPEG stays JPEG;
    everything else is written losslessly (Flate)."""
    if not doc.is_pdf:
        return
    if im.picture is not None:
        _write_picture(doc, im)
        return
    pixels = np.ascontiguousarray(np.rot90(im.pixels, -im.turns)) if im.turns else im.pixels  # as stored
    h, w = pixels.shape[:2]
    cs = "/DeviceGray" if im.gray else "/DeviceRGB"
    head = f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace {cs} /BitsPerComponent 8"
    if im.jpeg:
        src = cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY) if im.gray else pixels
        _put_stored(doc, im.xref, head + " /Filter /DCTDecode >>", encode_jpeg(src))
    else:
        arr = cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY) if im.gray else cv2.cvtColor(pixels, cv2.COLOR_BGR2RGB)
        doc.update_object(im.xref, head + " >>")
        doc.update_stream(im.xref, arr.tobytes(), compress=True)


def restore(doc: pymupdf.Document, pno: int, im: PageImage) -> None:
    """Put back the original image object byte for byte."""
    im.pixels = im.original.copy()
    if doc.is_pdf and im.xref:
        _put_stored(doc, im.xref, im.orig_object, im.orig_stream)
        p = im.picture
        if p is not None and p.smask_xref:
            _put_stored(doc, p.smask_xref, p.smask_object, p.smask_stream)


# ------------------------------------------------------------ pictures on native pages

NO_PICTURE = "there is no picture under this line"
_TOLERANCE_PT = 2.0  # how far a line may reach past the picture's edge (OCR boxes are padded)


def _key(doc: pymupdf.Document, xref: int, key: str) -> tuple[str, str]:
    return doc.xref_get_key(xref, key)


def _colorspace_text(doc: pymupdf.Document, xref: int) -> str:
    """The /ColorSpace entry, references to arrays followed one level (enough to
    see a palette, spot colours or Lab)."""
    kind, val = _key(doc, xref, "ColorSpace")
    if kind == "xref":
        try:
            val = doc.xref_object(int(val.split()[0]), compressed=True)
        except (ValueError, RuntimeError):
            pass
    return val if kind != "null" else ""


def picture_problem(doc: pymupdf.Document, xref: int) -> str:
    """Why this image object cannot be edited and written back as it is, or ""."""
    if _key(doc, xref, "ImageMask")[1] == "true":
        return "it is a stencil mask (drawn in the fill colour)"
    if _key(doc, xref, "Mask")[0] != "null":
        return "it has a colour-key or stencil mask the edit cannot keep"
    if _key(doc, xref, "SMaskInData")[1] not in ("", "0", "null"):
        return "its transparency is inside the JPEG 2000 data"
    cs = _colorspace_text(doc, xref)
    for name, what in (("/Separation", "spot colours"), ("/DeviceN", "spot colours"), ("/Lab", "Lab colours"),
                       ("/Pattern", "a pattern colour space")):
        if name in cs:
            return f"it uses {what}, which cannot be written back"
    bpc = _key(doc, xref, "BitsPerComponent")[1]
    if bpc == "16":
        return "it has 16 bits per component"
    kind, sm = _key(doc, xref, "SMask")
    if kind == "xref":
        sx = int(sm.split()[0])
        if _key(doc, sx, "Matte")[0] != "null":
            return "its transparency is premultiplied (/Matte)"
        if (_key(doc, sx, "Width")[1], _key(doc, sx, "Height")[1]) != \
                (_key(doc, xref, "Width")[1], _key(doc, xref, "Height")[1]):
            return "its transparency mask has another size than the picture"
    return ""


def find_picture(doc: pymupdf.Document, pno: int, pts, page_cache: dict | None = None) -> int:
    """The image object of the picture under a line (``pts``: the line's corners
    in MuPDF page space) on a native page. Raises ``RasterError`` saying why
    when there is none, or when editing it in place is not safe: an inline
    image, a picture drawn more than once or on other pages too (one object,
    so they would all change), rotated, mirrored or skewed, or masked or
    coloured in a way that cannot be written back. ``page_cache`` keeps, per
    image object, the pages that draw it."""
    page = doc[pno]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    centre = pymupdf.Point(sum(xs) / len(xs), sum(ys) / len(ys))
    infos = page.get_image_info(xrefs=True)
    under = [i for i in infos if pymupdf.Rect(i["bbox"]).contains(centre)]
    if not under:
        raise RasterError(NO_PICTURE)
    info = under[-1]  # drawn last: the one seen
    xref = info["xref"]
    if not xref:
        raise RasterError("the picture is an inline image, not an image object of its own")
    a, b, c, d, _e, _f = pymupdf.Matrix(info["transform"]) * page.rotation_matrix
    if abs(b) > 1e-3 * (abs(a) + abs(d)) or abs(c) > 1e-3 * (abs(a) + abs(d)) or a <= 0 or d <= 0:
        raise RasterError("the picture is rotated, mirrored or skewed on the page")
    box = pymupdf.Rect(info["bbox"])
    if min(xs) < box.x0 - _TOLERANCE_PT or max(xs) > box.x1 + _TOLERANCE_PT \
            or min(ys) < box.y0 - _TOLERANCE_PT or max(ys) > box.y1 + _TOLERANCE_PT:
        raise RasterError("the line runs past the edge of the picture")
    if sum(1 for i in infos if i["xref"] == xref) > 1:
        raise RasterError("the picture is drawn more than once on this page")
    pages = picture_pages(doc, xref, page_cache)
    others = [q + 1 for q in pages if q != pno]
    if others:
        raise RasterError(f"the same picture is used on other pages too ({', '.join(map(str, others[:5]))}"
                          f"{', ...' if len(others) > 5 else ''}): editing it would change them all")
    why = picture_problem(doc, xref)
    if why:
        raise RasterError(f"the picture cannot be written back: {why}")
    return xref


def picture_pages(doc: pymupdf.Document, xref: int, cache: dict | None = None) -> list[int]:
    """The pages that draw an image object: pages whose resources name it
    (cheap), confirmed by what they actually draw."""
    if cache is not None and xref in cache:
        return cache[xref]
    pages = [q for q in range(len(doc)) if any(x[0] == xref for x in doc[q].get_images(full=True))
             and any(i["xref"] == xref for i in doc[q].get_image_info(xrefs=True))]
    if cache is not None:
        cache[xref] = pages
    return pages


def _background(doc: pymupdf.Document, pno: int, xref: int, to_pixel: pymupdf.Matrix,
                w: int, h: int) -> np.ndarray:
    """What lies under a transparent picture, at the picture's pixels (BGR): the
    page rendered with the picture made fully transparent, in a one-page copy."""
    stored = doc.xref_stream_raw(xref)
    tmp = pymupdf.open()
    try:
        tmp.insert_pdf(doc, from_page=pno, to_page=pno)
        page = tmp[0]
        page.set_rotation(0)
        # the copied picture, found by its stored bytes and not by drawing the
        # page: MuPDF would keep the decoded picture, mask and all, and draw
        # that again after the mask is changed
        found = [x[1] for x in page.get_images(full=True) if x[1] and tmp.xref_stream_raw(x[0]) == stored]
        if not found:
            raise RasterError("the picture's transparency could not be separated from the page")
        for sx in set(found):
            tmp.update_object(sx, "<< /Type /XObject /Subtype /Image /Width 1 /Height 1 "
                                  "/ColorSpace /DeviceGray /BitsPerComponent 8 >>")
            tmp.update_stream(sx, b"\x00", compress=False)
        bbox = pymupdf.Rect(0, 0, w, h) * ~to_pixel
        pix = page.get_pixmap(matrix=to_pixel, clip=bbox, alpha=False, colorspace=pymupdf.csRGB)
    finally:
        tmp.close()
    bg = cv2.cvtColor(np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3), cv2.COLOR_RGB2BGR)
    if bg.shape[:2] != (h, w):
        bg = cv2.resize(bg, (w, h), interpolation=cv2.INTER_LINEAR)
    return bg


def _samples(pix: pymupdf.Pixmap) -> np.ndarray:
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n).copy()


def load_picture(doc: pymupdf.Document, pno: int, xref: int) -> PageImage:
    """A picture of a native page at its own pixels. A transparent picture is
    edited as seen: over what lies under it on the page."""
    page = doc[pno]
    infos = page.get_image_info(xrefs=True)
    mine = [k for k, i in enumerate(infos) if i["xref"] == xref]
    if len(mine) != 1:
        raise RasterError("the picture is no longer drawn once on this page" if mine
                          else "the picture is not on this page")
    why = picture_problem(doc, xref)
    if why:
        raise RasterError(f"the picture cannot be written back: {why}")
    pix = pymupdf.Pixmap(doc, xref)
    if pix.n - pix.alpha not in (1, 3, 4):
        raise RasterError("the picture's colour space cannot be written back")
    native = _samples(pix)
    h, w = native.shape[:2]
    n = native.shape[2]
    if n == 4:
        rgb = pymupdf.Pixmap(pymupdf.csRGB, pix if not pix.alpha else pymupdf.Pixmap(pix, 0))
        bgr = cv2.cvtColor(_samples(rgb), cv2.COLOR_RGB2BGR)
    elif n == 1:
        bgr = cv2.cvtColor(native, cv2.COLOR_GRAY2BGR)
    else:
        bgr = cv2.cvtColor(native, cv2.COLOR_RGB2BGR)
    to_page = pymupdf.Matrix(1 / w, 0, 0, 1 / h, 0, 0) * pymupdf.Matrix(infos[mine[0]]["transform"])
    cs = _colorspace_text(doc, xref)
    bpc_text = _key(doc, xref, "BitsPerComponent")[1]
    bpc = int(bpc_text) if bpc_text.isdigit() else 8
    colorspace = None
    if "/Indexed" in cs or not cs:
        # a palette cannot take the new anti-aliased colours (and JPEG 2000
        # may carry no /ColorSpace): written in the colours it stands for
        colorspace = {1: "/DeviceGray", 3: "/DeviceRGB", 4: "/DeviceCMYK"}[n]
        bpc = 8
    pic = Picture(native, bpc, colorspace)
    kind, sm = _key(doc, xref, "SMask")
    if kind == "xref":
        sx = int(sm.split()[0])
        alpha = _samples(pymupdf.Pixmap(doc, sx))[:, :, 0]
        if alpha.shape != (h, w):
            raise RasterError("the picture cannot be written back: its transparency mask has another size")
        sb = _key(doc, sx, "BitsPerComponent")[1]
        pic.alpha, pic.smask_xref, pic.smask_bpc = alpha, sx, int(sb) if sb.isdigit() else 8
        pic.smask_object, pic.smask_stream = doc.xref_object(sx), doc.xref_stream_raw(sx)
        bg = _background(doc, pno, xref, ~to_page, w, h)
        pic.colour, pic.under = bgr, bg
        a = alpha.astype(np.float32)[..., None] / 255
        bgr = np.clip(bgr * a + bg * (1 - a) + 0.5, 0, 255).astype(np.uint8)
    # written back losslessly, whatever the encoding (a JPEG too): every pixel
    # the edit did not touch stays exactly as it was, as the check after Save As expects
    return PageImage(bgr, bgr.copy(), n == 1, to_page, xref, False, doc.xref_object(xref),
                     doc.xref_stream_raw(xref), pic)


def _to_native(bgr: np.ndarray, n: int) -> np.ndarray:
    """BGR pixels (k, 3) in an image's own colour space (k, n)."""
    if n == 1:
        return cv2.cvtColor(bgr[:, None, :], cv2.COLOR_BGR2GRAY).reshape(-1, 1)
    rgb = np.ascontiguousarray(bgr[:, ::-1])
    if n == 3:
        return rgb
    pix = pymupdf.Pixmap(pymupdf.csCMYK, pymupdf.Pixmap(pymupdf.csRGB, len(rgb), 1, rgb.tobytes(), False))
    return np.frombuffer(pix.samples, np.uint8).reshape(-1, 4)


def _pack(samples: np.ndarray, bpc: int) -> bytes:
    """Samples (h, w, n), 0-255, as rows of ``bpc``-bit components."""
    if bpc == 8:
        return np.ascontiguousarray(samples).tobytes()
    h = samples.shape[0]
    levels = (1 << bpc) - 1
    q = ((samples.reshape(h, -1).astype(np.uint16) * levels + 127) // 255).astype(np.uint8)
    per = 8 // bpc
    pad = (-q.shape[1]) % per
    if pad:
        q = np.pad(q, ((0, 0), (0, pad)))
    q = q.reshape(h, -1, per)
    out = np.zeros(q.shape[:2], np.uint8)
    for i in range(per):
        out |= q[:, :, i] << (8 - bpc * (i + 1))
    return out.tobytes()


def _rewrite(doc: pymupdf.Document, xref: int, original: str, data: bytes, colorspace: str | None = None,
             bpc: int | None = None) -> None:
    """New samples for an image object, Flate-compressed: its own dictionary
    (colour space, bits, soft mask and the rest kept), less what described the
    old encoding."""
    doc.update_object(xref, original)
    for k in ("Filter", "DecodeParms", "Decode"):
        if doc.xref_get_key(xref, k)[0] != "null":
            doc.xref_set_key(xref, k, "null")
    if colorspace:
        doc.xref_set_key(xref, "ColorSpace", colorspace)
    if bpc:
        doc.xref_set_key(xref, "BitsPerComponent", str(bpc))
    doc.update_stream(xref, data, compress=True)


def _write_picture(doc: pymupdf.Document, im: PageImage) -> None:
    """Store an edited picture in its own image object: the pixels the edit
    changed, converted to the picture's colour space and bits per component,
    and every other sample exactly as it was. A transparent picture was edited
    over what lies under it: see below for how its opacity is kept."""
    p = im.picture
    changed = np.any(im.pixels != im.original, axis=2)
    alpha = p.alpha.copy() if p.alpha is not None else None
    if not changed.any():  # nothing applied (edits turned off): the very same objects
        _put_stored(doc, im.xref, im.orig_object, im.orig_stream)
        if p.smask_xref:
            _put_stored(doc, p.smask_xref, p.smask_object, p.smask_stream)
        return
    recolour = changed
    if alpha is not None:
        # A transparent picture was edited as seen, over what lies under it.
        # Where the result is the picture's own colour at some opacity (text
        # erased to what is under it, new strokes in the logo's colour), only
        # the opacity changes: the picture stays transparent there, and a
        # scaled-down rendering, which scales colour and opacity apart, shows
        # no outline of what was erased. Other changed pixels become opaque.
        under = p.under[changed].astype(np.float32)
        d = p.colour[changed].astype(np.float32) - under
        e = im.pixels[changed].astype(np.float32) - under
        dd = (d * d).sum(axis=1)
        a = np.where(dd > 100, (e * d).sum(axis=1) / np.maximum(dd, 1), 0.0).clip(0, 1)
        fits = np.abs(e - a[:, None] * d).max(axis=1) <= 6
        alpha[changed] = np.where(fits, np.round(a * 255), 255).astype(np.uint8)
        recolour = changed.copy()
        recolour[changed] = ~fits
    native = p.native.copy()
    if recolour.any():
        native[recolour] = _to_native(im.pixels[recolour], native.shape[2])
        _rewrite(doc, im.xref, im.orig_object, _pack(native, p.bpc), colorspace=p.colorspace,
                 bpc=p.bpc if p.colorspace else None)
    else:  # the colours are untouched: only the soft mask changes
        _put_stored(doc, im.xref, im.orig_object, im.orig_stream)
    if alpha is not None:
        _rewrite(doc, p.smask_xref, p.smask_object, _pack(alpha[..., None], p.smask_bpc))
