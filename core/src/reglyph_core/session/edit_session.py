"""EditSession: the one entry point the UI uses for editing (plan section 10).

State is the original document plus an ordered list of edit records. Every
change (commit, undo, redo, turning an edit on or off) restores the affected
pages to their original content streams and replays the enabled edits on
them in order, so the result never depends on the path taken. Edits whose
text can no longer be found are reported as conflicts, never guessed.

The original file is never written. Render workers read a working copy that
is rewritten after each change; page revisions tell the UI which tiles to
reload.
"""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

import pymupdf

from .. import __version__
from ..document.pdf.editor import Anchor, EditOutcome, EditStatus, Layout, PdfEditor
from ..text.numbers import find_number, parse_format, reformat
from .xmp import add_edit_record

PROJECT_FORMAT = 1
PROJECT_SUFFIX = ".reglyph"


class SessionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class EditRecord:
    id: str
    timestamp: str
    page: int
    op: int
    start: int
    end: int
    old_text: str
    new_text: str
    layout: str
    allow_overflow: bool = False
    enabled: bool = True
    kind: str = "text"  # "text" | "number"
    engine: str = "pdf_text"

    @property
    def anchor(self) -> Anchor:
        return Anchor(self.page, self.op, self.start, self.end, self.old_text)


@dataclass
class Selection:
    page: int
    op: int
    start: int
    end: int
    text: str
    kind: str  # "text" | "number"
    rect: tuple[float, float, float, float]  # user space x0, y0, x1, y1
    font: str
    font_size: float
    embedded: bool
    editable: bool
    reason: str = ""
    default_layout: str = Layout.ALIGN_LEFT.value


@dataclass
class _Cmd:
    kind: str  # "add" | "replace" | "toggle"
    before: EditRecord | None
    after: EditRecord | None


@dataclass
class ApplyReport:
    statuses: dict[str, str] = field(default_factory=dict)  # edit id -> status
    page_revs: dict[int, int] = field(default_factory=dict)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class EditSession:
    def __init__(self, source: Path, work_dir: Path, source_sha256: str | None = None, font_index=None):
        self.source = Path(source).resolve()
        self.source_sha256 = source_sha256 or _sha256(self.source)
        self.doc = pymupdf.open(str(self.source))
        if not self.doc.is_pdf:
            self.doc.close()
            raise SessionError("unsupported", "only PDF text can be edited in this version")
        self.font_index = font_index
        self.editor = PdfEditor(self.doc, self._fallbacks(self.doc))
        self.records: list[EditRecord] = []
        self.statuses: dict[str, str] = {}
        self._undo: list[_Cmd] = []
        self._redo: list[_Cmd] = []
        self.page_rev: dict[int, int] = {}
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._work_seq = 0
        self.work_path: Path = self.source  # workers read the original until the first edit
        self.signature_warning_acknowledged = False

    def _fallbacks(self, doc):
        from ..fonts.embed import FallbackFonts

        return FallbackFonts(doc, self.font_index) if self.font_index is not None else None

    @property
    def is_signed(self) -> bool:
        return self.doc.get_sigflags() > 0

    def close(self) -> None:
        self.doc.close()
        for p in self.work_dir.glob(f"{self._prefix()}*.pdf"):
            p.unlink(missing_ok=True)

    def _prefix(self) -> str:
        return f"w{id(self):x}_"

    # ------------------------------------------------------------ coordinates

    def _to_mu(self, pno: int, x: float, y: float) -> tuple[float, float]:
        p = pymupdf.Point(x, y) * self.doc[pno].transformation_matrix
        return p.x, p.y

    def _rect_to_user(self, pno: int, r) -> tuple[float, float, float, float]:
        inv = ~self.doc[pno].transformation_matrix
        rr = pymupdf.Rect(r)
        pts = [rr.tl * inv, rr.br * inv, rr.tr * inv, rr.bl * inv]
        xs, ys = [p.x for p in pts], [p.y for p in pts]
        return (round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3))

    # ------------------------------------------------------------ selection

    def select(self, pno: int, x: float, y: float, mode: str = "word") -> Selection | None:
        """Selection under user-space point (x, y). mode: char | word | line."""
        with self.editor.lock:
            if not 0 <= pno < self.doc.page_count:
                raise SessionError("invalid_params", f"page {pno} out of range")
            xm, ym = self._to_mu(pno, x, y)
            m = self.editor.page_model(pno)
            if m.problem:
                hit = self._raw_hit(pno, xm, ym)
                if hit is None:
                    return None
                return Selection(pno, -1, 0, 0, hit[0], "text", self._rect_to_user(pno, hit[1]), hit[2], hit[3],
                                 True, False, m.problem)
            found = self.editor.glyph_at(pno, xm, ym)
            if found is None:
                return None
            _, gi = found
            g = m.glyphs[gi]
            text = self.editor.op_text(pno, g.op)
            start, end, kind = self._expand(text, g.index, mode)
            if start == end:
                return None
            glyphs = m.by_op[g.op][start:end]
            rect = (min(q.bbox[0] for q in glyphs), min(q.bbox[1] for q in glyphs),
                    max(q.bbox[2] for q in glyphs), max(q.bbox[3] for q in glyphs))
            codec = self.editor.codec_for(pno, m.ops[g.op])
            from ..document.pdf.editor import SUBSET_TAG
            sel_text = text[start:end]
            layout = Layout.ALIGN_LEFT
            if kind == "number" and sel_text.strip() == text.strip():
                layout = Layout.ALIGN_DECIMAL if "." in sel_text else Layout.ALIGN_RIGHT
            return Selection(pno, g.op, start, end, sel_text, kind, self._rect_to_user(pno, rect),
                             SUBSET_TAG.sub("", codec.base_font), m.ops[g.op].state.size,
                             codec.program_kind != "", True, "", layout.value)

    def _raw_hit(self, pno, xm, ym):
        for span in self.doc[pno].get_texttrace():
            for ch in span["chars"]:
                r = pymupdf.Rect(ch[3])
                if r.contains(pymupdf.Point(xm, ym)):
                    return chr(ch[0]), r, span["font"], span["size"]
        return None

    @staticmethod
    def _expand(text: str, i: int, mode: str) -> tuple[int, int, str]:
        if mode == "line":
            s, e = 0, len(text)
            while s < e and text[s].isspace():
                s += 1
            while e > s and text[e - 1].isspace():
                e -= 1
            kind = "number" if parse_format(text[s:e]) else "text"
            return s, e, kind
        num = find_number(text, i)
        if mode == "word" and num:
            return num[0], num[1], "number"
        if mode == "char" or text[i].isspace():
            return i, i + 1, "number" if text[i].isdigit() else "text"

        def cls(c: str) -> str:
            if c.isspace():
                return "space"
            if "㐀" <= c <= "鿿" or "豈" <= c <= "﫿" or "\U00020000" <= c <= "\U0003134f":
                return "han"
            if c.isalnum() or c in "_'’-":
                return "word"
            return "punct" + c
        k = cls(text[i])
        s = e = i
        while s > 0 and cls(text[s - 1]) == k:
            s -= 1
        while e < len(text) and cls(text[e]) == k:
            e += 1
        return s, e, "text"

    # ------------------------------------------------------------ preview / commit

    def _prepare(self, sel: Selection, new_text: str) -> tuple[str, str]:
        kind = sel.kind
        if kind == "number":
            formatted = reformat(sel.text, new_text)
            if formatted is not None:
                return formatted, "number"
        return new_text, "text"

    def preview(self, sel: Selection, new_text: str, layout: str | None, scale: float, out_dir: Path,
                allow_overflow: bool = False) -> dict:
        """Render the selection's line area with the edit applied, without keeping it."""
        text, _ = self._prepare(sel, new_text)
        lay = Layout(layout or sel.default_layout)
        with self.editor.lock:
            pno = sel.page
            xrefs = self.doc[pno].get_contents()
            saved = {x: self.doc.xref_stream(x) for x in xrefs}
            anchor = Anchor(pno, sel.op, sel.start, sel.end, sel.text)
            dry = self.editor.replace(anchor, text, lay, allow_overflow, dry_run=True)
            result = self._outcome_dict(dry, text)
            if dry.status != EditStatus.OK and not (dry.status == EditStatus.OVERFLOW and allow_overflow):
                return result
            sel_mu = pymupdf.Rect(self._user_rect_to_mu(pno, sel.rect))
            area = sel_mu | pymupdf.Rect(dry.rect_mu)
            area = pymupdf.Rect(area.x0 - 2, area.y0 - 2, area.x1 + 2, area.y1 + 2) & self.doc[pno].rect
            try:
                self.editor.replace(anchor, text, lay, allow_overflow=True)
                pix = self.doc[pno].get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=area, alpha=False)
            finally:
                for x, data in saved.items():
                    self.doc.update_stream(x, data)
                self.editor.invalidate(pno)
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / f"preview_{uuid.uuid4().hex[:12]}.png"
            f.write_bytes(pix.tobytes("png"))
            result.update(file=str(f), rect=self._rect_to_user(pno, area), w=pix.width, h=pix.height)
            return result

    def _user_rect_to_mu(self, pno, rect):
        x0, y0, x1, y1 = rect
        a = pymupdf.Point(x0, y0) * self.doc[pno].transformation_matrix
        b = pymupdf.Point(x1, y1) * self.doc[pno].transformation_matrix
        return (min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y))

    @staticmethod
    def _outcome_dict(o: EditOutcome, text: str) -> dict:
        return {"status": o.status.value, "detail": o.detail, "text": text,
                "width_delta_pt": round(o.width_delta_pt, 3), "overflow_pt": round(o.overflow_pt, 3),
                "missing": o.missing, "fallback_font": o.fallback_font}

    def commit(self, sel: Selection, new_text: str, layout: str | None = None,
               allow_overflow: bool = False) -> tuple[dict, ApplyReport]:
        text, kind = self._prepare(sel, new_text)
        lay = Layout(layout or sel.default_layout)
        with self.editor.lock:
            anchor = Anchor(sel.page, sel.op, sel.start, sel.end, sel.text)
            dry = self.editor.replace(anchor, text, lay, allow_overflow, dry_run=True)
            if dry.status != EditStatus.OK:
                return self._outcome_dict(dry, text), ApplyReport()
            # Editing text that an earlier edit produced: amend that edit.
            prev = next((r for r in reversed(self.records) if r.enabled and r.page == sel.page and r.op == sel.op
                         and r.start == sel.start and r.new_text == sel.text), None)
            if prev is not None:
                new = replace(prev, new_text=text, layout=lay.value, allow_overflow=allow_overflow,
                              timestamp=_now())
                cmd = _Cmd("replace", prev, new)
            else:
                new = EditRecord(uuid.uuid4().hex[:12], _now(), sel.page, sel.op, sel.start, sel.end,
                                 sel.text, text, lay.value, allow_overflow, True, kind)
                cmd = _Cmd("add", None, new)
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            report = self._replay({sel.page})
            out = self._outcome_dict(dry, text)
            out["edit_id"] = new.id
            out["status"] = report.statuses.get(new.id, out["status"])
            return out, report

    # ------------------------------------------------------------ history

    def _do(self, cmd: _Cmd) -> None:
        if cmd.kind == "add":
            self.records.append(cmd.after)
        else:
            i = next(i for i, r in enumerate(self.records) if r.id == cmd.before.id)
            self.records[i] = cmd.after

    def _undo_cmd(self, cmd: _Cmd) -> None:
        if cmd.kind == "add":
            self.records = [r for r in self.records if r.id != cmd.after.id]
        else:
            i = next(i for i, r in enumerate(self.records) if r.id == cmd.after.id)
            self.records[i] = cmd.before

    def undo(self) -> ApplyReport:
        with self.editor.lock:
            if not self._undo:
                return ApplyReport()
            cmd = self._undo.pop()
            self._undo_cmd(cmd)
            self._redo.append(cmd)
            return self._replay({(cmd.after or cmd.before).page})

    def redo(self) -> ApplyReport:
        with self.editor.lock:
            if not self._redo:
                return ApplyReport()
            cmd = self._redo.pop()
            self._do(cmd)
            self._undo.append(cmd)
            return self._replay({(cmd.after or cmd.before).page})

    def set_enabled(self, edit_id: str, enabled: bool) -> ApplyReport:
        with self.editor.lock:
            rec = next((r for r in self.records if r.id == edit_id), None)
            if rec is None:
                raise SessionError("not_found", f"unknown edit {edit_id}")
            if rec.enabled == enabled:
                return ApplyReport()
            cmd = _Cmd("toggle", rec, replace(rec, enabled=enabled))
            self._do(cmd)
            self._undo.append(cmd)
            self._redo.clear()
            return self._replay({rec.page})

    def history(self) -> dict:
        return {"edits": [dict(asdict(r), status=self.statuses.get(r.id, "ok" if r.enabled else "disabled"))
                          for r in self.records],
                "can_undo": bool(self._undo), "can_redo": bool(self._redo)}

    # ------------------------------------------------------------ replay

    def _apply_records(self, editor: PdfEditor, pages: set[int]) -> dict[str, str]:
        statuses = {}
        for pno in sorted(pages):
            editor.restore_page(pno)
            for r in self.records:
                if r.page != pno:
                    continue
                if not r.enabled:
                    statuses[r.id] = "disabled"
                    continue
                o = editor.replace(r.anchor, r.new_text, Layout(r.layout), allow_overflow=True)
                statuses[r.id] = o.status.value
        return statuses

    def _replay(self, pages: set[int]) -> ApplyReport:
        statuses = self._apply_records(self.editor, pages)
        self.statuses.update(statuses)
        for pno in pages:
            self.page_rev[pno] = self.page_rev.get(pno, 0) + 1
        self._write_working_copy()
        return ApplyReport(statuses, {p: self.page_rev[p] for p in pages})

    def _write_working_copy(self) -> None:
        self._work_seq += 1
        path = self.work_dir / f"{self._prefix()}{self._work_seq}.pdf"
        self.doc.save(str(path), garbage=0, deflate=False)
        old = self.work_path
        self.work_path = path
        # keep the previous copy: workers may still be rendering from it
        for p in self.work_dir.glob(f"{self._prefix()}*.pdf"):
            if p not in (path, old):
                p.unlink(missing_ok=True)

    # ------------------------------------------------------------ export

    def save_as(self, out: Path, xmp: bool = True) -> dict:
        out = Path(out).expanduser().resolve()
        if out == self.source or (out.exists() and os.path.samefile(out, self.source)):
            raise SessionError("refused", "ReGlyph never overwrites the original file; choose another name")
        if out.parent == self.work_dir.resolve():
            raise SessionError("refused", "choose a location outside the ReGlyph cache")
        enabled = [r for r in self.records if r.enabled]
        tmp = out.with_name(f".{out.name}.reglyph-tmp")
        t0 = time.perf_counter()
        with self.editor.lock:
            if self.is_signed:
                # Keep the signed revision byte-for-byte; append the edits as an
                # incremental update (plan section 4, step 7).
                shutil.copyfile(self.source, tmp)
                d = pymupdf.open(str(tmp))
                ed = PdfEditor(d, self._fallbacks(d))
                statuses = self._apply_records(ed, {r.page for r in enabled})
                if xmp:
                    d.set_xml_metadata(add_edit_record(d.get_xml_metadata(), __version__, len(enabled), _now()))
                d.save(str(tmp), incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
                d.close()
                incremental = True
            else:
                statuses = dict(self.statuses)
                before = self.doc.get_xml_metadata()
                if xmp:
                    self.doc.set_xml_metadata(add_edit_record(before, __version__, len(enabled), _now()))
                try:
                    self.doc.save(str(tmp), garbage=3, deflate=True)
                finally:
                    if xmp:
                        self.doc.set_xml_metadata(before)
                incremental = False
        os.replace(tmp, out)
        conflicts = [r.id for r in enabled if statuses.get(r.id) not in (None, "ok")]
        return {"path": str(out), "edits": len(enabled) - len(conflicts), "conflicts": conflicts,
                "overflow": [r.id for r in enabled if r.allow_overflow],
                "incremental": incremental, "xmp": xmp, "is_signed": self.is_signed,
                "ms": round((time.perf_counter() - t0) * 1000, 1)}

    # ------------------------------------------------------------ project file

    def save_project(self, path: Path) -> str:
        path = Path(path).expanduser().resolve()
        if path.suffix != PROJECT_SUFFIX:
            path = path.with_suffix(PROJECT_SUFFIX)
        manifest = {"format_version": PROJECT_FORMAT, "app": f"ReGlyph {__version__}", "saved": _now(),
                    "source_path": str(self.source), "source_sha256": self.source_sha256,
                    "signature_warning_acknowledged": self.signature_warning_acknowledged}
        tmp = path.with_name(f".{path.name}.tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
            z.writestr("edits.jsonl", "".join(json.dumps(asdict(r), ensure_ascii=False) + "\n"
                                              for r in self.records))
        os.replace(tmp, path)
        return str(path)

    @staticmethod
    def read_project(path: Path) -> tuple[dict, list[EditRecord]]:
        try:
            with zipfile.ZipFile(path) as z:
                manifest = json.loads(z.read("manifest.json"))
                lines = z.read("edits.jsonl").decode("utf-8").splitlines()
        except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as e:
            raise SessionError("unsupported", f"not a ReGlyph project: {e}") from e
        if manifest.get("format_version") != PROJECT_FORMAT:
            raise SessionError("unsupported", f"project format {manifest.get('format_version')} is not supported")
        fields = set(EditRecord.__dataclass_fields__)
        records = [EditRecord(**{k: v for k, v in json.loads(ln).items() if k in fields}) for ln in lines if ln]
        return manifest, records

    def load_records(self, records: list[EditRecord], acknowledged: bool = False) -> ApplyReport:
        with self.editor.lock:
            self.records = list(records)
            self._undo.clear()
            self._redo.clear()
            self.signature_warning_acknowledged = acknowledged
            pages = {r.page for r in records}
            return self._replay(pages) if pages else ApplyReport()
