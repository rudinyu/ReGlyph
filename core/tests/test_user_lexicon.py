"""The user's word list (ocr/user_lexicon.py): what it fixes, what it leaves
alone, and that the server applies it to results without changing the cache."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from reglyph_core.ocr.choose import LanguageTally
from reglyph_core.ocr.user_lexicon import FLAG, HEADER, UserLexicon, apply, apply_line, parse
from reglyph_core.rpc import protocol as P
from reglyph_core.rpc.server import Server


def _line(text: str, conf: float | dict[int, float] = 0.99, **extra) -> dict:
    confs = conf if isinstance(conf, dict) else {}
    base = 0.99 if isinstance(conf, dict) else conf
    chars = [{"char": c, "quad": [[i, 0], [i + 1, 0], [i + 1, 1], [i, 1]], "confidence": confs.get(i, base)}
             for i, c in enumerate(text)]
    return {"text": text, "quad": [[0, 0], [len(text), 0], [len(text), 1], [0, 1]], "confidence": base,
            "orientation": 0, "reading_order": 0, "chars": chars, **extra}


def test_the_file_format():
    lex = parse(HEADER + "Prepaid\n  NIPPON PAINT \n騰本 => 謄本\n# a comment\nX\nab => abc\n\nPrepaid\n")
    assert lex.words == ("NIPPON PAINT", "Prepaid")  # longest first, once each
    assert lex.pairs == (("騰本", "謄本"),)
    assert lex.skipped == ("X", "ab => abc")
    assert lex.all_words == 2


def test_an_uncertain_misreading_becomes_the_word():
    lex = parse("Prepaid\n")
    out = apply_line(_line("Freight Prepald here", {13: 0.6}), lex)
    assert out["text"] == "Freight Prepaid here"
    c = out["chars"][13]
    assert c["char"] == "i" and FLAG in c["flags"] and c["alternatives"][0] == "l" and c["confidence"] < 0.8


def test_look_alikes_are_fixed_even_when_read_with_confidence():
    lex = parse("NIPPON PAINT\n")
    assert apply_line(_line("NIPP0N PAINT"), lex)["text"] == "NIPPON PAINT"


def test_a_confident_different_letter_stays():
    lex = parse("Prepaid\n")
    line = _line("Prepaim")  # m read with confidence, not a look-alike of d
    assert apply_line(line, lex) is line


def test_digits_spaces_and_longer_words_are_left_alone():
    lex = parse("NT$ 5650\nPrepaid\n")
    for text in ("NT$ 5660", "NT$5 650", "Prepaids", "XPrepald"):
        line = _line(text, 0.5)
        assert apply_line(line, lex) is line, text


def test_too_many_differences_stay():
    lex = parse("Prepaid\n")
    line = _line("Proposd", 0.5)
    assert apply_line(line, lex) is line


def test_chinese_words_and_counterparts():
    lex = parse("華霖企業社\n")
    out = apply_line(_line("委任人：华霖企業社"), lex)  # 华 is the Simplified counterpart of 華
    assert out["text"] == "委任人：華霖企業社"
    assert out["chars"][4]["alternatives"][0] == "华"
    short = parse("華霖\n")  # two characters: only a "wrong => right" line fixes it
    line = _line("华霖", 0.5)
    assert apply_line(line, short) is line
    assert apply_line(line, parse("华霖 => 華霖\n"))["text"] == "華霖"


def test_applying_twice_changes_nothing_more_and_the_result_is_a_copy():
    lex = parse("Prepaid\n")
    res = {"lines": [_line("Prepald", {5: 0.5}), _line("other")]}
    before = json.dumps(res)
    once = apply(res, lex)
    assert json.dumps(res) == before  # the cached result is never changed
    assert once["lines"][0]["text"] == "Prepaid" and once["lines"][1] is res["lines"][1]
    assert apply(once, lex) is once
    assert apply(res, parse("")) is res


def test_a_line_whose_characters_do_not_match_its_text_is_left_alone():
    line = _line("Prepald", 0.5)
    line["chars"] = line["chars"][:-1]
    assert apply_line(line, parse("Prepaid\n")) is line


def test_the_file_is_read_again_when_it_changes(tmp_path):
    u = UserLexicon(tmp_path / "lexicon.txt")
    assert not u.current() and u.error == ""
    u.ensure()
    assert (tmp_path / "lexicon.txt").read_text("utf-8") == HEADER
    assert u.add("Prepaid") and not u.add("Prepaid")
    assert u.current().words == ("Prepaid",)
    time.sleep(0.01)
    (tmp_path / "lexicon.txt").write_text("Collect\n", "utf-8")
    assert u.current().words == ("Collect",)
    with pytest.raises(ValueError):
        u.add("x")


def test_long_lists_are_quick():
    lex = parse("\n".join(f"Word{i:05d}" for i in range(1000)))
    res = {"lines": [_line("Invoice number Word00123 paid in full on time " * 2) for _ in range(40)]}
    t = time.perf_counter()
    apply(res, lex)
    assert time.perf_counter() - t < 2.0  # about 0.2 s here; a page has far fewer long lines


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("REGLYPH_FONT_SCAN", "0")
    s = Server(cache_dir=tmp_path / "cache" / "tiles", workers=1, ocr_cache_limit_bytes=1 << 20)
    yield s
    s.pool.shutdown(wait=False, cancel_futures=True)
    s.requests.shutdown(wait=False)
    s.ocr_requests.shutdown(wait=False)


def test_the_server_applies_the_list_to_cached_results(server, tmp_path):
    assert server.lexicon.path == tmp_path / "cache" / "lexicon.txt"  # beside the caches in tests
    cache = server.ocr_dir / ("a" * 20 + ".json")
    cache.write_text(json.dumps({"lines": [_line("Prepald", {5: 0.5})]}), "utf-8")
    assert server._read_ocr_cache(SimpleNamespace(script=LanguageTally(), script_from=set()), cache)["lines"][0]["text"] == "Prepald"
    info = server.rpc_lexicon_add(P.LexiconAddParams(word="Prepaid"), None)
    assert info.added and info.words == 1 and info.exists
    assert server._read_ocr_cache(SimpleNamespace(script=LanguageTally(), script_from=set()), cache)["lines"][0]["text"] == "Prepaid"
    assert json.loads(cache.read_text("utf-8"))["lines"][0]["text"] == "Prepald"  # the cache keeps the reading
    assert server.rpc_lexicon_info(P.Empty(), None).words == 1
