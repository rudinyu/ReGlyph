"""Glyph library from a folder: read every scanned page and picture in it and keep
the letters OCR is sure of, as ReGlyph does for the pages it reads (plan B1,
ADR 0019, docs/glyph-library.md).

    python build_glyphs.py FOLDER [FOLDER ...] [--library DIR]
    python build_glyphs.py --merge OTHER [--library DIR]
    python build_glyphs.py --list [--library DIR]

FOLDER is searched with its subfolders for PDFs and pictures (PNG, JPEG, TIFF,
WebP, BMP). In a PDF only scanned pages are read (a page of text has a font, not
print). A PDF that needs a password is passed over.

The library is kept in DIR/glyphs (default: ReGlyph's own data folder on this
computer, which the app uses at once). A library built on another computer is
taken in with --merge (the folder that holds ``glyphs``, or ``glyphs`` itself),
or with "Merge a library from another computer..." in ReGlyph's Plugins panel.
A page is collected once: running again over the same folder adds only new pages.

Nothing leaves the computer. The library holds pieces of the documents read: keep
it out of this repository. This script needs only reglyph_core, so ReGlyph's own
Python runs it (the .bat and .command beside it do).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}


def bootstrap() -> None:
    """Make ``reglyph_core`` importable when started with the Mac app's own Python
    (``ReGlyph.app/Contents/Resources/reglyph-core/runtime/bin/python3``); in the
    development setup and in Windows' reglyph-core.exe it already is."""
    try:
        import reglyph_core  # noqa: F401
        return
    except ImportError:
        pass
    core = Path(sys.executable).resolve().parents[2]  # reglyph-core/runtime/bin/python3
    site = core / "site-packages"
    if site.is_dir():
        sys.path.insert(0, str(site))
        os.environ["REGLYPH_BUNDLE_DIR"] = os.environ.get("REGLYPH_BUNDLE_DIR") or str(core)


def files_in(folders: list[Path]) -> list[Path]:
    out = []
    for f in folders:
        if f.is_file():
            out.append(f)
            continue
        for root, dirs, names in os.walk(f):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "glyphs")
            out += [Path(root) / n for n in sorted(names) if Path(n).suffix.lower() in SUFFIXES
                    and not n.startswith(".")]
    return out


def scanned_pages(path: Path) -> list[int] | str:
    """The pages to read, or why the file is passed over."""
    import pymupdf

    from reglyph_core.document.opener import page_is_scan

    try:
        doc = pymupdf.open(str(path))
    except Exception as e:  # noqa: BLE001
        return f"cannot open: {e}"
    try:
        if doc.needs_pass:
            return "needs a password"
        if not doc.is_pdf:
            return list(range(doc.page_count))
        return [i for i in range(doc.page_count) if page_is_scan(doc[i])]
    finally:
        doc.close()


def collect(folders: list[Path], lib) -> int:
    from reglyph_core.document.opener import content_key
    from reglyph_core.render.glyph_library import collect_page, page_key
    from reglyph_core.workers import ocr as ocr_worker

    files = files_in(folders)
    if not files:
        print("No PDFs or pictures found.")
        return 0
    print(f"{len(files)} files")
    total_pages = total = 0
    t0 = time.monotonic()
    for n, path in enumerate(files, 1):
        pages = scanned_pages(path)
        if isinstance(pages, str):
            print(f"[{n}/{len(files)}] {path.name}: skipped ({pages})")
            continue
        if not pages:
            print(f"[{n}/{len(files)}] {path.name}: no scanned pages")
            continue
        key = content_key(path) + "_v0"  # as ReGlyph opens it: one page is not collected twice
        kept = read = 0
        for pno in pages:
            pk = page_key(key, pno)
            if lib.seen(pk):
                continue
            try:
                res = ocr_worker.run(ocr_worker.OcrJob(str(path), pno, None, None))
            except Exception as e:  # noqa: BLE001  one bad page does not stop the rest
                print(f"    page {pno + 1}: {type(e).__name__}: {e}")
                continue
            kept += collect_page(lib, pk, str(path), pno, res["lines"])
            read += 1
        total_pages += read
        total += kept
        done = "already collected" if not read else f"{read} pages read, {kept} glyphs kept"
        print(f"[{n}/{len(files)}] {path.name}: {done}")
    print(f"\n{total_pages} pages read, {total} glyphs kept in {time.monotonic() - t0:.0f} s")
    return total


def show(lib) -> None:
    info = lib.info()
    print(f"\nGlyph library: {info['folder']}")
    print(f"{info['groups']} styles, {info['chars']} characters, {info['samples']} glyphs from {info['pages']} pages, "
          f"{info['bytes'] / (1 << 20):.1f} MB")
    for g in lib.groups()[:20]:
        s = g["style"]
        chars = g["chars"] if len(g["chars"]) <= 60 else g["chars"][:60] + "..."
        print(f"  {g['id']}  line {s['line_h']:.0f} px, stroke {s['stroke']:.1f} px, {g['lines']} lines, "
              f"{g['samples']} glyphs: {chars}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folders", nargs="*", type=Path, help="folders (or files) to read")
    ap.add_argument("--library", type=Path, help="where to keep the library (default: ReGlyph's data folder)")
    ap.add_argument("--merge", type=Path, help="take in a library built on another computer")
    ap.add_argument("--list", action="store_true", help="only show what the library holds")
    args = ap.parse_args(argv)
    bootstrap()
    from reglyph_core.render.glyph_library import GlyphLibrary
    from reglyph_core.rpc.server import default_data_dir

    target = args.library or default_data_dir()
    if target.name == "glyphs":
        target = target.parent
    here = Path(__file__).resolve()
    repo = here.parents[2] if len(here.parents) > 2 else None
    if repo and (repo / "core" / "src" / "reglyph_core").is_dir() and target.resolve().is_relative_to(repo):
        print("The library holds pieces of your documents: keep it outside the ReGlyph source folder.",
              file=sys.stderr)
        return 2
    lib = GlyphLibrary(target)
    if args.merge:
        other = args.merge.parent if args.merge.name == "glyphs" else args.merge
        if not (other / "glyphs" / "index.json").is_file():
            print(f"{args.merge} holds no glyph library", file=sys.stderr)
            return 1
        print(f"Merged {lib.merge(GlyphLibrary(other))} glyphs from {other / 'glyphs'}")
    if args.folders:
        from reglyph_core.ocr.models import find_models

        if find_models() is None:
            print("OCR models not found", file=sys.stderr)
            return 1
        missing = [f for f in args.folders if not f.exists()]
        if missing:
            print(f"Not found: {', '.join(map(str, missing))}", file=sys.stderr)
            return 1
        collect(args.folders, lib)
    elif not args.merge and not args.list:
        ap.print_help()
        return 1
    show(lib)
    if args.folders and not lib.enabled:
        print("\nTo use it, turn on the glyph library in ReGlyph's Plugins panel.")
    if args.folders:
        print("To use it on another computer: copy the glyphs folder above, then in ReGlyph there choose "
              "Plugins > Glyph library > Merge a library from another computer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
