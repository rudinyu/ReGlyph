"""The colour of edited PDF text: by default the old text's, or one the user picks; the
text after it on the line keeps its own."""

from __future__ import annotations

import pymupdf

from .test_raster_phase6 import ok
from .test_rpc import Client


def _colours(path, pno=0):
    with pymupdf.open(str(path)) as d:
        return [("".join(chr(c[0]) for c in t["chars"]), tuple(round(v, 2) for v in t["color"]))
                for t in d[pno].get_texttrace() if t["type"] == 0]


def test_edited_text_takes_the_colour_picked_and_what_follows_keeps_its_own(tmp_path):
    d = pymupdf.open()
    p = d.new_page(width=400, height=300)
    p.insert_text((40, 80), "Total 4096 paid", fontsize=14, color=(0, 0, 0.6))
    p.insert_text((40, 120), "Second line", fontsize=14)  # black, set after the blue
    src = tmp_path / "c.pdf"
    d.save(str(src))
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = ok(c.call("session.open", path=str(src)))["doc_id"]
        sel = ok(c.call("edit.find", doc_id=doc, query="4096"))["matches"][0]["selection"]
        hit = ok(c.call("edit.select", doc_id=doc, page=0, x=80, y=300 - 76))["selection"]
        assert hit["color"] == [0.0, 0.0, 0.6]  # the colour the picker starts at
        style = {"color": [0.8, 0.1, 0.1]}
        pv = ok(c.call("edit.preview", doc_id=doc, selection=sel, text="4097", style=style, timeout=120))
        assert pv["status"] == "ok", pv
        r = ok(c.call("edit.commit", doc_id=doc, selection=sel, text="4097", style=style, timeout=120))
        assert r["status"] == "ok", r
        out = tmp_path / "out.pdf"
        ok(c.call("session.save_as", doc_id=doc, path=str(out)))
        cols = _colours(out)
        joined = {}
        for text, col in cols:
            for ch in text:
                joined.setdefault(col, "")
                joined[col] += ch
        assert "4097" in joined[(0.8, 0.1, 0.1)]
        blue = joined[(0.0, 0.0, 0.6)]
        assert "Total" in blue and "paid" in blue and "4097" not in blue
        assert "Second" in joined[(0.0, 0.0, 0.0)]
        with pymupdf.open(str(out)) as o:
            assert "Total 4097 paid" in o[0].get_text()
        v = ok(c.call("session.verify", doc_id=doc, path=str(out), timeout=120))
        assert v["ok"], v
        # a colour that is not one is refused
        bad = c.call("edit.preview", doc_id=doc, selection=sel, text="4098", style={"color": [2, 0, 0]})
        assert "error" in bad or bad["result"]["status"] != "ok"
    finally:
        c.close()
