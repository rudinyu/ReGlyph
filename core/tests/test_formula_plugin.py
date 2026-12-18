"""The formula plugin: its file, installing it, and the formulas it sets (ADR 0010)."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from reglyph_core.fonts.index import FontIndex, bundled_font_dir
from reglyph_core.plugins import FormulaError, PluginError, Plugins
from reglyph_core.session.edit_session import EditSession, SessionError

needs_fonts = pytest.mark.skipif(not any(bundled_font_dir().glob("*.otf")), reason="bundled fonts not fetched")


ROOT = Path(__file__).resolve().parents[2]


def _builder():
    spec = importlib.util.spec_from_file_location("build_plugin", ROOT / "tools" / "build_plugin.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def package(tmp_path_factory):
    """The plugin's file, as it is published."""
    _manifest, data = _builder().build("formula")
    f = tmp_path_factory.mktemp("plugin") / "ReGlyph-formula.rgplugin"
    f.write_bytes(data)
    return f


@pytest.fixture(scope="module")
def installed(package, tmp_path_factory):
    p = Plugins(tmp_path_factory.mktemp("plugins"))
    assert p.install(package) == "formula"
    assert p.get("formula") is not None, p.listing()
    return p


@pytest.fixture(scope="module")
def engine(installed):
    return installed.get("formula")


@pytest.fixture
def chem(engine):
    return sys.modules["reglyph_formula.chem"]


@pytest.fixture
def simple(engine):
    return sys.modules["reglyph_formula.simple"]


# ---------------------------------------------------------------- the file


def test_the_file_is_the_one_reglyph_knows(package):
    """Fails after a change to the plugin: raise its version if it was released, then
    uv run --project core python tools/build_plugin.py formula --write"""
    import hashlib

    from reglyph_core.plugins import known_files

    manifest = json.loads(zipfile.ZipFile(package).read("plugin.json"))
    assert hashlib.sha256(package.read_bytes()).hexdigest() == known_files()["formula"][manifest["version"]]
    assert _builder().build("formula")[1] == package.read_bytes()  # the same each time


def test_the_file_holds_what_it_needs_and_its_licences(package):
    with zipfile.ZipFile(package) as z:
        names = z.namelist()
        text = z.read("LICENSES.txt").decode()
    assert {"README.txt", "plugin.json", "ziamath/fonts/STIXTwoMath-Regular.ttf", "latex2mathml/converter.py"} <= set(names)
    assert not [n for n in names if n.startswith(("/", "..")) or "__pycache__" in n]
    for part in ("ziamath", "ziafont", "latex2mathml", "STIX Two Math", "Permission is hereby granted", "SIL OPEN FONT LICENSE"):
        assert part in text


def test_installing_removing_and_installing_again(package, tmp_path):
    p = Plugins(tmp_path / "plugins")
    before = p.listing()[0]
    assert not before["installed"] and not before["available"] and before["file"].endswith(".rgplugin")
    assert p.get("formula") is None
    p.install(package)
    now = p.listing()[0]
    assert now["installed"] and now["available"] and now["version"] and not now["reason"]
    assert before["ui"] is None and not before["languages"]
    assert {"zh-TW", "zh-CN", "en-US"} <= set(now["languages"])
    assert Plugins(tmp_path / "plugins").get("formula") is not None  # there after a restart
    p.set_enabled("formula", False)
    p.install(package)  # installing turns it on
    assert p.get("formula") is not None
    p.remove("formula")
    assert p.get("formula") is None and not p.listing()[0]["installed"]
    assert [f.name for f in (tmp_path / "plugins").iterdir()] == ["settings.json"]
    p.install(package)
    assert p.get("formula").draw("x", "math").paths


@pytest.mark.skipif(sys.platform == "win32", reason="makes symbolic links; the release check installs it on Windows")
def test_it_needs_nothing_that_only_the_development_environment_has(package, tmp_path):
    """Its packages are installed here too, but not in the packaged app."""
    import subprocess

    import pymupdf

    own = json.loads(zipfile.ZipFile(package).read("plugin.json"))["packages"]
    site = tmp_path / "site"
    site.mkdir()
    for f in Path(pymupdf.__file__).parents[1].iterdir():
        if f.suffix != ".pth" and not f.name.startswith(tuple(own)):
            (site / f.name).symlink_to(f)
    code = f"""
import importlib.util, sys
from pathlib import Path
from reglyph_core.plugins import Plugins
assert not any(importlib.util.find_spec(m) for m in {own!r})
p = Plugins(Path({str(tmp_path / "plugins")!r}))
p.install(Path({str(package)!r}))
e = p.get("formula")
assert e, p.listing()[0]["reason"]
for x in p.listing()[0]["ui"]["examples"]:
    assert e.draw(x["text"].replace("{{words}}", "速度 = 距離/時間"), x["notation"]).paths
"""
    env = {"PYTHONPATH": f"{site}:{ROOT / 'core' / 'src'}", "PYTHONUTF8": "1"}
    r = subprocess.run([sys.executable, "-S", "-c", code], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _zip(**files) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files.items():
            z.writestr(k.replace("__", "."), v)
    return buf.getvalue()


def test_only_files_that_were_published_are_taken(package, tmp_path):
    p = Plugins(tmp_path / "plugins")
    good = package.read_bytes()
    evil = "raise SystemExit('this ran')"
    cases = {
        "not a ReGlyph plugin": [b"", b"hello", _zip(a="b"), _zip(plugin__json="[]"), _zip(plugin__json='{"name": "other"}')],
        "is version 99.0.0, but this version of ReGlyph takes version 1.0.0": [_zip(plugin__json='{"name": "formula", "version": "99.0.0", "module": "evil"}', evil__py=evil)],
        "changed or damaged": [good[:-1], good + b"x", good.replace(b"def draw(", b"def drew(", 1),
                               _zip(plugin__json='{"name": "formula", "version": "1.0.0", "module": "evil"}', evil__py=evil)],
    }
    for why, files in cases.items():
        for k, data in enumerate(files):
            f = tmp_path / f"{k}.rgplugin"
            f.write_bytes(data)
            with pytest.raises(PluginError, match=why):
                p.install(f)
    f = tmp_path / "odd.rgplugin"
    f.write_bytes(_zip(plugin__json='{"name": "formula", "version": "<b>x</b>"}'))
    with pytest.raises(PluginError, match="made for another version"):
        p.install(f)  # a version that is not a version is not repeated
    with pytest.raises(PluginError, match="cannot be read"):
        p.install(tmp_path / "nowhere.rgplugin")
    assert not p.installed("formula") and not (tmp_path / "plugins").exists()


def test_files_changed_after_installing_are_not_run(package, tmp_path):
    p = Plugins(tmp_path / "plugins")
    p.install(package)
    home, = (tmp_path / "plugins").glob("formula-*")
    (home / "reglyph_formula" / "__init__.py").write_text("raise SystemExit('this ran')")
    (home / "ziamath" / "tex.py").unlink()
    assert Plugins(tmp_path / "plugins").get("formula").draw("x^2", "math").paths  # put back as packed
    f = tmp_path / "plugins" / "formula.rgplugin"
    f.write_bytes(f.read_bytes()[:-1])
    q = Plugins(tmp_path / "plugins")
    assert q.get("formula") is None and "changed or damaged" in q.listing()[0]["reason"]


def test_the_buttons_and_examples_it_shows_can_be_drawn(installed):
    row, e = installed.listing()[0], installed.get("formula")
    for x in row["ui"]["examples"]:
        for lang in row["languages"].values():
            assert e.draw(x["text"].replace("{words}", lang["texts"]["words"]), x["notation"]).paths
    for n in row["ui"]["notations"]:
        for key in (k for r in n["keys"] for k in r):
            typed = key["types"].replace("|", "x").replace("()", "(2)").replace("{}", "{2}").replace("[[x,],[,]]", "[[x,1],[2,3]]")
            # a key is typed beside or between other things
            assert e.draw(f"A{typed}B" if n["id"] != "chem" or key["label"] != "²²⁷₉₀X" else typed + "Th", n["id"]).paths, key


# ---------------------------------------------------------------- formulas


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
def test_the_simple_way_becomes_latex(engine, simple, typed, latex):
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


def test_what_is_raised_and_lowered_in_chemistry(chem):
    assert chem.ce("SO4^2-") == r"\mathrm {S}\mathrm {O}_{4}{}^{2-}"
    assert chem.ce("2H2O").startswith(r"2\,\mathrm {H}_{2}")
    assert chem.ce("^{227}_{90}Th+") == r"{}_{90}^{227}\mathrm {Th}{}^{+}"
    assert r"\xrightarrow" in chem.ce(r"A ->[\Delta] B")


@pytest.mark.parametrize("source, latex", [
    ("9.8 m/s2", r"9.8\,\mathrm {m}/\mathrm {s}^{2}"),
    ("1.2e3 kg m^-3", r"1.2\times 10^{3}\,\mathrm {kg}\,\mathrm {m}^{-3}"),
    ("25 °C", r"25{}^\circ \mathrm {C}"),
])
def test_units(engine, chem, source, latex):
    assert chem.pu(source) == latex
    assert engine.draw(r"g=\pu{%s}" % source, "math").paths


@pytest.mark.parametrize("read, draft", [
    ("Zn (s) → Zn2+ + 2e − 1", "Zn(s) -> Zn^2+ + 2e^{-1}"),
    ("Cu2+ (aq) + 2e− →Cu (s)", "Cu^2+(aq) + 2e- -> Cu(s)"),
    ("SO42-", "SO4^2-"), ("NH4+ + OH-", "NH4^+ + OH^-"), ("[Fe(CN)6]3-", "[Fe(CN)6]^3-"),
    ("2H2 + O2 → 2H2O", "2H2 + O2 -> 2H2O"),
])
def test_drafts_of_what_ocr_read(engine, chem, read, draft):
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


def test_a_plugin_can_be_off_and_the_rest_goes_on(package, tmp_path):
    p = Plugins(tmp_path)
    p.install(package)
    assert p.enabled("formula") and p.get("formula") is not None
    p.set_enabled("formula", False)
    assert p.get("formula") is None and Plugins(tmp_path).get("formula") is None
    p.set_enabled("formula", True)
    assert Plugins(tmp_path).enabled("formula")
    with pytest.raises(KeyError):
        p.set_enabled("os", True)
    for damaged in ("{", "[]", '{"off": 3}', '{"off": [3, null]}'):
        (tmp_path / "settings.json").write_text(damaged)
        assert p.enabled("formula")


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
def session(tmp_path, fonts, package):
    plugins = Plugins(tmp_path / "plugins")
    plugins.install(package)
    s = EditSession(_page_with_pictures(tmp_path / "a.pdf"), tmp_path / "work", font_index=fonts, plugins=plugins)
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


def test_it_says_which_version_is_installed_and_which_to_download(package, tmp_path):
    p = Plugins(tmp_path / "plugins")
    row = p.listing()[0]
    assert (row["version"], row["latest"], row["file"]) == ("", "1.0.0", "ReGlyph-formula-1.0.0.rgplugin")
    p.install(package)
    row = p.listing()[0]
    assert (row["version"], row["latest"]) == ("1.0.0", "1.0.0")
