"""Which of the model's readings of a character fits the page.

The model reads one character at a time and knows Traditional and Simplified Chinese and
Japanese at once. In poor print it takes 額 for 额, in Japanese also 二 for ニ or 込 for 达,
while the right character is its next choice. Here that one is taken, but only on the evidence
of the picture: of 1938 characters printed in Simplified Chinese, one had its Traditional form
at ``FORM_MIN_P`` or more; of 75 Traditional or Japanese ones read as Simplified, 66 had. So
Simplified text in a Traditional document stays as printed, and nothing is converted.

The other way round there is nothing to repair (no Simplified character was read as Traditional),
and a Traditional character often has its Simplified form as the next choice: it is left alone.

Every character taken this way is marked (``FLAG``) and of low confidence, with the model's first
reading as its alternative, so the app shows it for checking."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Literal

from ..text.script import ScriptTally, char_script, counterparts, seldom_hant, suspect_chars

Language = Literal["ja", "zh-Hant", "zh-Hans", "und"]
FLAG = "other_reading"
MAX_CONF = 0.79  # below the app's low-confidence line
FORM_MIN_P = 0.02  # the form of a character in the page's own script
KANA_MIN_P = 0.02  # katakana for the Han character that looks alike, or the reverse
SMALL_MIN_P = 0.1  # ティ for テイ
JAPANESE_SHARE = 0.1  # kana among the kana and Han characters of a Japanese page

_HIRAGANA = re.compile(r"[\u3041-\u3096]")
_KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
_HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3005]")
_KATAKANA = re.compile(r"[\u30a1-\u30fa\u30fc]")
_LOOKS = {"ニ": "二", "タ": "夕", "カ": "力", "ロ": "口", "ハ": "八", "エ": "工", "ト": "卜", "チ": "千", "ミ": "三", "ー": "一"}
_ALIKE = _LOOKS | {han: kana for kana, han in _LOOKS.items()}
_SMALL = {"イ": ("ィ", "テデ"), "ヤ": ("ャ", "キシチニヒミリギジビピ"), "ユ": ("ュ", "キシチニヒミリギジビピ"),
          "ヨ": ("ョ", "キシチニヒミリギジビピ")}
_ONLY_KANA = "ト"  # 卜 is hardly ever written in Japanese
_SEEN_FOR = {"ヅ": "ジ", "ヂ": "ジ"}  # rare, and taken for the common one in small print
_POSTCODE = re.compile(r"T(?=[0-9]{3}-[0-9]{4}(?![0-9]))")
_AMOUNT = re.compile(r"([YS])(?=[0-9]{1,3}(?:[,.][0-9]{3})+(?![0-9]))")
# an amount of money: its groups of three are never decimals
_MONEY = re.compile(r"(?:(?<=[$＄¥￥])[0-9]{1,3}(?:[,.][0-9]{3})+(?![0-9])|"
                    r"(?<![0-9.,])[0-9]{1,3}(?:[,.][0-9]{3})+(?=[元円圓]))")


@dataclass
class LanguageTally(ScriptTally):
    """What a document is written in. Japanese has kana among its characters; which Chinese
    script it is, the characters tell that only one of them has."""

    kana: int = 0
    han: int = 0

    def add(self, text: str) -> None:
        super().add(text)
        self.kana += len(_KANA.findall(text))
        self.han += len(_HAN.findall(text))

    @property
    def language(self) -> Language:
        if self.kana >= 3 and self.kana >= JAPANESE_SHARE * (self.kana + self.han):
            return "ja"
        return ScriptTally.script.fget(self)

    @property
    def script(self):
        """The Chinese script; none for Japanese, whose characters are in part the
        Simplified (会, 国), in part the Traditional ones (貿, 請)."""
        return "und" if self.language == "ja" else self.language


def language(texts: Iterable[str]) -> Language:
    t = LanguageTally()
    for s in texts:
        t.add(s)
    return t.language


def foreign(text: str, page: Language) -> list[int]:
    """Characters that do not belong to the page's language, by their place."""
    if page == "ja":
        return [i for i, c in enumerate(text) if _not_japanese(c, bool(_KANA.search(text))) and counterparts(c)]
    return suspect_chars(text, page)


def in_japanese(c: str) -> bool:
    """Whether Japanese print has the character: 会 and 額, but not 额."""
    try:
        c.encode("cp932")
    except UnicodeEncodeError:
        return False
    return True


def _not_japanese(c: str, kana: bool) -> bool:
    """A Han character Japanese does not have. A Traditional one (稅, 說) counts only in a line
    with ``kana``: the others of a page in two languages may be Chinese."""
    return bool(_HAN.match(c)) and not in_japanese(c) and (kana or char_script(c) != "zh-Hant")


def _everyday(c: str) -> bool:
    """Whether a character is among the common ones of Japanese (JIS level 1): 覧, not 覽."""
    b = c.encode("cp932")
    return len(b) == 2 and 0x889F <= int.from_bytes(b, "big") <= 0x9872


def _form(c: str, rivals: list, ja: bool, kana: bool, seldom: bool = False) -> str | None:
    """The character of the page's own script for one of the other's, or one it hardly has (``seldom``)."""
    if ja:
        if not _not_japanese(c, kana):
            return None
        fits = [r for r, p in rivals if p >= FORM_MIN_P and _HAN.match(r) and in_japanese(r)]
        fits.sort(key=lambda r: not _everyday(r))
    else:
        if char_script(c) != "zh-Hans" and not seldom:
            return None
        fits = [r for r, p in rivals if p >= FORM_MIN_P and r in counterparts(c)]
    return fits[0] if fits else None


def _kana(text: str, k: int, p: dict[str, float]) -> str | None:
    """Katakana and the Han characters that look the same, told by what stands beside them."""
    c, left, right = text[k], text[k - 1:k], text[k + 1:k + 2]
    other = _ALIKE.get(c)
    if other and p.get(other, 0.0) >= KANA_MIN_P:
        def han(x: str) -> bool:  # and not perhaps a katakana itself
            return bool(_HAN.match(x)) and x not in _ALIKE

        beside = bool(_KATAKANA.match(left)) or (bool(_KATAKANA.match(right)) and "ー" not in (c, other))
        if c in _LOOKS:
            told = han(right) or han(left) or _HIRAGANA.match(right)
            return other if told and not beside and c not in _ONLY_KANA else None
        return other if beside and not han(left) and not han(right) else None
    small, after = _SMALL.get(c, ("", ""))
    if small and left and left in after and p.get(small, 0.0) >= SMALL_MIN_P:
        return small
    if c in _SEEN_FOR and p.get(_SEEN_FOR[c], 0.0) >= SMALL_MIN_P / 2:
        return _SEEN_FOR[c]
    if c in "·•" and p.get("・", 0.0) >= KANA_MIN_P:
        return "・"
    return None


def better(text: str, rivals: list[list], page: Language) -> dict[int, str]:
    """The characters of a line to read another way: {index: character}. ``rivals``: for each
    character the model's other ones, (character, probability), best first."""
    ja = page == "ja" or len(_HIRAGANA.findall(text)) >= 2
    out: dict[int, str] = {}
    for m in _POSTCODE.finditer(text) if ja else ():
        if any(r == "〒" for r, _ in rivals[m.start()]):
            out[m.start()] = "〒"
    for m in _AMOUNT.finditer(text):
        signs = "¥￥" if m.group() == "Y" else "$＄"
        sign = next((r for r, p in rivals[m.start()] if r in signs and p >= FORM_MIN_P), None)
        if sign:
            out[m.start()] = sign
    for m in _MONEY.finditer("".join(out.get(i, c) for i, c in enumerate(text))):
        for i in range(m.start(), m.end()):
            if text[i] == "." and any(r == "," for r, _ in rivals[i]):
                out[i] = ","
    seldom = set(seldom_hant(text)) if page == "zh-Hant" and not ja else ()
    for k, c in enumerate(text):
        if k in out or not rivals[k]:
            continue
        new = _form(c, rivals[k], ja, bool(_KANA.search(text)), k in seldom) if ja or page != "zh-Hans" else None
        if new is None and ja:
            new = _kana("".join(out.get(i, x) for i, x in enumerate(text)), k, dict(map(tuple, rivals[k])))
        if new:
            out[k] = new
    return out


def first_reading(line: dict) -> str:
    """A result line as the model read it, before ``choose``."""
    return "".join(c["alternatives"][0] if FLAG in (c.get("flags") or ()) and c.get("alternatives") else c["char"]
                   for c in line["chars"])


def choose(res: dict | None, document: Language = "und") -> dict | None:
    """An OCR result (``workers.ocr.run``) with the better readings taken; ``document`` is what
    the rest of the document is written in, for a page too short to tell. Never changes ``res``."""
    if not res or not res.get("lines"):
        return res
    page = language(ln["text"] for ln in res["lines"])
    if page == "und":
        page = document
    lines = []
    for ln in res["lines"]:
        chars, text = ln.get("chars") or [], ln["text"]
        if len(chars) == len(text) and any(c.get("rivals") for c in chars):
            new = better(text, [c.get("rivals") or [] for c in chars], page)
            if new:
                chars = [c if i not in new else
                         dict(c, char=new[i], confidence=min(c["confidence"], MAX_CONF),
                              flags=[*(c.get("flags") or []), FLAG], alternatives=[c["char"]])
                         for i, c in enumerate(chars)]
                ln = dict(ln, text="".join(c["char"] for c in chars), chars=chars)
        lines.append(ln)
    return dict(res, lines=lines)
