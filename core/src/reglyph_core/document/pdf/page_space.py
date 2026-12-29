"""The page's coordinates: PDF user space (pt, origin bottom left) and MuPDF's (y down,
from the top left corner of the crop box, before the page is turned)."""

from __future__ import annotations

import pymupdf
from pymupdf import mupdf


def to_mupdf(page: pymupdf.Page) -> pymupdf.Matrix:
    """User space -> MuPDF's coordinates of the page, not turned.

    ``page.transformation_matrix`` is this only on a page that is not turned: on a turned one
    PyMuPDF leaves out where the crop box starts, so on a page that is both turned and
    cropped everything lands off by the margin that was cropped."""
    if not page.rotation % 360 or not page.parent.is_pdf:
        return pymupdf.Matrix(page.transformation_matrix)  # (a tuple for an image document)
    whole = mupdf.FzMatrix()  # with the turn in it
    mupdf.pdf_page_transform(mupdf.pdf_page_from_fz_page(page.this), mupdf.FzRect(mupdf.FzRect.Fixed_UNIT), whole)
    m = pymupdf.Matrix(whole.a, whole.b, whole.c, whole.d, whole.e, whole.f) * page.derotation_matrix
    return pymupdf.Matrix(*(round(v, 5) + 0.0 for v in m))
