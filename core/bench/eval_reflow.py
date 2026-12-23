"""Measure pushing text on to the next lines of a paragraph (ADR 0022, step 3) on
tools/gen_testset/gen_paragraph.py's pages.

    uv run python bench/eval_reflow.py DATASET_DIR [--show 5] [--every 1] [--jobs 4] [--save DIR] [--fonts FILE]

Every paragraph of a page gets one edit through the core's own requests, of these kinds in
turn: a few characters more, a dozen more (both push), a few fewer (pull). The page is
saved and read again:

* right: the place of the edit and every place where a line now ends or starts read as the
  new text; whole: all of the paragraph does (Han or letters; one that was not touched may
  read otherwise than before);
* elsewhere: pixels that changed outside the paragraph from the edited line on (none should);
* forms: lines of a form for which pushing was offered (none should: they are no paragraph).
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1]))
from bench.eval_vertical_edit import NEW, client

KINDS = ["longer", "shorter", "dozen"]


def plain(t: str) -> str:
    return "".join(c for c in t if c.isalnum()).lower()


def pages(folder: str, items: list[tuple[int, dict]], save: str | None, fonts: str | None) -> list[dict]:
    from difflib import SequenceMatcher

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
            doc, a = info["doc_id"], cv2.imread(str(src))
            scale = a.shape[0] / info["pages"][0]["h"]
            vertical, english = item["kind"] == "vertical", item["kind"] == "english"
            allowed = np.zeros(a.shape[:2], bool)
            edits = []
            for i, par in enumerate(item["paragraphs"]):
                lines = [ln for ln in call("ocr.page", doc_id=doc, page=0)["lines"] if ln["text"]]
                like = [max(lines, key=lambda ln: SequenceMatcher(None, ln["text"], t, autojunk=False).ratio()) for t in par]
                k = rng.randrange(max(1, len(par) - 1))
                ln, kind = like[k], KINDS[(i + n) % 3]
                old = ln["text"]
                e = {"file": item["file"], "dpi": item["dpi"], "page": item["kind"], "kind": kind, "old": old}
                at = [j for j in range(2, len(old) - 6) if not english or old[j - 1] == " "] or [min(2, len(old))]
                j = rng.choice(at)
                if english:
                    add = {"longer": "new date ", "dozen": "name and number of the main common method "}.get(kind)
                    end = old.find(" ", j + 3) + 1 or len(old)
                else:
                    add = {"longer": "".join(rng.sample(NEW, rng.randint(2, 5))), "dozen": "".join(rng.sample(NEW, 13))}.get(kind)
                    end = j + 4
                text = old[:j] + add + old[j:] if add else old[:j] + old[end:]
                e.update(new=text, offered=False)
                ask = {"doc_id": doc, "page": 0, "line": ln, "text": text, "page_glyphs": "auto"}
                try:
                    r = call("raster.preview", **ask)
                    e["offered"] = r["can_push"] if add else r["can_pull"]
                    if item["kind"] == "form":
                        out.append({**e, "form": True})
                        continue
                    edits.append(e)
                    t = time.perf_counter()
                    r = call("raster.preview", **ask, reflow="push" if add else "pull")
                    e["ms"], e["status"] = (time.perf_counter() - t) * 1000, r["status"]
                    e["why"] = r["detail"]
                    if r["status"] != "ok":
                        continue
                    e["status"] = call("raster.commit", **{**ask, "page_glyphs": "off"}, reflow="push" if add else "pull")["status"]
                except RuntimeError as x:
                    e["status"] = str(x)
                    if e not in edits:
                        edits.append(e)
                    continue
                sep = " " if english else ""
                e["want"] = sep.join([*(x["text"] for x in like[:k]), text, *(x["text"] for x in like[k + 1:])])
                qs = np.array([p for x in like[k:] for p in x["quad"]]) * scale
                s = item["size_px"]
                x0, y0, x1, y1 = qs[:, 0].min() - s, qs[:, 1].min() - 0.4 * s, qs[:, 0].max() + s, qs[:, 1].max() + 0.4 * s
                if add and k == 0 and len(par) == 1 or add:  # it may take lines more
                    x0, y1 = (x0 - 6 * s, y1) if vertical else (x0, y1 + 6 * s)
                if vertical:
                    y0, y1 = min(y0, 2 * s), max(y1, a.shape[0] - 2 * s)
                else:
                    x0, x1 = min(x0, 2 * s), max(x1, a.shape[1] - 2 * s)
                allowed[max(0, int(y0)):int(y1) + 1, max(0, int(x0)):int(x1) + 1] = True
            if not edits:
                call("session.close", doc_id=doc)
                continue
            to = (Path(save) if save else tmp) / f"{src.stem}-edited.png"
            call("session.save_as", doc_id=doc, path=str(to))
            b = cv2.imread(str(to))
            call("session.close", doc_id=doc)
            doc = call("session.open", path=str(to))["doc_id"]
            got = [ln["text"] for ln in call("ocr.page", doc_id=doc, page=0)["lines"]]
            call("session.close", doc_id=doc)
            all_ = plain("".join(got))
            for e in edits:
                if e["status"] == "ok":
                    want = plain(e["want"])
                    e["whole"] = want in all_
                    m = 0
                    while m < min(len(e["old"]), len(e["new"])) and e["old"][m] == e["new"][m]:
                        m += 1
                    z = 0
                    while z < min(len(e["old"]), len(e["new"])) - m and e["old"][-1 - z] == e["new"][-1 - z]:
                        z += 1
                    spot = plain(e["new"][:m])[-1:] + plain(e["new"][m:len(e["new"]) - z]) + plain(e["new"][len(e["new"]) - z:])[:1]
                    e["spot"] = spot in all_
                    e["joints"] = True
                    mine = [t for t in got if len(plain(t)) > 3 and sum(b_.size for b_ in SequenceMatcher(
                        None, want, plain(t), autojunk=False).get_matching_blocks() if b_.size > 2) > 0.6 * len(plain(t))]
                    for p, q in zip(mine, mine[1:]):  # where one of its lines ends and the next starts
                        p, q = plain(p)[-3:], plain(q)[:3]
                        if len(p) == len(q) == 3 and p in want and q in want and not want.endswith(p) and not want.startswith(q):
                            e["joints"] &= p + q in want
                    e["count"] = abs(sum(b_.size for b_ in SequenceMatcher(None, want, all_, autojunk=False).get_matching_blocks()) - len(want))
                    e["got"] = got
            stray = (a != b).any(axis=2) & ~allowed
            out += edits
            out.append({"file": item["file"], "stray": int(stray.sum())})
    finally:
        c.close()
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset", type=Path)
    ap.add_argument("--show", type=int, default=5)
    ap.add_argument("--every", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--save", type=Path)
    ap.add_argument("--fonts", help="a font index (fonts.sqlite) to use instead of looking at every font again")
    a = ap.parse_args()
    if a.save:
        a.save.mkdir(parents=True, exist_ok=True)
    todo = list(enumerate(json.loads((a.dataset / "index.json").read_text("utf-8"))[::a.every]))
    with ProcessPoolExecutor(a.jobs) as pool:
        got = [e for part in pool.map(pages, [str(a.dataset)] * a.jobs, [todo[k::a.jobs] for k in range(a.jobs)],
                                      [str(a.save) if a.save else None] * a.jobs, [a.fonts] * a.jobs) for e in part]
    if a.save:
        (a.save / "results.json").write_text(json.dumps(got, ensure_ascii=False, indent=1), "utf-8")
    edits = [e for e in got if "kind" in e and not e.get("form")]
    forms = [e for e in got if e.get("form")]
    for key in ("page", "kind", "dpi"):
        groups = collections.defaultdict(list)
        for e in edits:
            groups[e[key]].append(e)
        for k, es in sorted(groups.items(), key=str):
            done = [e for e in es if e["status"] == "ok"]
            print(f"{key} {k}: {len(es)} paragraphs, offered {sum(e['offered'] for e in es)}, done {len(done)}, spot right "
                  f"{sum(e['spot'] for e in done)}, joints {sum(e['joints'] for e in done)}, whole {sum(e['whole'] for e in done)}")
    done = [e for e in edits if e["status"] == "ok"]
    print("not done:", dict(collections.Counter(f"{e['status']}: {e.get('why', '')}" for e in edits if e["status"] != "ok")))
    chars = sum(len(plain(e["want"])) for e in done)
    print(f"right {sum(e['spot'] and e['joints'] for e in done) / max(1, len(done)):.1%} of {len(done)}, whole paragraph "
          f"{sum(e['whole'] for e in done) / max(1, len(done)):.1%}, characters read otherwise "
          f"{sum(e['count'] for e in done) / max(1, chars):.2%} of {chars}")
    ms = sorted(e["ms"] for e in edits if "ms" in e) or [0]
    print(f"preview: median {ms[len(ms) // 2]:.0f} ms, slowest {ms[-1]:.0f} ms")
    print("pages with pixels changed elsewhere:", {e["file"]: e["stray"] for e in got if e.get("stray")})
    print(f"forms: offered for {sum(e['offered'] for e in forms)} of {len(forms)} lines")
    for e in [e for e in done if not (e["spot"] and e["joints"])][:a.show]:
        print(e["file"], e["page"], e["kind"], e["status"], e.get("why", ""), "\n  ", e["old"], "\n  ", e["new"],
              "\n  want", e.get("want"), "\n  got ", " / ".join(e.get("got", [])))


if __name__ == "__main__":
    main()
