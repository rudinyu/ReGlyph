"""Traditional / Simplified conversion the user asks for (text/conversion.py, find with convert)."""

from __future__ import annotations

import random

import pymupdf
import pytest

from reglyph_core.fonts.index import bundled_font_dir
from reglyph_core.text import conversion

from .test_ocr_search import core, needs_ocr, ok  # noqa: F401  (core is a fixture)
from .test_rpc import Client

SERIF = bundled_font_dir() / "NotoSerifCJKtc-Regular.otf"
COMMON = "貨後請發週軟體電話聯絡經理設備雙驗確認風間運費實際報價單準與為線條頁圖檔儲"
needs_font = pytest.mark.skipif(not SERIF.exists(), reason="needs the bundled fonts")


def apply(text: str, mode: str) -> str:
    out = text
    for c in reversed(conversion.changes(text, mode)):
        out = out[:c.start] + c.new + out[c.end:]
    return out


@pytest.mark.parametrize("mode", conversion.MODES)
def test_the_same_as_opencc(mode):
    opencc = pytest.importorskip("opencc")
    cc, tables, rnd = opencc.OpenCC(mode), conversion._tables(), random.Random(5)
    src = ("STPhrases", "STCharacters", "TWPhrasesRev") if mode[0] == "s" else ("TSPhrases", "TSCharacters", "TWPhrasesRev")
    words = [w for name in src for w in tables[name]]
    texts = ["".join(rnd.choice(words) + rnd.choice(["", "，", " A1"]) for _ in range(10)) for _ in range(1500)]
    for t in texts:
        want, got = cc.convert(t), conversion.convert(t, mode)
        assert apply(conversion._normal(t), mode) == got
        assert len(got) == len(want)
        for g, w in zip(got, want):  # the rare Simplified forms left out (TSCharactersExt) stay Traditional
            assert g == w or (mode[0] == "t" and w == cc.convert(g) and g not in COMMON), t


def test_changes_are_as_small_as_they_can_be():
    assert conversion.changes("皇后在後面", "tw2s") == [(3, 4, "后")]
    assert conversion.changes("头发干燥", "s2tw") == [(0, 3, "頭髮乾")]
    assert conversion.changes("這個軟體", "tw2sp") == [(0, 4, "这个软件")]  # neighbours in one
    assert conversion.changes("ReGlyph 2026", "s2twp") == [] and conversion.changes("", "tw2s") == []


def pdf(path, lines):
    d = pymupdf.open()
    page = d.new_page(width=595, height=300)
    for i, t in enumerate(lines):
        page.insert_text((60, 80 + 40 * i), t, fontsize=16, fontname="F0", fontfile=str(SERIF))
    d.save(str(path))
    return page


def text_of(path) -> str:
    with pymupdf.open(str(path)) as d:
        return d[0].get_text().replace("\u00a0", " ")


@needs_font
def test_a_pdfs_text_is_converted_only_where_asked_and_as_one_undo_step(core, tmp_path):
    src = tmp_path / "a.pdf"
    pdf(src, ["滑鼠與軟體", "皇后在後面", "Invoice 777"])
    doc = ok(core.call("session.open", path=str(src)))["doc_id"]
    found = ok(core.call("edit.find", doc_id=doc, convert="tw2sp"))["matches"]
    assert [(m["selection"]["text"], m["replacement"]) for m in found] == [("滑鼠與軟體", "鼠标与软件"), ("後", "后")]
    assert ok(core.call("edit.find", doc_id=doc, convert="s2twp"))["matches"] == []  # already Traditional
    assert core.call("edit.find", doc_id=doc)["error"] and core.call("ocr.find", doc_id=doc)["error"]
    r = ok(core.call("edit.replace_all", doc_id=doc, selections=[m["selection"] for m in found], text="",
                     texts=[m["replacement"] for m in found], dry_run=False))
    assert [x["status"] for x in r["results"]] == ["ok", "ok"]
    ok(core.call("session.save_as", doc_id=doc, path=str(tmp_path / "b.pdf")))
    got = text_of(tmp_path / "b.pdf")
    assert "鼠标与软件" in got and "皇后在后面" in got and "Invoice 777" in got
    ok(core.call("edit.undo", doc_id=doc))
    ok(core.call("session.save_as", doc_id=doc, path=str(tmp_path / "c.pdf")))
    assert "滑鼠與軟體" in text_of(tmp_path / "c.pdf")


@needs_ocr
@needs_font
def test_a_scan_is_converted_in_one_font(tmp_path):
    lines = ["本公司已於上週寄出貨物，請查收後回覆", "設備安裝完成後，由雙方共同檢驗確認", "颱風期間運費另計，依報價單為準"]
    page = pdf(tmp_path / "a.pdf", lines)
    png = tmp_path / "a.png"
    page.get_pixmap(dpi=200).save(str(png))
    c = Client(tmp_path / "cache" / "tiles", {"REGLYPH_FONT_DIRS": str(bundled_font_dir())})
    try:
        c.wait(lambda m: m.get("method") == "core.ready", 60)
        ok(c.call("fonts.rebuild", timeout=120))
        doc = ok(c.call("session.open", path=str(png)))["doc_id"]
        r = ok(c.call("ocr.find", doc_id=doc, convert="tw2s", recognise=True, timeout=240))
        found = r["matches"]
        assert len({m["line"]["text"] for m in found}) == 3 and all(m["replacement"] for m in found)
        args = dict(doc_id=doc, text="", texts=[m["replacement"] for m in found],
                    matches=[{k: m[k] for k in ("page", "line", "start", "end", "uncertain")} for m in found])
        assert "error" in c.call("raster.replace_all", **dict(args, texts=args["texts"][:-1]))
        done = ok(c.call("raster.replace_all", dry_run=False, timeout=480, **args))
        sure = [x for m, x in zip(found, done["results"]) if not m["uncertain"]]
        assert sure and all(x["status"] == "ok" for x in sure), done["results"]
        edits = ok(c.call("edit.history", doc_id=doc))["edits"]
        assert len(edits) == 3
        now = "".join(ln["text"] for ln in ok(c.call("ocr.page", doc_id=doc, page=0, timeout=240))["lines"])
        assert "寄出货物" in now and "双方共同检验" in now and "报价单" in now
        ok(c.call("edit.undo", doc_id=doc, timeout=120))
        assert ok(c.call("edit.history", doc_id=doc))["edits"] == []
    finally:
        c.p.terminate()


def test_lines_printed_alike():
    from reglyph_core.render.raster_edit import printed_alike

    a = {"line_h": 40.0, "stroke": 3.0, "kinds": {"han": (36.0, 3.0, 12)}}
    assert printed_alike(a, dict(a)) and not printed_alike(a, None)
    assert not printed_alike(a, {"line_h": 40.0, "stroke": 5.0, "kinds": {"han": (36.0, 5.0, 12)}})  # bold
    assert not printed_alike(a, {"line_h": 60.0, "stroke": 3.0, "kinds": {"han": (54.0, 3.0, 12)}})  # a heading
