"""The table cells of a scan (ADR 0023), and new text that stays in them."""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from reglyph_core.document.image_cells import _divided, _hats, cut_lines, image_cells, true_unit
from reglyph_core.ocr.models import find_models
from reglyph_core.render.raster_edit import params_to_dict
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render
from reglyph_core.session.edit_session import EditSession

from .test_raster_phase6 import client, ok  # noqa: F401  (client: fixture)

SANS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts")) / "SourceHanSansTC-Regular.otf"
needs_font = pytest.mark.skipif(not SANS.exists(), reason="test fonts missing")
DPI = 200
XS, YS = (200, 600, 1000, 1400), (300, 370, 440, 510)


def page(xs=XS, ys=YS, width=3, dots=0, ink=30, high=2339):
    img = np.full((high, 1654, 3), 245, np.uint8)
    for a, b in [((x, ys[0]), (x, ys[-1])) for x in xs] + [((xs[0], y), (xs[-1], y)) for y in ys]:
        if not dots:
            cv2.line(img, a, b, (ink,) * 3, width)
            continue
        n = int(np.hypot(b[0] - a[0], b[1] - a[1]) // (2 * dots))
        for k in range(n):
            s, t = 2 * k * dots, (2 * k + 1) * dots - 1
            p, q = ((a[0] + s, a[1]), (a[0] + t, a[1])) if a[1] == b[1] else ((a[0], a[1] + s), (a[0], a[1] + t))
            cv2.line(img, p, q, (ink,) * 3, width)
    return img


def turned(img, degrees):
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), degrees, 1)
    return cv2.warpAffine(img, m, (w, h), borderValue=(245,) * 3), m


def where(cells, sure=True):
    """Column and row of the cells' middles."""
    out = []
    for c in cells:
        if c.sure == sure:
            x, y = np.mean(c.quad, axis=0)
            out.append((int(np.searchsorted(XS, x)), int(np.searchsorted(YS, y))))
    return sorted(out)


ALL = [(c, r) for c in (1, 2, 3) for r in (1, 2, 3)]


# ---------------------------------------------------------------- finding them


@pytest.mark.parametrize("tilt", [0, 1.2])
def test_each_box_of_a_ruled_table_is_a_cell(tilt):
    img, m = turned(page(), tilt)
    cells = [c for c in image_cells(img, DPI) if c.sure]
    assert len(cells) == 9
    middles = np.array([np.mean(c.quad, axis=0) for c in cells])
    want = [m @ ((a + b) / 2, (c + d) / 2, 1) for a, b in zip(XS, XS[1:]) for c, d in zip(YS, YS[1:])]
    assert all(np.hypot(*(middles - w).T).min() < 4 for w in want)


def test_a_dotted_table_is_not_certain():
    cells = image_cells(page(dots=9), DPI)
    assert where(cells) == []
    assert all(c.why for c in cells)


def test_a_faint_rule_through_a_cell_is_noticed_and_a_character_is_not():
    level = np.full((200, 500), 245, np.uint8)
    cv2.rectangle(level, (50, 50), (450, 120), 200, 1)
    box, unit = (50, 50, 450, 120), DPI / 72
    level[70:100, 150:152] = 60  # the stroke of a 1
    assert not _divided(_hats(level, unit), box, unit)
    level[51:120, 250] = 215
    assert _divided(_hats(level, unit), box, unit)


def test_the_bars_of_a_chart_make_its_grid_no_table():
    img = page(ys=(300, 400, 500, 600), width=2)
    for k, high in enumerate((250, 120, 190, 80)):
        cv2.rectangle(img, (260 + 270 * k, 600 - high), (380 + 270 * k, 600), (120,) * 3, -1)
    assert not [c for c in image_cells(img, DPI) if c.sure]


def test_an_image_that_tells_no_resolution_is_taken_for_a_page():
    assert true_unit(3508, 1.0) == pytest.approx(300 / 72, abs=0.01)
    assert true_unit(842, 2.0) == 2.0


# ---------------------------------------------------------------- lines over two cells


def line(x0, x1, y=335, h=30):
    return np.array([[x0, y - h / 2], [x1, y - h / 2], [x1, y + h / 2], [x0, y + h / 2]], np.float32)


def test_a_line_over_two_cells_is_cut_at_the_rule():
    cells = image_cells(page(), DPI)
    a, b = cut_lines([line(420, 800)], cells, DPI / 72)
    assert a[0][0] == 420 and b[1][0] == 800
    assert a[1][0] < XS[1] - 1 and b[0][0] > XS[1] + 1 and b[0][0] - a[1][0] < 6


def test_lines_in_one_cell_and_beside_the_table_stay_whole():
    cells = image_cells(page(), DPI)
    lines = [line(220, 590), line(100, 1500, y=700), line(214, 596)]
    assert all(a is b for a, b in zip(cut_lines(lines, cells, DPI / 72), lines))


def test_a_number_with_a_box_for_each_digit_stays_whole():
    xs = tuple(range(200, 561, 40))
    cells = image_cells(page(xs=xs, ys=(300, 350)), DPI)
    assert sum(c.sure for c in cells) == 9
    assert len(cut_lines([line(205, 555, y=325)], cells, DPI / 72)) == 1


# ---------------------------------------------------------------- text that grows


def scan(tmp_path, text="12,345", at=(230, 350), size=36, **kw):
    """A session of a page with the text in its table, and the record of an edit of it."""
    p = RenderParams(FaceRef(str(SANS)), size, color=(20, 20, 20), blur_sigma=0.4)
    r = render(text, p)
    f = tmp_path / "scan.png"
    cv2.imwrite(str(f), composite(page(**kw), r, p, at))
    ends = [at[0] + x for x in (*r.char_x[:len(text)], r.advance)]
    top, bottom = at[1] - 0.85 * size, at[1] + 0.15 * size
    rec = {"quad": [[ends[0], top], [ends[-1], top], [ends[-1], bottom], [ends[0], bottom]],
           "chars": [[c, [ends[i], top, ends[i + 1], bottom], 0.99] for i, c in enumerate(text)],
           "params": params_to_dict(p), "origin": list(at), "span": True, "fine": True, "bank": True}
    return EditSession(f, tmp_path / "work"), rec


def outside(before, after, cell):
    """Pixels changed outside a cell (column, row)."""
    d = np.abs(before.astype(int) - after.astype(int)).max(axis=2)
    d[YS[cell[1] - 1]:YS[cell[1]] + 1, XS[cell[0] - 1]:XS[cell[0]] + 1] = 0
    return int((d > 0).sum())


@needs_font
def test_longer_text_stays_in_its_cell_or_is_not_applied(tmp_path):
    s, rec = scan(tmp_path)
    before = s.page_image(0).pixels.copy()
    r = s.raster_preview(0, rec, "12,345", "12,345 12,345 12,345 12,345", "align_left", False, tmp_path / "pv")
    assert r["status"] == "overflow" and r["in_cell"] and "table cell" in r["detail"]
    done, _ = s.raster_commit(0, rec, "12,345", "12,345 12,345 12,345 12,345", "align_left", False)
    assert done["status"] == "overflow" and not s.records
    r = s.raster_preview(0, rec, "12,345", "12,345 12,345", "align_left", False, tmp_path / "pv")
    assert r["status"] == "ok" and not r["in_cell"]
    done, _ = s.raster_commit(0, rec, "12,345", "12,345 12,345", "align_left", False)
    assert done["status"] == "ok"
    after = s.page_image(0).pixels
    assert (after != before).any() and outside(before, after, (1, 1)) == 0
    s.close()


@needs_font
def test_the_user_can_let_it_go_over(tmp_path):
    s, rec = scan(tmp_path)
    done, _ = s.raster_commit(0, rec, "12,345", "12,345 12,345 12,345 12,345", "align_left", True)
    assert done["status"] == "ok"
    s.close()


@needs_font
def test_without_a_cell_only_what_stands_there_is_in_the_way(tmp_path):
    s, rec = scan(tmp_path, xs=(1500, 1600), ys=(1500, 1600))
    r = s.raster_preview(0, rec, "12,345", "12,345 12,345 12,345 12,345", "align_left", False, tmp_path / "pv")
    assert r["status"] == "ok" and not r["in_cell"]
    s.close()


@needs_font
def test_a_number_at_the_right_grows_to_the_left_up_to_the_side(tmp_path):
    s, rec = scan(tmp_path, at=(470, 350))
    r = s.raster_preview(0, rec, "12,345", "9,912,345", None, False, tmp_path / "pv")
    assert (r["status"], r["layout"]) == ("ok", "align_right")
    r = s.raster_preview(0, rec, "12,345", "99,999,999,999,912,345", None, False, tmp_path / "pv")
    assert r["status"] == "overflow" and r["in_cell"]
    s.close()


@needs_font
def test_text_moved_or_made_larger_stays_in_the_cell_it_is_put_in(tmp_path):
    s, rec = scan(tmp_path)

    def tried(**t):
        full = dict(rec, transform={"width": 1.0, "height": 1.0, "dx": 0.0, "dy": 0.0, **t})
        r = s.raster_preview(0, full, "12,345", "12,345", "align_left", False, tmp_path / "pv")
        return r["status"], r["in_cell"]

    assert tried(dx=400.0, dy=70.0) == ("ok", False)  # another cell
    assert tried(dx=300.0) == ("overflow", True)
    assert tried(width=3.6) == ("overflow", True)
    s.close()


@needs_font
def test_an_edit_made_before_is_made_again_whatever_its_cell(tmp_path):
    s, rec = scan(tmp_path)
    long = "12,345 12,345 12,345 12,345"
    done, _ = s.raster_commit(0, rec, "12,345", long, "align_left", True)
    before = s.page_image(0).pixels.copy()
    assert done["status"] == "ok"
    s.undo()
    s.redo()
    assert np.array_equal(s.page_image(0).pixels, before)
    s.close()


@needs_font
@pytest.mark.skipif(find_models() is None, reason="OCR models missing")
def test_the_text_of_two_cells_is_read_and_edited_apart(client, tmp_path):
    """Side by side at a rule, they were read as one line, and a longer first one pushed the second."""
    img = page(ys=(100, 1100))  # (higher than what is looked at around a click)
    p = RenderParams(FaceRef(str(SANS)), 40, color=(20, 20, 20), blur_sigma=0.4)
    a, b = render("22,121.56", p), render("B-77", p)
    img = composite(composite(img, a, p, (XS[1] - 14 - a.advance, 600)), b, p, (XS[1] + 14, 600))
    f = tmp_path / "scan.png"
    cv2.imwrite(str(f), img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    info = ok(client.call("session.open", path=str(f)))
    doc = info["doc_id"]
    k = info["pages"][0]["h"] / img.shape[0]
    hit = ok(client.call("ocr.at", doc_id=doc, page=0, x=(XS[1] - 60) * k, y=(600 - 14) * k, timeout=180))
    assert hit["line"]["text"] == "22,121.56"
    lines = {ln["text"]: ln for ln in ok(client.call("ocr.page", doc_id=doc, page=0, timeout=180))["lines"]}
    assert set(lines) == {"22,121.56", "B-77"}
    at = dict(doc_id=doc, page=0, line=lines["22,121.56"], fonts=["SourceHanSansTC-Regular"], timeout=180)
    r = ok(client.call("raster.preview", text="22,121.56 22,121.56 22,121.56", grow="right", **at))
    assert r["status"] == "overflow" and r["in_cell"]
    ok(client.call("raster.commit", text="122,121.56", **at))
    after = ok(client.call("ocr.page", doc_id=doc, page=0, timeout=180))["lines"]
    assert {ln["text"] for ln in after} == {"122,121.56", "B-77"}
