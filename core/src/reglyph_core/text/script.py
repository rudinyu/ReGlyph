"""Which Chinese script a text is written in, and characters from the other one.

Used after OCR (plan section 5, "字形一致性檢查"): the recogniser sometimes
reads a Traditional character as its Simplified look-alike (營 -> 营) or the
reverse. ReGlyph must never write such a swap silently, so characters of the
other script are flagged as low confidence with their counterparts as
candidates. Nothing is converted here.

Characters written the same way in both scripts (and characters valid in
both, like 后 or 乾) are neutral and never flagged. A few of the latter are
hardly ever met in Traditional text (``SELDOM_HANT``): in a document known to
be Traditional they are flagged as well.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Literal

Script = Literal["zh-Hant", "zh-Hans", "und"]
FLAG = "cross_script"
CROSS_SCRIPT_MAX_CONF = 0.5
MIN_EVIDENCE = 3  # script-specific characters needed before deciding
DOMINANCE = 0.8
# Valid in both by OpenCC's tables, but in Traditional a rare character of its own (价 in 小价, 种 the
# surname), while its Simplified use is everyday: those outside the common level of Big5 whose
# counterpart is inside it, less the ones Traditional text does have today (names and places: 筱 璇 涂 淀 厘,
# 膻中). They say nothing about which script a text is in. (tests/test_script.py checks them.)
SELDOM_HANT = {"万": "萬", "价": "價", "党": "黨", "厂": "廠", "叶": "葉", "广": "廣", "据": "據", "极": "極", "柜": "櫃",
               "硷": "鹼", "确": "確", "种": "種", "胜": "勝", "腊": "臘", "苹": "蘋", "蜡": "蠟", "适": "適"}
_REAL = ("拮据",)  # words of modern Traditional that have one of them


@lru_cache(maxsize=1)
def _tables() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    d = json.loads((Path(__file__).parent / "script_tables.json").read_text("utf-8"))
    return d["hant_only"], d["hans_only"]


def char_script(c: str) -> Script:
    hant, hans = _tables()
    if c in hant:
        return "zh-Hant"
    if c in hans:
        return "zh-Hans"
    return "und"


def counterparts(c: str) -> list[str]:
    hant, hans = _tables()
    return list(hant.get(c) or hans.get(c) or SELDOM_HANT.get(c, ""))


def seldom_hant(text: str) -> list[int]:
    """Indexes of characters that a Traditional text hardly has, though it could."""
    real = {m + i for w in _REAL for m in range(len(text)) if text.startswith(w, m) for i in range(len(w))}
    return [i for i, c in enumerate(text) if c in SELDOM_HANT and i not in real]


@dataclass
class ScriptTally:
    """Running count of script-specific characters (per document)."""

    hant: int = 0
    hans: int = 0

    def add(self, text: str) -> None:
        for c in text:
            s = char_script(c)
            if s == "zh-Hant":
                self.hant += 1
            elif s == "zh-Hans":
                self.hans += 1

    @property
    def script(self) -> Script:
        n = self.hant + self.hans
        if n < MIN_EVIDENCE:
            return "und"
        if self.hant / n >= DOMINANCE:
            return "zh-Hant"
        if self.hans / n >= DOMINANCE:
            return "zh-Hans"
        return "und"  # genuinely mixed: do not guess


def detect(texts: Iterable[str]) -> Script:
    t = ScriptTally()
    for s in texts:
        t.add(s)
    return t.script


def other_script_chars(text: str, script: Script) -> list[int]:
    """Indexes of characters that belong to the other script than ``script``."""
    if script == "und":
        return []
    other = "zh-Hans" if script == "zh-Hant" else "zh-Hant"
    seldom = set(seldom_hant(text)) if script == "zh-Hant" else ()
    return [i for i, c in enumerate(text) if char_script(c) == other or i in seldom]


def suspect_chars(text: str, script: Script) -> list[int]:
    """Characters to flag as possibly read in the wrong script.

    With a known document script: those of the other script. Without one (too
    little text to tell, or a genuinely mixed document), a line that mixes
    Traditional-only and Simplified-only characters is still suspicious, since
    real text rarely mixes them within a line: flag the minority script's
    characters, or both kinds on a tie. Nothing is converted either way."""
    if script != "und":
        return other_script_chars(text, script)
    hant = [i for i, c in enumerate(text) if char_script(c) == "zh-Hant"]
    hans = [i for i, c in enumerate(text) if char_script(c) == "zh-Hans"]
    if not hant or not hans:
        return []
    if len(hant) == len(hans):
        return sorted(hant + hans)
    return hans if len(hant) > len(hans) else hant
