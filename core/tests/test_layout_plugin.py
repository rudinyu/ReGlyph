"""The layout plugin (ADR 0015): the file ReGlyph knows, installed, gives the model;
the macOS app, which carries the model, does not list it."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

from reglyph_core.plugins import Plugins, known_files

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "models" / "PP-DocLayout_plus-L.onnx"
pytestmark = pytest.mark.skipif(not MODEL.is_file(), reason="run tools/convert_models/convert.py first")


def _builder():
    spec = importlib.util.spec_from_file_location("build_plugin", ROOT / "tools" / "build_plugin.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def package(tmp_path_factory):
    _manifest, data = _builder().build("layout")
    f = tmp_path_factory.mktemp("plugin") / "ReGlyph-layout.rgplugin"
    f.write_bytes(data)
    return f


def test_the_file_is_the_one_reglyph_knows(package):
    """Fails after a change to the plugin or a new conversion of the model: raise its
    version if it was released, then uv run --project core python tools/build_plugin.py layout --write"""
    manifest = json.loads(zipfile.ZipFile(package).read("plugin.json"))
    assert hashlib.sha256(package.read_bytes()).hexdigest() == known_files()["layout"][manifest["version"]]
    names = zipfile.ZipFile(package).namelist()
    assert "reglyph_layout/PP-DocLayout_plus-L.onnx" in names and "reglyph_layout/layout.json" in names
    assert "Apache License" in zipfile.ZipFile(package).read("LICENSES.txt").decode()


def test_installed_it_gives_the_model_where_the_app_has_none(package, tmp_path, monkeypatch):
    from reglyph_core.ocr.layout import find_layout

    empty = tmp_path / "models"
    empty.mkdir()
    monkeypatch.setenv("REGLYPH_MODEL_DIR", str(empty))  # as on Windows: no model in the app
    p = Plugins(tmp_path / "plugins")
    assert [x["name"] for x in p.listing()] == ["formula", "layout"]
    assert p.install(package) == "layout"
    plugin = p.get("layout")
    assert plugin is not None and find_layout() is None
    assert find_layout(Path(plugin.model_dir)) is not None


def test_the_app_with_the_model_lists_it_as_built_in(tmp_path, monkeypatch):
    monkeypatch.setenv("REGLYPH_MODEL_DIR", str(ROOT / "models"))  # as on macOS
    got = {x["name"]: x for x in Plugins(tmp_path / "plugins").listing()}
    assert list(got) == ["formula", "layout"]
    assert got["layout"]["built_in"] and got["layout"]["available"] and not got["layout"]["installed"]
    assert not got["layout"]["file"]  # nothing to download
    assert not got["formula"].get("built_in")
