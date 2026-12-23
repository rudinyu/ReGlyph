"""Traditional / Simplified conversion with OpenCC's dictionaries (plan section 5).

Nothing in ReGlyph converts on its own: this is only called for the conversion
the user asks for. OpenCC's rules are applied here instead of its library, so
no native code is shipped and no dictionary is opened by path (the library
cannot open one under every Windows user name). ``conversion.txt.gz`` is made by
``tools/gen_script_tables``; ``tests/test_conversion.py`` compares with OpenCC.

The rules: the text is cut at the words of a dictionary, longest first; each part
then goes through one or two steps, each replacing the longest entry at every
place. A step's dictionaries are asked in order; the first with an entry wins.

One departure, in the vocabulary: OpenCC changes words by what they mean in
computing (项目 to 專案, 行程 to 进程), wrong in a contract or a form. Those that
are everyday words on both sides stay (``_KEPT``); compounds that can only be
computing's still change (源代码 to 原始碼, 应用程序 to 應用程式).
"""

from __future__ import annotations

import gzip
import re
from functools import lru_cache
from importlib.resources import files
from typing import NamedTuple

# (the dictionaries the text is cut with, the steps); "a+b": the longer entry of the two
_ST = "STPhrases+STPhrases_GeneratedFromRegionalPhrases"
_TS = ("TSPhrases", "TSCharacters")
_RULES: dict[str, tuple[str, tuple[tuple[str, ...], ...]]] = {
    "tw2s": ("TSPhrases", (("TWVariantsRevPhrases", "TWVariantsRev"), _TS)),
    "tw2sp": ("TSPhrases", (("TWPhrasesRev", "TWVariantsRevPhrases", "TWVariantsRev"), _TS)),
    "s2tw": (_ST, ((_ST, "STCharacters"), ("TWVariantsPhrases", "TWVariants"))),
    "s2twp": (_ST, ((_ST, "STCharacters"), ("TWPhrases", "TWVariantsPhrases", "TWVariants"))),
}
MODES = tuple(_RULES)
# everyday words left as they are, by the dictionary that would change them
_KEPT = {
    "TWPhrases": """代碼 項目 設備 對象 全局 局部 消息 支持 類型 參數 性能 運行 連接 程序 文件 循環 保存 調度 實例 發佈
        審覈 刷新 分區 聲明 綁定 權限 拋出 擴展 溢出 鏡像 進程 窗口 菜單 腳本 社區 重載 性價比""".split(),
    "TWPhrasesRev": """程序 資料 執行 物件 元件 宣告 建立 呼叫 查詢 序列 啟用 核心 互動 桌布 新增 批次 整合 通訊 複製
        類比 行程 社群 過載 外接""".split(),
}
# compounds of those that OpenCC changes only by their parts
_ADDED = {
    "STPhrases": {"项目经理": "項目經理", "项目管理": "項目管理", "计算机程序": "計算機程序"},  # not cut in two
    "TWPhrases": {"項目經理": "專案經理", "項目管理": "專案管理", "應用程序": "應用程式", "安裝程序": "安裝程式",
                  "驅動程序": "驅動程式", "計算機程序": "計算機程式", "電腦程序": "電腦程式", "小程序": "小程式"},
}
# what else such a step asks: a kept word still gets the characters of the region
_VARIANTS = {"TWPhrases": ("TWVariantsPhrases", "TWVariants"),
             "TWPhrasesRev": ("TWVariantsRevPhrases", "TWVariantsRev")}
_KANA = re.compile(r"[\u3041-\u3096]|[\u30a1-\u30fa\uff66-\uff9d][\u30a1-\u30fa\u30fc\uff66-\uff9f]")


class Change(NamedTuple):
    start: int  # in the text
    end: int
    new: str


class _Dict(NamedTuple):
    words: dict[str, str]
    longest: dict[str, int]  # first character -> length of its longest entry

    def match(self, text: str, at: int, end: int) -> tuple[int, str] | None:
        for n in range(min(self.longest.get(text[at], 0), end - at), 0, -1):
            new = self.words.get(text[at:at + n])
            if new is not None:
                return n, new
        return None


@lru_cache(maxsize=1)
def _tables() -> dict[str, dict[str, str]]:
    raw = gzip.decompress(files(__package__).joinpath("conversion.txt.gz").read_bytes()).decode("utf-8")
    out: dict[str, dict[str, str]] = {}
    for line in raw.splitlines():
        if line.startswith("# "):
            continue
        if line.startswith("@"):
            table = out[line[1:]] = {}
            continue
        key, _, new = line.partition("\t")
        table[key] = new
    return out


@lru_cache(maxsize=None)
def _dict(name: str) -> _Dict:
    words: dict[str, str] = {}
    for part in reversed(name.split("+")):  # the first one named wins
        words.update(_tables()[part])
        words.update(_ADDED.get(part, {}))
        for w in _KEPT.get(part, ()):
            words[w] = "".join(new for *_, new in _step(w, _VARIANTS[part]))
    longest: dict[str, int] = {}
    for w in words:
        longest[w[0]] = max(longest.get(w[0], 0), len(w))
    return _Dict(words, longest)


def _step(text: str, names: tuple[str, ...]) -> list[tuple[int, int, str]]:
    """The parts of ``text`` and what each becomes; together they cover it."""
    dicts, out, i = [_dict(n) for n in names], [], 0
    while i < len(text):
        hit = next((m for d in dicts if (m := d.match(text, i, len(text)))), None) or (1, text[i])
        out.append((i, i + hit[0], hit[1]))
        i += hit[0]
    return out


def _parts(text: str, name: str) -> list[tuple[int, int]]:
    """``text`` cut at the dictionary's words; what lies between two words is one part."""
    d, out, i, loose = _dict(name), [], 0, 0
    while i < len(text):
        hit = d.match(text, i, len(text))
        if hit is None:
            i += 1
            continue
        if loose < i:
            out.append((loose, i))
        out.append((i, i + hit[0]))
        i = loose = i + hit[0]
    if loose < len(text):
        out.append((loose, len(text)))
    return out


def _pieces(text: str, mode: str) -> list[tuple[int, int, str]]:
    """Which characters of ``text`` become what, in order; together they cover it."""
    cut, steps = _RULES[mode]
    out = []
    for a, b in _parts(text, cut):
        pieces = [(a + i, a + j, new) for i, j, new in _step(text[a:b], steps[0])]
        for names in steps[1:]:
            now = "".join(new for *_, new in pieces)
            ends, at = [], 0  # where each piece ends in ``now``
            for *_, new in pieces:
                at += len(new)
                ends.append(at)
            merged, k, begun, held = [], 0, 0, ""
            for _i, j, new in _step(now, names):
                held += new
                if j not in ends[k:]:
                    continue  # ends inside a piece: that piece is taken whole, with the next match
                last = k + ends[k:].index(j)
                while last + 1 < len(ends) and ends[last + 1] == j:
                    last += 1
                merged.append((pieces[begun][0], pieces[last][1], held))
                k = begun = last + 1
                held = ""
            pieces = merged
        out += pieces
    return out


def convert(text: str, mode: str) -> str:
    return "".join(new for *_, new in _pieces(_normal(text), mode))


def japanese(text: str) -> bool:
    """Whether a line is Japanese: it has hiragana, or katakana in a row (one by
    itself may be a misread 口 or 二)."""
    return _KANA.search(text) is not None


def changes(text: str, mode: str) -> list[Change]:
    """What the conversion changes, left to right: neighbours in one, and without
    the characters at either end that stay as they are. Nothing in a line of
    Japanese: its 塗料 or 会社 is neither Traditional nor Simplified Chinese."""
    if japanese(text):
        return []
    plain = _normal(text)
    out: list[Change] = []
    for a, b, new in _pieces(plain, mode):
        old = plain[a:b]
        if new == old:
            continue
        while len(old) > 1 and len(new) > 1 and old[0] == new[0]:
            a, old, new = a + 1, old[1:], new[1:]
        while len(old) > 1 and len(new) > 1 and old[-1] == new[-1]:
            b, old, new = b - 1, old[:-1], new[:-1]
        if out and out[-1].end == a:
            out[-1] = Change(out[-1].start, b, out[-1].new + new)
        else:
            out.append(Change(a, b, new))
    return out


def _normal(text: str) -> str:
    """Compatibility ideographs read as the characters they stand for."""
    table = _tables()["CJK_Compatibility_Ideographs"]
    return "".join(table.get(c, c) for c in text)
