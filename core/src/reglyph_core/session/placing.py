"""Where a new text goes: two settings that are easily taken for one.

* ``grow``: the way its box gets longer when the text needs more room than the
  old one had ("left" or "right"; None: the side with room).
* ``align``: the side of the box the text stands at when the box is wider than
  the text (an editor layout; None: automatic).

While the box is just as long as the text the two cannot be told apart, and an
editor ``Layout`` says both at once: ALIGN_RIGHT keeps the end, so the text
stands at the right and gets longer to the left. ``candidates`` turns the
settings into the layouts to try. A text box with line breaks has a width of
its own: there the layout places the box and ``TextStyle.align`` its lines.
"""

from __future__ import annotations

from dataclasses import dataclass

LEFT, RIGHT, CENTER, DECIMAL, FIT = "align_left", "align_right", "align_center", "align_decimal", "fit_box"


@dataclass(frozen=True)
class Place:
    layout: str | None = None  # says both at once; the other two do not count then
    grow: str | None = None
    align: str | None = None

    @classmethod
    def of(cls, v: Place | str | None) -> Place:
        return v if isinstance(v, cls) else cls(layout=v)

    @property
    def automatic(self) -> bool:
        return self.layout is None and self.grow is None and self.align is None

    def candidates(self, longer: bool) -> list[str]:
        """Layouts to try in this order; the first one when none has room."""
        if self.layout is not None:
            return [self.layout]
        if not longer:  # the box stays as it is
            return [self.align or LEFT]
        if self.align == FIT:  # the text is made to fit instead
            return [FIT]
        if self.grow is not None:
            return [RIGHT if self.grow == "left" else LEFT]
        if self.align in (CENTER, DECIMAL):
            return [self.align]
        return [RIGHT, LEFT] if self.align == RIGHT else [LEFT, RIGHT]

    @property
    def box(self) -> str:
        """The layout that places a text box with a width of its own."""
        if self.layout is not None:
            return self.layout
        if self.grow is not None:
            return RIGHT if self.grow == "left" else LEFT
        return self.align if self.align in (RIGHT, CENTER) else LEFT
