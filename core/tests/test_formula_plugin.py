"""Formulas of mathematics, physics and chemistry, set by a plugin (ADR 0010)."""

from __future__ import annotations

import json

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core import plugins as plugin_module
from reglyph_core.fonts.index import FontIndex, bundled_font_dir
from reglyph_core.plugins import FormulaError, Plugins
from reglyph_core.plugins.formula import chem, simple
from reglyph_core.session.edit_session import EditSession, SessionError

needs_fonts = pytest.mark.skipif(not any(bundled_font_dir().glob("*.otf")), reason="bundled fonts not fetched")


@pytest.fixture(scope="module")
def engine():
    p = Plugins()
    e = p.get("formula")
    assert e is not None, p.listing()
    return e


@pytest.mark.parametrize("typed, latex", [
    ("(-b ± sqrt(b^2-4ac))/(2a)", r"\frac{- b \pm \sqrt{b^{2} - 4 a c}}{2 a}"),
    ("int_0^inf e^(-x^2) dx", r"\int_{0}^{\infty} e^{- x^{2}} \,dx"),
    ("sum from n=1 to 10 n^2", r"\sum_{n = 1}^{10} n^{2}"),
    ("lim_(x->0) sin x/x = 1", r"\lim_{x \to 0} \frac{\sin x}{x} = 1"),
    ("vec F = m vec a", r"\vec{F} = m \vec{a}"),
    ("E = 1/2 mv^2", r"E = \frac{1}{2} m v^{2}"),
    ("dy/dx", r"\frac{dy}{dx}"),
    ("x² + a₁", r"x^{2} + a_{1}"),
    ("[[a,b],[c,d]]", r"\begin{pmatrix}a & b \\ c & d\end{pmatrix}"),
    ("f(x)", r"f \left( x \right)"),
    ("10^-3", "10^{-3}"),
    ("速度 = 距離/時間", r"\text{速度} = \frac{\text{距離}}{\text{時間}}"),
    (r"\frac{1}{2}", r"\frac{1}{2}"),  # LaTeX already
])
def test_the_simple_way_becomes_latex(engine, typed, latex):
    assert simple.to_latex(typed) == latex
    assert engine.draw(typed, "simple").paths


@pytest.mark.parametrize("source, plain", [
    ("2H2 + O2 -> 2H2O", "2 H2 + O2 → 2 H2O"),
    ("Zn(s) -> Zn^2+ + 2e-", "Zn (s) → Zn2+ + 2 e−"),
    ("SO4^2-", "SO42−"),
    ("N2 + 3H2 <=> 2NH3", "N2 + 3 H2 ⇌ 2 NH3"),
    ("H⁺ + OH⁻ → H₂O", "H+ + OH− → H2O"),
    ("CuSO4*5H2O", "CuSO4·5 H2O"),
    ("[Fe(CN)6]^3-", "[Fe(CN)6]3−"),
    ("CaCO3 v", "CaCO3↓"),
])
def test_chemistry(engine, source, plain):
    assert engine.draw(source, "chem").text == plain


def test_what_is_raised_and_lowered_in_chemistry():
    assert chem.ce("SO4^2-") == r"\mathrm {S}\mathrm {O}_{4}{}^{2-}"
    assert chem.ce("2H2O").startswith(r"2\,\mathrm {H}_{2}")
    assert chem.ce("^{227}_{90}Th+") == r"{}_{90}^{227}\mathrm {Th}{}^{+}"
    assert r"\xrightarrow" in chem.ce(r"A ->[\Delta] B")


@pytest.mark.parametrize("source, latex", [
    ("9.8 m/s2", r"9.8\,\mathrm {m}/\mathrm {s}^{2}"),
    ("1.2e3 kg m^-3", r"1.2\times 10^{3}\,\mathrm {kg}\,\mathrm {m}^{-3}"),
    ("25 °C", r"25{}^\circ \mathrm {C}"),
])
def test_units(engine, source, latex):
    assert chem.pu(source) == latex
    assert engine.draw(r"g=\pu{%s}" % source, "math").paths


@pytest.mark.parametrize("read, draft", [
    ("Zn (s) → Zn2+ + 2e − 1", "Zn(s) -> Zn^2+ + 2e^{-1}"),
    ("Cu2+ (aq) + 2e− →Cu (s)", "Cu^2+(aq) + 2e- -> Cu(s)"),
    ("SO42-", "SO4^2-"), ("NH4+ + OH-", "NH4^+ + OH^-"), ("[Fe(CN)6]3-", "[Fe(CN)6]^3-"),
    ("2H2 + O2 → 2H2O", "2H2 + O2 -> 2H2O"),
])
def test_drafts_of_what_ocr_read(engine, read, draft):
    assert chem.guess(read) == draft
    assert engine.draw(draft, "chem").paths


def test_letters_the_math_font_lacks_come_from_the_shipped_one(engine):
    if not (bundled_font_dir() / "NotoSerifCJKtc-Regular.otf").is_file():
        pytest.skip("bundled fonts not fetched")
    assert len(engine.draw(r"\frac{距離}{\text{時間}}", "math").paths) == 5
    with pytest.raises(FormulaError, match="no font has"):
        engine.draw("x\U0001f600", "math")


@pytest.mark.parametrize("notation, source", [
    ("math", ""), ("math", r"\foo{x}"), ("math", r"\frac{1}"), ("math", "x^"), ("math", "a_b_c"), ("math", "a & b"),
    ("math", r"\left(x"), ("math", "{" * 500 + "}" * 500), ("math", "{x"), ("math", "a+" * 3000), ("math", r"\begin{matrix}a"),
    ("simple", "(a"), ("simple", "a)"), ("simple", "/2"), ("simple", "sqrt"), ("simple", '"a'), ("simple", "(" * 300 + ")" * 300),
    ("simple", "a^2^3"), ("simple", "[[a,b]"), ("simple", "from"),
    ("chem", "H2O @"), ("chem", "(OH"), ("chem", " "), ("chem", "A_"),
])
def test_what_cannot_be_read_is_refused_with_a_reason(engine, notation, source):
    with pytest.raises(FormulaError) as e:
        engine.draw(source, notation)
    assert 5 < len(str(e.value)) < 120


def test_a_plugin_can_be_off_or_broken_and_the_rest_goes_on(tmp_path, monkeypatch):
    p = Plugins(tmp_path / "plugins.json")
    assert p.enabled("formula") and p.get("formula") is not None
    p.set_enabled("formula", False)
    assert p.get("formula") is None and Plugins(tmp_path / "plugins.json").get("formula") is None
    p.set_enabled("formula", True)
    assert Plugins(tmp_path / "plugins.json").enabled("formula")
    with pytest.raises(KeyError):
        p.set_enabled("os", True)
    for damaged in ("{", "[]", '{"off": 3}', '{"off": [3, null]}'):
        (tmp_path / "plugins.json").write_text(damaged)
        assert p.enabled("formula")
    monkeypatch.setitem(plugin_module.MODULES, "formula", "reglyph_core.plugins.not_there")
    q = Plugins()
    assert q.get("formula") is None
    assert q.listing()[0]["available"] is False and "not_there" in q.listing()[0]["reason"]


# ---------------------------------------------------------------- on a page


@pytest.fixture(scope="module")
def fonts(tmp_path_factory):
    idx = FontIndex(tmp_path_factory.mktemp("idx") / "f.sqlite", [bundled_font_dir()])
    idx.rebuild()
    return idx


def _page_with_pictures(path):
    """A native page as Word writes it: a picture of one formula with a blank over it, and a taller picture."""
    d = pymupdf.open()
    p = d.new_page(width=500, height=400)
    p.insert_text((50, 60), "The zinc is oxidised:", fontsize=12)
    for r, shape in ((pymupdf.Rect(50, 80, 200, 98), (54, 450, 3)), (pymupdf.Rect(50, 200, 250, 350), (450, 600, 3))):
        img = np.full(shape, 255, np.uint8)
        cv2.putText(img, "Zn - Zn2+ + 2e", (6, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
        p.insert_image(r, stream=cv2.imencode(".png", img)[1].tobytes())
    p.insert_text((50, 95), " ", fontsize=14)
    d.save(path)
    return path


@pytest.fixture
def session(tmp_path, fonts):
    s = EditSession(_page_with_pictures(tmp_path / "a.pdf"), tmp_path / "work", font_index=fonts,
                    plugins=Plugins(tmp_path / "plugins.json"))
    yield s
    s.close()


def _line(x0, y0, x1, y1):
    return [[x0, 400 - y0], [x1, 400 - y0], [x1, 400 - y1], [x0, 400 - y1]]


def _shot(doc):
    return doc[0].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False).samples


@needs_fonts
@pytest.mark.parametrize("notation, source, found", [
    ("simple", "E = mc^2", "E = mc^2"), ("math", r"\frac{a}{b}", "a/b"), ("chem", "H2O", "H2O")])
def test_a_formula_is_added_as_shapes_and_can_be_found(session, tmp_path, notation, source, found):
    box = {"x": 300, "y": 300, "size": 20, "formula": notation, "color": [1, 0, 0]}
    v = session.insert_preview(0, box, source, 2.0, tmp_path / "p")
    assert v["status"] == "ok" and v["latex"] and not v["off_page"]
    assert (tmp_path / "p").is_dir() and v["formula_file"] != v["file"]
    r, _ = session.insert_commit(0, box, source)
    assert r["status"] == "ok"
    session.save_as(tmp_path / "o.pdf")
    assert session.verify_saved(tmp_path / "o.pdf")["ok"]
    with pymupdf.open(tmp_path / "o.pdf") as d:
        assert found in d[0].get_text()
        px = np.frombuffer(d[0].get_pixmap(clip=pymupdf.Rect(298, 70, 420, 115)).samples, np.uint8).reshape(-1, 3)
        assert (px[:, 0] > 200).all() and (px[:, 1] < 60).any()  # red on white


@needs_fonts
def test_a_formula_beyond_the_page_is_said_to_be(session, tmp_path):
    v = session.insert_preview(0, {"x": 480, "y": 300, "size": 20, "formula": "math"}, "a+b+c", 2.0, tmp_path / "p")
    assert v["off_page"]


@needs_fonts
def test_a_picture_of_a_formula_gives_way_to_the_formula(session, tmp_path):
    before = _shot(session.doc)
    f = session.formula_for_picture(0, _line(52, 81, 198, 97), "Zn → Zn2+ + 2e-")
    assert f["text"] == "Zn -> Zn^2+ + 2e-" and f["box"]["formula"] == "chem" and f["box"]["hide"]
    v = session.insert_preview(0, f["box"], f["text"], 2.0, tmp_path / "p")
    assert v["status"] == "ok"
    assert _shot(session.doc) == before  # looking at it changes nothing
    r, _ = session.insert_commit(0, f["box"], f["text"])
    assert len(session.doc[0].get_image_info()) == 1  # the other picture stays
    # changed again, and the picture still gives way
    session.insert_commit(0, f["box"], "Zn -> Zn^2+", edit_id=r["edit_id"])
    assert len(session.doc[0].get_image_info()) == 1
    out = session.save_as(tmp_path / "o.pdf")
    assert not out["conflicts"] and session.verify_saved(tmp_path / "o.pdf")["ok"]
    project = session.save_project(tmp_path / "p.reglyph")
    session.undo(), session.undo()
    assert _shot(session.doc) == before
    _m, records = EditSession.read_project(project)
    session.load_records(records)
    assert len(session.doc[0].get_image_info()) == 1


@needs_fonts
def test_only_a_picture_of_one_formula_is_replaced(session):
    with pytest.raises(SessionError, match="single formula"):
        session.formula_for_picture(0, _line(52, 205, 240, 225), "Zn")
    with pytest.raises(SessionError):
        session.formula_for_picture(0, _line(300, 20, 400, 40), "Zn")


@needs_fonts
def test_without_the_plugin_a_formula_waits(session, tmp_path):
    box = {"x": 300, "y": 300, "size": 20, "formula": "math"}
    k = session.insert_commit(0, box, "a+b")[0]["edit_id"]
    session.plugins.set_enabled("formula", False)
    assert session.insert_preview(0, box, "c", 2.0, tmp_path / "p")["status"] == "no_plugin"
    session.insert_commit(0, {"x": 300, "y": 200, "size": 12}, "plain text")
    assert session.statuses[k] == "no_plugin" and "plain text" in session.doc[0].get_text()
    assert session.save_as(tmp_path / "o.pdf")["conflicts"] == [k]  # said, not lost silently
    session.plugins.set_enabled("formula", True)
    session.undo()
    assert session.statuses[k] == "ok"


def test_records_with_an_unknown_notation_are_refused(tmp_path):
    from reglyph_core.document.pdf.added_text import AddedText

    for bad in ({"formula": "tex"}, {"hide": 0}, {"hide": "x"}):
        with pytest.raises(ValueError):
            AddedText.of({"x": 1, "y": 1, "size": 10, **bad})
    assert json.loads(json.dumps(AddedText.of({"x": 1, "y": 1, "size": 10}).plain()))["formula"] == ""
