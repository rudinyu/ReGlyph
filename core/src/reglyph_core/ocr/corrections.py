"""Corrected readings, and the record of corrections (plan A2, ADR 0018).

When OCR misreads a line, the user can correct the reading without changing
the picture. Two things are kept, both on the user's computer only:

* **Corrected readings** (``readings.json``): for one state of one page (the
  OCR cache key names it), the line's box, what was read and what is right.
  They are applied whenever results are served (after the word list), so
  search, copy and a searchable PDF get the corrected text. Always kept: a
  correction is the user's work on the document.
* **The record** (``training/``), only when the user turned it on: the line's
  picture (PNG, as OCR saw it), what was read, what is right, the character
  height and the page's kind, for a private test set and, later, training
  (plan A3, A4). At most ``LIMIT_BYTES``; the oldest go first.

The same misreading corrected twice or more is offered for the word list.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from .choose import first_reading

FLAG = "corrected"
LIMIT_BYTES = 500 << 20
SUGGEST_AFTER = 2  # corrections of the same misreading before it is offered for the word list
MIN_SPAN_IOU = 0.5


# ------------------------------------------------------------------ geometry

def _bbox(quad) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    return min(xs), min(ys), max(xs), max(ys)


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _lerp(p, q, t: float) -> list[float]:
    return [round(p[0] + (q[0] - p[0]) * t, 2), round(p[1] + (q[1] - p[1]) * t, 2)]


def _split(left: list, right: list, n: int) -> list[list]:
    """``n`` quads side by side from a left edge (top-left, bottom-left) to a
    right edge (top-right, bottom-right)."""
    (tl, bl), (tr, br) = left, right
    out = []
    for k in range(n):
        a, b = k / n, (k + 1) / n
        out.append([_lerp(tl, tr, a), _lerp(tl, tr, b), _lerp(bl, br, b), _lerp(bl, br, a)])
    return out


# ------------------------------------------------------------------ applying

def _best_span(line: dict, fix: dict) -> tuple[int, int] | None:
    """Where in ``line`` the corrected stretch is: an occurrence of what was read
    (or of the correction, once applied) whose characters lie where it was."""
    text, chars = line["text"], line["chars"]
    box = _bbox(fix["quad"])
    best = None
    # what the model read first counts too: the line was corrected when the app showed that
    for text, needle in ((text, fix["read"]), (first_reading(line), fix["read"]), (text, fix["text"])):
        start = text.find(needle)
        while start >= 0:
            end = start + len(needle)
            span = _bbox([p for c in chars[start:end] for p in c["quad"]])
            iou = _iou(span, box)
            if iou >= MIN_SPAN_IOU and (best is None or iou > best[0]):
                best = (iou, start, end, needle == fix["text"])
            start = text.find(needle, start + 1)
        if best is not None:
            break
    if best is None or best[3]:
        return None  # not on this line, or corrected already
    return best[1], best[2]


def apply_line(line: dict, fixes: list[dict]) -> dict:
    """``line`` with the corrections that belong to it; the same object when none do."""
    text, chars = line.get("text", ""), line.get("chars") or []
    if not fixes or not text or len(chars) != len(text):
        return line
    out = line
    for fix in fixes:
        span = _best_span(out, fix)
        if span is None:
            continue
        start, end = span
        old = out["chars"]
        first, last = old[start]["quad"], old[end - 1]["quad"]
        if line.get("orientation"):  # a column: from the top edge down
            quads = [[tl, tr, br, bl] for tl, bl, br, tr in
                     _split([first[0], first[1]], [last[3], last[2]], len(fix["text"]))]
        else:
            quads = _split([first[0], first[3]], [last[1], last[2]], len(fix["text"]))
        new_chars = [{"char": ch, "quad": q, "confidence": 1.0, "flags": [FLAG], "alternatives": []}
                     for ch, q in zip(fix["text"], quads)]
        chars2 = [*old[:start], *new_chars, *old[end:]]
        out = {**out, "chars": chars2, "text": "".join(c["char"] for c in chars2)}
    return out


def apply(res: dict | None, fixes: list[dict]) -> dict | None:
    """A result with its corrections (a new dict when anything changed)."""
    if res is None or not fixes or not res.get("lines"):
        return res
    lines = [apply_line(ln, fixes) for ln in res["lines"]]
    if all(a is b for a, b in zip(lines, res["lines"])):
        return res
    return {**res, "lines": lines}


def misreadings(read: str, right: str) -> list[tuple[str, str]]:
    """The words that differ between a reading and its correction, as
    (wrong, right): whole space-separated words, or the changed run of
    characters when the text has no spaces (Chinese)."""
    out = []
    a_words, b_words = read.split(), right.split()
    if len(a_words) > 1 or len(b_words) > 1:
        sm = SequenceMatcher(None, a_words, b_words, autojunk=False)
        for op, a0, a1, b0, b1 in sm.get_opcodes():
            if op == "replace" and a1 - a0 == b1 - b0:
                out += [(w, r) for w, r in zip(a_words[a0:a1], b_words[b0:b1]) if w != r]
        return out
    sm = SequenceMatcher(None, read, right, autojunk=False)
    for op, a0, a1, b0, b1 in sm.get_opcodes():
        if op == "replace":
            # with a character of context on each side, so that it names a word, not one letter
            a0c, b0c = max(0, a0 - 1), max(0, b0 - 1)
            out.append((read[a0c:min(len(read), a1 + 1)], right[b0c:min(len(right), b1 + 1)]))
    return out


# ------------------------------------------------------------------ the store

@dataclass
class Corrections:
    folder: Path
    _readings: dict | None = None  # cache key -> [fix]
    _lock: threading.RLock = field(default_factory=threading.RLock)

    # --- corrected readings
    @property
    def _readings_file(self) -> Path:
        return self.folder / "readings.json"

    def _load(self) -> dict:
        if self._readings is None:
            try:
                data = json.loads(self._readings_file.read_text("utf-8"))
                self._readings = data if isinstance(data, dict) else {}
            except (OSError, ValueError):
                self._readings = {}
        return self._readings

    def _save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self._readings_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._readings, ensure_ascii=False), "utf-8")
        os.replace(tmp, self._readings_file)

    def fixes(self, key: str) -> list[dict]:
        with self._lock:
            return list(self._load().get(key, ()))

    def correct(self, key: str, quad, read: str, text: str) -> None:
        """Keep (or, with ``text`` equal to ``read``, drop) one corrected reading."""
        box = _bbox(quad)
        with self._lock:
            fixes = []
            for f in self._load().get(key, []):
                here = _iou(_bbox(f["quad"]), box) >= MIN_SPAN_IOU
                if here and read == f["text"]:
                    read = f["read"]  # a correction of a corrected line keeps the first reading
                elif not (here and read == f["read"]):
                    fixes.append(f)
            if text != read:
                fixes.append({"quad": [list(map(float, p)) for p in quad], "read": read, "text": text,
                              "time": time.strftime("%Y-%m-%dT%H:%M:%S")})
            if fixes:
                self._readings[key] = fixes
            else:
                self._readings.pop(key, None)
            self._save()

    def suggestions(self, read: str, text: str, known=()) -> list[dict]:
        """Misreadings in this correction that were corrected ``SUGGEST_AFTER``
        times or more (this one included), for the word list."""
        with self._lock:
            seen = Counter(pair for fixes in self._load().values() for f in fixes
                           for pair in misreadings(f["read"], f["text"]))
        out = []
        known = set(known)
        for wrong, right in dict.fromkeys(misreadings(read, text)):
            if seen[(wrong, right)] < SUGGEST_AFTER:
                continue
            # a pair fixes exactly this misreading; a word of four or more characters fixes it
            # and its neighbours, but only one or two characters off (``user_lexicon``)
            if len(wrong) == len(right) and len(right) >= 2:
                line = f"{wrong} => {right}"
            elif len(right) >= 4:
                line = right
            else:
                continue  # the word list cannot say this
            if line in known or right in known:
                continue
            out.append({"wrong": wrong, "right": right, "count": seen[(wrong, right)], "line": line})
        return out

    # --- the record
    @property
    def _training(self) -> Path:
        return self.folder / "training"

    def settings(self) -> dict:
        try:
            s = json.loads((self._training / "settings.json").read_text("utf-8"))
            return {"enabled": bool(s.get("enabled")), "asked": bool(s.get("asked"))}
        except (OSError, ValueError, AttributeError):
            return {"enabled": False, "asked": False}

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._training.mkdir(parents=True, exist_ok=True)
            tmp = self._training / "settings.tmp"
            tmp.write_text(json.dumps({"enabled": enabled, "asked": True}), "utf-8")
            os.replace(tmp, self._training / "settings.json")

    def _entries(self) -> list[dict]:
        try:
            lines = (self._training / "index.jsonl").read_text("utf-8").splitlines()
        except OSError:
            return []
        out = []
        for ln in lines:
            try:
                out.append(json.loads(ln))
            except ValueError:
                continue
        return out

    def record(self, png: bytes, read: str, text: str, height_px: float, kind: str, dpi: float,
               name: str, page: int) -> str | None:
        """Keep one corrected line, when the record is on. Returns its id."""
        if not self.settings()["enabled"]:
            return None
        with self._lock:
            lines = self._training / "lines"
            lines.mkdir(parents=True, exist_ok=True)
            rid = uuid.uuid4().hex[:16]
            (lines / f"{rid}.png").write_bytes(png)
            entry = {"id": rid, "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "read": read, "text": text,
                     "height_px": round(height_px, 1), "kind": kind, "dpi": round(dpi), "file": name,
                     "page": page}
            with (self._training / "index.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            self._prune()
            return rid

    def _prune(self) -> None:
        entries = self._entries()
        sizes = {e["id"]: self._size(e["id"]) for e in entries}
        total = sum(sizes.values())
        if total <= LIMIT_BYTES:
            return
        keep = list(entries)
        while keep and total > LIMIT_BYTES:
            e = keep.pop(0)
            total -= sizes[e["id"]]
            (self._training / "lines" / f"{e['id']}.png").unlink(missing_ok=True)
        tmp = self._training / "index.tmp"
        tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in keep), "utf-8")
        os.replace(tmp, self._training / "index.jsonl")

    def _size(self, rid: str) -> int:
        try:
            return (self._training / "lines" / f"{rid}.png").stat().st_size
        except OSError:
            return 0

    def info(self) -> dict:
        with self._lock:
            entries = self._entries()
            readings = sum(len(v) for v in self._load().values())
        return {**self.settings(), "lines": len(entries), "bytes": sum(self._size(e["id"]) for e in entries),
                "readings": readings, "folder": str(self.folder)}

    def clear(self) -> None:
        """Delete the record and every corrected reading (the setting stays)."""
        with self._lock:
            settings = self.settings()
            shutil.rmtree(self._training / "lines", ignore_errors=True)
            (self._training / "index.jsonl").unlink(missing_ok=True)
            self._readings = {}
            self._readings_file.unlink(missing_ok=True)
            if settings["asked"]:
                self.set_enabled(settings["enabled"])

    def export(self, out: Path) -> int:
        """A zip of the record (index.jsonl and lines/), for a private test set
        or training. Returns how many lines it holds."""
        out = Path(out).expanduser().resolve()
        if self.folder.resolve() in out.parents:
            raise ValueError("choose a place outside ReGlyph's own folder")
        with self._lock:
            entries = [e for e in self._entries() if self._size(e["id"])]
            tmp = out.with_name(f".{out.name}.tmp")
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("index.jsonl", "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries))
                for e in entries:
                    z.write(self._training / "lines" / f"{e['id']}.png", f"lines/{e['id']}.png")
            os.replace(tmp, out)
        return len(entries)
