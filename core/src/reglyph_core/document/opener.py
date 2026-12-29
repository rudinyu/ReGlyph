"""Open a file as a viewable document (PDF or raster image).

Runs on the request thread pool, never on the dispatch thread: hashing a
large file takes hundreds of milliseconds.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

from ..rpc.protocol import ErrorCode, RpcFailure

PDF_SUFFIXES = {".pdf"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}
_CHUNK = 1 << 20


def content_key(path: Path, progress: Callable[[int, int], None] | None = None,
                cancelled: Callable[[], bool] | None = None) -> str:
    """SHA-256 prefix of the file content: stable cache key across renames."""
    total = path.stat().st_size
    h = hashlib.sha256()
    done = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            h.update(chunk)
            done += len(chunk)
            if cancelled and cancelled():
                raise RpcFailure(ErrorCode.CANCELLED, "cancelled")
            if progress and (done // _CHUNK) % 32 == 0:
                progress(done, total)
    return h.hexdigest()[:16]


def probe(path: Path, password: str | None = None) -> dict:
    """Page sizes and flags. Raises RpcFailure for files the core cannot show.

    A PDF that needs a password to open is opened with ``password``; without
    one, or with a wrong one, NEEDS_PASSWORD says so (``data.wrong``)."""
    import pymupdf

    from .pdf.page_space import to_mupdf

    if not path.exists():
        raise RpcFailure(ErrorCode.NOT_FOUND, f"file not found: {path.name}")
    if not path.is_file():
        raise RpcFailure(ErrorCode.UNSUPPORTED, f"not a file: {path.name}")
    suffix = path.suffix.lower()
    if suffix not in PDF_SUFFIXES | IMAGE_SUFFIXES:
        raise RpcFailure(ErrorCode.UNSUPPORTED, f"unsupported file type: {suffix or '(none)'}",
                         {"suffix": suffix})
    try:
        doc = pymupdf.open(str(path))
    except Exception as e:  # noqa: BLE001  MuPDF raises several types for bad files
        raise RpcFailure(ErrorCode.UNSUPPORTED, f"cannot open {path.name}: {e}") from e
    with doc:
        locked = bool(doc.needs_pass)
        if locked:
            if not password:
                raise RpcFailure(ErrorCode.NEEDS_PASSWORD, f"{path.name} is password protected",
                                 {"name": path.name, "wrong": False})
            if not doc.authenticate(password):
                raise RpcFailure(ErrorCode.NEEDS_PASSWORD, f"the password for {path.name} is not right",
                                 {"name": path.name, "wrong": True})
        if doc.page_count == 0:
            raise RpcFailure(ErrorCode.UNSUPPORTED, f"{path.name} has no pages")
        kind = "pdf" if doc.is_pdf and suffix in PDF_SUFFIXES else "image"
        pages = []
        for p in doc:
            # user space -> the page as it is seen, /Rotate included (a tuple for images)
            tm = to_mupdf(p) * pymupdf.Matrix(p.rotation_matrix)
            inv = ~tm
            pages.append((round(p.rect.width, 3), round(p.rect.height, 3),
                          [round(v, 6) + 0.0 for v in (inv.a, inv.b, inv.c, inv.d, inv.e, inv.f)],
                          [round(v, 6) + 0.0 for v in (tm.a, tm.b, tm.c, tm.d, tm.e, tm.f)]))
        signed = bool(doc.is_pdf and doc.get_sigflags() > 0)
        # Only a hint for warming up OCR at open: whether a page is a scan is
        # judged page by page (page_is_scan), since a PDF can mix both.
        first_page_scan = bool(doc.is_pdf and page_is_scan(doc[0]))
        permissions = int(doc.permissions) if locked else -1
    return {"kind": kind, "pages": pages, "is_signed": signed, "first_page_scan": first_page_scan,
            "locked": locked, "permissions": permissions}


def unlock(path: Path, password: str, out: Path) -> None:
    """Write a copy of a password-protected PDF without its encryption, to be
    edited in place of it (the original is never written). ``out``'s folder
    is ReGlyph's own; the copy is removed when the document is closed."""
    import os

    import pymupdf

    tmp = out.with_suffix(".tmp")
    with pymupdf.open(str(path)) as doc:
        if not doc.authenticate(password):
            raise RpcFailure(ErrorCode.NEEDS_PASSWORD, f"the password for {path.name} is not right",
                             {"name": path.name, "wrong": True})
        doc.save(str(tmp), encryption=pymupdf.PDF_ENCRYPT_NONE)
    os.replace(tmp, out)


def page_is_scan(page) -> bool:
    """Whether a PDF page is a scanned image whose text, if any, is not drawn.
    Each page is judged by itself: a native cover page can come before scans,
    and the other way round. A searchable scan (an image under an invisible OCR
    text layer) counts as a scan: what the page shows is the image, so the
    image is what gets edited. A page with any drawn text counts as native."""
    if not page.get_images():
        return False
    if not page.get_text("text").strip():
        return True
    from .pdf.editor import covered_until, span_painted

    under = covered_until(page)  # text under a picture of the page does not show either

    # a glyph with no Unicode (c[0] < 0) is still ink
    return not any(span_painted(s) and s.get("seqno", 0) >= under and any(c[0] < 0 or not chr(c[0]).isspace() for c in s["chars"])
                   for s in page.get_texttrace())
