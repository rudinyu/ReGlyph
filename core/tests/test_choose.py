"""Which of the model's readings fits the page (``ocr/choose.py``): what is taken, what is
left as printed, and that every character taken is shown to the user."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageDraw, ImageFont

from reglyph_core.ocr.choose import FLAG, LanguageTally, better, choose, foreign, language
from reglyph_core.ocr.corrections import apply as apply_corrections
from reglyph_core.rpc.server import Server

from .test_ocr import MODEL
from .test_raster_phase6 import ok
from .test_rpc import Client

FONTS = Path(__file__).resolve().parents[2] / "fonts" / "bundled"

HANT = "本公司營業登記證書及發票請妥為保管"
JA = "ご注文いただきありがとうございます"


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path / "cache")
    yield c
    c.close()


def _line(text: str, rivals: dict[int, list] | None = None) -> dict:
    chars = [{"char": c, "quad": [[i, 0], [i + 1, 0], [i + 1, 1], [i, 1]], "confidence": 0.95} for i, c in enumerate(text)]
    for i, r in (rivals or {}).items():
        chars[i]["rivals"] = r
    return {"text": text, "quad": [[0, 0], [len(text), 0], [len(text), 1], [0, 1]], "confidence": 0.95, "chars": chars}


def _read(page: str, text: str, rivals: dict[int, list]) -> str:
    return choose({"lines": [_line(page), _line(text, rivals)]})["lines"][1]["text"]


def test_the_language_of_a_page():
    assert language([HANT]) == "zh-Hant"
    assert language(["本公司营业登记证书及发票请妥为保管"]) == "zh-Hans"
    assert language([JA, "請求書", "会社"]) == "ja"
    assert language(["請求書"]) == "und"
    # a Chinese page with a few words of Japanese is still Chinese
    assert language([HANT * 3, "商品名稱：おにぎり"]) == "zh-Hant"
    t = LanguageTally()
    t.add("株式会社の営業部へ国際電話をかける")
    assert t.language == "ja" and t.script == "und"  # 会 and 国 do not make it Simplified Chinese


def test_a_traditional_character_read_as_the_simplified_one():
    res = {"lines": [_line(HANT), _line("金额", {1: [["額", 0.3]]})]}
    out = choose(res)["lines"][1]
    assert out["text"] == "金額"
    c = out["chars"][1]
    assert c["flags"] == [FLAG] and c["alternatives"] == ["额"] and c["confidence"] < 0.8  # shown for checking
    assert res["lines"][1]["text"] == "金额" and "flags" not in res["lines"][1]["chars"][1]  # the cache keeps the reading


def test_a_character_traditional_text_hardly_has():
    """价 and 适 are Traditional characters too, but of a kind such a page does not have."""
    assert _read(HANT, "售价适合", {1: [["價", 0.29]], 2: [["適", 0.31], ["通", 0.04]]}) == "售價適合"
    assert _read(HANT, "售价", {1: [["價", 0.01]]}) == "售价"  # printed so, it stays (and is marked)
    assert foreign("售价", "zh-Hant") == [1]
    assert _read(HANT, "手頭拮据", {3: [["據", 0.3]]}) == "手頭拮据"
    assert _read("本公司营业登记证书及发票请妥为保管", "售价", {1: [["價", 0.3]]}) == "售价"
    assert _read("price list", "售价", {1: [["價", 0.3]]}) == "售价"  # the script is not known


def test_what_is_printed_in_the_other_script_stays():
    assert _read(HANT, "金额", {1: [["額", 0.01]]}) == "金额"  # the picture does not show 額
    assert _read(HANT, "金额", {1: [["領", 0.3]]}) == "金额"  # nor is another character its counterpart
    assert _read(HANT, "金额", {}) == "金额"
    hans = "本公司营业登记证书及发票请妥为保管"
    assert _read(hans, "金额", {1: [["額", 0.3]]}) == "金额"  # a Simplified page
    assert _read(hans, "金額", {1: [["额", 0.3]]}) == "金額"  # never the other way round


def test_a_short_page_goes_by_its_document():
    res = {"lines": [_line("金额", {1: [["額", 0.3]]})]}
    assert choose(res, "zh-Hans")["lines"][0]["text"] == "金额"
    assert choose(res, "zh-Hant")["lines"][0]["text"] == "金額"


def test_japanese_keeps_its_own_forms():
    assert _read(JA, "会社の国", {0: [["會", 0.4]], 3: [["國", 0.4]]}) == "会社の国"
    assert _read(JA, "请求", {0: [["請", 0.2]]}) == "請求"
    assert _read(JA, "税达", {1: [["込", 0.3]]}) == "税込"  # not its counterpart, but Japanese
    assert foreign("会社国学請求", "ja") == [] and foreign("请求", "ja") == [0]


def test_a_page_in_japanese_and_chinese():
    chinese = "營業稅額說明"
    assert _read(JA, chinese, {2: [["税", 0.3]], 4: [["説", 0.3]]}) == chinese
    assert foreign(chinese, "ja") == []
    assert _read(JA, "稅込みの額", {0: [["税", 0.3]]}) == "税込みの額"  # with kana it is Japanese


@pytest.mark.parametrize("read, k, other, right", [
    ("モ二ター", 1, "ニ", "モニター"), ("夕イヤ", 0, "タ", "タイヤ"), ("コ一ヒー", 1, "ー", "コーヒー"),
    ("テイッシュ", 1, "ィ", "ティッシュ"), ("ア·イ", 1, "・", "ア・イ"), ("ニ回", 0, "二", "二回"), ("ロビーはー階", 4, "一", "ロビーは一階")])
def test_katakana_and_what_looks_like_it(read, k, other, right):
    assert _read(JA, read, {k: [[other, 0.2]]}) == right
    assert _read(HANT * 5, read, {k: [[other, 0.2]]}) == read  # in a Chinese page there is none
    assert _read(HANT * 5, "カを入れ", {0: [["力", 0.2]]}) == "力を入れ"  # but a line of hiragana is Japanese


def test_katakana_beside_other_characters_is_left_when_it_fits():
    assert _read(JA, "ニュース", {0: [["二", 0.4]]}) == "ニュース"
    assert _read(JA, "二回", {0: [["ニ", 0.4]]}) == "二回"
    assert _read(JA, "ト書き", {0: [["卜", 0.4]]}) == "ト書き"


def test_signs_and_separators_of_amounts():
    assert better("Y1,200", [[["￥", 0.1]]] + [[]] * 5, "ja") == {0: "￥"}
    assert better("YS150", [[["￥", 0.1]]] + [[]] * 4, "zh-Hant") == {}  # a part number
    assert better("￥1.200", [[], [], [[",", 0.01]], [], [], []], "ja") == {2: ","}
    assert better("1.200", [[], [[",", 0.01]], [], [], []], "ja") == {}  # may well be a decimal
    assert better("1.200元", [[], [[",", 0.01]], [], [], [], []], "zh-Hant") == {1: ","}
    assert better("T100-0001", [[["〒", 0.001]]] + [[]] * 8, "ja") == {0: "〒"}
    assert better("T100-0001", [[["〒", 0.001]]] + [[]] * 8, "zh-Hant") == {}


def test_a_correction_made_before_still_holds():
    fix = {"quad": [[0, 0], [4, 0], [4, 1], [0, 1]], "read": "金额一干", "text": "金額一千"}
    res = choose({"lines": [_line(HANT), _line("金额一干", {1: [["額", 0.3]]})]})
    assert res["lines"][1]["text"] == "金額一干"
    assert apply_corrections(res, [fix])["lines"][1]["text"] == "金額一千"


def test_marks_in_a_document_of_two_languages(tmp_path):
    s = Server(cache_dir=tmp_path / "cache" / "tiles", workers=1)
    try:
        def flagged(tally, *texts):
            lines, script = s._flag(SimpleNamespace(script=tally), [
                {**_line(t), "orientation": 0, "reading_order": i} for i, t in enumerate(texts)])
            return [c.char for ln in lines for c in ln.chars if "cross_script" in c.flags], script

        both = LanguageTally()
        for t in (JA, JA, HANT):
            both.add(t)
        assert both.language == "ja"
        assert flagged(both, HANT, "營業稅額說明") == ([], "zh-Hant")
        assert flagged(both, JA, "会社と国の請求") == ([], "und")
        chinese = LanguageTally()
        chinese.add(HANT)
        assert flagged(chinese, "金额") == (["额"], "zh-Hant")  # one line goes by its document
        assert flagged(chinese, JA, "会社と国の请求") == (["请"], "und")
    finally:
        s.pool.shutdown(wait=False, cancel_futures=True)
        s.requests.shutdown(wait=False)
        s.ocr_requests.shutdown(wait=False)


@pytest.mark.skipif(not MODEL.exists(), reason="recognition model not converted")
def test_a_japanese_scan_through_the_app(client, tmp_path):
    texts = ["請求書の金額をご確認ください", "ウェブサイトのセキュリティ対策について", "チョコレートケーキとジュースを注文",
             "電話番号とファックス番号の変更届"]
    f = ImageFont.truetype(str(FONTS / "NotoSerifCJKtc-Regular.otf"), 24)
    img = Image.new("L", (600, 60 * len(texts) + 40), 255)
    for i, t in enumerate(texts):
        ImageDraw.Draw(img).text((40, 30 + 60 * i), t, font=f, fill=30)
    grey = cv2.GaussianBlur(np.asarray(img), (3, 3), 0.8)
    doc = pymupdf.open()
    page = doc.new_page(width=img.width * 0.36, height=img.height * 0.36)
    page.insert_image(page.rect, stream=cv2.imencode(".png", grey)[1].tobytes())
    doc.save(tmp_path / "ja.pdf")
    d = ok(client.call("session.open", path=str(tmp_path / "ja.pdf")))["doc_id"]
    got = ok(client.call("ocr.page", doc_id=d, page=0, timeout=120))
    lines = got["lines"]
    assert [ln["text"] for ln in lines] == texts
    assert got["script"] == "und"
    assert not [c["char"] for ln in lines for c in ln["chars"] if "cross_script" in c["flags"]]
    assert all("rivals" not in c for ln in lines for c in ln["chars"])
