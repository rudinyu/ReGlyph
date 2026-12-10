"""Command-line interface (architecture plan section 10).

    reglyph find  IN.pdf "text" [--case-sensitive] [--page N ...] [--json]
    reglyph edit  IN.pdf --find "old" --replace "new" -o OUT.pdf
                  [--page N ...] [--layout align_left|...] [--allow-overflow]
                  [--dry-run] [--no-xmp] [--no-font-index] [--project OUT.reglyph] [--json]
    reglyph info  IN.pdf     (kind, pages, signed, scanned = every page is a scan, scanned_pages)

The same core as the app, without a window. ``edit`` never writes the input
file, checks every match first, and writes the output only if at least one
match can be replaced. Exit status: 0 = every match replaced, 2 = some (or
all) matches were skipped, 1 = error.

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


def _session(path: Path, args, work: Path):
    from .session.edit_session import EditSession, SessionError

    try:
        return EditSession(path, work, font_index=_font_index(args))
    except SessionError as e:
        raise SystemExit(_fail(str(e)))
    except FileNotFoundError:
        raise SystemExit(_fail(f"file not found: {path}"))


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


def cmd_find(args) -> int:
    with tempfile.TemporaryDirectory() as work:
        s = _session(Path(args.input), args, Path(work))
        matches, truncated = s.find(args.text, args.case_sensitive, _pages(args, s))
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


def cmd_edit(args) -> int:
    from .session.edit_session import SessionError

    src, out = Path(args.input).resolve(), Path(args.output).resolve()
    if out == src:
        return _fail("refusing to overwrite the original file; choose another output name")
    with tempfile.TemporaryDirectory() as work:
        s = _session(src, args, Path(work))
        matches, truncated = s.find(args.find, args.case_sensitive, _pages(args, s))
        if not matches:
            s.close()
            print(f"no match for {args.find!r}", file=sys.stderr)
            return 2
        sels = [m.selection for m in matches]
        results, _ = s.replace_all(sels, args.replace, args.layout, args.allow_overflow, dry_run=args.dry_run)
        ok = [r for r in results if r["status"] == "ok"]
        rows = []
        for sel, r in zip(sels, results):
            rows.append({"page": sel.page + 1, "old": sel.text, "new": r["text"], "status": r["status"],
                         "detail": r["detail"], "fallback_font": r.get("fallback_font", "")})
        report = {"matches": len(sels), "replaced": 0 if args.dry_run else len(ok), "ok": len(ok),
                  "skipped": len(sels) - len(ok), "truncated": truncated, "output": None, "rows": rows}
        if ok and not args.dry_run:
            try:
                saved = s.save_as(out, xmp=not args.no_xmp)
            except SessionError as e:
                s.close()
                return _fail(str(e))
            report["output"] = saved["path"]
            if args.project:
                report["project"] = s.save_project(Path(args.project))
        s.close()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        for r in rows:
            extra = f"  ({r['detail']})" if r["detail"] else ""
            font = f"  [font: {r['fallback_font']}]" if r["fallback_font"] else ""
            print(f"p.{r['page']}\t{r['status']}\t{r['old']} -> {r['new']}{font}{extra}")
        verb = "would replace" if args.dry_run else "replaced"
        print(f"{verb} {len(ok)} of {len(sels)}" + (f"; wrote {report['output']}" if report["output"] else ""),
              file=sys.stderr)
    return 0 if len(ok) == len(sels) else 2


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
    common.add_argument("--json", action="store_true", help="machine-readable output")
    common.add_argument("--no-font-index", action="store_true", help="do not fill missing glyphs from installed fonts")
    common.add_argument("--rebuild-fonts", action="store_true", help="scan installed fonts first")

    f = sub.add_parser("find", parents=[common], help="list matches of a text")
    f.add_argument("input")
    f.add_argument("text")
    f.set_defaults(func=cmd_find)

    e = sub.add_parser("edit", parents=[common], help="replace text and write a new file")
    e.add_argument("input")
    e.add_argument("--find", required=True)
    e.add_argument("--replace", required=True)
    e.add_argument("-o", "--output", required=True)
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
