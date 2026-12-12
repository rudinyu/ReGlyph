"""Command-line interface (architecture plan section 10).

    reglyph find  IN.pdf "text" [--case-sensitive] [--page N ...] [--json]
    reglyph edit  IN.pdf --find "old" --replace "new" -o OUT.pdf
                  [--page N ...] [--layout align_left|...] [--allow-overflow]
                  [--dry-run] [--no-xmp] [--no-font-index] [--project OUT.reglyph] [--json]
    reglyph edit  IN1.pdf IN2.pdf FOLDER ... --find "old" --replace "new" -o OUTFOLDER
                  (a batch: each output keeps its input's name in OUTFOLDER; a
                  folder means the PDFs directly in it)
    reglyph info  IN.pdf     (kind, pages, signed, scanned = every page is a scan, scanned_pages)

``--regex`` (find and edit) reads the text as a regular expression in
Python's syntax, matched on the same normalised text as a plain search; in
``--replace``, ``\\1`` or ``\\g<name>`` inserts a group from the original text.

The same core as the app, without a window. ``edit`` never writes the input
file, checks every match first, and writes the output only if at least one
match can be replaced. Exit status: 0 = every match replaced, 2 = some (or
all) matches were skipped or nothing matched, 1 = error. In a batch, a
failed file does not stop the others; the status is the worst of them.

Glyphs missing from a subset font are filled from installed fonts when the
app's font index exists (it is built by the app in the background); the CLI
does not build it on its own unless asked with ``--rebuild-fonts``.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

LAYOUTS = ["align_left", "align_right", "align_center", "align_decimal", "fit_box"]


def _font_index(args):
    if getattr(args, "no_font_index", False):
        return None
    from .fonts.index import FontIndex
    from .rpc.server import default_cache_dir

    db = default_cache_dir().parent / "fonts.sqlite"
    if not db.exists() and not args.rebuild_fonts:
        return None
    idx = FontIndex(db)
    if args.rebuild_fonts:
        r = idx.rebuild()
        print(f"font index: {r['faces']} faces ({r['scanned']} files scanned)", file=sys.stderr)
    return idx


def _open(path: Path, args, work: Path):
    """The session, or (None, why it could not be opened)."""
    from .session.edit_session import EditSession, SessionError

    try:
        return EditSession(path, work, font_index=_font_index(args)), None
    except SessionError as e:
        return None, str(e)
    except FileNotFoundError:
        return None, f"file not found: {path}"


def _session(path: Path, args, work: Path):
    s, err = _open(path, args, work)
    if s is None:
        raise SystemExit(_fail(err))
    return s


def _fail(msg: str) -> int:
    print(f"reglyph: {msg}", file=sys.stderr)
    return 1


def _pages(args, s) -> list[int] | None:
    if not args.page:
        return None
    bad = [p for p in args.page if not 1 <= p <= s.doc.page_count]
    if bad:
        raise SystemExit(_fail(f"page out of range: {bad[0]} (the document has {s.doc.page_count})"))
    return [p - 1 for p in args.page]


def _find(s, args, query: str, replacement: str | None = None):
    from .session.edit_session import SessionError

    try:
        return s.find(query, args.case_sensitive, _pages(args, s), regex=args.regex,
                      replacement=replacement if args.regex else None)
    except SessionError as e:
        s.close()
        raise SystemExit(_fail(str(e)))


def cmd_find(args) -> int:
    with tempfile.TemporaryDirectory() as work:
        s = _session(Path(args.input), args, Path(work))
        matches, truncated = _find(s, args, args.text)
        if args.json:
            print(json.dumps([{"page": m.selection.page + 1, "text": m.selection.text, "context": m.context,
                               "rect": m.selection.rect} for m in matches], ensure_ascii=False, indent=1))
        else:
            for m in matches:
                sel = m.selection
                ctx = m.context[:sel.start] + "[" + m.context[sel.start:sel.end] + "]" + m.context[sel.end:]
                print(f"p.{sel.page + 1}\t{ctx}")
            print(f"{len(matches)} match{'es' if len(matches) != 1 else ''}" + (" (more not shown)" if truncated else ""),
                  file=sys.stderr)
        s.close()
    return 0


def _inputs(args) -> tuple[list[Path], bool]:
    """The files to edit, and whether this is a batch (several files, or a
    folder: its PDFs, not its subfolders). A batch writes into the folder -o."""
    files, batch = [], len(args.input) > 1
    for name in args.input:
        p = Path(name)
        if p.is_dir():
            batch = True
            files += sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() == ".pdf")
        else:
            files.append(p)
    return [f.resolve() for f in files], batch


def _edit_one(src: Path, out: Path, args, project: Path | None) -> tuple[dict, int]:
    """Edit one file. Returns its report and exit status (0, 1 or 2 as for the command)."""
    from .session.edit_session import SessionError

    report = {"input": str(src), "matches": 0, "replaced": 0, "ok": 0, "skipped": 0, "truncated": False,
              "output": None, "rows": [], "error": None}
    if out == src:
        report["error"] = "refusing to overwrite the original file; choose another output name"
        return report, 1
    with tempfile.TemporaryDirectory() as work:
        s, err = _open(src, args, Path(work))
        if s is None:
            report["error"] = err
            return report, 1
        matches, truncated = _find(s, args, args.find, args.replace)
        report["truncated"] = truncated
        if not matches:
            s.close()
            report["error"] = f"no match for {args.find!r}"
            return report, 2
        sels = [m.selection for m in matches]
        texts = [m.replacement for m in matches] if args.regex else None
        results, _ = s.replace_all(sels, args.replace, args.layout, args.allow_overflow, dry_run=args.dry_run,
                                   texts=texts)
        ok = [r for r in results if r["status"] == "ok"]
        for sel, r in zip(sels, results):
            report["rows"].append({"page": sel.page + 1, "old": sel.text, "new": r["text"], "status": r["status"],
                                   "detail": r["detail"], "fallback_font": r.get("fallback_font", "")})
        report.update(matches=len(sels), replaced=0 if args.dry_run else len(ok), ok=len(ok),
                      skipped=len(sels) - len(ok))
        if ok and not args.dry_run:
            try:
                saved = s.save_as(out, xmp=not args.no_xmp)
            except SessionError as e:
                s.close()
                report["error"] = str(e)
                return report, 1
            report["output"] = saved["path"]
            if project:
                report["project"] = s.save_project(project)
        s.close()
    return report, 0 if len(ok) == len(sels) else 2


def _print_report(r: dict, args, prefix: str = "") -> None:
    for row in r["rows"]:
        extra = f"  ({row['detail']})" if row["detail"] else ""
        font = f"  [font: {row['fallback_font']}]" if row["fallback_font"] else ""
        print(f"{prefix}p.{row['page']}\t{row['status']}\t{row['old']} -> {row['new']}{font}{extra}")
    if r["error"]:
        print(f"{prefix}{r['error']}", file=sys.stderr)
    elif r["matches"]:
        verb = "would replace" if args.dry_run else "replaced"
        print(f"{prefix}{verb} {r['ok']} of {r['matches']}" + (f"; wrote {r['output']}" if r["output"] else ""),
              file=sys.stderr)


def cmd_edit(args) -> int:
    files, batch = _inputs(args)
    if not batch:
        report, code = _edit_one(files[0], Path(args.output).resolve(), args,
                                 Path(args.project) if args.project else None)
        if code == 1 and report["error"] and not report["rows"]:
            if args.json:
                print(json.dumps(report, ensure_ascii=False, indent=1))
            return _fail(report["error"])
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=1))
        else:
            _print_report(report, args)
        return code

    if args.project:
        return _fail("--project needs a single input file")
    if not files:
        return _fail("no PDF files found")
    names = [f.name for f in files]
    dup = next((n for n in names if names.count(n) > 1), None)
    if dup:
        return _fail(f"two inputs are named {dup}; their outputs would collide in one folder")
    outdir = Path(args.output).resolve()
    if outdir.exists() and not outdir.is_dir():
        return _fail("with several inputs or a folder, -o must be a folder")
    if not args.dry_run:
        outdir.mkdir(parents=True, exist_ok=True)
    reports, codes = [], []
    for src in files:
        report, code = _edit_one(src, outdir / src.name, args, None)
        reports.append(report)
        codes.append(code)
        if not args.json:
            _print_report(report, args, prefix=f"{src.name}: ")
    summary = {"files": len(files), "written": sum(1 for r in reports if r["output"]),
               "errors": sum(1 for c in codes if c == 1), "reports": reports}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print(f"{summary['written']} of {len(files)} files written to {outdir}"
              + (f"; {summary['errors']} failed" if summary["errors"] else ""), file=sys.stderr)
    return 1 if 1 in codes else (2 if 2 in codes else 0)


def cmd_info(args) -> int:
    import pymupdf

    from .document.opener import page_is_scan, probe
    from .rpc.protocol import RpcFailure

    path = Path(args.input).resolve()
    try:
        info = probe(path)
    except RpcFailure as e:
        return _fail(e.message)
    n = len(info["pages"])
    if info["kind"] == "pdf":  # each page judged by itself: a PDF can mix native pages and scans
        with pymupdf.open(str(path)) as doc:
            scans = [i + 1 for i in range(n) if page_is_scan(doc[i])]
    else:
        scans = list(range(1, n + 1))
    print(json.dumps({"kind": info["kind"], "pages": n, "signed": info["is_signed"],
                      "scanned": len(scans) == n, "scanned_pages": scans,
                      "page_size_pt": [info["pages"][0][0], info["pages"][0][1]]}, indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reglyph", description="Edit text in PDFs without changing anything else.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--page", type=int, action="append", help="page number (1-based); repeatable")
    common.add_argument("--case-sensitive", action="store_true")
    common.add_argument("--regex", action="store_true",
                        help="the text is a regular expression (Python syntax); in --replace, \\1 or \\g<name> "
                             "inserts a group")
    common.add_argument("--json", action="store_true", help="machine-readable output")
    common.add_argument("--no-font-index", action="store_true", help="do not fill missing glyphs from installed fonts")
    common.add_argument("--rebuild-fonts", action="store_true", help="scan installed fonts first")

    f = sub.add_parser("find", parents=[common], help="list matches of a text")
    f.add_argument("input")
    f.add_argument("text")
    f.set_defaults(func=cmd_find)

    e = sub.add_parser("edit", parents=[common], help="replace text and write new files")
    e.add_argument("input", nargs="+", help="PDF files or folders (a folder: the PDFs in it)")
    e.add_argument("--find", required=True)
    e.add_argument("--replace", required=True)
    e.add_argument("-o", "--output", required=True,
                   help="output file; with several inputs or a folder, the output folder")
    e.add_argument("--layout", choices=LAYOUTS, default=None, help="placement (default: per match)")
    e.add_argument("--allow-overflow", action="store_true")
    e.add_argument("--dry-run", action="store_true", help="check every match, write nothing")
    e.add_argument("--no-xmp", action="store_true", help="do not record the edit in the output's XMP metadata")
    e.add_argument("--project", help="also save the edits as a .reglyph project")
    e.set_defaults(func=cmd_edit)

    i = sub.add_parser("info", help="what kind of document this is")
    i.add_argument("input")
    i.set_defaults(func=cmd_info)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
