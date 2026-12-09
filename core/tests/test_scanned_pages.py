"""Whether a page is a scan is judged page by page: a PDF can open with a scanned
page and go on with native text, or the other way round. The first page used to
decide for the whole document ("Recognise page", the fonts panel, ``ocr.at`` and
``reglyph info``). None of these needs the OCR models."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

from reglyph_core.document.opener import page_is_scan, probe
from reglyph_core.rpc.protocol import ErrorCode

from .test_rpc import Client


def _png(tmp_path: Path) -> Path:
    png = tmp_path / "scan.png"
    pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 100), False).save(str(png))
    return png


def _pdf(tmp_path: Path, order: str) -> Path:
    """A PDF whose pages are "s" (one picture, no text) or "n" (native text), in that order."""
    png = _png(tmp_path)
    doc = pymupdf.open()
    for kind in order:
        page = doc.new_page()
        if kind == "s":
            page.insert_image(page.rect, filename=str(png))
        else:
            page.insert_text((72, 72), "Native text", fontname="helv")
    out = tmp_path / f"{order}.pdf"
    doc.save(out)
    return out


@pytest.mark.parametrize("order", ["sn", "ns", "ss", "nn"])
def test_each_page_is_judged_by_itself(tmp_path, order):
    with pymupdf.open(_pdf(tmp_path, order)) as doc:
        assert [page_is_scan(p) for p in doc] == [k == "s" for k in order]


def test_the_open_hint_looks_at_the_first_page_only(tmp_path):
    assert probe(_pdf(tmp_path, "sn"))["first_page_scan"] is True
    assert probe(_pdf(tmp_path, "ns"))["first_page_scan"] is False
    assert "scanned" not in probe(_pdf(tmp_path, "ns"))  # no document-wide flag to misread


@pytest.fixture
def client(tmp_path):
    c = Client(tmp_path / "cache")
    c.wait(lambda m: m.get("method") == "core.ready")
    yield c
    c.close()


def test_page_kind_answers_for_each_page(client, tmp_path):
    doc = client.call("session.open", path=str(_pdf(tmp_path, "sns")))["result"]
    assert "scanned" not in doc
    kinds = [client.call("page.kind", doc_id=doc["doc_id"], page=i)["result"]["scanned"] for i in range(3)]
    assert kinds == [True, False, True]
    assert client.call("page.kind", doc_id=doc["doc_id"], page=3)["error"]["code"] == ErrorCode.INVALID_PARAMS
    pic = client.call("session.open", path=str(_png(tmp_path)))["result"]["doc_id"]
    assert client.call("page.kind", doc_id=pic, page=0)["result"] == {"scanned": True}


def test_fonts_of_native_pages_behind_a_scanned_first_page_are_listed(client, tmp_path):
    doc = client.call("session.open", path=str(_pdf(tmp_path, "sn")))["result"]["doc_id"]
    r = client.call("fonts.document", doc_id=doc)["result"]
    assert not r["scanned"] and [f["name"] for f in r["fonts"]] == ["Helvetica"]
    scans = client.call("session.open", path=str(_pdf(tmp_path, "ss")))["result"]["doc_id"]
    assert client.call("fonts.document", doc_id=scans)["result"] == {"fonts": [], "kind": "pdf", "scanned": True}


def test_cli_info_lists_the_scanned_pages(tmp_path):
    def info(path: Path) -> dict:
        r = subprocess.run([sys.executable, "-m", "reglyph_core.cli", "info", str(path)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    mixed = info(_pdf(tmp_path, "nsn"))
    assert mixed["scanned"] is False and mixed["scanned_pages"] == [2]
    scan = info(_pdf(tmp_path, "ss"))
    assert scan["scanned"] is True and scan["scanned_pages"] == [1, 2]
    pic = info(_png(tmp_path))
    assert pic["kind"] == "image" and pic["scanned"] is True and pic["scanned_pages"] == [1]
