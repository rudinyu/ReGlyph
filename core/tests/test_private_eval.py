"""tools/private-eval/private_eval.py: the private test set read from the record of corrections."""

import importlib.util
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.ocr.corrections import Corrections
from reglyph_core.ocr.models import find_models
from reglyph_core.ocr.user_lexicon import parse

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("private_eval", ROOT / "tools" / "private-eval" / "private_eval.py")
pe = importlib.util.module_from_spec(spec)
sys.modules["private_eval"] = pe  # its dataclasses look the module up
spec.loader.exec_module(pe)

needs_ocr = pytest.mark.skipif(find_models() is None, reason="needs the OCR models")

LINES = [("Receipt 777 paid", "Receipt 777 pald", "scan"),
         ("Invoice 2026 total", "Invoice 2O26 tota1", "fax"),
         ("Nippon Paint 12 kg", "NIPP0N Paint 12 kg", "photo")]


def _picture(text: str) -> bytes:
    img = np.full((70, 40 + len(text) * 30, 3), 255, np.uint8)
    cv2.putText(img, text, (15, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 0), 2, cv2.LINE_AA)
    return cv2.imencode(".png", img)[1].tobytes()


@pytest.fixture
def record(tmp_path):
    c = Corrections(tmp_path / "data")
    c.set_enabled(True)
    for text, read, kind in LINES:
        c.record(_picture(text), read, text, 40, kind, 300, "x.pdf", 1)
    c.export(tmp_path / "rec.zip")
    return c


def test_errors_ignore_spaces():
    assert pe.edits("Receipt 777 paid", "Receipt777paid") == 0
    assert pe.edits("Receipt 777 pald", "Receipt 777 paid") == 1
    assert pe.edits("", "abc") == 3


def test_zip_and_folder_give_the_same_entries(record, tmp_path):
    a = pe.load(tmp_path / "rec.zip")
    b = pe.load(record.folder / "training")
    assert [(e.id, e.text, e.read, e.kind) for e in a] == [(e.id, e.text, e.read, e.kind) for e in b]
    assert [e.kind for e in a] == ["scan", "fax", "photo"]


def test_lines_without_a_picture_are_left_out(record, tmp_path):
    first = pe.load(tmp_path / "rec.zip")[0]
    (record.folder / "training" / "lines" / f"{first.id}.png").unlink()
    assert first.id not in [e.id for e in pe.load(record.folder / "training")]


def test_no_index_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        pe.load(tmp_path)


def test_the_report_stays_outside_the_repository(tmp_path):
    with pytest.raises(SystemExit):
        pe.check_out(ROOT / "docs" / "report", ROOT)
    with pytest.raises(SystemExit):
        pe.check_out(ROOT, ROOT)
    pe.check_out(tmp_path / "report", ROOT)


def test_reports_in_the_repository_go_to_documents(tmp_path):
    docs = Path.home() / "Documents" / "ReGlyph private test set"
    assert pe.reports_home(ROOT / "tools" / "private-eval", ROOT) == docs
    assert pe.reports_home(tmp_path, ROOT) == tmp_path.resolve()


def test_the_run_before_and_the_newest_export(tmp_path):
    assert pe.last_report(tmp_path) is None and pe.newest_export(tmp_path) is None
    for run in ("private-eval-20261201-090000", "private-eval-20261220-153000", "private-eval-20261220-153000-2"):
        (tmp_path / run).mkdir()
        (tmp_path / run / "report.json").write_text("{}")
    assert pe.last_report(tmp_path).parent.name == "private-eval-20261220-153000-2"
    import os

    for n, name in enumerate(["reglyph-corrections.zip", "reglyph-corrections (1).zip"]):
        (tmp_path / name).write_bytes(b"")
        os.utime(tmp_path / name, (1_000_000 + n, 1_000_000 + n))
    assert pe.newest_export(tmp_path).name == "reglyph-corrections (1).zip"


def test_no_record_says_how_to_start_one(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pe, "default_record", lambda: tmp_path / "none")
    assert pe.main(["--reports", str(tmp_path), "--no-lexicon"]) == 1
    assert "修正記錄" in capsys.readouterr().err


def test_compare_counts_better_and_worse():
    def report(errs):
        return {"lines": [{"id": i, "edits": {"lexicon": e}} for i, e in errs.items()],
                "summary": {"all": {"cer_lexicon": 0.1}}}

    c = pe.compare(report({"a": 0, "b": 3, "c": 1, "d": 0}), report({"a": 2, "b": 1, "c": 1}))
    assert (c["better"], c["worse"], c["same"], c["new"]) == (1, 1, 1, 1)
    assert c["worse_ids"] == ["b"] and c["cer_before"] == 0.1


class _Pipe:
    """Reads every picture as the text stored for it (no models needed)."""

    def __init__(self, readings):
        self.readings = iter(readings)

    def run(self, img):
        text = next(self.readings)
        h, w = img.shape[:2]

        class C:
            def __init__(self, ch, x):
                self.char, self.quad, self.confidence = ch, ((x, 0), (x + 1, 0), (x + 1, h), (x, h)), 0.5
                self.flags, self.alternatives = (), ()

        class L:
            pass

        ln = L()
        ln.text, ln.quad, ln.confidence = text, ((0, 0), (w, 0), (w, h), (0, h)), 0.5
        ln.chars = tuple(C(ch, i) for i, ch in enumerate(text))
        return [ln]


def test_buckets_and_the_word_list(record, tmp_path):
    entries = pe.load(tmp_path / "rec.zip")
    pipe = _Pipe(["Receipt 777 paid", "Invoice 2026 tota1", "Nippon Palnt 12 kg"])
    r = pe.evaluate(entries, pipe, parse("Nippon Paint\n"))
    s = r["summary"]
    assert s["all"]["lines"] == 3 and s["fax"]["lines"] == 1
    assert s["fax"]["cer_now"] == round(1 / len("Invoice2026total"), 4)
    photo = next(ln for ln in r["lines"] if ln["kind"] == "photo")
    # the word list writes the uncertain letters as it has them
    assert photo["now"] == "Nippon Palnt 12 kg" and photo["lexicon"] == "Nippon Paint 12 kg"
    assert s["photo"]["right_lexicon"] == 1 and s["photo"]["right_now"] == 0
    assert s["all"]["right_recorded"] == 0
    md = pe.markdown({**r, "time": "t", "models": "m", "lexicon_words": 1})
    assert "| fax | 1 |" in md and "Invoice 2026 tota1" in md


@needs_ocr
def test_reads_the_record_with_the_real_pipeline(record, tmp_path):
    out = tmp_path / "report"
    assert pe.main([str(tmp_path / "rec.zip"), "--out", str(out), "--no-lexicon"]) == 0
    r = json.loads((out / "report.json").read_text("utf-8"))
    assert r["summary"]["all"]["lines"] == 3
    assert r["summary"]["all"]["cer_recorded"] > 0.1
    assert r["summary"]["all"]["cer_now"] < 0.05
    assert (out / "report.md").read_text("utf-8").startswith("# ReGlyph private test set")
    assert pe.main([str(tmp_path / "rec.zip"), "--out", str(tmp_path / "again"), "--no-lexicon",
                    "--compare", str(out / "report.json")]) == 0
    again = json.loads((tmp_path / "again" / "report.json").read_text("utf-8"))
    assert again["compare"]["same"] == 3


@needs_ocr
def test_reports_folder_as_the_double_click_starters_use_it(record, tmp_path):
    kit = tmp_path / "私人測試集"
    kit.mkdir()
    (tmp_path / "rec.zip").rename(kit / "reglyph-corrections.zip")
    assert pe.main(["--reports", str(kit), "--no-lexicon"]) == 0
    assert pe.main(["--reports", str(kit), "--no-lexicon"]) == 0
    runs = sorted(kit.glob("private-eval-*"))
    assert len(runs) == 2
    first = json.loads((runs[0] / "report.json").read_text("utf-8"))
    second = json.loads((runs[1] / "report.json").read_text("utf-8"))
    assert "compare" not in first and second["compare"]["same"] == 3
    assert second["summary"]["all"]["lines"] == 3
