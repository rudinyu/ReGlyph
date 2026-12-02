"""Pixel access to the image behind a page (phase 6).

Two kinds of page carry text as pixels:
* an image document (PNG, JPEG, TIFF, WebP, BMP): the page is the image;
* a scanned PDF page: an image XObject covering (most of) the page.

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


def load(doc: pymupdf.Document, pno: int, source_path: str | None = None) -> PageImage:
    page = doc[pno]
    if not doc.is_pdf:
        # image document: decode the file itself (full quality), the page is the image
        data = np.fromfile(source_path, np.uint8) if source_path else None
        img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if data is not None else None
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
    area = abs(page.rect)
    best = max(infos, key=lambda i: abs(pymupdf.Rect(i["bbox"]) & page.rect))
    if abs(pymupdf.Rect(best["bbox"]) & page.rect) < 0.5 * area:
        raise RasterError("only pages that are one scanned image can be edited in this version")
    xref = best["xref"]
    pix = pymupdf.Pixmap(doc, xref)
    img, gray = _to_bgr(pix)
    h, w = img.shape[:2]
    # image space: unit square -> page via the placement transform; pixel (x, y) -> (x / w, y / h)
    t = pymupdf.Matrix(best["transform"])
    m = pymupdf.Matrix(1 / w, 0, 0, 1 / h, 0, 0) * t
    jpeg = "DCTDecode" in doc.xref_get_key(xref, "Filter")[1]
    return PageImage(img, img.copy(), gray, m, xref, jpeg, doc.xref_object(xref), doc.xref_stream_raw(xref))


def write_back(doc: pymupdf.Document, pno: int, im: PageImage) -> None:
    """Store the edited pixels in the page's image object, in place (same xref,
    so restoring and replaying never chase a moving object). JPEG stays JPEG;
    everything else is written losslessly (Flate)."""
    if not doc.is_pdf:
        return
    h, w = im.pixels.shape[:2]
    cs = "/DeviceGray" if im.gray else "/DeviceRGB"
    head = f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace {cs} /BitsPerComponent 8"
    if im.jpeg:
        src = cv2.cvtColor(im.pixels, cv2.COLOR_BGR2GRAY) if im.gray else im.pixels
        ok, buf = cv2.imencode(".jpg", src, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            raise RasterError("JPEG encoding failed")
        doc.update_object(im.xref, head + " /Filter /DCTDecode >>")
        doc.update_stream(im.xref, buf.tobytes(), compress=False)
    else:
        arr = cv2.cvtColor(im.pixels, cv2.COLOR_BGR2GRAY) if im.gray else cv2.cvtColor(im.pixels, cv2.COLOR_BGR2RGB)
        doc.update_object(im.xref, head + " >>")
        doc.update_stream(im.xref, arr.tobytes(), compress=True)


def restore(doc: pymupdf.Document, pno: int, im: PageImage) -> None:
    """Put back the original image object byte for byte."""
    im.pixels = im.original.copy()
    if doc.is_pdf and im.xref:
        doc.update_object(im.xref, im.orig_object)
        doc.update_stream(im.xref, im.orig_stream, compress=False)
