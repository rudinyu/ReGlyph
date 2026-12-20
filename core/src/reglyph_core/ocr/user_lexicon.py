"""The user's own word list: a text file that fixes OCR misreadings.

The file is plain UTF-8 the user edits in any text editor (``lexicon.txt`` in
the data folder). One word per line; ``wrong => right`` names a misreading
seen before; a line starting with ``#`` is a comment.

After recognition, a stretch of a line that is one or two characters away from
a word (one per four characters, words of four or more) becomes that word, but
only where the differing characters were uncertain: low confidence, the word's
character among the alternatives, or a look-alike (0/O, 1/l, 5/S, a Traditional
or Simplified counterpart). Digits are never changed into other digits, and a
space is never added or taken away. Every changed character keeps a
``lexicon`` flag and what was read as its alternative, so the user sees it,
the same as the built-in lexicon in ``pipeline``.

The list is applied to results as they are served, not when a page is read:
changing the file needs no new recognition, and the OCR cache is unchanged.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

FLAG = "lexicon"
FLAGGED_MAX_CONF = 0.79  # the same as pipeline.FLAGGED_MAX_CONF: below the low-confidence line
UNSURE_CONF = 0.95  # a character read with less than this may be corrected
FUZZY_MIN_LEN = 4  # shorter words are only fixed by a "wrong => right" line
MAX_WORDS = 20000
LOOK_ALIKE = [set(s) for s in ("0OoDQ", "1lIi|!", "5S", "8B", "2Z", "6G", "9g", "—-–", ",，", ".。", ":：", ";；",
                                "(（", ")）")]

HEADER = """\
# ReGlyph 個人詞庫 / 个人词库 / Personal word list
#
# 一行一個詞：辨識讀錯時（例如 Prepald、NIPP0N），改成這裡的寫法，改過的字會標出來。
# 四個字以上的詞會自動比對（每四個字最多差一個字）；較短的詞請用「錯讀 => 正確」。
# 「錯讀 => 正確」指定已知的錯讀（兩邊字數要相同），例如：騰本 => 謄本
# 以 # 開頭的行是註解。存檔後就生效，不必重新開啟 ReGlyph。
#
# One word per line: a misreading (Prepald, NIPP0N) becomes the word as written here, and is marked.
# Words of four or more characters are matched (one differing character in four); for shorter ones, use "=>".
# "wrong => right" names a misreading seen before (the same number of characters on both sides).
# Lines starting with # are comments. Saving the file is enough.

"""


@dataclass(frozen=True)
class Lexicon:
    words: tuple[str, ...] = ()  # four or more characters, longest first
    pairs: tuple[tuple[str, str], ...] = ()
    skipped: tuple[str, ...] = ()  # lines that could not be used, as written
    all_words: int = 0

    def __bool__(self) -> bool:
        return bool(self.words or self.pairs)


def parse(text: str) -> Lexicon:
    words: list[str] = []
    pairs: list[tuple[str, str]] = []
    skipped: list[str] = []
    seen: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        if "=>" in line:
            wrong, _, right = (s.strip() for s in line.partition("=>"))
            if wrong and right and len(wrong) == len(right) and wrong != right:
                pairs.append((wrong, right))
            else:
                skipped.append(raw.strip())
            continue
        if len(line) < 2:
            skipped.append(raw.strip())
            continue
        if line not in seen and len(seen) < MAX_WORDS:
            seen.add(line)
            words.append(line)
    fuzzy = sorted((w for w in words if len(w) >= FUZZY_MIN_LEN), key=len, reverse=True)
    return Lexicon(tuple(fuzzy), tuple(pairs), tuple(skipped), len(words))


def _counterparts(c: str) -> list[str]:
    from ..text.script import counterparts

    return counterparts(c)


def _alike(a: str, b: str) -> bool:
    if a.casefold() == b.casefold():
        return True
    if any(a in s and b in s for s in LOOK_ALIKE):
        return True
    return b in _counterparts(a)


def _unsure(c: dict, want: str) -> bool:
    return (c["confidence"] < UNSURE_CONF or want in (c.get("alternatives") or ())
            or _alike(c["char"], want))


def _word_char(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _fix(chars: list[dict], i: int, right: str) -> None:
    c = dict(chars[i])
    c["alternatives"] = [c["char"], *[a for a in (c.get("alternatives") or ()) if a not in (c["char"], right)]]
    c["flags"] = [*[f for f in (c.get("flags") or ()) if f != FLAG], FLAG]
    c["char"] = right
    c["confidence"] = min(c["confidence"], FLAGGED_MAX_CONF)
    chars[i] = c


def apply_line(line: dict, lex: Lexicon) -> dict:
    """``line`` (a result line as the OCR worker gives it) with the word list
    applied; the same object when nothing changes."""
    text, chars = line.get("text", ""), line.get("chars") or []
    if not lex or not text or len(chars) != len(text):
        return line
    out = list(chars)
    taken = [False] * len(text)
    for wrong, right in lex.pairs:
        start = text.find(wrong)
        while start >= 0:
            for k, (a, b) in enumerate(zip(wrong, right)):
                if a != b and not taken[start + k]:
                    _fix(out, start + k, b)
                    taken[start + k] = True
            start = text.find(wrong, start + 1)
    for word in lex.words:
        n = len(word)
        if n > len(text):
            continue
        allowed = n // FUZZY_MIN_LEN
        latin = _word_char(word[0]) or _word_char(word[-1])
        for s in range(len(text) - n + 1):
            window = text[s:s + n]
            if window == word or any(taken[s:s + n]):
                continue
            if latin and ((s > 0 and _word_char(text[s - 1]) and _word_char(word[0]))
                          or (s + n < len(text) and _word_char(text[s + n]) and _word_char(word[-1]))):
                continue  # inside a longer word
            diffs = [k for k in range(n) if window[k] != word[k]]
            if len(diffs) > allowed:
                continue
            ok = True
            for k in diffs:
                a, b = window[k], word[k]
                if a.isspace() or b.isspace() or (a.isdigit() and b.isdigit()) or not _unsure(chars[s + k], b):
                    ok = False
                    break
            if not ok:
                continue
            for k in diffs:
                _fix(out, s + k, word[k])
            for k in range(n):
                taken[s + k] = True
    if out == chars:
        return line
    new = dict(line)
    new["chars"] = out
    new["text"] = "".join(c["char"] for c in out)
    return new


def apply(res: dict | None, lex: Lexicon) -> dict | None:
    """A page or region result with the list applied to every line (a new dict
    when anything changed; the cached result itself is never changed)."""
    if res is None or not lex or not res.get("lines"):
        return res
    lines = [apply_line(ln, lex) for ln in res["lines"]]
    if all(a is b for a, b in zip(lines, res["lines"])):
        return res
    new = dict(res)
    new["lines"] = lines
    return new


@dataclass
class UserLexicon:
    """The word list file, read again whenever it changes on disk."""

    path: Path
    _stamp: tuple | None = None
    _lex: Lexicon = field(default_factory=Lexicon)
    _error: str = ""
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def current(self) -> Lexicon:
        try:
            st = self.path.stat()
            stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = None
        with self._lock:
            if stamp != self._stamp:
                self._stamp = stamp
                self._error = ""
                if stamp is None:
                    self._lex = Lexicon()
                else:
                    try:
                        self._lex = parse(self.path.read_text("utf-8-sig"))
                    except (OSError, UnicodeDecodeError) as e:
                        self._lex, self._error = Lexicon(), f"{type(e).__name__}: {e}"
            return self._lex

    @property
    def error(self) -> str:
        self.current()
        return self._error

    def ensure(self) -> None:
        """Create the file with its explanation, when there is none."""
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(HEADER, "utf-8")
            os.replace(tmp, self.path)

    def add(self, word: str) -> bool:
        """Append one word (or ``wrong => right``); False when it is there already."""
        word = " ".join(word.split())
        if len(word) < 2 or "\n" in word:
            raise ValueError("a word needs two or more characters")
        self.ensure()
        text = self.path.read_text("utf-8-sig")
        if word in (ln.strip() for ln in text.splitlines()):
            return False
        sep = "" if text.endswith("\n") or not text else "\n"
        with self.path.open("a", encoding="utf-8") as f:
            f.write(f"{sep}{word}\n")
        return True
