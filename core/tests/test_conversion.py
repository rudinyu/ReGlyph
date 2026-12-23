"""Traditional / Simplified conversion the user asks for (text/conversion.py, find with convert)."""

from __future__ import annotations

import random
from functools import lru_cache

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
def test_the_same_as_opencc(mode, monkeypatch):
    opencc = pytest.importorskip("opencc")
    monkeypatch.setattr(conversion, "_KEPT", {})  # ReGlyph's departures in the vocabulary
    monkeypatch.setattr(conversion, "_ADDED", {})
    monkeypatch.setattr(conversion, "_dict", lru_cache(maxsize=None)(conversion._dict.__wrapped__))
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


@pytest.mark.parametrize("mode,text,want", [
    ("s2twp", "统一社会信用代码", "統一社會信用代碼"), ("s2twp", "项目名称", "項目名稱"),
    ("s2twp", "审核后保存文件", "審核後保存文件"), ("s2twp", "社区服务窗口", "社區服務窗口"),
    ("s2twp", "项目经理的软件", "專案經理的軟體"), ("s2twp", "源代码", "原始碼"),
    ("s2twp", "计算机程序", "計算機程式"), ("s2twp", "应用程序文件夹", "應用程式資料夾"),
    ("tw2sp", "執行合約的法定程序", "执行合约的法定程序"), ("tw2sp", "個人資料與電子元件", "个人资料与电子元件"),
    ("tw2sp", "行程安排", "行程安排"), ("tw2sp", "專案的資料夾", "项目的文件夹")])
def test_everyday_words_are_not_taken_for_computing_terms(mode, text, want):
    assert conversion.convert(text, mode) == apply(text, mode) == want


def test_every_word_kept_is_one_opencc_would_change():
    for name, words in conversion._KEPT.items():
        assert not [w for w in words if conversion._tables()[name].get(w, w) == w], name


def test_a_line_of_japanese_is_left_alone():
    for t in ("塗料の製造会社", "塗料メーカー", "電話ﾊﾞﾝ号"):
        assert conversion.changes(t, "tw2s") == conversion.changes(t, "s2twp") == [], t
    # one katakana by itself is a 口 or 二 misread
    assert [c.new for c in conversion.changes("進ロ貨物", "tw2s")] == ["进", "货"]


def test_lines_printed_alike_get_one_face_of_their_class(monkeypatch):
    """Fitted as whole lines, two of three Kai lines took a Song face; one is Hei lettering."""
    from types import SimpleNamespace as N

    from reglyph_core.fonts import match
    from reglyph_core.render import raster_edit
    from reglyph_core.rpc import server

    faces = [N(id=i, postscript_name=n, path=f"/{n}", index=0, weight=400, italic=False, style="", embeddable=True)
             for i, n in enumerate(("SimSun", "BiauKaiTC-Regular", "STKaitiSC-Regular", "SimHei"))]
    fonts = N(faces=lambda: faces, covers=lambda f, t: True, covering=lambda t: faces,
              by_postscript_name=lambda n: next((f for f in faces if f.postscript_name == n), None))
    monkeypatch.setattr(raster_edit, "line_print", lambda px, quad, chars: {"line_h": quad[2][1]})
    monkeypatch.setattr(raster_edit, "printed_alike", lambda a, b: a == b)
    monkeypatch.setattr(match, "script_ok", lambda f, script: "TC" not in f.postscript_name)

    class Q(N):
        def model_copy(self, update):
            return Q(**{**vars(self), **update})

    def line(text, new, fit, looks, size=40.0, quad=40, error=0.1):
        base = {"quad": [(0, 0), (200, 0), (200, quad), (0, quad)], "chars": [], "params": {"path": "/own", "index": 0, "size_px": size, "blur_sigma": 0.5}}
        return Q(doc_id="d", page=0, line=N(text=text), text=new, looks=looks), base, N(face_id=fit, appearance=error)

    fitted = [line("為準備會議場地", "为准备会议场地", 0, "BiauKaiTC-Regular"),
              line("聯絡電話", "联络电话", 1, "BiauKaiTC-Regular"), line("訂購單", "订购单", 0, "BiauKaiTC-Regular"),
              line("鴻發", "鸿发", 0, "SimHei", quad=70, error=0.3)]

    def refit(q, ctx):
        # one fit goes wrong (few characters, far apart), and nothing comes near the lettering
        size, error = (72.0 if q.line.text == "訂購單" else 41.0), (1.2 if q.line.text == "鴻發" else 0.1)
        base = {"params": {"path": f"/{q.font}", "index": 0, "size_px": size, "blur_sigma": blur.get(q.font, 0.7)}}
        return None, (None, base, [N(appearance=error)], None, None)

    score = {"聯絡電話": 0.3}  # one line cut badly says nothing of the others printed like it
    blur: dict[str, float] = {}
    core = N(fonts=fonts, _raster_args=refit, rpc_fonts_match=lambda p, ctx: N(
        candidates=[N(postscript_name=next(q.looks for q, *_ in fitted if q.line is p.line), score=score.get(p.line.text, 0.7))]))
    monkeypatch.setattr(server.P, "FontMatchParams", lambda **k: N(**k))
    page = N(page_image=lambda page, xref: N(original=None))
    out = server.Server._one_font(core, page, fitted, N(check=lambda: None), True)
    # Kai, and the Kai made for Simplified: 关 has another form in the Traditional one
    assert [b["params"]["path"] for b in out[:3]] == ["/STKaitiSC-Regular"] * 3
    assert [b["params"]["size_px"] for b in out[:3]] == [41.0, 41.0, 40.0]
    fitted[3] = fitted[3][:2] + (N(face_id=1, appearance=0.3),)
    assert server.Server._one_font(core, page, fitted, N(check=lambda: None), True)[3] is None
    monkeypatch.setattr(core, "_raster_args", lambda q, ctx: refit(q.model_copy({"line": N(text="")}), ctx))
    assert server.Server._one_font(core, page, fitted, N(check=lambda: None), True)[3] is not None
    score["鴻發"] = 0.38  # fitted well enough as a line, but its characters are nobody's
    assert [b is None for b in server.Server._one_font(core, page, fitted, N(check=lambda: None), True)] == [False] * 3 + [True]
    # a face that only looks like the print when blurred gives way to the next one
    score.clear()
    songs = [line("本公司已於上週", "本公司已于上周", 0, "SimSun"), line("滑鼠與軟體", "滑鼠与软体", 3, "SimHei"),
             line("付款方式電匯", "付款方式电汇", 0, "SimSun"), line("收後", "收后", 3, "SimHei")]
    fitted[:] = songs
    pick = lambda: [b["params"]["path"] for b in server.Server._one_font(core, page, fitted, N(check=lambda: None), True)]
    assert pick() == ["/own", "/SimSun", "/own", "/SimSun"]
    fitted[0][1]["params"]["blur_sigma"], blur["SimSun"] = 1.9, 2.5
    assert pick() == ["/SimHei", "/own", "/SimHei", "/own"]


def test_which_form_of_a_character_was_drawn():
    """OCR reads 貨 as 货 among Simplified characters: the shape says which is there."""
    import cv2
    import numpy as np

    from reglyph_core.render.raster_edit import params_to_dict
    from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render
    from reglyph_core.session.edit_session import EditSession, _unread

    old, new = "货到付款", "貨到付款"
    assert _unread(["货到付款"], old, new) == [(0, 1)] and _unread(["货到付款"], old, new, either_script=True) == []
    if not SERIF.exists():
        pytest.skip("needs the bundled fonts")
    p = RenderParams(FaceRef(str(SERIF)), 24, color=(30, 30, 30), blur_sigma=0.8)
    quad = [[20, 20], [120, 20], [120, 50], [20, 50]]
    rec = {"quad": quad, "params": params_to_dict(p),
           "chars": [[c, [20 + 24 * i, 20, 44 + 24 * i, 50], 0.9] for i, c in enumerate(old)]}
    rng = np.random.default_rng(3)
    for text, want in ((new, True), (old, False)):
        img = composite(np.full((80, 160, 3), 235, np.uint8), render(text, p), p, (20.0, 43.0))
        img = np.clip(img + rng.normal(0, 6, img.shape), 0, 255).astype(np.uint8)
        png = cv2.imencode(".png", img)[1].tobytes()
        assert EditSession._drawn_as(png, quad, rec, old, new, [(0, 1)]) is want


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


@needs_font
def test_a_batch_tells_how_far_it_is_and_stops_before_it_changes_anything(tmp_path):
    from reglyph_core.session.edit_session import EditSession

    src = tmp_path / "a.pdf"
    pdf(src, ["滑鼠與軟體", "皇后在後面", "請查收後回覆"])
    s = EditSession(src, tmp_path / "work")
    try:
        found = [(m.selection, m.replacement) for m in s.find("", True, convert="tw2sp")[0]]
        args = dict(selections=[a for a, _ in found], new_text="", texts=[b for _, b in found])
        n, seen = len(found), []
        assert n > 2
        s.replace_all(**args, dry_run=True, progress=lambda *p: seen.append(p))
        assert seen == [(i, n) for i in range(n)]

        def stop(done, total):
            if done == 1:
                raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            s.replace_all(**args, progress=stop)
        assert not s.records
        seen.clear()
        s.replace_all(**args, progress=lambda *p: seen.append(p))
        assert seen == sorted(seen) and seen[0] == (0, 2 * n) and seen[-1] == (2 * n, 2 * n)
    finally:
        s.close()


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
        steps = [m["params"]["done"] for m in c.msgs if m.get("method") == "rpc.progress" and m["params"]["total"] == 9]
        assert steps == sorted(steps) and steps[0] == 0 and steps[-1] > 3  # three lines, three steps each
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
