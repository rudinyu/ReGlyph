"""Measure how well the cells of tables are found (ADR 0023).

    uv run --project core python core/bench/eval_table_cells.py DATASET_DIR [--kinds grid fax ...]
        [--looks native] [--save DIR] [--against] [--md FILE] [--today CELLS]

DATASET_DIR is from tools/gen_testset/gen_table.py. The rows "= solid", "= thin" (a quarter of a
point) and "= dotted" are the ruled kinds (grid, merged, digits, open) by how their rules are drawn.
``--save`` draws what was found on the pages (green: sure, orange: not sure), ``--against`` also runs
PyMuPDF's own table finder on the PDFs, ``--today`` asks the core itself what it does with text that
grows in a cell.

Measured are the core's own finders, ``document/cells.py`` for PDF pages and
``document/image_cells.py`` for pictures.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from reglyph_core.document.cells import Cell, page_cells
from reglyph_core.document.image_cells import image_cells

# ------------------------------------------------------------------ measuring

def overlap(a, b) -> float:
    a, b = np.array(a, np.float32), np.array(b, np.float32)
    both = cv2.intersectConvexConvex(a, b)[0]
    return both / max(1e-6, cv2.contourArea(a) + cv2.contourArea(b) - both)


def score(truth: list, cells: list[Cell], need: float = 0.8) -> tuple[Counter, list[int]]:
    """Each cell of the page and each one found counts once: found (sure or not), missed, invented."""
    c, free, hits = Counter(cells=len(truth)), set(range(len(cells))), []
    mids = np.array([np.mean(x.quad, axis=0) for x in cells]).reshape(-1, 2)
    for q in truth:
        lo, hi = np.min(q, axis=0), np.max(q, axis=0)
        near = [i for i in np.flatnonzero(((mids >= lo) & (mids <= hi)).all(axis=1)) if i in free]
        best = max(near, key=lambda i: overlap(q, cells[i].quad), default=None)
        if best is not None and overlap(q, cells[best].quad) >= need:
            free.discard(best)
            hits.append(best)
            c["sure" if cells[best].sure else "unsure"] += 1
        else:
            c["missed"] += 1
    c["wrong"] = sum(cells[i].sure for i in free)
    c["wrong_unsure"] = len(free) - c["wrong"]
    return c, hits


def today(data: Path, items: list[dict], most: int) -> None:
    """What the released core does with cells, through its own requests: which empty cells it offers
    to fill in, how much of a cell's text a click takes, and where a text twice as long goes, as it
    is and broken into lines as wide as the cell."""
    import sys

    sys.path.insert(0, str(Path(__file__).parents[1]))
    from bench.eval_vertical_edit import client

    c, tmp = client(None)

    def picture(path: Path) -> np.ndarray:
        pix = pymupdf.open(path)[0].get_pixmap(dpi=144, colorspace=pymupdf.csGRAY)
        return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w].copy()

    def call(method, **kw):
        r = c.call(method, timeout=300, **kw)
        if "error" in r:
            raise RuntimeError(f"{method}: {r['error']['message']}")
        return r["result"]

    n: Counter = Counter()
    for item in items:
        info = call("session.open", path=str(data / item["files"]["native"]))
        at = {"doc_id": info["doc_id"], "page": 0}
        high = info["pages"][0]["h"]
        fields = [f["rect"] for f in call("insert.fields", **at)["fields"] if f["kind"] == "rule"]  # what the app marks
        before = picture(data / item["files"]["native"])
        tried = 0
        for cell in item["cells"]:
            x0, y0, x1, y1 = cell["rect"]
            y0, y1 = high - y1, high - y0  # user space
            if not cell["text"]:
                n["empty"] += 1
                n["empty, offered"] += any(x0 <= (f[0] + f[2]) / 2 <= x1 and y0 <= (f[1] + f[3]) / 2 <= y1 for f in fields)
                continue
            several = "\n" in cell["text"]
            if tried >= most and not several:
                continue
            tried += not several
            words = [w for w in call("edit.objects", **at)["objects"]
                     if x0 - 1 <= (w["rect"][0] + w["rect"][2]) / 2 <= x1 + 1 and y0 <= (w["rect"][1] + w["rect"][3]) / 2 <= y1]
            if not words:
                n["nothing to click"] += 1
                continue
            r = words[0]["rect"]
            sel = call("edit.select", **at, x=(r[0] + r[2]) / 2, y=(r[1] + r[3]) / 2, mode="line")["selection"]
            if sel is None or not sel["editable"]:
                n["not editable"] += 1
                continue
            of = "several lines" if several else "one line"
            n[f"clicked, {of}"] += 1
            n[f"clicked, {of}: all of its text taken"] += sel["text"].split() == cell["text"].split()
            if several:
                continue
            for how, style in (("longer", None), ("longer, in a box as wide as the cell", {"box_width_pt": x1 - x0 - 6})):
                p = call("edit.commit", doc_id=info["doc_id"], selection=sel, text=sel["text"] + " " + sel["text"], style=style)
                if p["status"] != "ok":
                    n[f"{how}: {p['status']}"] += 1
                    continue
                call("session.save_as", doc_id=info["doc_id"], path=str(tmp / "after.pdf"))
                call("edit.undo", doc_id=info["doc_id"])
                y, x = np.nonzero(cv2.absdiff(before, picture(tmp / "after.pdf")) > 60)
                x, y = (x + 0.5) / 2, (y + 0.5) / 2  # points, from the top
                a0, b0, a1, b1 = cell["rect"]
                out = ((x < a0 - 1) | (x > a1 + 1) | (y < b0 - 1) | (y > b1 + 1)).any()
                n[f"{how}: " + ("said ok, but goes over a side" if out else "ok, in the cell")] += 1
        call("session.close", doc_id=info["doc_id"])
    for k, v in n.items():
        print(f"{k}: {v}")


def today_scan(data: Path, items: list[dict], look: str, most: int) -> None:
    """The same for a picture: a line twice as long in cells that have one line of text."""
    import sys

    sys.path.insert(0, str(Path(__file__).parents[1]))
    from bench.eval_vertical_edit import client

    c, tmp = client(None)

    def call(method, **kw):
        r = c.call(method, timeout=300, **kw)
        if "error" in r:
            raise RuntimeError(f"{method}: {r['error']['message']}")
        return r["result"]

    n: Counter = Counter()
    for item in items:
        path = data / item["files"][look]
        before = cv2.imread(str(path), 0)
        info = call("session.open", path=str(path))
        doc, (h, w) = info["doc_id"], before.shape
        k = info["pages"][0]["h"] / h  # points in a pixel (y down in a picture)
        cells = [(q, cell["text"]) for q, cell in zip(item["quads"][look], item["cells"])
                 if cell["text"] and "\n" not in cell["text"]]
        for q, text in cells[::max(1, len(cells) // most)][:most]:
            q = np.array(q, np.float32)
            inside = np.zeros((h, w), np.uint8)
            cv2.fillPoly(inside, [np.round(q).astype(np.int32)], 1)
            inside = cv2.dilate(inside, np.ones((5, 5), np.uint8))
            clean = (before < 128) & (cv2.erode(inside, np.ones((15, 15), np.uint8)) > 0)
            y, x = np.nonzero(clean)
            if not len(x):
                continue
            line = call("ocr.at", doc_id=doc, page=0, x=float(np.median(x)) * k, y=float(np.median(y)) * k)["line"]
            n["tried"] += 1
            if line is None or not line["text"]:
                n["not read"] += 1
                continue
            on = np.array(line["quad"]) / k
            n["line taken reaches out of the cell"] += bool(on[:, 0].min() < q[:, 0].min() - 6 or on[:, 0].max() > q[:, 0].max() + 6)
            try:
                p = call("raster.commit", doc_id=doc, page=0, line=line, text=line["text"] + " " + line["text"])
            except RuntimeError:
                n["longer: refused"] += 1
                continue
            if p["status"] != "ok":
                n[f"longer: {p['status']}"] += 1
                continue
            call("session.save_as", doc_id=doc, path=str(tmp / "after.png"))
            call("edit.undo", doc_id=doc)
            out = ((cv2.absdiff(before, cv2.imread(str(tmp / "after.png"), 0)) > 60) & (inside == 0)).sum() > 5
            n["longer: " + ("said ok, but goes over a side" if out else "ok, in the cell")] += 1
            if out:
                n["  over a side, rules " + ("dotted" if item["dashes"] else "drawn") + f": {item['name']}"] += 1
        call("session.close", doc_id=doc)
    print(look, *(f"{k}: {v}" for k, v in n.items()), sep="\n  ")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data", type=Path)
    ap.add_argument("--kinds", nargs="*", default=[])
    ap.add_argument("--looks", nargs="*", default=["native", "scan300", "scan150", "fax"])
    ap.add_argument("--save", type=Path)
    ap.add_argument("--against", action="store_true")
    ap.add_argument("--md", type=Path)
    ap.add_argument("--today", type=int, metavar="CELLS", help="instead: what the core does now with this many cells a page")
    a = ap.parse_args()
    items = [i for i in json.loads((a.data / "index.json").read_text(encoding="utf-8")) if not a.kinds or i["kind"] in a.kinds]
    if a.today:
        for look in a.looks:
            some = [i for i in items if i["cells"]]
            today(a.data, some, a.today) if look == "native" else today_scan(a.data, some, look, a.today)
        return
    total: dict[tuple[str, str], Counter] = defaultdict(Counter)
    ms: dict[str, list[float]] = defaultdict(list)
    why: dict[str, Counter] = defaultdict(Counter)
    for item in items:
        for look in a.looks + (["pymupdf"] if a.against else []):
            if look in ("native", "pymupdf"):
                page = pymupdf.open(a.data / item["files"]["native"])[0]
                t = time.perf_counter()
                if look == "native":
                    cells = page_cells(page)
                else:
                    cells = [Cell(b, True, "", [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]])
                             for tab in page.find_tables().tables for b in tab.cells if b]
            else:
                img = cv2.imread(str(a.data / item["files"][look]), 0)
                dpi = {"scan300": 300, "scan150": 150, "fax": 204}[look]
                t = time.perf_counter()
                cells = image_cells(img, dpi)
            ms[look].append((time.perf_counter() - t) * 1000)
            c, _ = score(item["quads"]["native" if look == "pymupdf" else look], cells)
            c["pages"] = 1
            total[look, item["kind"]] += c
            if item["kind"] in ("grid", "merged", "digits", "open"):
                total[look, "= " + ("dotted" if item["dashes"] else "thin" if item["width"] < 0.4 else "solid")] += c
            why[look].update(x.why for x in cells if not x.sure)
            if a.save and look != "pymupdf":
                a.save.mkdir(parents=True, exist_ok=True)
                if look == "native":
                    pix = page.get_pixmap(dpi=100, colorspace=pymupdf.csRGB)
                    out, z = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3).copy(), 100 / 72
                else:
                    z = 100 / dpi
                    out = cv2.cvtColor(cv2.resize(img, None, fx=z, fy=z, interpolation=cv2.INTER_AREA), cv2.COLOR_GRAY2BGR)
                for x in cells:
                    q = np.array(x.quad) * z
                    q += np.sign(q.mean(axis=0) - q) * 2
                    cv2.polylines(out, [q.round().astype(np.int32)], True, (0, 170, 0) if x.sure else (0, 120, 255), 1)
                cv2.imwrite(str(a.save / f"{item['name']}-{look}.png"), out)
    rows = ["| | | pages | cells | sure | not sure | missed | invented, sure | invented, not sure |", "|---|---|---|---|---|---|---|---|---|"]
    for (look, kind), c in sorted(total.items(), key=lambda i: (i[0][1], a.looks.index(i[0][0]) if i[0][0] in a.looks else 9)):
        rows.append(f"| {look} | {kind} | " + " | ".join(str(c[k]) for k in ("pages", "cells", "sure", "unsure", "missed", "wrong", "wrong_unsure")) + " |")
    print("\n".join(rows))
    for look, v in ms.items():
        print(f"{look}: median {statistics.median(v):.0f} ms, slowest {max(v):.0f} ms; not sure because {dict(why[look])}")
    if a.md:
        a.md.write_text("\n".join(rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
