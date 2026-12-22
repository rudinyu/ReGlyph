from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GEN = REPO / "tools" / "gen_testset" / "gen_spike_a.py"


def _load_gen():
    spec = importlib.util.spec_from_file_location("gen_spike_a", GEN)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses need the module registered
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="session")
def testset(tmp_path_factory) -> dict[str, tuple[Path, dict]]:
    gen = _load_gen()
    font_dir = Path(gen.DEFAULT_FONT_DIR)
    needed = ["TW-Sung-98_1.ttf", "SourceHanSansTC-Regular.otf", "SourceHanSansSC-Regular.otf"]
    missing = [f for f in needed if not (font_dir / f).exists()]
    if missing:
        pytest.skip(f"test fonts not installed in {font_dir}: {missing} (set REGLYPH_TEST_FONT_DIR)")
    out = tmp_path_factory.mktemp("spike_a")
    pdfs = gen.generate(out, font_dir)
    return {k: (p, json.loads(p.with_suffix(".json").read_text("utf-8"))) for k, p in pdfs.items()}


def char_point(ann: dict, page: int, line_text: str, ch: str, nth: int = 0) -> tuple[float, float]:
    """User-space point at the centre of the nth occurrence of ch in a line."""
    line = next(ln for ln in ann["pages"][page]["lines"] if ln["text"] == line_text)
    idx = [i for i, c in enumerate(line["text"]) if c == ch][nth]
    q = line["chars"][idx]["quad"]
    return (q[0][0] + q[1][0]) / 2, line["y"] + 0.3 * line["size"]


def pytest_configure(config):
    """No test, nor any core or command line a test starts, may touch the cache of the ReGlyph
    the user is running: a core that started on it cleared the scratch files of documents
    open in the app ("no such file … work/w…_7.pdf")."""
    import os
    import tempfile

    if not os.environ.get("REGLYPH_CACHE_DIR"):
        os.environ["REGLYPH_CACHE_DIR"] = str(Path(tempfile.mkdtemp(prefix="reglyph-test-cache-")) / "tiles")
