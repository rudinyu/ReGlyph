"""Evaluate ReGlyph on the phase 10 dataset (architecture plan section 14).

    uv run python bench/eval_dataset.py DATASET_DIR [--out report.json] [--md report.md] [--quick]

DATASET_DIR comes from tools/gen_testset/gen_dataset.py. Every metric goes
through the product's own code path (OCR pipeline, font index and matching
with OCR character boxes, inverse rendering, EditSession edit + Save As):

  OCR CER         per script and resolution. Spaces are ignored (OCR drops
                  inter-script spaces; layout restores them). Full-/half-width
                  punctuation and Latin case are folded and counted separately,
                  so they do not hide real misreadings (plan section 14, item 5).
  cross-script    a Traditional character read as its Simplified form (or the
                  reverse) that the app would NOT flag (same rule as the
                  server: text/script.py suspect_chars), with lines grouped
                  into ten-line pages of one script as a scanned page would be.
                  Must be 0; flagged ones, and the count for one-line images,
                  are reported separately.
  box IoU         detected line quad (all pieces of the line) vs the ink's minimum-area
                  rectangle (tilted lines compare as tilted boxes).
  Latin font      top-1 / top-5 family among all installed fonts; near-identical
                  families (Helvetica/Arial, Times/Times New Roman, ...) count as one.
  CJK similarity  SSIM between the line re-rendered with the best fitted font
                  and the original; share of lines with SSIM >= 0.9. Only lines
                  OCR read correctly count (a misread line re-renders other text;
                  that error is already in the CER).
  layout          native PDFs: edit numbers, Save As, render every page before
                  and after; pixels outside the edited boxes must not change.
  image edits     scans: the app's own path over JSON-RPC (OCR, fonts.match,
                  raster.commit with the top 3 fonts, Save As PNG). The user's
                  edit is one number (or one word) changed in the OCR text.
                  Checked: the edit is applied; no pixel outside the edited
                  line changes; OCR of the saved file reads the new value and
                  not the old; SSIM (sigma 1, as above) between the result and
                  the same line drawn with the new text and the same
                  degradation (gen_dataset scans_edit/) around the changed
                  characters.
  objects         bookmarks, links and image stream bytes must survive.
"""

from __future__ import annotations

import argparse
import collections
import json
import statistics
import tempfile
import time
import unicodedata
from pathlib import Path

import cv2
import numpy as np

THRESHOLDS = {  # plan section 14
    "cer_300_zh-Hant": 0.02, "cer_300_zh-Hans": 0.02, "cer_300_en": 0.01, "cer_150": 0.06,
    "latin_top1": 0.70, "latin_top5": 0.92, "cjk_ssim_ok": 0.85, "box_iou": 0.90,
    "layout_changed_px": 0, "objects_preserved": 1.0, "cross_script": 0,
    # image edits: set before the first measurement (2026-12-02); see docs/quality-report.md
    "raster_changed_px": 0, "raster_read_back_300": 0.95, "raster_ssim_ok_300": 0.85,
}

NEAR_IDENTICAL = [
    {"helvetica", "arial", "arial unicode ms", "helvetica neue", "liberation sans", "nimbus sans", "arimo"},
    {"times", "times new roman", "stix", "stixgeneral", "stix two text", "liberation serif", "tinos", "nimbus roman"},
    {"courier", "courier new", "liberation mono", "cousine", "nimbus mono ps"},
    {"palatino", "palatino linotype", "book antiqua"},
]


def levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def substitutions(a: str, b: str) -> list[tuple[str, str]]:
    """Aligned (ref, hyp) substitution pairs (for the confusion list)."""
    n, m = len(a), len(b)
    d = np.zeros((n + 1, m + 1), np.int32)
    d[:, 0], d[0, :] = np.arange(n + 1), np.arange(m + 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + (a[i - 1] != b[j - 1]))
    out, i, j = [], n, m
    while i and j:
        if d[i, j] == d[i - 1, j - 1] + (a[i - 1] != b[j - 1]):
            if a[i - 1] != b[j - 1]:
                out.append((a[i - 1], b[j - 1]))
            i, j = i - 1, j - 1
        elif d[i, j] == d[i - 1, j] + 1:
            i -= 1
        else:
            j -= 1
    return out


def fold(s: str) -> str:
    """Full-width -> half-width (NFKC) and Latin case folded; spaces removed."""
    return unicodedata.normalize("NFKC", s).casefold().replace(" ", "")


def box_iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def quad_iou(a, b) -> float:
    """IoU of two convex quadrilaterals (tilted lines compare as tilted boxes)."""
    pa = cv2.convexHull(np.asarray(a, np.float32))
    pb = cv2.convexHull(np.asarray(b, np.float32))
    inter, _ = cv2.intersectConvexConvex(pa, pb)
    union = cv2.contourArea(pa) + cv2.contourArea(pb) - inter
    return float(inter / union) if union > 0 else 0.0


def quad_box(q) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in q], [p[1] for p in q]
    return min(xs), min(ys), max(xs), max(ys)


def ssim(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a.astype(np.float32) / 255, b.astype(np.float32) / 255
    c1, c2 = 0.01**2, 0.03**2
    mu_a, mu_b = cv2.GaussianBlur(a, (7, 7), 1.5), cv2.GaussianBlur(b, (7, 7), 1.5)
    s_a = cv2.GaussianBlur(a * a, (7, 7), 1.5) - mu_a**2
    s_b = cv2.GaussianBlur(b * b, (7, 7), 1.5) - mu_b**2
    s_ab = cv2.GaussianBlur(a * b, (7, 7), 1.5) - mu_a * mu_b
    return float((((2 * mu_a * mu_b + c1) * (2 * s_ab + c2)) / ((mu_a**2 + mu_b**2 + c1) * (s_a + s_b + c2))).mean())


def family_key(name: str) -> str:
    n = name.lower().replace(" mt", "").replace(" std", "").replace(" pro", "").strip()
    for group in NEAR_IDENTICAL:
        if n in group:
            return sorted(group)[0]
    return n


# ---------------------------------------------------------------- scans


def eval_scans(root: Path, scans: list[dict], quick: bool) -> dict:
    import opencc

    from reglyph_core.fonts.index import FontIndex
    from reglyph_core.fonts.match import CharBox, _binarize, _snap_to_gaps, match
    from reglyph_core.ocr.models import find_models
    from reglyph_core.ocr.pipeline import OcrPipeline
    from reglyph_core.render.inverse import rerank
    from reglyph_core.render.text_renderer import composite, render
    from reglyph_core.text.script import char_script, detect, suspect_chars

    t2s, s2t = opencc.OpenCC("t2s"), opencc.OpenCC("s2t")
    pipe = OcrPipeline(find_models())
    work = Path(tempfile.mkdtemp())
    t = time.perf_counter()
    index = FontIndex(work / "fonts.sqlite")
    index.rebuild()
    index_s = time.perf_counter() - t

    cer = collections.defaultdict(lambda: [0, 0, 0, 0, 0])  # (bucket) -> [edits, chars, width_diffs, case_diffs, n]
    confusions = collections.Counter()
    cross, cross_flagged, cross_line, ious, ocr_ms = [], [], [], [], []
    latin = {"n": 0, "top1": 0, "top5": 0, "misses": []}
    cjk = {"n": 0, "ok": 0, "ssim": [], "ssim_raw": []}
    ocr = {}
    for s in scans:
        img = cv2.imread(str(root / s["file"]))
        t = time.perf_counter()
        ocr[s["file"]] = pipe.run(img)
        ocr_ms.append((time.perf_counter() - t) * 1000)
    # The app decides a document's script from all of its text. Group lines of the
    # same script and resolution into ten-line "pages", as one scanned page would be.
    page_script = {}
    groups = collections.defaultdict(list)
    for s in scans:
        groups[(s["script"], s["dpi"])].append(s["file"])
    for files in groups.values():
        for k in range(0, len(files), 10):
            chunk = files[k:k + 10]
            sc = detect(ln.text for f in chunk for ln in ocr[f])
            for f in chunk:
                page_script[f] = sc
    for s in scans:
        img = cv2.imread(str(root / s["file"]))
        lines = ocr[s["file"]]
        truth_box = s["ink_box"]
        best = max(lines, key=lambda ln: box_iou(quad_box(ln.quad), truth_box), default=None)
        # all detected pieces of this line, left to right
        parts = sorted((ln for ln in lines if box_iou(quad_box(ln.quad), truth_box) > 0.05),
                       key=lambda ln: quad_box(ln.quad)[0])
        if parts:  # the line as the app shows it: all its pieces, first piece's top-left to last's bottom-right
            q0, q1 = parts[0].quad, parts[-1].quad
            ious.append(quad_iou([q0[0], q1[1], q1[2], q0[3]], s["ink_quad"]))
        else:
            ious.append(0.0)
        hyp = "".join(ln.text for ln in parts)
        # what the app would flag: on a page of such lines, and on this line alone
        def flagged_with(sc):
            return ({c.char for ln in parts for i in suspect_chars(ln.text, sc) for c in [ln.chars[i]]
                     if len(ln.chars) == len(ln.text)} | {c.char for ln in parts for c in ln.chars if c.flags})

        flagged = flagged_with(page_script[s["file"]])
        flagged_alone = flagged_with(detect(ln.text for ln in lines))
        ref = s["text"]
        strict = levenshtein(ref.replace(" ", ""), hyp.replace(" ", ""))
        folded = levenshtein(fold(ref), fold(hyp))
        width = levenshtein(unicodedata.normalize("NFKC", ref).replace(" ", ""), unicodedata.normalize("NFKC", hyp).replace(" ", ""))
        script_bucket = "zh-Hant" if s["kind"] in ("zh-Hant", "gov") else s["kind"]
        for bucket in (f"{s['kind']}@{s['dpi']}", f"{script_bucket}@{s['dpi']}", f"all@{s['dpi']}"):
            c = cer[bucket]
            c[0] += folded
            c[1] += len(fold(ref))
            c[2] += strict - width if strict > width else 0
            c[3] += width - folded if width > folded else 0
            c[4] += 1
        for r, h in substitutions(fold(ref), fold(hyp)):
            confusions[(s["kind"], r, h)] += 1
            # only characters of the other script count (台 for 臺 is valid Traditional: a plain misread)
            if (s["script"] == "zh-Hant" and t2s.convert(r) == h != r and char_script(h) == "zh-Hans"
                    or s["script"] == "zh-Hans" and s2t.convert(r) == h != r and char_script(h) == "zh-Hant"):
                (cross_flagged if h in flagged else cross).append({"file": s["file"], "ref": r, "hyp": h})
                if h not in flagged_alone:
                    cross_line.append({"file": s["file"], "ref": r, "hyp": h})
        if s["dpi"] != 300 or best is None or (quick and len(latin["misses"]) + latin["top1"] > 20):
            continue
        # fonts: the product path (OCR boxes, snapped, matched among all installed fonts)
        x0, y0, x1, y1 = (int(v) for v in quad_box(best.quad))
        lh = y1 - y0
        cx0, cy0 = max(0, int(x0 - 0.3 * lh)), max(0, int(y0 - 0.3 * lh))
        crop = img[cy0:int(y1 + 0.3 * lh), cx0:int(x1 + 0.3 * lh)]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        boxes = [CharBox(c.char, tuple(v - o for v, o in zip(quad_box(c.quad), (cx0, cy0, cx0, cy0))))
                 for c in best.chars]
        if not boxes:
            continue
        script = {"en": "und", "zh-Hans": "zh-Hans"}.get(s["kind"], "zh-Hant")
        r = match(index, cv2.GaussianBlur(gray, (3, 3), 0), boxes, script, snap_boxes=True)
        fams = [family_key(c.face.family) for c in r.candidates]
        if s["kind"] == "en":
            latin["n"] += 1
            truth = family_key(s["family"])
            latin["top1"] += bool(fams[:1] == [truth])
            latin["top5"] += truth in fams[:5]
            if fams[:1] != [truth]:
                latin["misses"].append({"truth": s["family"], "got": [c.face.family for c in r.candidates[:3]]})
        elif s["kind"] in ("zh-Hant", "zh-Hans", "gov") and r.candidates and fold(best.text) == fold(ref):
            snapped = _snap_to_gaps(_binarize(gray), boxes)
            chars = [(b.char, box) for b, box in zip(boxes, snapped)]
            ranked = rerank(crop, best.text, chars, [c.face for c in r.candidates], index, top=3)
            res = ranked[0].result
            rep = composite(np.full_like(crop, res.measured.bg_color), render(best.text, res.params), res.params,
                            res.origin)
            rg = cv2.cvtColor(rep, cv2.COLOR_BGR2GRAY)
            # compare at stroke scale: scan grain is not something the renderer reproduces
            v = ssim(cv2.GaussianBlur(rg, (0, 0), 1.0), cv2.GaussianBlur(gray, (0, 0), 1.0))
            cjk["n"] += 1
            cjk["ok"] += v >= 0.9
            cjk["ssim"].append(round(v, 4))
            cjk["ssim_raw"].append(round(ssim(rg, gray), 4))
            cjk.setdefault("lines", []).append({"file": s["file"], "truth": s["postscript_name"], "ssim": round(v, 4),
                                                "font": Path(res.params.face.path).name, "residual": res.residual,
                                                "size_px": round(res.params.size_px, 1), "truth_px": round(s["size_px"], 1)})

    def rate(b):
        c = cer.get(b)
        return None if not c or not c[1] else round(c[0] / c[1], 4)

    return {
        "lines": len(scans), "font_index_s": round(index_s, 1), "indexed_faces": len(index.faces()),
        "cer": {b: {"cer": rate(b), "chars": c[1], "width_only_diffs": c[2], "case_only_diffs": c[3], "lines": c[4]}
                for b, c in sorted(cer.items())},
        "top_confusions": [{"kind": k, "ref": r, "hyp": h, "n": n} for (k, r, h), n in confusions.most_common(15)],
        "cross_script": cross, "cross_script_flagged": cross_flagged, "cross_script_single_line_silent": cross_line,
        "box_iou_mean": round(statistics.mean(ious), 4) if ious else None,
        "ocr_ms_p50": round(statistics.median(ocr_ms), 1) if ocr_ms else None,
        "latin": {**latin, "top1_rate": round(latin["top1"] / latin["n"], 3) if latin["n"] else None,
                  "top5_rate": round(latin["top5"] / latin["n"], 3) if latin["n"] else None},
        "cjk": {"n": cjk["n"], "skipped_misread": sum(1 for x in scans if x["dpi"] == 300 and x["kind"] in ("zh-Hant", "zh-Hans", "gov")) - cjk["n"], "ok_rate": round(cjk["ok"] / cjk["n"], 3) if cjk["n"] else None,
                "ssim_median": round(statistics.median(cjk["ssim"]), 4) if cjk["ssim"] else None,
                "ssim_raw_median": round(statistics.median(cjk["ssim_raw"]), 4) if cjk["ssim_raw"] else None,
                "ok_rate_raw": round(sum(v >= 0.9 for v in cjk["ssim_raw"]) / cjk["n"], 3) if cjk["n"] else None,
                "lines": sorted(cjk.get("lines", []), key=lambda x: x["ssim"])},
    }


# ---------------------------------------------------------------- native PDFs


def _render_all(path: Path, scale: float) -> list[np.ndarray]:
    import pymupdf

    with pymupdf.open(str(path)) as d:
        return [np.frombuffer((p := pg.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)).samples,
                              np.uint8).reshape(p.h, p.w, p.n).copy() for pg in d]


def _objects(path: Path) -> dict:
    import pymupdf

    with pymupdf.open(str(path)) as d:
        links = [[(ln["kind"], ln.get("uri"), ln.get("page"), tuple(round(v, 1) for v in ln["from"])) for ln in pg.get_links()]
                 for pg in d]
        images = [[d.xref_stream_raw(im[0]) for im in pg.get_images(full=True)] for pg in d]
        return {"toc": d.get_toc(), "links": links, "images": images}


def eval_native(root: Path, docs: list[dict]) -> dict:
    import pymupdf

    from reglyph_core.session.edit_session import EditSession

    scale = 150 / 72
    out = []
    for doc in docs:
        src = root / doc["file"]
        work = Path(tempfile.mkdtemp())
        s = EditSession(src, work)
        edited_rects: dict[int, list] = collections.defaultdict(list)
        results = []
        picks = doc["numbers"][::3] + [n for n in doc["numbers"] if n["page"] in doc.get("rotated_pages", [])]
        picks = [n for k, n in enumerate(picks) if n not in picks[:k]]  # each number once
        for num in picks:
            matches, _ = s.find(num["text"], pages=[num["page"]])
            if not matches:
                results.append({"text": num["text"], "status": "not_found"})
                continue
            sel = matches[0].selection
            digits = [c for c in sel.text if c.isdigit()]
            new_digits = iter(digits[::-1] if digits[::-1] != digits else digits[1:] + digits[:1])
            new = "".join(next(new_digits) if c.isdigit() else c for c in sel.text)
            outcome, _ = s.commit(sel, new)
            results.append({"page": sel.page, "old": sel.text, "new": new, "status": outcome["status"]})
            if outcome["status"] == "ok":
                edited_rects[sel.page].append(sel.rect)
        dst = Path(tempfile.mkdtemp()) / "out.pdf"  # Save As refuses the session's own work folder
        s.save_as(dst)
        s.close()
        before, after = _render_all(src, scale), _render_all(dst, scale)
        changed = 0
        with pymupdf.open(str(src)) as d:
            for pno, (a, b) in enumerate(zip(before, after)):
                diff = (a != b).any(axis=2)
                page = d[pno]
                h = page.mediabox.height
                m = page.rotation_matrix * pymupdf.Matrix(scale, scale)
                for x0, y0, x1, y1 in edited_rects.get(pno, []):
                    r = pymupdf.Rect(x0 - 3, h - y1 - 3, x1 + 3, h - y0 + 3) * m  # user -> MuPDF -> pixmap
                    diff[max(0, int(r.y0)):int(np.ceil(r.y1)), max(0, int(r.x0)):int(np.ceil(r.x1))] = False
                changed += int(diff.sum())
        ob_a, ob_b = _objects(src), _objects(dst)
        same = {k: ob_a[k] == ob_b[k] for k in ob_a}
        out.append({"file": doc["file"], "edits": results, "changed_px_outside_edits": changed, "objects_same": same,
                    "pages_same_size": [a.shape for a in before] == [b.shape for b in after]})
    n_ok = sum(1 for d in out for e in d["edits"] if e.get("status") == "ok")
    return {"docs": out, "edits_ok": n_ok, "edits": sum(len(d["edits"]) for d in out),
            "changed_px_outside_edits": sum(d["changed_px_outside_edits"] for d in out),
            "objects_preserved": sum(all(d["objects_same"].values()) for d in out) / max(1, len(out))}


# ---------------------------------------------------------------- image edits


class _Rpc:
    """The core server as the app runs it (stdin/stdout JSON-RPC)."""

    def __init__(self, cache: Path):
        import os
        import subprocess
        import sys
        import threading

        env = {**os.environ, "REGLYPH_CACHE_DIR": str(cache), "REGLYPH_FONT_SCAN": "0"}
        self.log = cache.parent / "core.log"  # the core's own log, for failures
        self.p = subprocess.Popen([sys.executable, "-m", "reglyph_core.rpc"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.log.open("w"), env=env, text=True,
                                  encoding="utf-8", bufsize=1)
        self.replies: dict[int, dict] = {}
        self.cv = threading.Condition()
        self.n = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            m = json.loads(line)
            if "id" in m:
                with self.cv:
                    self.replies[m["id"]] = m
                    self.cv.notify_all()

    def __call__(self, method: str, timeout: float = 300, **params):
        self.n += 1
        i = self.n
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        with self.cv:
            if not self.cv.wait_for(lambda: i in self.replies, timeout):
                raise TimeoutError(method)
            m = self.replies.pop(i)
        if "error" in m:
            raise RuntimeError(f"{method}: {m['error'].get('message')}")
        return m["result"]

    def close(self):
        self.p.stdin.close()
        self.p.wait(30)


def _squash(t: str) -> str:
    return fold(t).replace(" ", "")


def _segment(text: str, changed: list[int]) -> tuple[int, int]:
    return min(changed), max(changed) + 1


def eval_raster(root: Path, scans: list[dict], dpis: tuple[int, ...], per_kind: int | None) -> dict:
    from reglyph_core.ocr.models import find_models
    from reglyph_core.ocr.pipeline import OcrPipeline

    picked, seen = [], collections.Counter()
    for s in scans:
        if "edit" in s and s["dpi"] in dpis and (per_kind is None or seen[(s["kind"], s["dpi"])] < per_kind):
            seen[(s["kind"], s["dpi"])] += 1
            picked.append(s)
    if not picked:
        return {"n": 0}
    pipe = OcrPipeline(find_models())
    work = Path(tempfile.mkdtemp())
    rpc = _Rpc(work / "cache")
    rpc("fonts.rebuild", timeout=600)
    rows = []
    for k, s in enumerate(picked):
        e = s["edit"]
        a, b = _segment(s["text"], e["changed"])
        old_seg, new_seg = s["text"][a:b], e["text"][a:b]
        row = {"file": s["file"], "kind": s["kind"], "dpi": s["dpi"], "old": old_seg, "new": new_seg,
               "font": s["postscript_name"]}
        rows.append(row)
        t0 = time.perf_counter()
        doc = None
        try:
            doc = rpc("session.open", path=str(root / s["file"]))["doc_id"]
            lines = rpc("ocr.page", doc_id=doc, page=0)["lines"]
            # the piece of the line that holds the value, as the user would click it
            piece = next((ln for ln in lines if _squash(old_seg) in _squash(ln["text"])), None)
            if piece is None:
                row["status"] = "ocr_misread"
                row["ocr"] = " | ".join(ln["text"] for ln in lines)
                continue
            text = piece["text"]
            # the value as OCR shows it (full- or half-width punctuation alike);
            # the user changes its digits and keeps the rest as shown
            nf = unicodedata.normalize
            folded = "".join(nf("NFKC", c) if len(nf("NFKC", c)) == 1 else c for c in text)
            j = folded.find(old_seg)
            if j < 0:
                row["status"] = "ocr_misread"
                row["ocr"] = text
                continue
            shown = text[j:j + len(old_seg)]
            new_text = text[:j] + "".join(n if o != n else s_ for o, n, s_ in zip(old_seg, new_seg, shown)) \
                + text[j + len(old_seg):]
            fonts = [c["postscript_name"] for c in rpc("fonts.match", doc_id=doc, page=0, line=piece)["candidates"][:3]]
            res = rpc("raster.commit", doc_id=doc, page=0, line=piece, text=new_text, fonts=fonts)
            row["status"] = res["status"]
            row["fonts"] = fonts
            if res["status"] != "ok":
                row["detail"] = res.get("detail")
                continue
            out = work / f"out_{k}.png"
            row["out"] = str(out)
            rpc("session.save_as", doc_id=doc, path=str(out))
        except Exception as ex:  # noqa: BLE001 - one broken sample is a result, not a crash
            row["status"] = "error"
            row["detail"] = str(ex)
            continue
        finally:
            row["ms"] = round((time.perf_counter() - t0) * 1000)
            if doc:
                try:
                    rpc("session.close", doc_id=doc)
                except Exception:  # noqa: BLE001
                    pass
        before = cv2.imread(str(root / s["file"]))
        after = cv2.imread(str(out))
        ideal = cv2.imread(str(root / e["file"]))
        if after is None or after.shape != before.shape:
            row["status"] = "bad_output"
            continue
        # pixels changed outside the edited line (the line's ink and OCR box, plus half an em)
        em = s["size_px"]
        x0, y0, x1, y1 = s["ink_box"]
        allowed = np.zeros(before.shape[:2], bool)
        pad = int(0.5 * em)
        allowed[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad] = True
        diff = (np.abs(after.astype(np.int16) - before.astype(np.int16)).max(axis=2) > 0)
        row["changed_outside"] = int((diff & ~allowed).sum())
        row["changed_inside"] = int((diff & allowed).sum())
        # read back
        got = "".join(ln.text for ln in pipe.run(after))
        row["read"] = got
        row["read_back"] = _squash(new_seg) in _squash(got) and (_squash(old_seg) not in _squash(got))
        # similarity to the ideal edit, around the changed characters
        quads = [s["char_quads"][i]["quad"] for i in e["changed"]] + e["quads"]
        xs = [pt[0] for q in quads for pt in q]
        ys = [pt[1] for q in quads for pt in q]
        m = int(0.15 * em)
        rx0, ry0 = max(0, int(min(xs)) - m), max(0, int(min(ys)) - m)
        rx1, ry1 = min(before.shape[1], int(max(xs)) + m), min(before.shape[0], int(max(ys)) + m)
        g = [cv2.GaussianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (0, 0), 1.0)[ry0:ry1, rx0:rx1]
             for im in (after, ideal, before)]
        row["ssim"] = round(ssim(g[0], g[1]), 4)
        row["ssim_untouched"] = round(ssim(g[2], g[1]), 4)  # the original vs the ideal: how different the edit is
    rpc.close()
    print(f"image edits: core log in {rpc.log}", file=__import__("sys").stderr)

    def summary(rs: list[dict]) -> dict:
        done = [r for r in rs if "ssim" in r]
        st = collections.Counter(r["status"] for r in rs)
        return {"n": len(rs), "status": dict(st), "applied_rate": round(len(done) / len(rs), 3) if rs else None,
                "read_back_rate": round(sum(r["read_back"] for r in done) / len(rs), 3) if rs else None,
                "ssim_ok_rate": round(sum(r["ssim"] >= 0.9 for r in done) / len(rs), 3) if rs else None,
                "ssim_median": round(statistics.median(r["ssim"] for r in done), 4) if done else None,
                "changed_px_outside": sum(r.get("changed_outside", 0) for r in rs),
                "ms_median": statistics.median(r["ms"] for r in rs if "ms" in r) if rs else None}

    by = {f"all@{d}": summary([r for r in rows if r["dpi"] == d]) for d in dpis}
    for kind in sorted({r["kind"] for r in rows}):
        for d in dpis:
            by[f"{kind}@{d}"] = summary([r for r in rows if r["kind"] == kind and r["dpi"] == d])
    return {"n": len(rows), "by": by, "changed_px_outside": sum(r.get("changed_outside", 0) for r in rows),
            "rows": rows}


# ---------------------------------------------------------------- report


def verdicts(r: dict) -> list[tuple[str, object, object, bool]]:
    s, n = r["scans"], r["native"]
    c = s["cer"]

    def cer_of(b):
        return c.get(b, {}).get("cer")

    rows = [
        ("OCR CER 300 dpi, Traditional", cer_of("zh-Hant@300"), THRESHOLDS["cer_300_zh-Hant"]),
        ("OCR CER 300 dpi, Simplified", cer_of("zh-Hans@300"), THRESHOLDS["cer_300_zh-Hans"]),
        ("OCR CER 300 dpi, English/digits", cer_of("en@300"), THRESHOLDS["cer_300_en"]),
        ("OCR CER 150 dpi, all", cer_of("all@150"), THRESHOLDS["cer_150"]),
        ("Cross-script substitutions", len(s["cross_script"]), THRESHOLDS["cross_script"]),
        ("Line box IoU (mean)", s["box_iou_mean"], THRESHOLDS["box_iou"]),
        ("Latin font top-1", s["latin"]["top1_rate"], THRESHOLDS["latin_top1"]),
        ("Latin font top-5", s["latin"]["top5_rate"], THRESHOLDS["latin_top5"]),
        ("CJK re-render SSIM >= 0.9", s["cjk"]["ok_rate"], THRESHOLDS["cjk_ssim_ok"]),
        ("Pixels changed outside edits", n["changed_px_outside_edits"], THRESHOLDS["layout_changed_px"]),
        ("Bookmarks, links, images kept", n["objects_preserved"], THRESHOLDS["objects_preserved"]),
    ]
    ra = r.get("raster") or {}
    if ra.get("n"):
        b300 = ra["by"].get("all@300", {})
        rows += [
            ("Pixels changed outside image edits", ra["changed_px_outside"], THRESHOLDS["raster_changed_px"]),
            ("Image edits read back, 300 dpi", b300.get("read_back_rate"), THRESHOLDS["raster_read_back_300"]),
            ("Image edits SSIM >= 0.9 vs ideal, 300 dpi", b300.get("ssim_ok_rate"), THRESHOLDS["raster_ssim_ok_300"]),
        ]
    out = []
    for name, value, limit in rows:
        lower_is_better = name.startswith(("OCR", "Cross", "Pixels"))
        ok = value is not None and (value <= limit if lower_is_better else value >= limit)
        out.append((name, value, limit, ok))
    return out


def markdown(r: dict) -> str:
    lines = ["| Metric | Result | Target | |", "| --- | --- | --- | --- |"]
    for name, value, limit, ok in verdicts(r):
        v = f"{value:.2%}" if isinstance(value, float) and value <= 1 and "IoU" not in name else str(value)
        lim = f"{limit:.0%}" if isinstance(limit, float) and limit <= 1 and "IoU" not in name else str(limit)
        lines.append(f"| {name} | {v} | {'≤' if name.startswith(('OCR', 'Cross', 'Pixels')) else '≥'} {lim} | "
                     f"{'pass' if ok else 'FAIL'} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("dataset")
    ap.add_argument("--out")
    ap.add_argument("--md")
    ap.add_argument("--quick", action="store_true", help="fewer font-matching samples")
    ap.add_argument("--raster-dpi", default="300,150", help="resolutions for the image-edit check ('' = skip)")
    ap.add_argument("--raster-n", type=int, help="image edits per kind and resolution (default: all)")
    ap.add_argument("--only-raster", action="store_true", help="run only the image-edit check")
    a = ap.parse_args()
    root = Path(a.dataset)
    idx = json.loads((root / "index.json").read_text())
    t = time.perf_counter()
    dpis = tuple(int(x) for x in a.raster_dpi.split(",") if x)
    if a.only_raster:
        report = {"dataset_seed": idx["seed"], "raster": eval_raster(root, idx["scans"], dpis, a.raster_n)}
        report["seconds"] = round(time.perf_counter() - t, 1)
        if a.out:
            Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
        print(json.dumps({k: v for k, v in report["raster"].items() if k != "rows"}, ensure_ascii=False, indent=1))
        return 0
    report = {"dataset_seed": idx["seed"], "scans": eval_scans(root, idx["scans"], a.quick),
              "native": eval_native(root, idx["native"]),
              "raster": eval_raster(root, idx["scans"], dpis, a.raster_n) if dpis else {"n": 0}}
    report["seconds"] = round(time.perf_counter() - t, 1)
    report["verdicts"] = [{"metric": n, "value": v, "target": lim, "pass": ok} for n, v, lim, ok in verdicts(report)]
    if a.out:
        Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    md = markdown(report)
    if a.md:
        Path(a.md).write_text(md)
    print(md)
    return 0 if all(v["pass"] for v in report["verdicts"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
