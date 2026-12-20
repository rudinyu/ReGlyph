"""Password-protected PDFs: opened with the password, edited through an
unlocked copy that lives only while the document is open, and saved with the
same password; the user's file is never written."""

from __future__ import annotations

import json
import zipfile

import pymupdf
import pytest

from reglyph_core.rpc import protocol as P
from reglyph_core.rpc.protocol import ErrorCode, RpcFailure
from reglyph_core.rpc.server import RequestContext, Server


def _locked(path, user_pw="u", owner_pw="o", permissions=-1):
    d = pymupdf.open()
    d.new_page(width=300, height=200).insert_text((40, 60), "Total 100 due", fontname="helv", fontsize=14)
    d.save(str(path), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=user_pw, owner_pw=owner_pw,
           permissions=permissions)
    d.close()
    return path


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("REGLYPH_FONT_SCAN", "0")
    s = Server(cache_dir=tmp_path / "cache" / "tiles", workers=1)
    yield s
    s.pool.shutdown(wait=False, cancel_futures=True)
    s.requests.shutdown(wait=True)
    s.ocr_requests.shutdown(wait=False)


def _ctx(s):
    return RequestContext(s, 1)


def _open(s, path, password=None):
    return s.rpc_session_open(P.OpenParams(path=str(path), password=password), _ctx(s))


def test_it_asks_for_the_password_and_says_when_it_is_wrong(server, tmp_path):
    f = _locked(tmp_path / "locked.pdf")
    for pw, wrong in ((None, False), ("", False), ("nope", True)):
        with pytest.raises(RpcFailure) as e:
            _open(server, f, pw)
        assert e.value.code == ErrorCode.NEEDS_PASSWORD and e.value.data == {"name": "locked.pdf", "wrong": wrong}
    assert not any(server.unlocked_dir.glob("*")) if server.unlocked_dir.exists() else True


@pytest.mark.parametrize("pw", ["u", "o"])  # the user's or the owner's password
def test_edit_and_save_with_the_password(server, tmp_path, pw):
    f = _locked(tmp_path / "locked.pdf")
    before = f.read_bytes()
    info = _open(server, f, pw)
    assert info.name == "locked.pdf" and info.page_count == 1
    d = server.docs[info.doc_id]
    copy = server.unlocked_dir / f"{info.doc_id}.pdf"
    assert d.path == str(copy) and copy.exists() and d.shown == str(f.resolve())
    assert not pymupdf.open(str(copy)).needs_pass

    found = server.rpc_edit_find(P.FindParams(doc_id=info.doc_id, query="100"), _ctx(server))
    sel = [m.selection for m in found.matches]
    rep = server.rpc_edit_replace_all(P.ReplaceAllParams(doc_id=info.doc_id, selections=sel, text="250",
                                                         dry_run=False), _ctx(server))
    assert [r.status for r in rep.results] == ["ok"]

    with pytest.raises(RpcFailure) as e:  # never the user's file
        server.rpc_session_save_as(P.SaveAsParams(doc_id=info.doc_id, path=str(f)), _ctx(server))
    assert e.value.code == ErrorCode.REFUSED
    out = tmp_path / "out.pdf"
    report = server.rpc_session_save_as(P.SaveAsParams(doc_id=info.doc_id, path=str(out)), _ctx(server))
    assert report.encrypted and report.edits == 1
    with pymupdf.open(str(out)) as saved:
        assert saved.needs_pass and not saved.authenticate("wrong") and saved.authenticate(pw)
        assert "Total 250 due" in saved[0].get_text()
    checked = server.rpc_session_verify(P.VerifyParams(doc_id=info.doc_id, path=str(out)), _ctx(server))
    assert checked.unchecked == "" and checked.ok

    project = tmp_path / "locked.reglyph"
    server.rpc_project_save(P.ProjectSaveParams(doc_id=info.doc_id, path=str(project)), _ctx(server))
    with zipfile.ZipFile(project) as z:
        manifest = json.loads(z.read("manifest.json"))
    assert manifest["source_path"] == "locked.pdf"  # the user's file, not the copy

    server.rpc_session_close(None, P.DocParams(doc_id=info.doc_id))
    server.requests.shutdown(wait=True)
    assert not copy.exists()
    assert f.read_bytes() == before


def test_a_project_of_a_locked_file_opens_with_the_password(server, tmp_path):
    f = _locked(tmp_path / "locked.pdf")
    info = _open(server, f, "u")
    found = server.rpc_edit_find(P.FindParams(doc_id=info.doc_id, query="100"), _ctx(server))
    server.rpc_edit_replace_all(P.ReplaceAllParams(doc_id=info.doc_id, selections=[m.selection for m in found.matches],
                                                   text="250", dry_run=False), _ctx(server))
    project = tmp_path / "locked.reglyph"
    server.rpc_project_save(P.ProjectSaveParams(doc_id=info.doc_id, path=str(project)), _ctx(server))
    server.rpc_session_close(None, P.DocParams(doc_id=info.doc_id))

    with pytest.raises(RpcFailure) as e:
        server.rpc_project_open(P.ProjectOpenParams(path=str(project)), _ctx(server))
    assert e.value.code == ErrorCode.NEEDS_PASSWORD
    opened = server.rpc_project_open(P.ProjectOpenParams(path=str(project), password="u"), _ctx(server))
    assert opened.info.name == "locked.pdf" and len(opened.changes.page_revs) == 1


def test_copies_left_by_an_earlier_run_are_removed(tmp_path, monkeypatch):
    monkeypatch.setenv("REGLYPH_FONT_SCAN", "0")
    left = tmp_path / "cache" / "unlocked" / "old.pdf"
    left.parent.mkdir(parents=True)
    left.write_bytes(b"%PDF")
    s = Server(cache_dir=tmp_path / "cache" / "tiles", workers=1)
    try:
        assert not left.exists()
    finally:
        s.pool.shutdown(wait=False, cancel_futures=True)
        s.requests.shutdown(wait=False)
        s.ocr_requests.shutdown(wait=False)


def test_a_file_with_only_an_owner_password_opens_as_before(server, tmp_path):
    f = _locked(tmp_path / "owner.pdf", user_pw="", owner_pw="o")
    info = _open(server, f)
    assert server.docs[info.doc_id].path == str(f.resolve()) and not server.docs[info.doc_id].shown


def test_a_file_that_allows_no_changes_opens_to_read_only(server, tmp_path):
    f = _locked(tmp_path / "printonly.pdf", permissions=pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_COPY)
    info = _open(server, f, "u")  # the reading password: viewing and searching only
    assert server.rpc_edit_find(P.FindParams(doc_id=info.doc_id, query="100"), _ctx(server)).matches
    with pytest.raises(RpcFailure) as e:
        server.rpc_edit_undo(P.DocParams(doc_id=info.doc_id), _ctx(server))
    assert e.value.code == ErrorCode.REFUSED and "owner password" in str(e.value)
    server.rpc_session_close(None, P.DocParams(doc_id=info.doc_id))
    owner = _open(server, f, "o")  # the owner's password allows everything
    found = server.rpc_edit_find(P.FindParams(doc_id=owner.doc_id, query="100"), _ctx(server))
    rep = server.rpc_edit_replace_all(P.ReplaceAllParams(doc_id=owner.doc_id, selections=[m.selection for m in found.matches],
                                                         text="250", dry_run=False), _ctx(server))
    assert [r.status for r in rep.results] == ["ok"]
