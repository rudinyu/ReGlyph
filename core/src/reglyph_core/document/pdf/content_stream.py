"""Minimal PDF content-stream tokenizer for locating text-show operands.

Only what Spike A needs: find every string operand of ``Tj``, ``'``, ``"``
and ``TJ`` together with its exact byte span in the (decompressed) stream and
the font resource selected by the active ``Tf``. Spans let the editor
rewrite a few bytes and leave every other byte of the stream untouched.

Not handled (reported by the caller as unsupported): text inside Form
XObjects, Type 3 fonts and non-Identity CMaps.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterator

WS = b"\x00\t\n\x0c\r "
DELIM = b"()<>[]{}/%"


@dataclass(frozen=True)
class Token:
    kind: str  # num | name | str | hexstr | op | [ | ] | << | >> | inline_image
    start: int  # byte offset in the stream (inclusive)
    end: int  # byte offset (exclusive)
    value: bytes  # decoded bytes for strings, raw text otherwise


@dataclass(frozen=True)
class ShowString:
    """One string operand of a text-show operator."""

    stream_index: int  # index into the page's content streams
    token: Token
    font_resource: str | None  # resource name without the leading slash
    operator: str


def _read_literal(data: bytes, i: int) -> tuple[bytes, int]:
    """Decode a literal string starting after '('. Returns (value, end_index)."""
    out = bytearray()
    depth = 1
    n = len(data)
    while i < n:
        c = data[i]
        if c == 0x5C:  # backslash
            i += 1
            if i >= n:
                break
            e = data[i]
            simple = {0x6E: 0x0A, 0x72: 0x0D, 0x74: 0x09, 0x62: 0x08, 0x66: 0x0C,
                      0x28: 0x28, 0x29: 0x29, 0x5C: 0x5C}
            if e in simple:
                out.append(simple[e])
                i += 1
            elif 0x30 <= e <= 0x37:
                j = i
                while j < n and j - i < 3 and 0x30 <= data[j] <= 0x37:
                    j += 1
                out.append(int(data[i:j], 8) & 0xFF)
                i = j
            elif e == 0x0D:  # line continuation
                i += 1
                if i < n and data[i] == 0x0A:
                    i += 1
            elif e == 0x0A:
                i += 1
            else:
                out.append(e)
                i += 1
            continue
        if c == 0x28:
            depth += 1
        elif c == 0x29:
            depth -= 1
            if depth == 0:
                return bytes(out), i + 1
        out.append(c)
        i += 1
    raise ValueError("unterminated literal string")


def tokenize(data: bytes) -> Iterator[Token]:
    i, n = 0, len(data)
    while i < n:
        c = data[i]
        if c in WS:
            i += 1
            continue
        if c == 0x25:  # % comment
            while i < n and data[i] not in b"\r\n":
                i += 1
            continue
        start = i
        if c == 0x28:
            val, i = _read_literal(data, i + 1)
            yield Token("str", start, i, val)
        elif c == 0x3C:
            if i + 1 < n and data[i + 1] == 0x3C:
                i += 2
                yield Token("<<", start, i, b"<<")
            else:
                j = data.index(b">", i)
                hexs = bytes(b for b in data[i + 1:j] if b not in WS)
                if len(hexs) % 2:
                    hexs += b"0"
                i = j + 1
                yield Token("hexstr", start, i, bytes.fromhex(hexs.decode("ascii")))
        elif c == 0x3E:
            if i + 1 < n and data[i + 1] == 0x3E:
                i += 2
                yield Token(">>", start, i, b">>")
            else:
                raise ValueError(f"stray '>' at {i}")
        elif c in b"[]{}":
            i += 1
            yield Token(chr(c), start, i, bytes([c]))
        elif c == 0x2F:
            i += 1
            while i < n and data[i] not in WS and data[i] not in DELIM:
                i += 1
            yield Token("name", start, i, data[start + 1:i])
        else:
            while i < n and data[i] not in WS and data[i] not in DELIM:
                i += 1
            if i == start:  # a stray delimiter (")" in a damaged stream): skip it, as MuPDF does
                i += 1
                continue
            word = data[start:i]
            try:
                float(word)
                yield Token("num", start, i, word)
            except ValueError:
                yield Token("op", start, i, word)
                if word == b"ID":
                    # Inline image data: skip one whitespace byte, then scan
                    # for whitespace + "EI" + (whitespace | EOF).
                    j = i + 1
                    while True:
                        k = data.find(b"EI", j)
                        if k < 0:
                            raise ValueError("unterminated inline image")
                        before_ok = data[k - 1] in WS
                        after_ok = k + 2 >= n or data[k + 2] in WS
                        if before_ok and after_ok:
                            yield Token("inline_image", i + 1, k, b"")
                            yield Token("op", k, k + 2, b"EI")
                            i = k + 2
                            break
                        j = k + 2


TEXT_SHOW = {b"Tj", b"'", b'"', b"TJ"}


def show_strings(streams: list[bytes]) -> tuple[list[ShowString], list[str]]:
    """Walk the page's content streams (logically concatenated) and return all
    text-show string operands in drawing order, plus a list of notes about
    constructs the spike does not follow (e.g. Form XObjects)."""
    result: list[ShowString] = []
    notes: list[str] = []
    font: str | None = None
    font_stack: list[str | None] = []
    for si, data in enumerate(streams):
        # operands are Tokens, or lists of Tokens for arrays
        operands: list[Token | list[Token]] = []
        array_stack: list[list[Token]] = []
        for tok in tokenize(data):
            if tok.kind == "[":
                array_stack.append([])
                continue
            if tok.kind == "]":
                if not array_stack:  # damaged stream: stray "]"
                    continue
                arr = array_stack.pop()
                if array_stack:
                    array_stack[-1].extend(arr)  # nested arrays: flatten (not used by TJ)
                else:
                    operands.append(arr)
                continue
            if array_stack:
                array_stack[-1].append(tok)
                continue
            if tok.kind != "op":
                operands.append(tok)
                continue
            op = tok.value
            last = operands[-1] if operands else None
            if op == b"q":
                font_stack.append(font)
            elif op == b"Q":
                font = font_stack.pop() if font_stack else None
            elif op == b"Tf" and len(operands) >= 2 and isinstance(operands[-2], Token) \
                    and operands[-2].kind == "name":
                font = operands[-2].value.decode("latin-1")
            elif op in TEXT_SHOW:
                if op == b"TJ":
                    members = last if isinstance(last, list) else []
                else:
                    members = [last] if isinstance(last, Token) else []
                for s in members:
                    if s.kind in ("str", "hexstr"):
                        result.append(ShowString(si, s, font, op.decode()))
            elif op == b"Do" and isinstance(last, Token):
                notes.append("Do /" + last.value.decode("latin-1"))
            operands.clear()
    return result, notes


def encode_string_token(original: Token, raw: bytes) -> bytes:
    """Serialize ``raw`` in the same syntax (literal or hex) as ``original``."""
    if original.kind == "hexstr":
        return b"<" + raw.hex().encode("ascii") + b">"
    out = bytearray(b"(")
    for b in raw:
        if b in b"()\\":
            out += b"\\" + bytes([b])
        elif 0x20 <= b < 0x7F:
            out.append(b)
        else:
            out += b"\\%03o" % b
    out += b")"
    return bytes(out)


# ---------------------------------------------------------------- phase 2: whole operators


@dataclass(frozen=True)
class TextState:
    """Text state parameters that affect glyph advances (PDF 32000-1 §9.3)."""

    font: str | None = None  # resource name without the slash
    size: float = 0.0  # Tfs
    char_spacing: float = 0.0  # Tc, unscaled text space units
    word_spacing: float = 0.0  # Tw
    h_scale: float = 1.0  # Tz / 100
    rise: float = 0.0  # Ts, unscaled text space units


@dataclass(frozen=True)
class Look:
    """Everything but the text state that decides how text comes out. Two
    operators with the same look and text state draw glyphs the same way, only
    at other places, so a glyph of one can be drawn by the other."""

    ctm: tuple[float, ...] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    text_matrix: tuple[float, ...] = (1.0, 0.0, 0.0, 1.0)  # its linear part
    fill: tuple = ("g", 0.0)
    stroke: tuple = ("G", 0.0)
    render: float = 0.0  # Tr
    clip: tuple = ()  # every clip path in force, with the matrix it was set under
    ext: tuple[bytes, ...] = ()  # ExtGState names, the last applied last
    line: tuple = ()  # line width, dash, ...: (operator, operands)
    tags: tuple[int, ...] = ()  # the marked content it is in, numbered in page order

    @property
    def linear(self) -> tuple[float, ...]:
        """The linear part of text space to page space."""
        (a, b, c, d), (p, q, r, s) = self.text_matrix, self.ctm[:4]
        return a * p + b * r, a * q + b * s, c * p + d * r, c * q + d * s

    def same(self, o: Look) -> bool:
        return (all(abs(x - y) < 1e-4 * (1 + abs(x)) for x, y in zip(self.linear, o.linear))
                and (self.fill, self.stroke, self.render, self.clip, self.ext, self.line, self.tags)
                == (o.fill, o.stroke, o.render, o.clip, o.ext, o.line, o.tags))


PATH = {b"m", b"l", b"c", b"v", b"y", b"h", b"re"}
PATH_END = {b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"S", b"s", b"n"}
FILL = {b"g", b"rg", b"k", b"cs", b"sc", b"scn"}
STROKE = {b"G", b"RG", b"K", b"CS", b"SC", b"SCN"}
LINE = {b"w", b"J", b"j", b"M", b"d", b"ri", b"i"}


class _LookTracker:
    """Follows the operators of a page and keeps its ``Look``."""

    def __init__(self) -> None:
        self.now = Look()
        self.stack: list[Look] = []
        self.painted = 0  # drawings so far that are not text
        self.tags = 0
        self.path_from: int | None = None  # where the current path starts in the stream
        self.clipping: tuple | None = None

    def step(self, op: bytes, operands: list, data: bytes, lead: int, at: int) -> None:
        """One operator: its operands start after ``lead`` and it starts at ``at``."""
        now = self.now
        if op in PATH:
            if self.path_from is None:
                self.path_from = lead
        elif op in (b"W", b"W*"):
            path = b" ".join(data[self.path_from if self.path_from is not None else lead:at].split())
            self.clipping = (now.ctm, path, op)
        elif op in PATH_END:
            if op != b"n":
                self.painted += 1
            if self.clipping is not None and self.clipping not in now.clip:
                self.now = replace(now, clip=(*now.clip, self.clipping))
            self.path_from = self.clipping = None
        elif op in (b"sh", b"Do", b"EI"):
            self.painted += 1
        elif op == b"q":
            self.stack.append(now)
        elif op == b"Q":
            # marked content and the text matrix are not part of the graphics state
            self.now = replace(self.stack.pop() if self.stack else Look(), tags=now.tags,
                               text_matrix=now.text_matrix)
        elif op == b"cm" and (m := _nums(operands, 6)):
            (a, b, c, d, e, f), (p, q, r, s, t, u) = m, now.ctm
            self.now = replace(now, ctm=(a * p + b * r, a * q + b * s, c * p + d * r, c * q + d * s,
                                         e * p + f * r + t, e * q + f * s + u))
        elif op == b"BT":
            self.now = replace(now, text_matrix=(1.0, 0.0, 0.0, 1.0))
        elif op == b"Tm" and (m := _nums(operands, 6)):
            self.now = replace(now, text_matrix=m[:4])
        elif op == b"Tr" and (m := _nums(operands, 1)):
            self.now = replace(now, render=m[0])
        elif op in FILL or op in STROKE:
            key = "fill" if op in FILL else "stroke"
            value = (op.decode().lower(), *(_plain(t) for t in operands))
            if op.lower() in (b"sc", b"scn"):  # in the colour space chosen before
                was = getattr(now, key)
                value = (*(was[:2] if was[0] == "cs" else was), *value[1:])
            self.now = replace(now, **{key: value if key == "fill" or value[0] != "g" else ("G", *value[1:])})
        elif op == b"gs" and operands:
            name = _plain(operands[-1])
            self.now = replace(now, ext=(*(n for n in now.ext if n != name), name))
        elif op in LINE:
            kept = tuple(v for v in now.line if v[0] != op)
            self.now = replace(now, line=tuple(sorted((*kept, (op, *map(str, map(_plain, operands)))))))
        elif op in (b"BDC", b"BMC"):
            self.tags += 1
            self.now = replace(now, tags=(*now.tags, self.tags))
        elif op == b"EMC":
            self.now = replace(now, tags=now.tags[:-1])


def _plain(tok):
    """An operand as a value that compares equal however it is written."""
    if isinstance(tok, tuple):  # an array
        return tuple(_plain(t) for t in tok[3])
    n = _num(tok)
    return tok.value if n is None else n


def _nums(operands: list, count: int) -> tuple[float, ...] | None:
    vals = [_num(t) for t in operands[-count:]]
    return tuple(vals) if len(vals) == count and None not in vals else None


@dataclass(frozen=True)
class TextOp:
    """One text-show operator with the byte spans needed to rewrite it."""

    ordinal: int  # index among the page's text-show operators, in drawing order
    stream_index: int
    operator: str  # "Tj" | "TJ" | "'" | '"'
    operand_span: tuple[int, int]  # bytes of the string, or of the whole [ ... ] array
    operator_span: tuple[int, int]  # bytes of the operator keyword
    members: tuple[Token, ...]  # strings and (for TJ) numbers, in order
    state: TextState
    lead: int = 0  # where its operands may start: the end of the operator before it
    look: Look = Look()
    painted: int = 0  # drawings (not text) on the page before it

    @property
    def strings(self) -> list[Token]:
        return [m for m in self.members if m.kind in ("str", "hexstr")]


def _num(tok) -> float | None:
    if isinstance(tok, Token) and tok.kind == "num":
        try:
            return float(tok.value)
        except ValueError:
            return None
    return None


def text_ops(streams: list[bytes]) -> tuple[list[TextOp], list[str]]:
    """Every text-show operator of a page (streams logically concatenated), in
    drawing order, with its text state. Notes list constructs not followed
    (Form XObjects via ``Do``)."""
    ops: list[TextOp] = []
    notes: list[str] = []
    st = TextState()
    stack: list[TextState] = []
    look = _LookTracker()
    for si, data in enumerate(streams):
        look.path_from = look.clipping = None  # an offset counts in one stream only
        operands: list = []  # Token, or ("array", start, end, [Token...])
        arr_start: list[tuple[int, list[Token]]] = []
        lead = 0
        for tok in tokenize(data):
            if tok.kind == "[":
                arr_start.append((tok.start, []))
                continue
            if tok.kind == "]":
                if not arr_start:  # damaged stream: a stray "]" (MuPDF skips it too)
                    notes.append(f"unbalanced ']' at byte {tok.start}")
                    continue
                start, items = arr_start.pop()
                if arr_start:
                    arr_start[-1][1].extend(items)
                else:
                    operands.append(("array", start, tok.end, items))
                continue
            if arr_start:
                arr_start[-1][1].append(tok)
                continue
            if tok.kind != "op":
                operands.append(tok)
                continue
            op = tok.value
            look.step(op, operands, data, lead, tok.start)
            if op == b"q":
                stack.append(st)
            elif op == b"Q":
                st = stack.pop() if stack else TextState()
            elif op == b"Tf" and len(operands) >= 2 and isinstance(operands[-2], Token) \
                    and operands[-2].kind == "name":
                size = _num(operands[-1])
                st = replace(st, font=operands[-2].value.decode("latin-1"),
                             size=size if size is not None else st.size)
            elif op == b"Tc" and operands and _num(operands[-1]) is not None:
                st = replace(st, char_spacing=_num(operands[-1]))
            elif op == b"Tw" and operands and _num(operands[-1]) is not None:
                st = replace(st, word_spacing=_num(operands[-1]))
            elif op == b"Ts" and operands and _num(operands[-1]) is not None:
                st = replace(st, rise=_num(operands[-1]))
            elif op == b"Tz" and operands and _num(operands[-1]) is not None:
                st = replace(st, h_scale=_num(operands[-1]) / 100)
            elif op in TEXT_SHOW:
                name = op.decode()
                last = operands[-1] if operands else None
                if op == b'"' and len(operands) >= 3:
                    # aw ac string " : sets Tw and Tc, then shows
                    aw, ac = _num(operands[-3]), _num(operands[-2])
                    st = replace(st, char_spacing=ac if ac is not None else st.char_spacing,
                                 word_spacing=aw if aw is not None else st.word_spacing)
                if op == b"TJ" and isinstance(last, tuple):
                    _, a, b, items = last
                    members = tuple(t for t in items if t.kind in ("str", "hexstr", "num"))
                    ops.append(TextOp(len(ops), si, name, (a, b), (tok.start, tok.end), members, st, lead,
                                      look.now, look.painted))
                elif op != b"TJ" and isinstance(last, Token) and last.kind in ("str", "hexstr"):
                    ops.append(TextOp(len(ops), si, name, (last.start, last.end), (tok.start, tok.end),
                                      (last,), st, lead, look.now, look.painted))
            elif op == b"Do" and operands and isinstance(operands[-1], Token):
                notes.append("Do /" + operands[-1].value.decode("latin-1"))
            operands.clear()
            lead = tok.end
    return ops, notes
