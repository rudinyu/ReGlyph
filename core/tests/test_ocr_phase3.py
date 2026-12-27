"""Phase 3: OCR pipeline, script flags and the ocr.* RPC methods."""

from __future__ import annotations

import concurrent.futures as cf
import os
import unicodedata
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.ocr.models import find_models
from reglyph_core.ocr.pipeline import OcrPipeline, quad_iou

from .test_rpc import Client


def cer(ref: str, hyp: str) -> float:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
    from bench_spike_c import align

    ref, hyp = ref.replace(" ", "").replace("　", ""), hyp.replace(" ", "").replace("　", "")
    return align(ref, hyp)[0] / max(1, len(ref))

FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
pytestmark = pytest.mark.skipif(find_models() is None, reason="run tools/convert_models/convert.py first")

LINES = ["臺灣營業收入報告", "合計金額 NT$ 12,345.67 元", "負責人：王大明　電話 02-2345-6789"]


def scan_image(lines=LINES, font="SourceHanSansTC-Regular.otf", px=46, gap=40):
    """A 300-dpi 'scan' with known line boxes (pixels)."""
    from PIL import Image, ImageDraw, ImageFont

    path = FONTS / font
    if not path.exists():
        pytest.skip(f"font {font} not installed")
    f = ImageFont.truetype(str(path), px)
    w, h = 1700, 160 + len(lines) * (px + gap)
    im = Image.new("RGB", (w, h), "white")
    dr = ImageDraw.Draw(im)
    boxes, y = [], 120
    for text in lines:
        dr.text((150, y), text, font=f, fill="black")
        l, t, r, b = dr.textbbox((150, y), text, font=f)
        boxes.append(((l, t), (r, t), (r, b), (l, b)))
        y += px + gap
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR), boxes


@pytest.fixture(scope="module")
def pipe():
    m = find_models()
    m.rec_providers = ["CPUExecutionProvider"]  # deterministic across machines
    return OcrPipeline(m)


def test_pipeline_finds_and_reads_every_line(pipe):
    img, boxes = scan_image()
    lines = pipe.run(img)
    # the wide ideographic space splits the third line into two detections
    texts = [ln.text for ln in lines]
    assert len(texts) == 4, texts
    assert cer(LINES[0], texts[0]) == 0
    assert cer(LINES[1], texts[1]) <= 0.1  # the model sometimes drops thin punctuation (Spike C)
    assert cer(LINES[2], texts[2] + texts[3]) <= 0.1
    for ln, box in zip(lines[:2], boxes[:2]):
        assert quad_iou(ln.quad, box) > 0.6
        # character quads lie inside the line quad, left to right
        xs = [c.quad[0][0] for c in ln.chars]
        assert xs == sorted(xs) and ln.quad[0][0] - 2 <= xs[0] and xs[-1] <= ln.quad[1][0] + 2
        assert all(0 < c.confidence <= 1 for c in ln.chars)


def _scanned_pdf(tmp_path, lines=LINES) -> Path:
    img, _ = scan_image(lines)
    png = tmp_path / "scan.png"
    cv2.imwrite(str(png), img)
    doc = pymupdf.open()
    page = doc.new_page(width=img.shape[1] * 72 / 300, height=img.shape[0] * 72 / 300)
    page.insert_image(page.rect, filename=str(png))
    out = tmp_path / "scan.pdf"
    doc.save(str(out))
    return out


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path / "cache" / "tiles")
    c.wait(lambda m: m.get("method") == "core.ready")
    yield c
    c.close()


def ok(m):
    assert "result" in m, m
    return m["result"]


def test_ocr_page_and_click_on_a_scanned_pdf(client, tmp_path):
    info = ok(client.call("session.open", path=str(_scanned_pdf(tmp_path))))
    doc = info["doc_id"]
    page = ok(client.call("ocr.page", doc_id=doc, page=0, timeout=120))
    assert not page["cached"] and page["script"] == "zh-Hant"
    texts = [ln["text"] for ln in page["lines"]]
    assert cer(LINES[0], texts[0]) == 0 and cer(LINES[1], texts[1]) <= 0.1
    again = ok(client.call("ocr.page", doc_id=doc, page=0))
    assert again["cached"] and [ln["text"] for ln in again["lines"]] == [ln["text"] for ln in page["lines"]]
    # click in the middle of the second line (user space)
    q = page["lines"][1]["quad"]
    x, y = (q[0][0] + q[2][0]) / 2, (q[0][1] + q[2][1]) / 2
    at = ok(client.call("ocr.at", doc_id=doc, page=0, x=x, y=y))
    assert at["reason"] == "ok" and at["cached"] and at["line"]["text"] == texts[1]


def test_click_without_page_cache_recognises_only_that_line(client, tmp_path):
    pdf = _scanned_pdf(tmp_path)
    doc = ok(client.call("session.open", path=str(pdf)))["doc_id"]
    h = pymupdf.open(str(pdf))[0].rect.height
    # first line sits about 120 px from the top at 300 dpi -> ~29 pt + half a line
    at = ok(client.call("ocr.at", doc_id=doc, page=0, x=80, y=h - 35, timeout=120))
    assert at["reason"] == "ok" and not at["cached"]
    assert at["line"]["text"].replace(" ", "") == "臺灣營業收入報告"
    blank = ok(client.call("ocr.at", doc_id=doc, page=0, x=5, y=5))
    assert blank["reason"] == "no_text" and blank["line"] is None


def test_a_page_read_in_parts_reads_the_same_and_lets_a_click_in(tmp_path, monkeypatch):
    from reglyph_core.rpc import protocol as P
    from reglyph_core.rpc.server import RequestContext, Server
    from reglyph_core.workers import ocr as worker

    pdf = _scanned_pdf(tmp_path)
    whole = worker.run(worker.OcrJob(str(pdf), 0, None, None))["lines"]
    monkeypatch.setattr(worker, "PART_LINES", 1)
    parts = worker.find_lines(worker.OcrJob(str(pdf), 0, None, None))
    assert len(parts) > 1

    order = []
    one = cf.ThreadPoolExecutor(1)  # one worker, as in the app

    class Pool:
        def submit(self, fn, *args, priority=None):
            def job():
                order.append("click" if fn is print else fn.__name__)
                return fn(*args) if fn is not print else None

            if fn is worker.run and len(order) == 1:  # the first part: the user clicks while it runs
                fut = one.submit(job)
                one.submit(order.append, "click")
                return fut
            return one.submit(job)

    monkeypatch.setenv("REGLYPH_FONT_SCAN", "0")
    s = Server(cache_dir=tmp_path / "cache" / "tiles", workers=1)
    s._ocr = Pool
    try:
        res = s._read_page(str(pdf), 0).result(timeout=120)
        assert [(ln["text"], ln["quad"], ln["reading_order"]) for ln in res["lines"]] == \
            [(ln["text"], ln["quad"], ln["reading_order"]) for ln in whole]
        assert order.index("click") < len(order) - 1  # before the rest of the page
        ctx = RequestContext(s, None)
        doc = s.rpc_session_open(P.OpenParams(path=str(pdf)), ctx).doc_id
        assert len(s.rpc_ocr_page(P.OcrPageParams(doc_id=doc, page=0), ctx).lines) == len(whole)
    finally:
        s.pool.shutdown(wait=False, cancel_futures=True)
        s.requests.shutdown(wait=False)
        one.shutdown()


def test_the_boxes_come_before_the_text(client, tmp_path):
    doc = ok(client.call("session.open", path=str(_scanned_pdf(tmp_path))))["doc_id"]
    first = ok(client.call("ocr.boxes", doc_id=doc, page=0, timeout=120))["quads"]
    lines = ok(client.call("ocr.page", doc_id=doc, page=0, timeout=120))["lines"]
    assert len(first) == len(lines)
    assert all(quad_iou(a, ln["quad"]) > 0.9 for a, ln in zip(first, lines))
    assert ok(client.call("ocr.boxes", doc_id=doc, page=0))["quads"] == [ln["quad"] for ln in lines]


def test_every_model_takes_denormal_numbers_as_zero():
    """Without it a page took more than five minutes on an Intel CPU."""
    pipe = OcrPipeline(find_models())
    for sess in (pipe.det.sess, pipe.rec.sess):
        assert sess.get_session_options().get_session_config_entry("session.set_denormal_as_zero") == "1"


def test_a_click_off_the_text_never_reads_the_whole_page(tmp_path, monkeypatch):
    """It took 35 to 40 s on the CPU, and again for each click, even with the page read before."""
    from reglyph_core.rpc import protocol as P
    from reglyph_core.rpc.server import RequestContext, Server
    from reglyph_core.workers import ocr as worker

    class Pool:  # runs the jobs here and keeps them
        jobs = []

        def submit(self, fn, *args, priority=None):
            if fn is worker.run:
                self.jobs.append(args[0])
            fut = cf.Future()
            fut.set_result(fn(*args))
            return fut

    monkeypatch.setenv("REGLYPH_FONT_SCAN", "0")
    s = Server(cache_dir=tmp_path / "cache" / "tiles", workers=1)
    s._ocr = Pool
    ctx = RequestContext(s, None)
    try:
        doc = s.rpc_session_open(P.OpenParams(path=str(_scanned_pdf(tmp_path))), ctx).doc_id
        blank = P.OcrAtParams(doc_id=doc, page=0, x=5, y=5)
        assert s.rpc_ocr_at(blank, ctx).reason == "no_text"
        assert Pool.jobs and all(j.point_mu is not None for j in Pool.jobs)
        page = s.rpc_ocr_page(P.OcrPageParams(doc_id=doc, page=0), ctx)
        # a whole row reads as it does with the rest of the page
        q = page.lines[1].quad
        row = worker.run(worker.OcrJob(str(s.docs[doc].path), 0, None, None,
                                       (5.0, s.docs[doc].pages[0][1] - (q[0][1] + q[2][1]) / 2), row=True))
        assert [ln["text"] for ln in row["lines"]] == [page.lines[1].text]
        Pool.jobs.clear()
        assert s.rpc_ocr_at(blank, ctx).reason == "no_text"
        assert len(Pool.jobs) == 1 and Pool.jobs[0].rect_mu is not None  # the band only
    finally:
        s.pool.shutdown(wait=False, cancel_futures=True)
        s.requests.shutdown(wait=False)


def test_cross_script_characters_are_flagged_not_converted(client, tmp_path):
    lines = ["臺灣營業收入報告書", "戶籍謄本申請說明", "營业額"]  # 业 is the Simplified form of 業
    doc = ok(client.call("session.open", path=str(_scanned_pdf(tmp_path, lines))))["doc_id"]
    page = ok(client.call("ocr.page", doc_id=doc, page=0, timeout=120))
    assert page["script"] == "zh-Hant"
    last = page["lines"][-1]
    assert last["text"] == "營业額"  # recognised as seen, never converted
    flagged = [c for c in last["chars"] if "cross_script" in c["flags"]]
    assert [c["char"] for c in flagged] == ["业"] and flagged[0]["alternatives"] == ["業"]
    assert flagged[0]["confidence"] <= 0.5 and "low_confidence" in flagged[0]["flags"]


def test_no_ocr_on_a_native_page_behind_a_scanned_first_page(client, tmp_path):
    """The first page used to decide for the whole PDF: behind a scanned first page,
    a click on native text was sent to OCR."""
    doc = pymupdf.open(str(_scanned_pdf(tmp_path)))
    doc.new_page().insert_text((72, 72), "Native text", fontname="helv")
    src = tmp_path / "scan-then-native.pdf"
    doc.save(src)
    doc_id = ok(client.call("session.open", path=str(src)))["doc_id"]
    assert ok(client.call("ocr.at", doc_id=doc_id, page=1, x=80, y=720))["reason"] == "native_text"


def test_no_ocr_on_native_pdf_text(client, testset):
    path, _ = testset["cff_identity_h"]
    with pymupdf.open(str(path)) as d:
        has_images = bool(d[0].get_images())
    doc = ok(client.call("session.open", path=str(path)))["doc_id"]
    at = ok(client.call("ocr.at", doc_id=doc, page=0, x=100, y=100))
    if not has_images:
        assert at["reason"] == "native_text"
    else:  # the test PDF has a picture: OCR runs there, but finds no text at this point
        assert at["reason"] in ("no_text", "ok")


def test_models_missing_is_reported(tmp_path):
    env = dict(os.environ, REGLYPH_MODEL_DIR=str(tmp_path / "none"))
    import subprocess
    import sys

    out = subprocess.run([sys.executable, "-c",
                          "from reglyph_core.ocr.models import find_models; print(find_models())"],
                         env=env, capture_output=True, text=True)
    assert out.stdout.strip() == "None"


def test_lexicon_fixes_misreadings_that_are_not_words_and_keeps_them_visible():
    from reglyph_core.ocr.pipeline import FLAG_LEXICON, OcrChar, apply_lexicon

    q = ((0, 0), (1, 0), (1, 1), (0, 1))
    chars = [OcrChar(c, q, 0.97) for c in "戶籍騰本騰飛"]
    out = apply_lexicon(chars)
    assert "".join(c.char for c in out) == "戶籍謄本騰飛"  # 騰飛 is a word: untouched
    fixed = out[2]
    assert FLAG_LEXICON in fixed.flags and fixed.alternatives == ("騰",) and fixed.confidence < 0.8
    assert out[4] == chars[4]


def test_half_scale_reading_only_replaces_when_it_is_better():
    from reglyph_core.ocr.pipeline import better_reading
    from reglyph_core.ocr.ppocr_onnx import RecResult

    full = RecResult("建號申請書", 0.95, ())
    assert better_reading(full, RecResult("建號、申請書", 0.93, ()))  # same text plus the missed 、
    assert not better_reading(full, RecResult("建號申請", 0.90, ()))  # different text, less sure
    assert better_reading(full, RecResult("建號申請書", 0.97, ()))   # more confident
    # never because it is "more confident" about the other script (營業額 -> 营业额)
    assert not better_reading(RecResult("營业額", 0.75, ()), RecResult("营业额", 0.80, ()))


def _reading(text: str, starts: list[int], punct: dict[int, tuple[str, float]], frames: int = 80):
    """A recogniser result with characters one frame wide at ``starts`` and, per
    frame, punctuation probabilities (frame -> (mark, p))."""
    from reglyph_core.ocr.ppocr_onnx import CTC_STRIDE, PUNCT_CLASSES, RecChar, RecResult

    probs = np.zeros((frames, len(PUNCT_CLASSES)), np.float32)
    for t, (mark, pr) in punct.items():
        probs[t, PUNCT_CLASSES.index(mark)] = pr
    chars = tuple(RecChar(c, 0.95, t * CTC_STRIDE, (t + 1) * CTC_STRIDE) for c, t in zip(text, starts))
    return RecResult(text, 0.95, chars, tuple((t, t + 1) for t in starts), probs, 1.0)


def test_dropped_punctuation_is_restored_from_the_models_own_evidence():
    from reglyph_core.ocr.pipeline import restore_punct

    # 本籍收件 read with a full cell between 籍 and 收 (the 、 the decode dropped)
    starts = [3, 8, 18, 23]
    out = restore_punct(_reading("本籍收件", starts, {13: ("、", 0.45)}))
    assert "".join(c.char for c, _ in out) == "本籍、收件"
    mark, alts = out[2]
    assert alts == () and mark.confidence < 0.8 and 9 * 8 <= mark.x0 < mark.x1 <= 18 * 8
    assert all(a is None for i, (_, a) in enumerate(out) if i != 2)
    # too little evidence, or an ordinary gap: nothing is inserted
    assert len(restore_punct(_reading("本籍收件", starts, {13: ("、", 0.04)}))) == 4
    assert len(restore_punct(_reading("本籍收件", [3, 8, 13, 18], {10: ("、", 0.9)}))) == 4
    # the evidence may come from the reading at the other scale
    other = _reading("本籍收件", starts, {13: ("、", 0.6)})
    assert len(restore_punct(_reading("本籍收件", starts, {}), [other])) == 5


def test_a_dot_the_model_nearly_read_as_a_full_stop_becomes_one():
    from reglyph_core.ocr.pipeline import restore_punct

    starts = [3, 8, 13, 18, 23]
    out = restore_punct(_reading("營業·編號", starts, {13: ("。", 0.4)}))
    assert out[2][0].char == "。" and out[2][1] == ("·",)
    kept = restore_punct(_reading("營業·編號", starts, {13: ("。", 0.05)}))
    assert kept[2][0].char == "·" and kept[2][1] is None


def test_corrected_characters_pass_the_protocol():
    from reglyph_core.rpc import protocol as P

    q = [[0, 0], [1, 0], [1, 1], [0, 1]]
    for flag in ("lexicon", "restored_punctuation"):
        c = P.OcrChar(char="謄", quad=q, confidence=0.7, flags=["low_confidence", flag], alternatives=["騰"])
        assert flag in c.flags


def test_line_boxes_hug_the_ink():
    """The detector grows its boxes on purpose; the line quad the app uses is the ink's."""
    import numpy as np

    from reglyph_core.ocr.pipeline import ink_extent, sub_quad

    crop = np.full((60, 300, 3), 235, np.uint8)
    for x in range(20, 280, 30):  # glyph-sized blocks with gaps, like a line of text
        cv2.rectangle(crop, (x, 15), (x + 21, 44), (30, 30, 30), -1)
    cv2.line(crop, (0, 55), (299, 55), (60, 60, 60), 1)  # an underline / table rule: not text
    lf, rt, tp, bt = ink_extent(crop)
    q = np.array([[100, 200], [400, 200], [400, 260], [100, 260]], np.float32)
    box = sub_quad(q, lf, rt, tp, bt)
    assert abs(box[0][0] - 119) <= 2 and abs(box[1][0] - 383) <= 2
    assert abs(box[0][1] - 214) <= 2 and abs(box[2][1] - 246) <= 2
    faint = np.full((40, 200, 3), 230, np.uint8)
    for x in range(10, 190, 20):  # light gray text must not vanish
        cv2.rectangle(faint, (x, 10), (x + 13, 30), (205, 205, 205), -1)
    lf, rt, tp, bt = ink_extent(faint)
    assert tp < 0.3 and bt > 0.7


def _table_row(cells: list[tuple[str, int]], px: int = 40, font: str | Path = "SourceHanSansTC-Regular.otf"):
    """One row of text pieces drawn at given x positions (pixels), white page."""
    from PIL import Image, ImageDraw, ImageFont

    path = FONTS / font
    if not path.exists():
        pytest.skip(f"font {font} not installed")
    f = ImageFont.truetype(str(path), px)
    im = Image.new("RGB", (1600, 3 * px), "white")
    dr = ImageDraw.Draw(im)
    for text, x in cells:
        dr.text((x, px), text, font=f, fill="black")
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


def test_neighbouring_table_cells_are_separate_lines(pipe):
    """No rule between two cells (quantity | unit price): the detector boxes
    them as one line; the column gap splits it (found on a real document)."""
    img = _table_row([("24", 300), ("982.7044", 395), ("技術服務", 700), ("無", 900)])
    texts = [ln.text for ln in pipe.run(img)]
    assert "24" in texts and "982.7044" in texts
    assert "技術服務" in texts and "無" in texts


def test_a_full_width_marks_own_blank_is_not_a_column(pipe):
    """Simplified fonts draw 、。： at the left of their cell, and （ sits at the
    right of its cell: the blank beside them is as wide as a column gap
    (0.7-0.95 ink heights), but the line is one line (the phase 10 dataset's
    Simplified lines were all cut there, and left out of the re-render
    measure). A wide cell gap after a mark still separates two cells."""
    img = _table_row([("凭证举办、事项品质", 100), ("帐户执行。处方：33688", 700)],
                     font="SourceHanSansSC-Regular.otf")
    assert [ln.text for ln in pipe.run(img)] == ["凭证举办、事项品质", "帐户执行。处方：33688"]
    img = _table_row([("地址、电话（05）2913", 100)], font="SourceHanSansSC-Regular.otf")
    assert [unicodedata.normalize("NFKC", ln.text) for ln in pipe.run(img)] == ["地址、电话(05)2913"]
    img = _table_row([("合计：", 300), ("1200", 300 + 3 * 40 + 60)], font="SourceHanSansSC-Regular.otf")
    assert [unicodedata.normalize("NFKC", ln.text) for ln in pipe.run(img)] == ["合计:", "1200"]


def test_wide_word_spaces_of_latin_text_are_not_columns(pipe):
    """Courier's word space is a whole character cell, and the Latin space of
    a Taiwanese CJK font is about as wide: 0.7-0.9 ink heights, as wide as a
    column gap. A gap a Latin letter touches, a dash standing between spaces
    and the space after a currency sign are word spaces (the phase 10
    dataset's Courier and mixed lines were cut into words there)."""
    courier = Path("/System/Library/Fonts/Courier.ttc")
    if not courier.exists():
        pytest.skip("Courier not installed")
    for text in ("Invoice Number Annual Shipping - 71.6%", "Approved Total Payment Date: NT$ 772,608.17"):
        img = _table_row([(text, 60)], px=46, font=courier)
        assert [ln.text for ln in pipe.run(img)] == [text]
    for text in ("掛號學校 Report Payment 100年1月20日", "年度營業 Invoice Discount 82897"):
        img = _table_row([(text, 60)], px=46, font="TW-Sung-98_1.ttf")
        assert [ln.text.replace(" ", "") for ln in pipe.run(img)] == [text.replace(" ", "")]


def test_word_spaces_and_spaced_out_words_stay_whole(pipe):
    """Word spaces and the gaps around 、 are not columns; a word set with wide
    letter spacing (數　量) stays one word, and so do two single characters set
    far apart across a cell (合　　　計)."""
    img = _table_row([("Invoice Total NT$ 1,200", 60), ("收件、建物登記", 800)])
    texts = [ln.text.replace(" ", "") for ln in pipe.run(img)]
    assert texts == ["InvoiceTotalNT$1,200", "收件、建物登記"]
    img = _table_row([("數", 300), ("量", 370), ("合", 800), ("計", 990)])
    assert [ln.text for ln in pipe.run(img)] == ["數量", "合計"]


def test_image_documents_are_read_at_their_own_resolution(tmp_path):
    """MuPDF lists no embedded image for an image document, which once made OCR
    render it at 300/72 (about 3x upscaled) and read it differently."""
    from reglyph_core.workers.ocr import OcrJob, run

    img = _table_row([("合計金額 1,200", 100)], px=20)
    path = tmp_path / "row.jpg"
    cv2.imwrite(str(path), img)
    res = run(OcrJob(str(path), 0, None, None))
    doc = pymupdf.open(str(path))
    assert res["scale"] == pytest.approx(img.shape[1] / doc[0].rect.width, rel=1e-3)
    assert [ln["text"].replace(" ", "") for ln in res["lines"]] == ["合計金額1,200"]


def test_a_margin_only_where_it_helps():
    from reglyph_core.ocr.pipeline import _with_widths_of, better_with_margin, wants_margin
    from reglyph_core.ocr.ppocr_onnx import RecChar, RecResult

    def read(text, conf):
        return RecResult(text, conf, tuple(RecChar(c, conf, i, i + 1) for i, c in enumerate(text)))

    assert wants_margin(read("ウブサイトの対策", 0.97))  # small kana go missing however sure the rest is
    assert wants_margin(read("貨物税額計算", 0.85)) and not wants_margin(read("貨物稅額計算", 0.97))
    assert not wants_margin(read("Annual Shipping", 0.6)) and not wants_margin(read("NT$ 21,950.00 元", 0.6))
    assert better_with_margin(read("負貴人", 0.85), read("負責人", 0.9))
    assert not better_with_margin(read("負責人", 0.85), read("负责人", 0.9))  # never into the other script
    assert not better_with_margin(read("負責人", 0.85), read("負貴人", 0.8))
    kept = _with_widths_of(read("(必埴):", 0.9), read("（必填）：", 0.85))
    assert kept.text == "（必埴）：" and "".join(c.char for c in kept.chars) == kept.text


def test_the_frame_of_a_line_leaves_its_characters_where_they_are(client):
    import numpy as np

    from reglyph_core.ocr.models import find_models
    from reglyph_core.ocr.ppocr_onnx import CTC_STRIDE, PpOcrRecognizer

    from .test_ocr import line_image

    m = find_models()
    rec = PpOcrRecognizer(m.rec, m.dictionary, m.rec_providers)
    img = line_image("稅額計算及發票資料", "SourceHanSansTC-Regular.otf")
    plain, framed = rec.recognize_batch([img])[0], rec.recognize_batch([img], 0.35)[0]
    assert plain.text == framed.text == "稅額計算及發票資料"
    a, b = (np.array([(c.x0 + c.x1) / 2 for c in r.chars]) for r in (plain, framed))
    assert abs(a - b).max() <= CTC_STRIDE * framed.scale  # within one of the model's frames
    assert all(0 <= c.x0 <= c.x1 <= img.shape[1] for c in framed.chars)
