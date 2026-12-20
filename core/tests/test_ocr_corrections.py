"""Corrected readings and the record of corrections (ocr/corrections.py, ADR 0018)."""

from __future__ import annotations

import json
import zipfile

import pymupdf
import pytest

from reglyph_core.ocr import corrections as C
from reglyph_core.ocr.corrections import FLAG, Corrections, apply, apply_line, misreadings

from .test_ocr_search import core, needs_ocr, ok, scan_page  # noqa: F401 - fixtures


def _line(text: str, x0: float = 0.0, y0: float = 0.0, w: float = 10.0) -> dict:
    chars = [{"char": c, "quad": [[x0 + w * i, y0 + w], [x0 + w * (i + 1), y0 + w], [x0 + w * (i + 1), y0],
                                  [x0 + w * i, y0]], "confidence": 0.9} for i, c in enumerate(text)]
    n = len(text)
    return {"text": text, "quad": [[x0, y0 + w], [x0 + w * n, y0 + w], [x0 + w * n, y0], [x0, y0]],
            "confidence": 0.9, "orientation": 0, "reading_order": 0, "chars": chars}


def _fix(line: dict, text: str) -> dict:
    return {"quad": line["quad"], "read": line["text"], "text": text}


def test_a_corrected_line_reads_as_corrected_and_is_marked():
    line = _line("Freight Prepald")
    out = apply_line(line, [_fix(line, "Freight Prepaid")])
    assert out["text"] == "Freight Prepaid" and len(out["chars"]) == len(out["text"])
    assert all(FLAG in c["flags"] for c in out["chars"])
    assert out["quad"] == line["quad"] and line["text"] == "Freight Prepald"  # a copy
    # the characters still cover the line, in order
    assert out["chars"][0]["quad"][0] == line["chars"][0]["quad"][0]
    assert out["chars"][-1]["quad"][2] == line["chars"][-1]["quad"][2]


def test_a_correction_of_another_length_spreads_over_the_line():
    line = _line("NT$5,65O")
    out = apply_line(line, [_fix(line, "NT$ 5,650 元")])
    assert out["text"] == "NT$ 5,650 元" and len(out["chars"]) == 11
    xs = [c["quad"][0][0] for c in out["chars"]]
    assert xs == sorted(xs) and xs[0] == 0 and out["chars"][-1]["quad"][1][0] == 80


def test_a_correction_holds_only_where_its_reading_still_is():
    line = _line("Prepald", x0=100)
    fix = _fix(line, "Prepaid")
    assert apply_line(_line("Prepald", x0=400), [fix])["text"] == "Prepald"  # another place
    other = _line("Prepaim", x0=100)
    assert apply_line(other, [fix]) is other  # read differently now (another model, an edit)
    done = apply_line(line, [fix])
    assert apply_line(done, [fix]) is done  # applied once


def test_a_result_is_copied_only_when_something_changed():
    res = {"lines": [_line("abc"), _line("Prepald", y0=50)]}
    assert apply(res, []) is res
    assert apply(res, [_fix(_line("zzz", y0=90), "yyy")]) is res
    out = apply(res, [_fix(res["lines"][1], "Prepaid")])
    assert out is not res and out["lines"][0] is res["lines"][0]
    assert [ln["text"] for ln in out["lines"]] == ["abc", "Prepaid"]


def test_misreadings_name_words():
    assert misreadings("Freight Prepald here", "Freight Prepaid here") == [("Prepald", "Prepaid")]
    assert misreadings("戶藉謄本", "戶籍謄本") == [("戶藉謄", "戶籍謄")]
    assert misreadings("same", "same") == []


def test_correcting_again_replaces_and_undoing_removes(tmp_path):
    c = Corrections(tmp_path)
    line = _line("Prepald")
    c.correct("k", line["quad"], "Prepald", "Prepaxd")
    c.correct("k", line["quad"], "Prepaxd", "Prepaid")  # the shown reading was the first correction
    assert [(f["read"], f["text"]) for f in c.fixes("k")] == [("Prepald", "Prepaid")]
    c.correct("k", line["quad"], "Prepaid", "Prepald")  # back to what was read
    assert c.fixes("k") == [] and json.loads((tmp_path / "readings.json").read_text("utf-8")) == {}
    c.correct("k", line["quad"], "Prepald", "Prepaid")
    assert Corrections(tmp_path).fixes("k")[0]["text"] == "Prepaid"  # kept on disk


def test_the_same_misreading_twice_is_offered_for_the_word_list(tmp_path):
    c = Corrections(tmp_path)
    a, b = _line("Freight Prepald"), _line("Prepald now", y0=40)
    c.correct("k", a["quad"], a["text"], "Freight Prepaid")
    assert c.suggestions(a["text"], "Freight Prepaid") == []
    c.correct("k", b["quad"], b["text"], "Prepaid now")
    s = c.suggestions(b["text"], "Prepaid now")
    assert s == [{"wrong": "Prepald", "right": "Prepaid", "count": 2, "line": "Prepald => Prepaid"}]
    assert c.suggestions(b["text"], "Prepaid now", known={"Prepald => Prepaid"}) == []


def test_the_record_is_kept_only_when_turned_on(tmp_path, monkeypatch):
    c = Corrections(tmp_path)
    assert c.settings() == {"enabled": False, "asked": False}
    assert c.record(b"png", "a", "b", 30, "fax", 200, "x.pdf", 0) is None
    assert not (tmp_path / "training" / "lines").exists()
    c.set_enabled(True)
    assert c.settings() == {"enabled": True, "asked": True}
    rid = c.record(b"x" * 100, "Prepald", "Prepaid", 31.4, "fax", 203.6, "x.pdf", 1)
    entry = json.loads((tmp_path / "training" / "index.jsonl").read_text("utf-8"))
    assert entry["id"] == rid and entry["read"] == "Prepald" and entry["text"] == "Prepaid"
    assert entry["kind"] == "fax" and entry["dpi"] == 204 and entry["file"] == "x.pdf" and entry["page"] == 1
    assert (tmp_path / "training" / "lines" / f"{rid}.png").read_bytes() == b"x" * 100
    info = c.info()
    assert info["lines"] == 1 and info["bytes"] == 100 and info["enabled"]
    # past the limit the oldest go first
    monkeypatch.setattr(C, "LIMIT_BYTES", 250)
    ids = [c.record(b"y" * 100, "r", "t", 30, "scan", 300, "x.pdf", 0) for _ in range(3)]
    kept = [e["id"] for e in c._entries()]
    assert kept == ids[1:] and not (tmp_path / "training" / "lines" / f"{rid}.png").exists()


def test_export_and_delete_everything(tmp_path):
    c = Corrections(tmp_path / "data")
    c.set_enabled(True)
    line = _line("Prepald")
    c.correct("k", line["quad"], "Prepald", "Prepaid")
    rid = c.record(b"png!", "Prepald", "Prepaid", 30, "scan", 300, "x.pdf", 0)
    assert c.export(tmp_path / "out.zip") == 1
    with zipfile.ZipFile(tmp_path / "out.zip") as z:
        assert sorted(z.namelist()) == ["index.jsonl", f"lines/{rid}.png"]
        assert json.loads(z.read("index.jsonl"))["text"] == "Prepaid"
    with pytest.raises(ValueError):
        c.export(tmp_path / "data" / "training" / "x.zip")
    c.clear()
    info = c.info()
    assert info["lines"] == 0 and info["readings"] == 0 and info["enabled"]  # the setting stays
    assert c.fixes("k") == []


# ---------------------------------------------------------------- through the core


@pytest.fixture
def receipt(tmp_path):
    d = pymupdf.open()
    scan_page(d, "Receipt 777 paid")
    scan_page(d, "Receipt 777 paid")
    out = tmp_path / "receipt.pdf"
    d.save(out)
    return out


@needs_ocr
def test_a_correction_is_found_by_search_and_kept_with_its_picture(core, receipt, tmp_path):  # noqa: F811
    doc = ok(core.call("session.open", path=str(receipt)))["doc_id"]
    assert ok(core.call("corrections.info"))["asked"] is False
    line = ok(core.call("ocr.at", doc_id=doc, page=0, x=150, y=842 - 180, timeout=240))["line"]
    assert line is not None and "777" in line["text"]
    right = line["text"].replace("777", "778")
    r = ok(core.call("ocr.correct", doc_id=doc, page=0, line=line, text=right))
    assert r["line"]["text"] == right and r["ask_record"] and not r["recorded"] and r["suggestions"] == []
    found = ok(core.call("ocr.find", doc_id=doc, query="778", pages=[0], recognise=True, timeout=240))
    assert [m["page"] for m in found["matches"]] == [0]
    assert ok(core.call("ocr.find", doc_id=doc, query="777", pages=[0], recognise=True, timeout=240))["matches"] == []

    # turned on, the next correction keeps the line's picture; the same misreading twice is offered
    assert ok(core.call("corrections.set", enabled=True))["enabled"]
    line2 = ok(core.call("ocr.at", doc_id=doc, page=1, x=150, y=842 - 180, timeout=240))["line"]
    r = ok(core.call("ocr.correct", doc_id=doc, page=1, line=line2, text=line2["text"].replace("777", "778")))
    assert r["recorded"] and not r["ask_record"]
    assert [s["line"] for s in r["suggestions"]] == ["777 => 778"]
    info = ok(core.call("corrections.info"))
    assert info["lines"] == 1 and info["readings"] == 2 and info["bytes"] > 1000
    folder = tmp_path / "cache" / "training"
    entry = json.loads((folder / "index.jsonl").read_text("utf-8"))
    assert entry["kind"] == "scan" and entry["dpi"] == 150 and entry["file"] == "receipt.pdf"
    png = pymupdf.Pixmap(str(folder / "lines" / f"{entry['id']}.png"))
    assert png.width > 3 * png.height and 50 < entry["height_px"] < 120

    # undone: the reading is the recognised one again
    shown = ok(core.call("ocr.at", doc_id=doc, page=0, x=150, y=842 - 180, timeout=240))["line"]
    assert shown["text"] == right
    ok(core.call("ocr.correct", doc_id=doc, page=0, line=shown, text=line["text"]))
    assert ok(core.call("ocr.at", doc_id=doc, page=0, x=150, y=842 - 180, timeout=240))["line"]["text"] == line["text"]
