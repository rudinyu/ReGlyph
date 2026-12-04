"""Parsed pages are not all kept: a long document is searched and edited page by page."""

import pymupdf

from reglyph_core.document.pdf import editor as pdf_editor
from reglyph_core.session.edit_session import EditSession

PAGES = 12


def make(path):
    doc = pymupdf.open()
    for i in range(PAGES):
        doc.new_page().insert_text((72, 72), f"Page {i} amount 1,234")
    doc.save(path)
    return path


def test_find_keeps_only_a_few_parsed_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_editor, "PAGE_MODEL_CACHE", 3)
    session = EditSession(make(tmp_path / "long.pdf"), tmp_path / "work")
    matches, truncated = session.find("amount")
    assert [m.selection.page for m in matches] == list(range(PAGES)) and not truncated
    assert list(session.editor._pages) == [9, 10, 11]
    session.editor.page_model(9)  # used again: now the last to be dropped
    session.editor.page_model(0)
    assert list(session.editor._pages) == [11, 9, 0]


def test_replace_all_reaches_pages_no_longer_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_editor, "PAGE_MODEL_CACHE", 1)
    session = EditSession(make(tmp_path / "long.pdf"), tmp_path / "work")
    matches, _ = session.find("1,234")
    results, _ = session.replace_all([m.selection for m in matches], "4,321")
    assert [r["status"] for r in results] == ["ok"] * PAGES
    assert len(session.find("4,321")[0]) == PAGES and not session.find("1,234")[0]
    session.undo()
    assert len(session.find("1,234")[0]) == PAGES
