"""Image edits: replay reuses earlier results, previews can be cancelled
part-way, drafts never change what is saved (design review §4.1, §4.2)."""

from __future__ import annotations

import threading
import time

import cv2
import numpy as np
import pytest

from reglyph_core.render import interrupt
from reglyph_core.render.raster_edit import LineGeometry, apply
from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

from .test_raster_phase6 import OLD, SANS, _paper, client, ok, write_png  # noqa: F401  (client: fixture)
from .test_raster_phase6 import pytestmark  # noqa: F401  same guard: models and test fonts (Windows runners have neither)

LINES = ["合計金額 NT$ 12,345.67 元", "運費 NT$ 1,250.00 元", "訂金 NT$ 5,000.00 元"]
NEW = {"12,345.67": "76,543.21", "1,250.00": "2,480.00", "5,000.00": "6,000.00"}


def _page(kind: str = "fibres") -> np.ndarray:
    p = RenderParams(FaceRef(str(SANS)), 46, color=(40, 35, 30))
    img = _paper(kind, H=420, W=1500)
    for i, t in enumerate(LINES):
        img = composite(img, render(t, p), p, (90.3, 110.6 + i * 95))
    return img


def _edits(c, doc):
    lines = ok(c.call("ocr.page", doc_id=doc, page=0, timeout=180))["lines"]
    for old, new in NEW.items():
        ln = next(l for l in lines if old in l["text"] or old.replace(",", "") in l["text"])
        o, n = (old, new) if old in ln["text"] else (old.replace(",", ""), new.replace(",", ""))
        yield ln, ln["text"].replace(o, n)


def test_cached_replay_gives_the_same_image_as_a_fresh_one(client, tmp_path):
    png = write_png(tmp_path / "page.png", _page())
    doc = ok(client.call("session.open", path=str(png)))["doc_id"]
    for ln, text in _edits(client, doc):
        args = dict(doc_id=doc, page=0, line=ln, text=text, fonts=["SourceHanSansTC-Regular"], timeout=300)
        ok(client.call("raster.preview", draft=True, **args))
        ok(client.call("raster.preview", **args))
        assert ok(client.call("raster.commit", **args))["status"] == "ok"
    ok(client.call("edit.undo", doc_id=doc, timeout=300))
    ok(client.call("edit.redo", doc_id=doc, timeout=300))
    a = tmp_path / "a.png"
    ok(client.call("session.save_as", doc_id=doc, path=str(a), timeout=300))
    proj = ok(client.call("project.save", doc_id=doc, path=str(tmp_path / "p.reglyph")))["path"]

    # a fresh core (no cache at all) replays the project from the original
    from .test_rpc import Client

    fresh = Client(tmp_path / "cache2" / "tiles", {"REGLYPH_FONT_DIRS": str(tmp_path / "fonts")})
    try:
        fresh.wait(lambda m: m.get("method") == "core.ready")
        fresh.call("fonts.rebuild", timeout=120)
        doc2 = ok(fresh.call("project.open", path=proj, timeout=300))["info"]["doc_id"]
        b = tmp_path / "b.png"
        ok(fresh.call("session.save_as", doc_id=doc2, path=str(b), timeout=300))
    finally:
        fresh.close()
    assert np.array_equal(cv2.imread(str(a)), cv2.imread(str(b)))


def _line(kind: str):
    p = RenderParams(FaceRef(str(SANS)), 46, color=(40, 35, 30))
    origin = (90.3, 150.6)
    r = render(OLD, p)
    img = composite(_paper(kind), r, p, origin)
    chars = tuple((ch, (origin[0] + r.char_x[i], origin[1] - 40,
                        origin[0] + (r.char_x[i + 1] if i + 1 < len(OLD) else r.advance), origin[1] + 8), 0.99)
                  for i, ch in enumerate(OLD))
    quad = ((origin[0], origin[1] - 40), (origin[0] + r.advance, origin[1] - 40),
            (origin[0] + r.advance, origin[1] + 8), (origin[0], origin[1] + 8))
    return img, LineGeometry(quad, chars), p, origin


def test_a_cancelled_preview_stops_part_way():
    img, geo, p, origin = _line("blotches")
    stop = threading.Event()
    threading.Timer(0.15, stop.set).start()
    t = time.perf_counter()
    with pytest.raises(InterruptedError), interrupt.scope(stop.is_set):
        apply(img, geo, OLD, OLD.replace("12,345.67", "76,543.21"), p, origin, "align_left", span=True)
    assert time.perf_counter() - t < 0.6  # the full repair takes over a second


@pytest.mark.parametrize("kind", ["weave", "blotches", "dark"])
def test_draft_gives_the_same_verdict(kind):
    img, geo, p, origin = _line(kind)
    new = OLD.replace("12,345.67", "76,543.21")
    full, _ = apply(img, geo, OLD, new, p, origin, "align_left", span=True)
    with interrupt.scope(None, draft=True):
        draft, _ = apply(img, geo, OLD, new, p, origin, "align_left", span=True)
    assert draft.status == full.status
