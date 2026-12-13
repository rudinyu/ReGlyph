"""Regular-expression search, per-match replacements, and CLI batches."""

from __future__ import annotations

import shutil
import subprocess
import sys

import pymupdf
import pytest

from reglyph_core.session.edit_session import EditSession, SessionError
from reglyph_core.text.normalize import for_matching
from reglyph_core.text.pattern import PatternError, check_template, compile_pattern, expand

# the generated test documents hold "A-20251107" on every page; swapping its
# halves only uses glyphs the subsets already have
DATE = r"A-(\d{4})(\d{4})"
SWAP = r"A-\2\1"


# ---------------------------------------------------------------- pattern module


def _expand(pattern, template, original, case_sensitive=True):
    rx = compile_pattern(pattern, case_sensitive)
    m = rx.search(for_matching(original, True))
    return expand(template, m, original)


def test_groups_come_from_the_original_text():
    # full-width digits are matched as digits but written back full-width
    assert _expand(r"(\d+)-(\d+)", r"\2-\1", "１２-３４") == "３４-１２"
    assert _expand(r"(?P<a>\d+)\s(?P<b>\d+)", r"\g<b>\g<a>", "12 34") == "3412"
    assert _expand(r"(\d+)(x)?", r"[\2]\1", "7") == "[]7"  # a group that did not match is empty
    assert _expand(r"(\d)", r"\\\1", "5") == "\\5"


def test_full_width_pattern_characters_are_literals():
    rx = compile_pattern("（\\d+）", True)  # full-width brackets: the text's own "(" and ")", not a group
    assert rx.groups == 0
    assert rx.search(for_matching("合計（12）元", True)).group() == "(12)"


def test_case_is_handled_by_the_flag():
    assert compile_pattern("qty", False).search("Qty")
    assert not compile_pattern("qty", True).search("Qty")


@pytest.mark.parametrize("pattern,template", [
    ("(", None), ("[a-", None),
    (r"(\d)", r"\2"), (r"(\d)", r"\g<name>"), (r"(\d)", r"\q"), (r"(\d)", "trailing\\"),
])
def test_bad_patterns_and_templates_are_refused(pattern, template):
    with pytest.raises(PatternError):
        rx = compile_pattern(pattern, True)
        check_template(template, rx)


# ---------------------------------------------------------------- session


@pytest.fixture(params=["cff_identity_h", "truetype_simple"])
def sess(request, testset, tmp_path):
    path, _ = testset[request.param]
    s = EditSession(path, tmp_path / "work")
    yield s
    s.close()


def test_regex_find_and_per_match_replace(sess):
    plain = sess.find("A-2025")[0]
    matches, _ = sess.find(DATE, regex=True, replacement=SWAP)
    assert len(matches) == len(plain) >= 1
    assert all(m.selection.text == "A-20251107" and m.replacement == "A-11072025" for m in matches)
    sels, texts = [m.selection for m in matches], [m.replacement for m in matches]
    results, _ = sess.replace_all(sels, "ignored when texts are given", texts=texts)
    assert all(r["status"] == "ok" and r["text"] == "A-11072025" for r in results)
    assert "A-11072025" in sess.doc[0].get_text() and "A-20251107" not in sess.doc[0].get_text()
    sess.undo()  # one step, as for a plain replace-all
    assert "A-20251107" in sess.doc[0].get_text()


def test_regex_without_replacement_and_empty_matches(sess):
    matches, _ = sess.find(r"\d{8}", regex=True)
    assert matches and all(m.replacement is None and m.selection.text == "20251107" for m in matches)
    assert sess.find(r"\b|^", regex=True)[0] == []  # matches of no characters are skipped
    assert {m.selection.text for m in sess.find("x*", regex=True)[0]} == {"x"}  # only the non-empty ones


def test_invalid_regex_and_mismatched_texts_are_refused(sess):
    with pytest.raises(SessionError) as e:
        sess.find("(", regex=True)
    assert e.value.code == "invalid_params"
    with pytest.raises(SessionError):
        sess.find(DATE, regex=True, replacement=r"\3")
    sels = [m.selection for m in sess.find(DATE, regex=True)[0]]
    with pytest.raises(SessionError):
        sess.replace_all(sels, "", texts=[])


# ---------------------------------------------------------------- CLI


def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "reglyph_core.cli", *args], capture_output=True, text=True)


def test_cli_regex_find_and_edit(testset, tmp_path):
    path, _ = testset["truetype_simple"]
    r = run_cli("find", str(path), r"A-\d+", "--regex")
    assert r.returncode == 0 and "[A-20251107]" in r.stdout
    out = tmp_path / "out.pdf"
    r = run_cli("edit", str(path), "--regex", "--find", DATE, "--replace", SWAP, "-o", str(out))
    assert r.returncode == 0, r.stderr
    assert "A-11072025" in pymupdf.open(str(out))[0].get_text()
    r = run_cli("find", str(path), "(", "--regex")
    assert r.returncode == 1 and "invalid regular expression" in r.stderr


def test_cli_batch_over_a_folder(testset, tmp_path):
    src = tmp_path / "in"
    src.mkdir()
    for name in ("a.pdf", "b.pdf"):
        shutil.copy(testset["truetype_simple"][0], src / name)
    (src / "notes.txt").write_text("not a PDF")
    before = {f.name: f.read_bytes() for f in src.iterdir()}
    out = tmp_path / "out"
    r = run_cli("edit", str(src), "--find", "Price", "--replace", "Cost", "-o", str(out), "--json")
    assert r.returncode == 0, r.stderr
    assert sorted(f.name for f in out.iterdir()) == ["a.pdf", "b.pdf"]
    assert all("單價 Cost" in pymupdf.open(str(out / n))[0].get_text() for n in ("a.pdf", "b.pdf"))
    assert '"written": 2' in r.stdout
    # into the input folder: each output would be its own original, so every file is refused
    r = run_cli("edit", str(src), "--find", "Price", "--replace", "Cost", "-o", str(src))
    assert r.returncode == 1 and r.stderr.count("original") == 2
    assert {f.name: f.read_bytes() for f in src.iterdir()} == before
    # two inputs with one name would overwrite each other's output
    other = tmp_path / "other"
    other.mkdir()
    shutil.copy(src / "a.pdf", other / "a.pdf")
    r = run_cli("edit", str(src / "a.pdf"), str(other / "a.pdf"), "--find", "Price", "--replace", "Cost",
                "-o", str(tmp_path / "out2"))
    assert r.returncode == 1 and "collide" in r.stderr


def test_cli_batch_reports_files_without_a_match(testset, tmp_path):
    a = testset["truetype_simple"][0]
    out = tmp_path / "out"
    r = run_cli("edit", str(a), str(testset["cff_identity_h"][0]), "--find", "no such text", "--replace", "x",
                "-o", str(out))
    assert r.returncode == 2 and r.stderr.count("no match") == 2


def test_cli_batch_refuses_names_differing_only_in_case(testset, tmp_path):
    a, b = tmp_path / "x", tmp_path / "y"
    a.mkdir()
    b.mkdir()
    shutil.copy(testset["truetype_simple"][0], a / "a.pdf")
    shutil.copy(testset["truetype_simple"][0], b / "A.PDF")
    r = run_cli("edit", str(a / "a.pdf"), str(b / "A.PDF"), "--find", "Price", "--replace", "Cost",
                "-o", str(tmp_path / "out"))
    assert r.returncode == 1 and "collide" in r.stderr
    assert not (tmp_path / "out").exists()


def test_cli_batch_names_outputs_after_links_not_targets(testset, tmp_path):
    src = tmp_path / "in"
    src.mkdir()
    shutil.copy(testset["truetype_simple"][0], tmp_path / "target.pdf")
    (src / "link.pdf").symlink_to(tmp_path / "target.pdf")
    r = run_cli("edit", str(src), "--find", "Price", "--replace", "Cost", "-o", str(tmp_path / "out"))
    assert r.returncode == 0, r.stderr
    assert [f.name for f in (tmp_path / "out").iterdir()] == ["link.pdf"]


def test_cli_output_into_an_existing_folder(testset, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    path = testset["truetype_simple"][0]
    r = run_cli("edit", str(path), "--find", "Price", "--replace", "Cost", "-o", str(out))
    assert r.returncode == 0, r.stderr
    assert [f.name for f in out.iterdir()] == [path.name]


def test_cli_checks_the_pattern_before_any_file(testset, tmp_path):
    png = tmp_path / "img.png"
    pymupdf.open(str(testset["truetype_simple"][0]))[0].get_pixmap().save(str(png))
    r = run_cli("edit", str(png), str(testset["truetype_simple"][0]), "--find", "(", "--regex",
                "--replace", "x", "-o", str(tmp_path / "out"))
    assert r.returncode == 1 and "invalid regular expression" in r.stderr and "no match" not in r.stderr
    assert not (tmp_path / "out").exists()


def test_escaped_full_width_characters_are_literals():
    assert compile_pattern("\\（\\d+\\）", True).fullmatch("(12)")
    assert compile_pattern("\\\\（", True).fullmatch("\\(")  # an escaped backslash, then the bracket


# The tests below need no test fonts, so they also run on the Windows release
# check, where the search's child process is started differently.


def test_a_runaway_pattern_times_out_instead_of_freezing():
    from reglyph_core.text import regex_worker

    with pytest.raises(regex_worker.RegexTimeout):
        regex_worker.search(r"(a+)+$", 0, ["a" * 40 + "b"], 10, timeout=0.5)
    # the next search gets a fresh worker
    assert regex_worker.search(r"\d+", 0, ["ab 12 cd 3"], 10) == ([(0, [(3, 5)]), (0, [(9, 10)])], False)
    cancelled = iter([False, False, True])
    with pytest.raises(regex_worker.RegexCancelled):
        regex_worker.search(r"(a+)+$", 0, ["a" * 40 + "b"], 10, timeout=30, cancelled=lambda: next(cancelled))


@pytest.fixture
def helv_sess(tmp_path):
    """A session on a one-page PDF in a built-in font."""
    path = tmp_path / "prices.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Total 12.50 and tax 3.50 paid", fontname="helv", fontsize=12)
    page.insert_text((72, 100), "a" * 40 + "b", fontname="helv", fontsize=12)
    doc.save(path)
    doc.close()
    s = EditSession(path, tmp_path / "work")
    yield s
    s.close()


def test_a_session_regex_search_runs_in_the_worker(helv_sess, monkeypatch):
    from reglyph_core.text import regex_worker

    matches, truncated = helv_sess.find(r"(\d+)\.50", regex=True, replacement=r"\1.75")
    assert not truncated
    assert [(m.selection.text, m.replacement) for m in matches] == [("12.50", "12.75"), ("3.50", "3.75")]
    # a runaway pattern is refused with a message, and the session still searches afterwards
    search = regex_worker.search
    monkeypatch.setattr(regex_worker, "search", lambda *a, **k: search(*a, **{**k, "timeout": 0.5}))
    with pytest.raises(SessionError) as e:
        helv_sess.find(r"(a+)+$", regex=True)
    assert e.value.code == "invalid_params" and "too long" in str(e.value)
    assert [m.selection.text for m in helv_sess.find(r"tax \d", regex=True)[0]] == ["tax 3"]


# ---------------------------------------------------------------- RPC


def test_regex_over_rpc(testset, tmp_path):
    from .test_rpc import Client

    path, _ = testset["truetype_simple"]
    c = Client(tmp_path / "cache" / "tiles")
    try:
        c.wait(lambda m: m.get("method") == "core.ready")
        doc = c.call("session.open", path=str(path))["result"]["doc_id"]
        found = c.call("edit.find", doc_id=doc, query=DATE, regex=True, replacement=SWAP)["result"]
        assert found["matches"] and all(m["replacement"] == "A-11072025" for m in found["matches"])
        sels = [m["selection"] for m in found["matches"]]
        texts = [m["replacement"] for m in found["matches"]]
        done = c.call("edit.replace_all", doc_id=doc, selections=sels, text="", texts=texts,
                      dry_run=False)["result"]
        assert all(r["status"] == "ok" and r["text"] == "A-11072025" for r in done["results"])
        bad = c.call("edit.find", doc_id=doc, query="(", regex=True)
        assert "error" in bad and "invalid regular expression" in bad["error"]["message"]
        plain = c.call("edit.find", doc_id=doc, query="(")["result"]  # without regex it is just a character
        assert plain["truncated"] is False
    finally:
        c.close()
