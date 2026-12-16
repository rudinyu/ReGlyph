"""Make text inside Form XObjects part of the page.

Filled-in contracts, invoices, letterheads and watermarks often draw their text
in a Form XObject: a content stream of its own that the page draws with ``Do``.
The editor works on the page's own streams, so before a page is first used every
``Do`` of a form that holds text is replaced by what it does (PDF 32000-1
section 8.10.1): save the graphics state, apply the form's Matrix, clip to its
BBox, draw its content, restore. The form itself is left as it is, so other
pages that draw it do not change when this page's text is edited.

The resources the content names are added to the page's under names of their
own. A form is left alone when its content would mean something else in the page
(patterns, whose matrix is relative to the form; default colour spaces;
optional content), and the page is put back as it was when it does not look the
same afterwards: the same glyphs at the same places, and the same picture.

This happens before any edit exists and always gives the same result, so the
places edits are recorded with stay valid. Marked content that belongs to the
form's own structure (``MCID``) loses that number in the page's copy, where it
would stand for something else.
"""

from __future__ import annotations

import re

import pymupdf

from .content_stream import Token, tokenize

MAX_DRAWS = 2000  # forms replaced on one page
MAX_BYTES = 20_000_000  # content added to one page
MAX_DEPTH = 8
MAX_SINGLE = 24  # forms tried one by one when all together do not look the same
CHECK_ZOOM = 1.0
CHECK_TOLERANCE = 24  # of 255: rounding in the rasteriser, not a visible change
PREFIX = "RGI"
_SHOWS_TEXT = re.compile(rb"T[jJ]|['\"]")
_REF = re.compile(r"^(\d+) \d+ R$")
_DEVICE_SPACES = {b"DeviceGray", b"DeviceRGB", b"DeviceCMYK", b"Pattern"}


class _Unfit(Exception):
    """The form's content cannot stand in the page."""


def _plain(name: bytes) -> bytes:
    """A name without its ``#xx`` escapes."""
    return re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), name)


def _entries(doc: pymupdf.Document, value: str) -> dict[bytes, str]:
    """The entries of a dictionary given as source text, or as a reference."""
    ref = _REF.match(value.strip())
    if ref:
        value = doc.xref_object(int(ref.group(1)), compressed=True)
    data = value.encode("utf-8", "surrogateescape")
    toks = list(tokenize(data))
    if not toks or toks[0].kind != "<<":
        return {}
    out: dict[bytes, str] = {}
    i = 1
    while i + 1 < len(toks) and toks[i].kind == "name":
        key = _plain(toks[i].value)
        j = i + 1
        depth = 0
        while j < len(toks):
            if toks[j].kind in ("<<", "["):
                depth += 1
            elif toks[j].kind in (">>", "]"):
                depth -= 1
            j += 1
            if depth == 0:
                break
        if toks[i + 1].kind == "num" and j + 1 < len(toks) and toks[j].kind == "num" \
                and toks[j + 1].kind == "op" and toks[j + 1].value == b"R":
            j += 2
        out[key] = data[toks[i + 1].start:toks[j - 1].end].decode("utf-8", "surrogateescape")
        i = j
    return out


def _numbers(doc: pymupdf.Document, xref: int, key: str, count: int) -> list[float] | None:
    t, v = doc.xref_get_key(xref, key)
    if t == "xref":
        v = doc.xref_object(int(v.split()[0]), compressed=True)
    elif t == "null":
        return None
    nums = re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)", v)
    if len(nums) != count:
        raise _Unfit(key)
    return [float(n) for n in nums]


def _num(v: float) -> str:
    s = f"{v:.8f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


class _Resources:
    """The page's resources: what is there, and adding to it."""

    def __init__(self, doc: pymupdf.Document, page_xref: int):
        self.doc = doc
        t, v = doc.xref_get_key(page_xref, "Resources")
        if t not in ("xref", "dict"):
            raise _Unfit("the page inherits its resources")
        self.holder = int(v.split()[0]) if t == "xref" else page_xref
        self.prefix = "" if t == "xref" else "Resources/"
        self.have: dict[str, dict[bytes, str]] = {}
        self.added = 0

    def entries(self, kind: str) -> dict[bytes, str]:
        if kind not in self.have:
            t, v = self.doc.xref_get_key(self.holder, self.prefix + kind)
            self.have[kind] = _entries(self.doc, v) if t in ("xref", "dict") else {}
        return self.have[kind]

    def name_for(self, kind: str, value: str) -> bytes:
        """The page's name for a resource, added to it if it has none."""
        have = self.entries(kind)
        for name, v in have.items():
            if v == value and re.fullmatch(rb"[A-Za-z0-9_.+-]+", name):
                return name
        while (name := f"{PREFIX}{self.added}").encode() in have:
            self.added += 1
        t, v = self.doc.xref_get_key(self.holder, self.prefix + kind)
        if t == "xref":
            self.doc.xref_set_key(int(v.split()[0]), name, value)
        elif t == "dict":
            self.doc.xref_set_key(self.holder, f"{self.prefix}{kind}/{name}", value)
        else:
            self.doc.xref_set_key(self.holder, self.prefix + kind, f"<</{name} {value}>>")
        have[name.encode()] = value
        return name.encode()


class _Forms:
    """The forms of one document page, read once."""

    def __init__(self, doc: pymupdf.Document, res: _Resources):
        self.doc = doc
        self.res = res
        self._content: dict[int, bytes | None] = {}
        self._text: dict[int, bool] = {}

    def form_xref(self, value: str | None) -> int:
        """The object a resource names, if it is a form; else 0."""
        ref = _REF.match(value or "")
        if not ref or self.doc.xref_get_key(int(ref.group(1)), "Subtype")[1] != "/Form":
            return 0
        return int(ref.group(1))

    def own_resources(self, xref: int) -> dict[bytes, str] | None:
        t, v = self.doc.xref_get_key(xref, "Resources")
        return _entries(self.doc, v) if t in ("xref", "dict") else None

    def has_text(self, xref: int, depth: int = 0) -> bool:
        if xref in self._text:
            return self._text[xref]
        self._text[xref] = False  # a form that draws itself
        found = bool(_SHOWS_TEXT.search(self.doc.xref_stream(xref) or b""))
        if not found and depth < MAX_DEPTH:
            inner = _entries(self.doc, (self.own_resources(xref) or {}).get(b"XObject", "<<>>"))
            found = any(self.has_text(x, depth + 1) for v in inner.values() if (x := self.form_xref(v)))
        self._text[xref] = found
        return found

    def family(self, xref: int) -> set[int]:
        """The form and every form drawn inside it."""
        seen: set[int] = set()
        todo = [xref]
        while todo:
            x = todo.pop()
            if x not in seen:
                seen.add(x)
                inner = _entries(self.doc, (self.own_resources(x) or {}).get(b"XObject", "<<>>"))
                todo += [y for v in inner.values() if (y := self.form_xref(v))]
        return seen

    def content(self, xref: int) -> bytes | None:
        """What drawing the form does, as page content; None if it must stay a form."""
        if xref not in self._content:
            try:
                self._content[xref] = self._build(xref)
            except (_Unfit, ValueError, UnicodeError):
                self._content[xref] = None
        return self._content[xref]

    def _build(self, xref: int) -> bytes:
        doc = self.doc
        if doc.xref_get_key(xref, "OC")[0] != "null":
            raise _Unfit("optional content")
        matrix = _numbers(doc, xref, "Matrix", 6)
        box = _numbers(doc, xref, "BBox", 4)
        if box is None:
            raise _Unfit("BBox")
        own = self.own_resources(xref)
        kinds = {k: _entries(doc, (own or {}).get(k.encode(), "<<>>"))
                 for k in ("Font", "XObject", "ExtGState", "ColorSpace", "Shading", "Properties")}
        if any(n.startswith(b"Default") for n in kinds["ColorSpace"]):
            raise _Unfit("default colour space")
        data = doc.xref_stream(xref) or b""
        edits: list[tuple[int, int, bytes]] = []

        def rename(kind: str, tok) -> None:
            if own is None:  # an old form that uses the page's resources
                return
            value = kinds[kind].get(_plain(tok.value))
            if value is None:
                raise _Unfit(f"{kind} is not there")
            edits.append((tok.start, tok.end, b"/" + self.res.name_for(kind, value)))

        depth = 0
        in_text = False
        args: list[Token] = []
        for tok in tokenize(data):
            if tok.kind == "inline_image":
                continue
            if tok.kind != "op":
                args.append(tok)
                continue
            op = tok.value
            last = args[-1] if args else None
            named = last is not None and last.kind == "name"
            if op == b"q":
                depth += 1
            elif op == b"Q":
                depth -= 1
                if depth < 0:
                    raise _Unfit("unbalanced Q")
            elif op == b"BT":
                in_text = True
            elif op == b"ET":
                in_text = False
            elif op == b"Tf" and len(args) >= 2 and args[-2].kind == "name":
                rename("Font", args[-2])
            elif op == b"Do" and named:
                rename("XObject", last)
            elif op == b"gs" and named:
                rename("ExtGState", last)
            elif op == b"sh" and named:
                rename("Shading", last)
            elif op in (b"cs", b"CS") and named:
                if last.value == b"Pattern":
                    raise _Unfit("pattern")
                if last.value not in _DEVICE_SPACES:
                    rename("ColorSpace", last)
            elif op in (b"scn", b"SCN") and named:
                raise _Unfit("pattern")
            elif op in (b"BDC", b"DP"):
                if len(args) == 2 and named:
                    rename("Properties", last)
                elif any(a.kind == "name" and a.value == b"MCID" for a in args):
                    if op == b"DP":
                        raise _Unfit("marked point")
                    edits.append((args[1].start, tok.end, b"BMC"))
            elif op == b"ID":  # the dictionary of an inline image
                for key, value in zip(args[::2], args[1::2]):
                    if key.kind == "name" and key.value in (b"CS", b"ColorSpace") and value.kind == "name" \
                            and _plain(value.value) in kinds["ColorSpace"]:
                        rename("ColorSpace", value)
            args = []
        if in_text:
            raise _Unfit("open text object")
        out, at = [], 0
        for a, b, new in edits:
            out += [data[at:a], new]
            at = b
        body = b"".join(out) + data[at:]
        head = "q "
        if matrix is not None:
            head += " ".join(_num(v) for v in matrix) + " cm "
        x0, y0, x1, y1 = min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])
        head += f"{_num(x0)} {_num(y0)} {_num(x1 - x0)} {_num(y1 - y0)} re W n\n"
        return head.encode() + body + b"\n" + b"Q " * (depth + 1)


def _replace_draws(data: bytes, forms: _Forms, only: set[int] | None, left: list[int]) -> bytes:
    """``data`` with the forms it draws (``only`` those) replaced by their content."""
    xobjects = forms.res.entries("XObject")
    out, at = [], 0
    in_text = False
    prev: Token | None = None
    for tok in tokenize(data):
        if tok.kind == "op":
            if tok.value in (b"BT", b"ET"):
                in_text = tok.value == b"BT"
            elif tok.value == b"Do" and prev is not None and prev.kind == "name" and not in_text:
                xref = forms.form_xref(xobjects.get(_plain(prev.value)))
                if xref and (only is None or xref in only) and forms.has_text(xref):
                    body = forms.content(xref)
                    if body is not None:
                        left[0] -= 1
                        left[1] -= len(body)
                        if min(left) < 0:
                            raise _Unfit("too much content")
                        out += [data[at:prev.start], body]
                        at = tok.end
        prev = tok
    return b"".join(out) + data[at:] if out else data


def _look(page: pymupdf.Page) -> tuple[list, bytes]:
    glyphs = [(c[0], c[1], c[2], s["size"], tuple(s["color"]), s["opacity"], s["type"])
              for s in page.get_texttrace() for c in s["chars"]]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(CHECK_ZOOM, CHECK_ZOOM), alpha=False, annots=False)
    return glyphs, pix.samples


def _same(a: tuple[list, bytes], b: tuple[list, bytes]) -> bool:
    import numpy as np

    if len(a[0]) != len(b[0]) or len(a[1]) != len(b[1]):
        return False
    for p, q in zip(a[0], b[0]):
        if p[:2] != q[:2] or p[4:] != q[4:] or abs(p[3] - q[3]) > 1e-2 \
                or abs(p[2][0] - q[2][0]) > 1e-2 or abs(p[2][1] - q[2][1]) > 1e-2:
            return False
    x, y = (np.frombuffer(s, np.uint8).astype(np.int16) for s in (a[1], b[1]))
    return bool(np.abs(x - y).max(initial=0) <= CHECK_TOLERANCE)


def inline_forms(doc: pymupdf.Document, pno: int) -> bool:
    """Replace the page's forms that hold text by their content. True when the
    page was changed; it looks the same either way."""
    if not doc.is_pdf:
        return False
    page = doc[pno]
    if not page.get_xobjects():
        return False
    xrefs = page.get_contents()
    if len(set(xrefs)) != len(xrefs):
        return False
    try:
        res = _Resources(doc, page.xref)
        forms = _Forms(doc, res)
        wanted = [x for v in res.entries("XObject").values() if (x := forms.form_xref(v)) and forms.has_text(x)]
    except (_Unfit, ValueError):
        return False
    if not wanted:
        return False
    original = [doc.xref_stream(x) or b"" for x in xrefs]
    before = None

    def attempt(streams: list[bytes], only: set[int] | None) -> list[bytes] | None:
        """The streams with forms replaced, when the page looks the same."""
        nonlocal before
        new = streams
        left = [MAX_DRAWS, MAX_BYTES]
        try:
            for _ in range(MAX_DEPTH):  # forms inside forms come to the page with their parent
                done = [_replace_draws(d, forms, only, left) for d in new]
                if done == new:
                    break
                new = done
        except (_Unfit, ValueError):
            return None
        if new == streams:
            return None
        before = before or _look(doc[pno])
        for x, d in zip(xrefs, new):
            doc.update_stream(x, d)
        if _same(before, _look(doc[pno])):
            return new
        for x, d in zip(xrefs, streams):
            doc.update_stream(x, d)
        return None

    if attempt(original, None) is not None:
        return True
    # something in there looks different: keep that form, take the others
    now = original
    for x in list(dict.fromkeys(wanted))[:MAX_SINGLE]:
        now = attempt(now, forms.family(x)) or now
    return now is not original
