"""Files under folders with Chinese characters (a Chinese Windows user name puts
them in ReGlyph's own data folder). On Windows OpenCV and FreeType open files
through the ANSI code page and fail on such paths; these pass everywhere only
because the core never hands them such a path."""

from __future__ import annotations

import shutil

import cv2
import numpy as np
import pytest

from reglyph_core.files import ft_face, imwrite
from reglyph_core.fonts.index import bundled_font_dir

FONT = bundled_font_dir() / "LiberationSans-Regular.ttf"


@pytest.fixture
def chinese(tmp_path):
    d = tmp_path / "王小明 資料"
    d.mkdir()
    return d


def _read(path):
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)


def test_images_are_written_under_any_folder(chinese):
    img = np.zeros((40, 60, 3), np.uint8)
    img[10:30, 20:40] = (30, 120, 220)
    for ext in (".png", ".tif", ".bmp", ".webp"):
        f = chinese / f"預覽{ext}"
        assert imwrite(f, img), ext
        back = _read(f)
        assert back is not None and back.shape == img.shape, ext
        if ext != ".webp":  # lossy
            assert np.array_equal(back, img), ext
    assert not imwrite(chinese / "x.unknown", img)


@pytest.mark.skipif(not FONT.exists(), reason="bundled fonts not fetched")
def test_fonts_open_from_any_folder(chinese):
    from reglyph_core.fonts import raster
    from reglyph_core.render import text_renderer

    f = chinese / "字型.ttf"
    shutil.copyfile(FONT, f)
    face = ft_face(str(f))
    assert face.family_name == b"Liberation Sans" and face.get_char_index(ord("A")) > 0
    for opened in (raster._ft(str(f), 0), text_renderer._ft_face(str(f), 0)):
        opened.set_char_size(32 * 64)
        opened.load_char("A")
        assert opened.glyph.metrics.width > 0


def test_an_image_is_saved_as_tiff_under_any_folder(chinese, tmp_path):
    from reglyph_core.session.edit_session import EditSession

    src = chinese / "掃描.png"
    page = np.full((300, 400, 3), 240, np.uint8)
    cv2.putText(page, "2026", (60, 160), cv2.FONT_HERSHEY_SIMPLEX, 2, (20, 20, 20), 4)
    assert imwrite(src, page)
    s = EditSession(src, chinese / "工作")
    try:
        for ext in (".tif", ".bmp", ".webp"):
            out = chinese / f"另存{ext}"
            s.save_as(out)
            back = _read(out)
            assert back is not None and back.shape[:2] == page.shape[:2], ext
    finally:
        s.close()
