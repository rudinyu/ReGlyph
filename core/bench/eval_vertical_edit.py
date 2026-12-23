"""Measure editing vertical Chinese (ADR 0022) on tools/gen_testset/gen_vertical.py's pages.

    uv run python bench/eval_vertical_edit.py DATASET_DIR [--show 5] [--every 1] [--jobs 3] [--save DIR] [--fonts FILE]

Every column of a page gets one edit through the core's own requests, of these kinds
in turn: a character for another, two characters more, one less, a mark more, a word
for a longer one, a character added at the end. The page is saved and read again:

* right: the place of the edit reads as the new text, with the character on either side
  (Han); also whether all Han of the column do, and all with its marks: a character that
  was not touched may read otherwise than before;
* untouched: pixels that changed outside the cells the edit has to touch (none should);
* moved: pixels of the characters moved along that are not what they were (none should).
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import shutil
import sys
import tempfile
import time
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1]))
NEW = "新增核准日期文件明容人理名次地市中本工共同主要方法"  # the same in both scripts
KINDS = ["replace", "longer", "shorter", "mark", "word", "end", "delete"]


def han(t: str) -> str:
    return "".join(c for c in t if unicodedata.category(c) == "Lo" or c == "〇")


def new_text(kind: str, t: str, rng: random.Random) -> str:
    at = [i for i, c in enumerate(t) if han(c)]
    k = rng.choice(at[1:-1] or at)
    some = "".join(rng.sample([c for c in NEW if c not in t], 3))
    if kind == "replace":
        return t[:k] + some[0] + t[k + 1:]
    if kind == "longer":
        return t[:k] + some[:2] + t[k:]
    if kind == "shorter":
        return t[:k] + t[k + 1:]
    if kind == "mark":
        return t[:k] + "，" + t[k:]
    if kind == "word":
        return t[:k] + some + t[k + 1:]
    if kind == "end":
        return t + some[0]
    return ""


def edited_right(old: str, new: str, got: str) -> bool:
    """Where the edit was, with the character on either side, reads as the new text: a
    character elsewhere that reads otherwise this time is not the edit's doing."""
    if not new:
        return not got
    a = 0
    while a < min(len(old), len(new)) and old[a] == new[a]:
        a += 1
    c = 0
    while c < min(len(old), len(new)) - a and old[-1 - c] == new[-1 - c]:
        c += 1
    before, after = han(new[:a])[-1:], han(new[len(new) - c:])[:1]
    return before + han(new[a:len(new) - c]) + after in han(got)


def client(fonts: str | None):
    from tests.test_rpc import Client

    tmp = Path(tempfile.mkdtemp())
    (tmp / "cache").mkdir()
    if fonts:
        shutil.copy(fonts, tmp / "cache" / "fonts.sqlite")
    c = Client(tmp / "cache" / "tiles", {})
    c.wait(lambda m: m.get("method") == "core.ready")
    if not fonts:
        c.call("fonts.rebuild", timeout=600)
    return c, tmp


def pages(folder: str, items: list[tuple[int, dict]], save: str | None, fonts: str | None) -> list[dict]:
    c, tmp = client(fonts)
    out = []

    def call(method, **kw):
        r = c.call(method, timeout=300, **kw)
        if "error" in r:
            raise RuntimeError(r["error"]["message"])
        return r["result"]

    try:
        for n, item in items:
            src = Path(folder) / item["file"]
            rng = random.Random(item["file"])
            info = call("session.open", path=str(src))
            doc = info["doc_id"]
            scale = cv2.imread(str(src)).shape[0] / info["pages"][0]["h"]
            lines = [ln for ln in call("ocr.page", doc_id=doc, page=0)["lines"] if ln["orientation"] == 90 and ln["text"]]
            edits = []
            for i, ln in enumerate(lines):
                kind = KINDS[(i + n) % len(KINDS)]
                text = new_text(kind, ln["text"], rng)
                e = {"file": item["file"], "dpi": item["dpi"], "kind": kind, "old": ln["text"], "new": text, "ln": ln}
                edits.append(e)
                t = time.perf_counter()
                try:
                    r = call("raster.preview", doc_id=doc, page=0, line=ln, text=text, page_glyphs="auto")
                    e["ms"] = (time.perf_counter() - t) * 1000
                    e["status"] = r["status"]
                    if r["status"] == "ok":
                        e["status"] = call("raster.commit", doc_id=doc, page=0, line=ln, text=text,
                                           page_glyphs="read" if r["page_glyphs"] == "used" else "off")["status"]
                except RuntimeError as x:
                    e["status"] = str(x)
            to = (Path(save) if save else tmp) / f"{src.stem}-edited.png"
            call("session.save_as", doc_id=doc, path=str(to))
            a, b = cv2.imread(str(src)), cv2.imread(str(to))
            call("session.close", doc_id=doc)
            doc = call("session.open", path=str(to))["doc_id"]
            again = [ln for ln in call("ocr.page", doc_id=doc, page=0)["lines"] if ln["orientation"] == 90]
            call("session.close", doc_id=doc)
            allowed = np.zeros(a.shape[:2], bool)
            for e in edits:
                ln = e.pop("ln")
                xs, ys = [p[0] * scale for p in ln["quad"]], [p[1] * scale for p in ln["quad"]]
                if e["status"] == "ok":
                    same = 0
                    while same < min(len(e["old"]), len(e["new"])) and e["old"][same] == e["new"][same]:
                        same += 1
                    one = len(e["old"]) == len(e["new"])
                    top = min(p[1] for p in ln["chars"][min(same, len(ln["chars"]) - 1)]["quad"]) * scale if e["new"] else min(ys)
                    if e["kind"] == "end":
                        top = max(ys)
                    pitch = float(np.median([max(p[1] for p in ch["quad"]) - min(p[1] for p in ch["quad"])
                                             for ch in ln["chars"]]))
                    low = top + pitch * scale if one else a.shape[0]
                    slack = 0.16 * pitch * scale
                    allowed[max(0, int(top - slack)):int(low + slack) + 1,
                            max(0, int(min(xs) - 0.4 * pitch * scale)):int(max(xs) + 0.4 * pitch * scale) + 1] = True
                mid = sum(xs) / 4
                got = "".join(x["text"] for x in sorted(again, key=lambda x: x["quad"][0][1])
                              if min(p[0] for p in x["quad"]) * scale <= mid <= max(p[0] for p in x["quad"]) * scale)
                e["got"] = got
                e["right"], e["same"], e["exact"] = edited_right(e["old"], e["new"], got), han(got) == han(e["new"]), got == e["new"]
                out.append(e)
            stray = (a != b).any(axis=2) & ~allowed
            ys, xs = np.nonzero(stray)
            where = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(xs) else None
            out.append({"file": item["file"], "stray": (int(stray.sum()), where) if len(xs) else 0})
    finally:
        c.close()
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset", type=Path)
    ap.add_argument("--show", type=int, default=5)
    ap.add_argument("--every", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--save", type=Path)
    ap.add_argument("--fonts", help="a font index (fonts.sqlite) to use instead of looking at every font again")
    a = ap.parse_args()
    if a.save:
        a.save.mkdir(parents=True, exist_ok=True)
    items = [i for i in json.loads((a.dataset / "index.json").read_text("utf-8")) if i["kind"] == "vertical"][::a.every]
    todo = list(enumerate(items))
    with ProcessPoolExecutor(a.jobs) as pool:
        got = [e for part in pool.map(pages, [str(a.dataset)] * a.jobs, [todo[k::a.jobs] for k in range(a.jobs)],
                                      [str(a.save) if a.save else None] * a.jobs, [a.fonts] * a.jobs) for e in part]
    edits, strays = [e for e in got if "kind" in e], [e for e in got if "stray" in e]
    for name, key in (("dpi", "dpi"), ("kind", "kind")):
        groups = collections.defaultdict(list)
        for e in edits:
            groups[e[key]].append(e)
        for k, es in sorted(groups.items(), key=lambda t: str(t[0])):
            done = [e for e in es if e["status"] == "ok"]
            print(f"{name} {k}: {len(es)} columns, edited {len(done)}, right {sum(e['right'] for e in done)}, "
                  f"all Han {sum(e['same'] for e in done)}, with marks {sum(e['exact'] for e in done)}")
    done = [e for e in edits if e["status"] == "ok"]
    print("refused:", dict(collections.Counter(e["status"] for e in edits if e["status"] != "ok")))
    print(f"right {sum(e['right'] for e in done) / max(1, len(done)):.1%} of {len(done)}; "
          f"all Han {sum(e['same'] for e in done) / max(1, len(done)):.1%}, "
          f"with marks {sum(e['exact'] for e in done) / max(1, len(done)):.1%}")
    ms = sorted(e["ms"] for e in edits if "ms" in e) or [0]
    print(f"preview: median {ms[len(ms) // 2]:.0f} ms, slowest {ms[-1]:.0f} ms")
    print("pages with pixels changed elsewhere:", {e["file"]: e["stray"] for e in strays if e["stray"]})
    for e in [e for e in edits if e["status"] != "ok" or not e["right"]][:a.show]:
        print(e["file"], e["kind"], e["status"], "\n  ", e["old"], "\n  ", e["new"], "\n  ", e["got"])


if __name__ == "__main__":
    main()
