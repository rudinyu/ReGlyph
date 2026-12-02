"""Where new text goes in an image line (plan sections 9 and 12, layout modes).

Given the parameters that reproduce the old text, place the new text so the
line still looks set by the same hand: keep the start, the end, the centre or
the decimal point, or squeeze it into the old width. Never overlaps the next
text silently: ``overflow_px`` reports how far it would reach past the free
space, and the caller decides.
"""

from __future__ import annotations

from dataclasses import dataclass

from .text_renderer import RenderParams, render

FIT_MIN_SCALE = 0.85  # fit_box narrows the glyphs at most to 85 % before shrinking the size


@dataclass(frozen=True)
class Placement:
    params: RenderParams
    origin: tuple[float, float]  # baseline start of the new text (pixels)
    width: float
    overflow_px: float  # > 0: reaches this far past the free space


def _decimal_x(text: str, xs: list[float], advance: float) -> float:
    i = text.find(".")
    return xs[i] if i >= 0 else advance


def place(old_text: str, new_text: str, p: RenderParams, origin: tuple[float, float], mode: str,
          free_left: float = 1e9, free_right: float = 1e9) -> Placement:
    old = render(old_text, p)
    new = render(new_text, p)
    w_old, w_new = old.advance, new.advance
    x, y = origin
    q = p
    if mode == "align_right":
        x += w_old - w_new
    elif mode == "align_center":
        x += (w_old - w_new) / 2
    elif mode == "align_decimal":
        x += _decimal_x(old_text, old.char_x, w_old) - _decimal_x(new_text, new.char_x, w_new)
    elif mode == "fit_box" and w_new > w_old:
        k = w_old / w_new
        if k >= FIT_MIN_SCALE:
            q = p.with_(h_scale=p.h_scale * k)
        else:  # narrow as far as allowed, then reduce the size
            q = p.with_(h_scale=p.h_scale * FIT_MIN_SCALE, size_px=p.size_px * k / FIT_MIN_SCALE)
        w_new = render(new_text, q).advance
    over_right = (x + w_new) - (origin[0] + w_old + free_right)
    over_left = (origin[0] - free_left) - x
    return Placement(q, (x, y), w_new, max(0.0, over_right, over_left))
