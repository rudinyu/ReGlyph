#!/usr/bin/env python3
"""Fingerprint what every OpenCV call of the core returns, to compare two OpenCV builds (ADR 0013).

    python tools/compare_opencv.py > wheel.txt
    PYTHONPATH=<folder with the built cv2 module> python tools/compare_opencv.py --against wheel.txt

Runs each OpenCV function the core uses, with the flags it uses, on a rendered
page of text (PyMuPDF), its binarisation and random pixels, and prints a hash of
each result. With --against, fails unless every hash is the same as there.
"""

from __future__ import annotations

import argparse
import hashlib
import sys

import cv2
import numpy as np
import pymupdf


def page() -> np.ndarray:
    doc = pymupdf.open()
    p = doc.new_page(width=420, height=300)
    p.insert_text((20, 40), "Invoice 8372.16  UTCH 565,110", fontsize=14)
    p.insert_text((20, 80), "The quick brown fox 0123456789", fontname="cour", fontsize=11)
    p.insert_text((20, 120), "1 SET  USD 12,345.00", fontname="tibo", fontsize=16)
    p.draw_rect(pymupdf.Rect(15, 150, 400, 260), width=1.2)
    p.draw_line((15, 200), (400, 200), width=0.8)
    p.insert_text((30, 185), "Total", fontsize=12)
    px = p.get_pixmap(dpi=200)
    img = np.frombuffer(px.samples, np.uint8).reshape(px.h, px.w, px.n)[..., :3]
    return cv2.cvtColor(np.ascontiguousarray(img), cv2.COLOR_RGB2BGR)


def operations():
    pg = page()
    g = cv2.cvtColor(pg, cv2.COLOR_BGR2GRAY)
    r = np.random.default_rng(3).integers(0, 256, (301, 457, 3), np.uint8)
    _, b = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 3))
    ke = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    tpl = g[60:110, 40:200]
    quad = np.float32([[0, 0], [400, 10], [390, 300], [5, 310]])
    rect = np.float32([[0, 0], [400, 0], [400, 300], [0, 300]])
    yield "otsu", b
    yield "dilate", cv2.dilate(b, k)
    yield "erode", cv2.erode(b, ke)
    yield "open", cv2.morphologyEx(b, cv2.MORPH_OPEN, k)
    yield "close", cv2.morphologyEx(b, cv2.MORPH_CLOSE, ke)
    yield "gradient", cv2.morphologyEx(g, cv2.MORPH_GRADIENT, k)
    yield "gauss", cv2.GaussianBlur(pg, (5, 5), 0)
    yield "gauss_sigma", cv2.GaussianBlur(r, (0, 0), 1.3)
    yield "distance", cv2.distanceTransform(b, cv2.DIST_L2, 5)
    yield "sobel", cv2.Sobel(g, cv2.CV_32F, 1, 0)
    yield "canny", cv2.Canny(g, 50, 150)
    yield "scale_abs", cv2.convertScaleAbs(cv2.Sobel(g, cv2.CV_16S, 0, 1))
    yield "absdiff", cv2.absdiff(pg, cv2.GaussianBlur(pg, (3, 3), 0))
    yield "mean", cv2.mean(pg)
    yield "bitwise", cv2.bitwise_or(cv2.bitwise_and(b, 255 - b), cv2.bitwise_not(b))
    yield "border_reflect", cv2.copyMakeBorder(r, 3, 4, 5, 6, cv2.BORDER_REFLECT)
    yield "border_replicate", cv2.copyMakeBorder(r, 3, 4, 5, 6, cv2.BORDER_REPLICATE)
    yield "border_constant", cv2.copyMakeBorder(r, 3, 4, 5, 6, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    yield "colour", cv2.cvtColor(cv2.cvtColor(r, cv2.COLOR_BGR2RGB), cv2.COLOR_RGB2GRAY)
    yield "colour_bgra", cv2.cvtColor(cv2.cvtColor(r, cv2.COLOR_BGR2BGRA), cv2.COLOR_BGRA2BGR)
    yield "colour_gray", cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    tm = cv2.matchTemplate(g, tpl, cv2.TM_CCORR_NORMED)
    yield "template", tm
    yield "minmax", cv2.minMaxLoc(tm)
    yield "components", cv2.connectedComponentsWithStats(b, 8)[2]
    yield "labels", cv2.connectedComponents(b)[1]
    yield "warp_affine", cv2.warpAffine(pg, cv2.getRotationMatrix2D((200, 150), 7.3, 1.1), (500, 400),
                                        flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    m = cv2.getPerspectiveTransform(quad, rect)
    yield "perspective", m
    yield "warp_perspective", cv2.warpPerspective(pg, m, (400, 300), flags=cv2.INTER_LINEAR)
    yield "fill_poly", cv2.fillPoly(np.zeros((300, 300), np.uint8), [np.int32([[10, 10], [290, 40], [150, 280]])], 255)
    contours = cv2.findContours(b, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]
    yield "contours", [(cv2.contourArea(c), cv2.minAreaRect(c), cv2.pointPolygonTest(c, (50.0, 50.0), True))
                       for c in contours]
    yield "box_points", cv2.boxPoints(((50, 60), (30, 10), 17))
    yield "convex", cv2.intersectConvexConvex(np.float32([[0, 0], [10, 0], [10, 10], [0, 10]]),
                                              np.float32([[5, 5], [15, 5], [15, 15]]))[0]
    yield "png", cv2.imencode(".png", pg, [cv2.IMWRITE_PNG_COMPRESSION, 6])[1]
    yield "png_rle", cv2.imencode(".png", pg, [cv2.IMWRITE_PNG_STRATEGY, cv2.IMWRITE_PNG_STRATEGY_RLE])[1]
    yield "png_read", cv2.imdecode(cv2.imencode(".png", pg)[1], cv2.IMREAD_UNCHANGED)
    yield "jpeg", cv2.imencode(".jpg", pg, [cv2.IMWRITE_JPEG_QUALITY, 92])[1]
    yield "jpeg_read", cv2.imdecode(cv2.imencode(".jpg", pg)[1], cv2.IMREAD_GRAYSCALE)
    for ext in (".tiff", ".webp", ".bmp"):
        yield ext, cv2.imdecode(cv2.imencode(ext, pg)[1], cv2.IMREAD_COLOR)
    for name, f, i in (("area", 0.37, cv2.INTER_AREA), ("cubic", 1.7, cv2.INTER_CUBIC),
                       ("linear", 0.61, cv2.INTER_LINEAR), ("nearest", 2.3, cv2.INTER_NEAREST),
                       ("lanczos", 1.3, cv2.INTER_LANCZOS4)):
        yield f"resize_{name}", cv2.resize(pg, None, fx=f, fy=f, interpolation=i)
    yield "resize_float", cv2.resize(r.astype(np.float32) / 255, (640, 48), interpolation=cv2.INTER_LINEAR)


def flat(value):
    if isinstance(value, (list, tuple)):
        return [x for v in value for x in flat(v)]
    return [value]


def fingerprint(value) -> str:
    a = value if isinstance(value, np.ndarray) else np.asarray(flat(value), dtype=np.float64)
    return hashlib.sha256(np.ascontiguousarray(a).tobytes() + str(a.shape).encode()).hexdigest()[:16]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--against", help="a file this printed with the other OpenCV")
    a = ap.parse_args()
    got = {name: fingerprint(v) for name, v in operations()}
    print(f"# {cv2.__file__}", file=sys.stderr)
    if not a.against:
        for name, h in got.items():
            print(name, h)
        return 0
    want = dict(line.split() for line in open(a.against, encoding="utf-8") if line.strip())
    bad = [n for n in want if got.get(n) != want[n]] + [n for n in got if n not in want]
    print(f"{len(got) - len(bad)} of {len(got)} OpenCV results the same" + (f"; different: {', '.join(bad)}" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
