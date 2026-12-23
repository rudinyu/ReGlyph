"""Replace text found in images, in one batch (raster.replace_all)."""

from __future__ import annotations

import numpy as np
import pymupdf

from .test_ocr_search import core, needs_ocr, ok  # noqa: F401  (core is a fixture)
from .test_ocr_search import SANS


def two_lines(path):
    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

    p = RenderParams(FaceRef(str(SANS)), 44, color=(20, 20, 20), blur_sigma=0.4)
    img = np.full((360, 1000, 3), 250, np.uint8)
    img = composite(img, render("Receipt 777 paid", p), p, (60, 100))
    img = composite(img, render("Order 777 sent", p), p, (60, 260))
    pymupdf.Pixmap(pymupdf.csRGB, 1000, 360, img[..., ::-1].tobytes(), False).save(str(path))


def matches(core, doc, q, recognise=False):
    return ok(core.call("ocr.find", doc_id=doc, query=q, recognise=recognise, timeout=240))["matches"]


@needs_ocr
def test_matches_in_two_lines_are_checked_then_replaced_as_one_undo_step(core, tmp_path):
    png = tmp_path / "a.png"
    two_lines(png)
    doc = ok(core.call("session.open", path=str(png)))["doc_id"]
    found = matches(core, doc, "777", True)
    assert len(found) == 2
    ms = [{k: m[k] for k in ("page", "line", "start", "end", "uncertain")} for m in found]

    dry = ok(core.call("raster.replace_all", doc_id=doc, matches=ms, text="888", timeout=480))
    assert [r["status"] for r in dry["results"]] == ["ok", "ok"] and dry["changes"] is None
    assert len(matches(core, doc, "777")) == 2  # a check changes nothing

    done = ok(core.call("raster.replace_all", doc_id=doc, matches=ms, text="888", dry_run=False, timeout=480))
    assert [r["status"] for r in done["results"]] == ["ok", "ok"] and all(r["edit_id"] for r in done["results"])
    assert done["changes"] is not None
    assert len(matches(core, doc, "888", True)) == 2 and matches(core, doc, "777") == []
    ok(core.call("edit.undo", doc_id=doc, timeout=120))  # one step takes both back
    assert len(matches(core, doc, "777")) == 2


@needs_ocr
def test_uncertain_and_overlapping_matches_are_left_alone(core, tmp_path):
    png = tmp_path / "a.png"
    two_lines(png)
    doc = ok(core.call("session.open", path=str(png)))["doc_id"]
    m = matches(core, doc, "777", True)[0]
    base = {k: m[k] for k in ("page", "line", "start", "end")}
    ms = [dict(base, uncertain=True), dict(base), dict(base, start=m["start"] + 1, end=m["end"])]
    r = ok(core.call("raster.replace_all", doc_id=doc, matches=ms, text="888", timeout=480))
    assert [x["status"] for x in r["results"]] == ["uncertain", "overlap", "ok"]
    assert "error" in core.call("raster.replace_all", doc_id=doc, text="1",
                                matches=[dict(base, start=0, end=len(m["line"]["text"]) + 5)])


def test_an_edit_counts_only_when_it_reads_as_the_new_text():
    from reglyph_core.session.edit_session import _reads_as

    def reads(got, old, new):
        return _reads_as([got], old, new)

    old, new = "Total Prepaid in Local Currency", "Total Collect in Local Currency"
    assert reads("Total Collect in Local Currency", old, new)
    assert reads("TotalCollect in Local Curren", old, new)  # spaces and a misread tail
    assert not reads("Total Prepaid in Local Currency", old, new)  # nothing changed
    assert not reads("Clo l l Pc t Currency", old, new)  # drawn badly, the rest wiped
    assert not reads("Collect", old, new)  # the new word, but the rest of the line is gone
    assert not reads("", old, new)
    assert reads("合計 888 元", "合計 777 元", "合計 888 元")
    assert not reads("合計 888 元", "合計 885 元", "合計 889 元")  # one digit changed: the number counts whole
    assert not reads("合計 180 元", "合計 100 元", "合計 900 元")
    # the marks a reading loses do not count, the characters do
    a, b = "货物已于上周寄出，请查收。", "貨物已於上週寄出，請查收。"
    assert reads("貨物已於上週寄出請查收", a, b) and not reads("貨物已于上週寄出，請查收。", a, b)
    assert not reads("合計1000元", "合計2,000元", "合計1,000元")  # a mark inside a number does


def test_a_character_misread_elsewhere_in_the_line_is_no_fault_of_the_edit():
    from reglyph_core.session.edit_session import _reads_as

    old, new = "這是總圖書館所收藏的舊報紙", "這是總图书馆所收藏的舊报纸"
    assert _reads_as(["這是縂图书馆所收藏的舊报纸"], old, new)  # 總 was not edited
    assert not _reads_as(["這是總图书馆所收藏的舊根纸"], old, new)  # 报 was
    # what was left Traditional is read as Simplified too, among Simplified characters
    assert _reads_as(["图书馆与会议纪录单"], "圖書館與會議紀錄單", "图书馆與會議紀錄單")
    # what the line alone misses at its end, its surroundings may show, and the lines around do not count
    assert _reads_as(["图书馆所收藏的舊报", "的舊纸 總图书馆所收藏的舊报纸 報紙及書單"], old[3:], new[3:])
    assert not _reads_as(["圖书馆所收藏的舊报", "總圖书馆所收藏的舊报纸 報紙及書單"], old[3:], new[3:])
    # taken out: the characters either side stand together now
    assert _reads_as(["貨物已寄出"], "貨物都已寄出", "貨物已寄出")
    assert not _reads_as(["貨物者已寄出"], "貨物都已寄出", "貨物已寄出")
