"""What is LOCKED (``render.locked``) must be a seal or security printing, not ordinary print in
colour or on a pattern: there is no way round a lock, so a wrong one cannot be waived."""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from reglyph_core.ocr.seals import seal_content
from reglyph_core.render import ground

from .test_ground import H, W, line_on, noisy, security_print
from .test_ocr_seals import SANS

pytestmark = pytest.mark.skipif(not SANS.exists(), reason="test fonts missing")
RED, BLUE, BLACK = (200, 30, 40), (30, 60, 190), (30, 30, 30)
SEAL = ["大同商行", "統一發票專用章", "53712849"]


class Page:
    def __init__(self) -> None:
        self.image = Image.new("RGB", (1200, 900), (248, 247, 244))
        self.draw = ImageDraw.Draw(self.image)
        self.quad: np.ndarray | None = None
        for i in range(4):
            self.text((80, 640 + 50 * i), "貨物名稱及規格說明 數量 120 單價 35.00", BLACK, 28)

    def text(self, xy, text, colour, size=32, asked=False):
        font = ImageFont.truetype(str(SANS), size)
        self.draw.text(xy, text, font=font, fill=colour)
        x0, y0, x1, y1 = self.draw.textbbox(xy, text, font=font)
        if asked:
            self.quad = np.float32([(x0 - 4, y0 - 4), (x1 + 4, y0 - 4), (x1 + 4, y1 + 4), (x0 - 4, y1 + 4)])
        return x0, y0, x1, y1

    def seal(self, shape: str, colour, at, r: int, angle: float = 0, line: int | None = None):
        m = int(r * 1.4)
        ink = Image.new("L", (2 * m, 2 * m), 0)
        d = ImageDraw.Draw(ink)
        ry = int(r * 0.62) if shape == "oval" else r
        box = (m - r, m - ry, m + r, m + ry)
        d.rectangle(box, outline=255, width=7) if shape == "square" else d.ellipse(box, outline=255, width=7)
        size = int(ry * 0.4)
        font, quad = ImageFont.truetype(str(SANS), size), None
        for i, text in enumerate(SEAL):
            w = d.textbbox((0, 0), text, font=font)[2]
            xy = (m - w / 2, m + (i - 1.5) * size * 1.25)
            d.text(xy, text, font=font, fill=255)
            if i == line:
                x0, y0, x1, y1 = d.textbbox(xy, text, font=font)
                quad = np.float32([[(x0 - 3, y0 - 3), (x1 + 3, y0 - 3), (x1 + 3, y1 + 3), (x0 - 3, y1 + 3)]])
        turn = cv2.getRotationMatrix2D((m, m), angle, 1)
        a = cv2.warpAffine(np.array(ink), turn, (2 * m, 2 * m)).astype(np.float32)[..., None] / 255 * 0.85
        im = np.array(self.image).astype(np.float32)
        x, y = at[0] - m, at[1] - m
        cut_x, cut_y = max(0, -x), max(0, -y)
        a = a[cut_y:, cut_x:]
        part = (slice(y + cut_y, y + 2 * m), slice(x + cut_x, x + 2 * m))
        im[part] *= 1 - a + a * np.float32(colour) / 255
        self.image = Image.fromarray(im.astype(np.uint8))
        self.draw = ImageDraw.Draw(self.image)
        if quad is not None:
            self.quad = cv2.transform(quad, turn)[0] + np.float32((x, y))

    def table(self, cols: int, rows: int, colour, w: int, h: int):
        for i in range(cols + 1):
            self.draw.line((80 + w * i, 60, 80 + w * i, 60 + h * rows), fill=colour, width=2)
        for j in range(rows + 1):
            self.draw.line((80, 60 + h * j, 80 + w * cols, 60 + h * j), fill=colour, width=2)

    def locked(self, compressed: bool, askew: float = 0.0) -> bool:
        im = cv2.cvtColor(np.array(self.image), cv2.COLOR_RGB2BGR).astype(np.float32)
        im = cv2.GaussianBlur(im, (0, 0), 1.1 if compressed else 0.7)
        im += np.random.default_rng(1).normal(0, 6 if compressed else 3, im.shape)
        im, q = np.clip(im, 0, 255).astype(np.uint8), self.quad
        if askew:
            turn = cv2.getRotationMatrix2D((400, 300), askew, 1)
            im = cv2.warpAffine(im, turn, (1200, 900), borderValue=(244, 247, 248))
            q = cv2.transform(q[None], turn)[0]
        if compressed:
            im = cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 55])[1], cv2.IMREAD_COLOR)
        return seal_content(im, tuple(q.mean(axis=0)), q)


def beside(p: Page, c):
    p.seal("round", c, (700, 300), 130)
    p.text((250, 285), "逾期每日加收", c, 40, True)


def under(p: Page, c):
    p.seal("round", c, (500, 250), 120)
    p.text((330, 390), "請蓋章後寄回本公司", c, 34, True)


def table(p: Page, c):  # as on an invoice: about as tall as wide
    p.table(3, 5, c, 140, 60)
    for i, text in enumerate(("品名", "數量", "單價")):
        p.text((92 + 140 * i, 72), text, c, 26, i == 1)


def notice(p: Page, c):
    p.draw.rectangle((80, 80, 330, 330), outline=c, width=2)
    for i, text in enumerate(("付款方式", "1. 現金付款", "2. 銀行匯款付款", "3. 支票", "4. 月結")):
        p.text((100, 95 + 45 * i), text, c, 26, i == 2)


def border(p: Page, c):
    p.draw.rectangle((60, 40, 1140, 860), outline=c, width=4)
    p.text((400, 70), "出貨單", c, 52, True)


def logo(p: Page, c):
    p.draw.ellipse((80, 60, 200, 180), outline=c, width=12)
    p.text((230, 90), "大同商行股份公司", c, 46, True)


def link(p: Page, c):
    x0, _, x1, y1 = p.text((170, 80), "www.example.com", c, 32, True)
    p.draw.line((x0, y1 + 3, x1, y1 + 3), fill=c, width=2)


def heading(p: Page, c):  # the seal of an invoice runs together with the rules under its heading
    p.draw.line((300, 170, 1000, 170), fill=c, width=4)
    p.draw.line((300, 182, 1000, 182), fill=c, width=4)
    p.seal("oval", c, (650, 170), 130)
    p.text((330, 90), "電子發票", c, 50, True)


@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("colour", [RED, BLUE])
@pytest.mark.parametrize("draw", [beside, under, table, notice, border, logo, link, heading])
def test_ordinary_text_in_a_seals_colour_is_not_a_seal(draw, colour, compressed):
    p = Page()
    draw(p, colour)
    assert not p.locked(compressed)


@pytest.mark.parametrize("draw", [table, border])
def test_a_form_scanned_askew_is_not_a_seal(draw):
    p = Page()
    draw(p, RED)
    assert not p.locked(False, askew=1.0)


@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("line", [0, 1, 2])
@pytest.mark.parametrize("shape,angle", [("round", 0), ("round", 12), ("oval", -8), ("square", 0), ("square", 6)])
@pytest.mark.parametrize("colour", [RED, BLUE])
def test_every_line_of_a_seal_is_a_seals(shape, angle, colour, line, compressed):
    p = Page()
    p.seal(shape, colour, (500, 320), 150, angle, line)
    assert p.locked(compressed)


def test_a_seal_cut_by_the_edge_of_the_page_is_a_seal():
    p = Page()
    p.seal("round", RED, (70, 320), 150, 0, 1)
    assert p.locked(False)


# ---------------------------------------------------------------- patterns

yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)


def on_white(where, colour) -> np.ndarray:
    im = np.full((H, W, 3), 250, np.float32)
    im[where] = colour
    return cv2.GaussianBlur(im, (0, 0), 0.6)


def halftone(step: float, colour) -> np.ndarray:
    u, v = (xx + yy) * 0.7071 * 2 * np.pi / step, (yy - xx) * 0.7071 * 2 * np.pi / step
    m = cv2.GaussianBlur((1 / (1 + np.exp(-(0.3 - (0.5 - (np.cos(u) + np.cos(v)) / 4)) * 18))), (0, 0), 0.8)[..., None]
    return 246 * (1 - m) + np.float32(colour) * m


def bricks() -> np.ndarray:
    row = (yy // 12).astype(int)
    joint = (yy % 12 < 2) | ((xx + (row % 2) * 15) % 30 < 2)
    tone = np.random.default_rng(5).normal(0, 14, (row.max() + 1, W // 30 + 2))[row, ((xx + (row % 2) * 15) // 30).astype(int)]
    im = np.stack([95 + tone, 110 + tone, 190 + tone], -1)
    im[joint] = (190, 195, 200)
    return cv2.GaussianBlur(im.astype(np.float32), (0, 0), 1)


ORDINARY = {
    "gray screen": lambda: halftone(6, (120, 120, 120)), "blue screen": lambda: halftone(8, (220, 160, 60)),
    "bricks": bricks, "squared paper": lambda: on_white((yy % 12 < 1) | (xx % 12 < 1), (230, 190, 140)),
    "ruled paper": lambda: on_white(yy % 16 < 1, (230, 170, 110)),
    "hatching": lambda: on_white((xx + yy) % 8 < 1.5, (150, 150, 150)),
    "dots": lambda: on_white((xx % 8 < 2) & (yy % 8 < 2), (120, 120, 120)),
}


@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("kind", ORDINARY)
def test_a_pattern_that_runs_the_same_way_everywhere_is_not_security_printing(kind, compressed):
    img, geo, _ = line_on(noisy(ORDINARY[kind]()))
    if compressed:
        img = cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 60])[1], cv2.IMREAD_COLOR)
    assert not ground.patterned(img, geo.quad)


def waves(step: float) -> np.ndarray:
    return on_white((yy + 5 * np.sin(xx / 10)) % step < 1.3, (200, 170, 110))


@pytest.mark.parametrize("bg", [lambda: security_print("tint"), lambda: security_print("tint", 2),
                                lambda: security_print("guilloche", 0.7), lambda: security_print("guilloche", 1.5),
                                lambda: noisy(waves(7)), lambda: noisy(waves(14)),
                                lambda: noisy(on_white((xx + yy) % 8 < 1.5, (230, 180, 90)))])
def test_fine_lines_that_bend_or_are_coloured_are_security_printing(bg):
    img, geo, _ = line_on(bg())
    assert ground.patterned(img, geo.quad)
