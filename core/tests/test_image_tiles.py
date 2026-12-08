"""Image documents shown larger than their own pixels are resampled sharply.

MuPDF magnifies an image smoothly; a 757 px wide contract scan looked visibly
softer in ReGlyph than in other viewers. Magnified tiles of image documents
are resampled from the image's pixels with Lanczos; PDFs and reduced tiles
are MuPDF's as before.
"""

from __future__ import annotations

import cv2
import numpy as np
import pymupdf

from reglyph_core.workers import tiles
from reglyph_core.workers.tiles import TileSpec, render_tile


def _png(path):
    img = np.full((240, 400, 3), 250, np.uint8)
    for i, y in enumerate(range(30, 230, 22)):
        cv2.putText(img, f"Contract line {i} 12,345.67", (8, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (20, 20, 20), 1,
                    cv2.LINE_AA)
    cv2.imwrite(str(path), img)
    return path


def _mupdf(path, scale, clip=None):
    page = pymupdf.open(str(path))[0]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, ::-1]


def _sharpness(a):
    g = cv2.cvtColor(np.ascontiguousarray(a), cv2.COLOR_BGR2GRAY).astype(np.float32)
    return float(cv2.Laplacian(g, cv2.CV_32F).var())


def test_a_magnified_image_tile_is_sharper_and_the_same_size(tmp_path):
    src = _png(tmp_path / "scan.png")
    tiles._native.clear()
    page = pymupdf.open(str(src))[0]
    scale = 2.75 * 400 / page.rect.width / 1.3  # device px per point: the image shown at about twice its size
    for tx in (0, 1):
        spec = TileSpec(str(src), "k", 0, scale, tx, 0, 256, "png")
        got = cv2.imread(render_tile(spec, str(tmp_path / "cache"))["file"])
        t = 256 / scale
        clip = pymupdf.Rect(tx * t, 0, (tx + 1) * t, t) & page.rect
        ref = _mupdf(src, scale, clip)
        assert got.shape == ref.shape
        assert _sharpness(got) > 1.2 * _sharpness(ref)
        shift, _ = cv2.phaseCorrelate(*(cv2.cvtColor(np.ascontiguousarray(x), cv2.COLOR_BGR2GRAY).astype(np.float32)
                                        for x in (got, ref)))
        assert max(abs(v) for v in shift) < 1.0  # where MuPDF draws it


def test_reduced_tiles_and_pdfs_are_mupdfs(tmp_path):
    src = _png(tmp_path / "scan.png")
    tiles._native.clear()
    small = cv2.imread(render_tile(TileSpec(str(src), "k", 0, 0.5, -1, -1, 512, "png"), str(tmp_path / "c"))["file"])
    assert np.array_equal(small, _mupdf(src, 0.5))
    doc = pymupdf.open()
    doc.new_page(width=300, height=180).insert_image(pymupdf.Rect(0, 0, 300, 180), filename=str(src))
    pdf = tmp_path / "scan.pdf"
    doc.save(str(pdf))
    big = cv2.imread(render_tile(TileSpec(str(pdf), "p", 0, 3.0, -1, -1, 512, "png"), str(tmp_path / "c"))["file"])
    assert np.array_equal(big, _mupdf(pdf, 3.0))
