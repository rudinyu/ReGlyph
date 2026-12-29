"""Command-line interface (architecture plan section 10).

    reglyph find  IN.pdf "text" [--case-sensitive] [--page N ...] [--json]
    reglyph edit  IN.pdf --find "old" --replace "new" -o OUT.pdf
                  [--page N ...] [--layout align_left|...] [--allow-overflow]
                  [--dry-run] [--no-xmp] [--no-font-index] [--project OUT.reglyph] [--json]
    reglyph edit  IN1.pdf IN2.pdf FOLDER ... --find "old" --replace "new" -o OUTFOLDER
                  (a batch: each output keeps its input's name in OUTFOLDER; a
                  folder means the PDFs directly in it)
    reglyph compare ORIGINAL OTHER [--json]
                  (where the two render differently; exit 0 = the same, 2 = differ, 1 = not comparable)
    reglyph info  IN.pdf     (kind, pages, signed, scanned = every page is a scan, scanned_pages)
    reglyph covers IN.pdf [--page N ...] [--json]
                  (what hides text: images, shapes, lines and annotations drawn over it)
    reglyph send-behind IN.pdf -o OUT.pdf (--text "hidden" | --all) [--kind image|shape|line|annotation ...]
                  [--page N ...] [--case-sensitive] [--dry-run] [--verify] [--no-xmp] [--project OUT.reglyph] [--json]
                  (move what hides that text behind it, as the app's "Send behind text")

``edit --verify`` reads each written file back and fails (status 1) if
anything changed outside the edited lines, or an edited PDF text is still
there (or the new one is not readable).

``--regex`` (find and edit) reads the text as a regular expression in
Python's syntax, matched on the same normalised text as a plain search; in
``--replace``, ``\\1`` or ``\\g<name>`` inserts a group from the original text.

The same core as the app, without a window. ``edit`` never writes the input
file, checks every match first, and writes the output only if at least one
match can be replaced. Exit status: 0 = every match replaced, 2 = some (or
all) matches were skipped or nothing matched, 1 = error. In a batch, a
failed file does not stop the others; the status is the worst of them.

``covers`` and ``send-behind`` look for drawings that hide text drawn before
them. ``send-behind`` moves those whose hidden text contains ``--text`` (spaces
ignored; case too, unless ``--case-sensitive``), or every one with ``--all``,
narrowed by ``--kind`` and ``--page``; an annotation becomes part of the page
and is hidden. Moving everything can also show text hidden on purpose, which
is why one of the two must be given. Exit status as for ``edit``: 0 = every
chosen drawing moved, 2 = some could not be moved or none was found.

Glyphs missing from a subset font are filled from installed fonts when the
app's font index exists (it is built by the app in the background); the CLI
does not build it on its own unless asked with ``--rebuild-fonts``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

LAYOUTS = ["align_left", "align_right", "align_center", "align_decimal", "fit_box"]
# The subcommands. The packaged core (packaging/reglyph_core_main.py, and
# packaging/windows_cross/sitecustomize.py on Windows) runs this module only
# for these, and is the app's JSON-RPC sidecar otherwise.
COMMANDS = ("find", "edit", "compare", "info", "covers", "send-behind")
HELP = ("-h", "--help")


def _font_index(args):
    if getattr(args, "no_font_index", False):
        return None
    from .fonts.index import FontIndex
    from .rpc.server import default_cache_dir

    db = Path(os.environ.get("REGLYPH_CACHE_DIR") or default_cache_dir()).parent / "fonts.sqlite"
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
                a = m.context_start
                b = a + len(sel.text)
                ctx = m.context[:a] + "[" + m.context[a:b] + "]" + m.context[b:]
                print(f"p.{sel.page + 1}\t{ctx}")
            print(f"{len(matches)} match{'es' if len(matches) != 1 else ''}" + (" (more not shown)" if truncated else ""),
                  file=sys.stderr)
        s.close()
    return 0


def _inputs(args) -> tuple[list[tuple[Path, str]], bool]:
    """The files to edit, each with the name its output takes, and whether this
    is a batch (several files, or a folder: its PDFs, not its subfolders). A
    batch writes into the folder -o. The output keeps the name the file was
    given (a symbolic link's own name, not its target's)."""
    files, batch = [], len(args.input) > 1
    for name in args.input:
        p = Path(name)
        if p.is_dir():
            batch = True
            files += sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() == ".pdf")
        else:
            files.append(p)
    return [(f.resolve(), f.name) for f in files], batch


def _check_pattern(args) -> str | None:
    """Why the --regex pattern or its replacement cannot be used, checked once
    before any file is opened."""
    from .text.pattern import PatternError, check_template, compile_pattern

    if not args.regex:
        return None
    try:
        rx = compile_pattern(args.find, args.case_sensitive)
        check_template(args.replace, rx)
    except PatternError as e:
        return str(e)
    return None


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
        try:
            matches, truncated = s.find(args.find, args.case_sensitive, _pages(args, s), regex=args.regex,
                                        replacement=args.replace if args.regex else None)
        except SessionError as e:  # e.g. a pattern that runs too long on this file
            s.close()
            report["error"] = str(e)
            return report, 1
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
            if args.verify:
                report["verify"] = s.verify_saved(Path(saved["path"]))
        s.close()
    if report.get("verify") and not report["verify"]["ok"]:
        # the copy stays where it was written, for a look at what went wrong
        report["error"] = (f"{Path(report['output']).name} was written but did not pass the check: "
                           + _verify_summary(report["verify"]))
        return report, 1
    return report, 0 if len(ok) == len(sels) else 2


def _verify_summary(v: dict) -> str:
    if v.get("unchecked"):
        return v["unchecked"]
    if v["mismatch"]:
        return v["mismatch"]
    if v["ok"]:
        return "only the edited lines changed" if v.get("edits", 1) else "nothing changed"
    parts = []
    if v["outside"]:
        parts.append("changes outside the edited lines on page "
                     + ", ".join(str(n + 1) for n in sorted({o["page"] for o in v["outside"]})))
    for t in v["text"]:
        what = "still readable" if t["issue"] == "old_remains" else "not readable"
        parts.append(f"{t['text']!r} {what} on page {t['page'] + 1}")
    return "; ".join(parts) or ("check cancelled" if v.get("cancelled") else "check failed")


def _print_report(r: dict, args, prefix: str = "") -> None:
    for row in r["rows"]:
        extra = f"  ({row['detail']})" if row["detail"] else ""
        font = f"  [font: {row['fallback_font']}]" if row["fallback_font"] else ""
        print(f"{prefix}p.{row['page']}\t{row['status']}\t{row['old']} -> {row['new']}{font}{extra}")
    if r.get("verify") and r["verify"]["ok"]:
        print(f"{prefix}checked: {_verify_summary(r['verify'])}", file=sys.stderr)
    if r["error"]:
        print(f"{prefix}{r['error']}", file=sys.stderr)
    if r["matches"]:
        verb = "would replace" if args.dry_run else "replaced"
        print(f"{prefix}{verb} {r['ok']} of {r['matches']}" + (f"; wrote {r['output']}" if r["output"] else ""),
              file=sys.stderr)


def cmd_edit(args) -> int:
    files, batch = _inputs(args)
    bad = _check_pattern(args)
    if bad:
        return _fail(bad)
    if not batch:
        src, name = files[0]
        out = Path(args.output).resolve()
        if out.is_dir():  # -o names a folder: the copy goes into it, under the input's name
            out = out / name
        report, code = _edit_one(src, out, args, Path(args.project) if args.project else None)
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
    # outputs share one folder; names differing only in case are the same file
    # on the usual macOS and Windows file systems
    keys = [name.casefold() for _, name in files]
    dup = next((name for (_, name), k in zip(files, keys) if keys.count(k) > 1), None)
    if dup:
        return _fail(f"two inputs are named {dup}; their outputs would collide in one folder")
    outdir = Path(args.output).resolve()
    if outdir.exists() and not outdir.is_dir():
        return _fail("with several inputs or a folder, -o must be a folder")
    if not args.dry_run:
        outdir.mkdir(parents=True, exist_ok=True)
    reports, codes = [], []
    for src, name in files:
        report, code = _edit_one(src, outdir / name, args, None)
        reports.append(report)
        codes.append(code)
        if not args.json:
            _print_report(report, args, prefix=f"{name}: ")
    unverified = sum(1 for r in reports if r.get("verify") and not r["verify"]["ok"])
    summary = {"files": len(files), "written": sum(1 for r in reports if r["output"]),
               "unverified": unverified, "errors": sum(1 for c in codes if c == 1), "reports": reports}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        notes = []
        if unverified:
            notes.append(f"{unverified} of them did not pass the check")
        if summary["errors"] - unverified:
            notes.append(f"{summary['errors'] - unverified} failed")
        print(f"{summary['written']} of {len(files)} files written to {outdir}"
              + "".join(f"; {n}" for n in notes), file=sys.stderr)
    return 1 if 1 in codes else (2 if 2 in codes else 0)


def _cover_row(pno: int, c: dict) -> dict:
    return {"page": pno + 1, "kind": c["kind"], "colour": c["colour"], "text": c["text"], "rect": c["rect"],
            "movable": c["movable"], "reason": c["reason"], "notes": c["notes"]}


def _what(row: dict) -> str:
    colour = row.get("colour")
    if row["kind"] in ("shape", "line") and colour:
        return f"{row['kind']} (rgb {' '.join(f'{v:g}' for v in colour)})"
    return row["kind"]


def _covers(s, args) -> list[tuple[int, dict]]:
    pages = _pages(args, s)
    out = []
    for pno in pages if pages is not None else range(s.doc.page_count):
        out += [(pno, c) for c in s.covers_on(pno)]
    return out


def cmd_covers(args) -> int:
    """List what hides text, page by page."""
    with tempfile.TemporaryDirectory() as work:
        s = _session(Path(args.input), args, Path(work))
        if s.is_image:
            s.close()
            return _fail("covers works on PDF files")
        rows = [_cover_row(pno, c) for pno, c in _covers(s, args)]
        s.close()
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        for r in rows:
            state = "movable" if r["movable"] else f"not movable: {r['reason']}"
            print(f"p.{r['page']}\t{_what(r)}\t{state}\t{r['text']}")
        print(f"{len(rows)} drawing{'s' if len(rows) != 1 else ''} hiding text", file=sys.stderr)
    return 0


def _hides(row_text: str, wanted: str, case_sensitive: bool) -> bool:
    a, b = "".join(row_text.split()), "".join(wanted.split())
    if not case_sensitive:
        a, b = a.casefold(), b.casefold()
    return bool(b) and b in a


def cmd_send_behind(args) -> int:
    """Move what hides the chosen text behind it, and write a new file."""
    src = Path(args.input).resolve()
    out = Path(args.output).resolve()
    if out.is_dir():
        out = out / src.name
    if out == src:
        return _fail("refusing to overwrite the original file; choose another output name")
    report = {"input": str(src), "found": 0, "moved": 0, "skipped": 0, "output": None, "rows": [], "error": None}
    with tempfile.TemporaryDirectory() as work:
        s = _session(src, args, Path(work))
        if s.is_image:
            s.close()
            return _fail("send-behind works on PDF files")
        chosen = [(pno, c) for pno, c in _covers(s, args)
                  if (not args.kind or c["kind"] in args.kind)
                  and (args.all or _hides(c["text"], args.text, args.case_sensitive))]
        for pno, c in chosen:
            row = _cover_row(pno, c)
            if not c["movable"]:
                row.update(status="unsupported", detail=c["reason"])
            elif args.dry_run:
                row.update(status="ok", detail="")
            else:
                r, _ = s.send_behind(pno, c["target"])
                row.update(status=r["status"], detail=r["detail"])
            report["rows"].append(row)
        ok = [r for r in report["rows"] if r["status"] == "ok"]
        report.update(found=len(chosen), moved=0 if args.dry_run else len(ok), skipped=len(chosen) - len(ok))
        if not chosen:
            report["error"] = "nothing hides " + ("any text" if args.all else repr(args.text))
        elif ok and not args.dry_run:
            from .session.edit_session import SessionError

            try:
                report["output"] = s.save_as(out, xmp=not args.no_xmp)["path"]
                if args.project:
                    report["project"] = s.save_project(Path(args.project))
                if args.verify:
                    report["verify"] = s.verify_saved(Path(report["output"]))
            except SessionError as e:
                report["error"] = str(e)
                s.close()
                if args.json:
                    print(json.dumps(report, ensure_ascii=False, indent=1))
                return _fail(str(e))
        s.close()
    code = 0 if chosen and len(ok) == len(chosen) else 2
    if report.get("verify") and not report["verify"]["ok"]:
        report["error"] = (f"{Path(report['output']).name} was written but did not pass the check: "
                           + _verify_summary(report["verify"]))
        code = 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return code
    for r in report["rows"]:
        verb = ("would move" if args.dry_run else "moved") if r["status"] == "ok" else r["status"]
        extra = f"  ({r['detail']})" if r["detail"] else ""
        print(f"p.{r['page']}\t{verb}\t{_what(r)}\t{r['text']}{extra}")
    if report.get("verify") and report["verify"]["ok"]:
        print(f"checked: {_verify_summary(report['verify'])}", file=sys.stderr)
    if report["error"]:
        print(report["error"], file=sys.stderr)
    if chosen:
        verb = "would move" if args.dry_run else "moved"
        print(f"{verb} {len(ok)} of {len(chosen)}" + (f"; wrote {report['output']}" if report["output"] else ""),
              file=sys.stderr)
    return code


def cmd_compare(args) -> int:
    """List where two files render differently, page by page."""
    import pymupdf

    from .document.pdf.page_space import to_mupdf
    from .session.verify import _open, compare

    a, b = Path(args.original).resolve(), Path(args.other).resolve()
    for f in (a, b):
        if not f.is_file():
            return _fail(f"file not found: {f}")
    rep = compare(a, b)
    why = rep.mismatch or rep.unchecked
    changes = []
    if rep.outside:
        with _open(a) as doc:
            def user(pno, r):
                inv = ~to_mupdf(doc[pno])
                rr = pymupdf.Rect(r) * inv
                return [round(rr.x0, 2), round(rr.y0, 2), round(rr.x1, 2), round(rr.y1, 2)]
            changes = [{"page": o["page"] + 1, "rect": user(o["page"], o["rect"])} for o in rep.outside]
    out = {"pages": rep.pages, "changed_pages": [p + 1 for p in rep.changed_pages], "changes": changes,
           "mismatch": why}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        for c in changes:
            print(f"p.{c['page']}\t{c['rect']}")
        if why:
            print(f"not compared: {why}", file=sys.stderr)
        else:
            print(f"{len(rep.changed_pages)} of {rep.pages} pages differ", file=sys.stderr)
    return 1 if why else (2 if changes else 0)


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


def parser() -> argparse.ArgumentParser:
    """The command line: one subcommand for each of ``COMMANDS``."""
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
    e.add_argument("--verify", action="store_true",
                   help="read each written file back: fail if anything changed outside the edited lines "
                        "or the edited text did not change")
    e.set_defaults(func=cmd_edit)

    c = sub.add_parser("compare", help="where two files render differently (e.g. an original and its edit)")
    c.add_argument("original")
    c.add_argument("other")
    c.add_argument("--json", action="store_true", help="machine-readable output")
    c.set_defaults(func=cmd_compare)

    pages = argparse.ArgumentParser(add_help=False)
    pages.add_argument("--page", type=int, action="append", help="page number (1-based); repeatable")
    pages.add_argument("--json", action="store_true", help="machine-readable output")
    pages.add_argument("--no-font-index", action="store_true", help=argparse.SUPPRESS)
    pages.add_argument("--rebuild-fonts", action="store_true", help=argparse.SUPPRESS)

    cv = sub.add_parser("covers", parents=[pages], help="list the drawings that hide text")
    cv.add_argument("input")
    cv.set_defaults(func=cmd_covers)

    sb = sub.add_parser("send-behind", parents=[pages],
                        help="move what hides text behind it and write a new file")
    sb.add_argument("input")
    which = sb.add_mutually_exclusive_group(required=True)
    which.add_argument("--text", help="move what hides this text (part of the hidden text is enough)")
    which.add_argument("--all", action="store_true", help="move everything that hides text")
    sb.add_argument("--kind", action="append", choices=["image", "shape", "line", "annotation"],
                    help="only this kind of drawing; repeatable")
    sb.add_argument("--case-sensitive", action="store_true")
    sb.add_argument("-o", "--output", required=True, help="output file (or a folder: the input's name in it)")
    sb.add_argument("--dry-run", action="store_true", help="list what would move, write nothing")
    sb.add_argument("--no-xmp", action="store_true", help="do not record the edit in the output's XMP metadata")
    sb.add_argument("--project", help="also save the moves as a .reglyph project")
    sb.add_argument("--verify", action="store_true",
                    help="read the written file back: fail if anything changed outside the moved drawings")
    sb.set_defaults(func=cmd_send_behind)

    i = sub.add_parser("info", help="what kind of document this is")
    i.add_argument("input")
    i.set_defaults(func=cmd_info)
    return ap


def _utf8_output() -> None:
    """Write UTF-8, whatever the system's code page. On Windows, output that goes
    to a pipe or a file is otherwise encoded in it (cp1252, cp950, ...), and a
    Chinese file name or text in a report would stop the command. A name that
    is not valid UTF-8 (POSIX) is written back as the bytes it was."""
    for stream, errors in ((sys.stdout, "surrogateescape"), (sys.stderr, "backslashreplace")):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)


def main(argv: list[str] | None = None) -> int:
    _utf8_output()
    args = parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
