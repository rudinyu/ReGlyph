"""Glyph library from a folder: read every scanned page and picture in it and keep
the letters OCR is sure of, as ReGlyph does for the pages it reads (plan B1,
ADR 0019, docs/glyph-library.md).

    python build_glyphs.py FOLDER [FOLDER ...] [--find] [--library DIR]
    python build_glyphs.py --saved [--find] [--library DIR]
    python build_glyphs.py --merge OTHER [--library DIR]
    python build_glyphs.py --list [--library DIR]

FOLDER is searched with its subfolders for PDFs and pictures (PNG, JPEG, TIFF,
WebP, BMP). In a PDF only scanned pages are read (a page of text has a font, not
print). A PDF that needs a password is passed over, and so are pictures too small
to be a page. --find only lists what would be read. The folders read are kept in
the library's list, which ReGlyph's Plugins panel shows; --saved reads that list
(the folders added there, or read here before).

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


REASONS = {"native": "PDFs of text (their letters are a font's)", "locked": "need a password",
           "small": "pictures too small to be a page", "unreadable": "cannot be read"}


def find(folders: list[Path], lib) -> list[dict]:
    """The files whose scanned pages can lend letters, as the Plugins panel finds them."""
    from reglyph_core.render.glyph_library import find_documents

    def tick(done: int, total: int) -> None:
        print(f"\rLooking through {done}/{total} files", end="", flush=True)

    r = find_documents(lib, folders, tick)
    print()
    new = sum(f["new"] for f in r["files"])
    for f in r["files"]:
        state = f"{f['new']} of {f['pages']} pages new" if f["new"] else "collected already"
        print(f"  {f['path']}: {state}")
    print(f"{len(r['files'])} files with scanned pages, {new} pages not collected yet")
    for why, n in r["skipped"].items():
        if n:
            print(f"  passed over: {n} {REASONS[why]}")
    return r["files"]


def collect(files: list[dict], lib) -> int:
    from reglyph_core.render.glyph_library import collect_documents
    from reglyph_core.workers import ocr as ocr_worker

    todo = [f["path"] for f in files if f["new"]]
    if not todo:
        print("Nothing new to read.")
        return 0
    t0 = time.monotonic()

    def read(path: str, page: int) -> dict:
        return ocr_worker.run(ocr_worker.OcrJob(path, page, None, None))

    def tick(done: int, total: int, name: str) -> None:
        print(f"[{done}/{total}] {name}", flush=True)

    r = collect_documents(lib, todo, read, tick)
    failed = f", {r['failed']} pages could not be read" if r["failed"] else ""
    print(f"\n{r['pages']} pages read, {r['kept']} glyphs kept in {time.monotonic() - t0:.0f} s{failed}")
    return r["kept"]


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
    ap.add_argument("--find", action="store_true", help="only list the files that would be read")
    ap.add_argument("--saved", action="store_true", help="read the folders kept in the library's list")
    args = ap.parse_args(argv)
    # file names may be in any script; a Windows pipe or an old code page cannot print them all
    # (the .bat switches its window to UTF-8 first)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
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
    folders = list(args.folders)
    if args.saved:
        folders += [Path(f) for f in lib.settings()["folders"]]
        if not folders:
            print("No folders kept yet: name one, or add one in ReGlyph's Plugins panel.", file=sys.stderr)
            return 1
    if folders:
        from reglyph_core.ocr.models import find_models

        missing = [f for f in folders if not f.exists()]
        if missing:
            print(f"Not found: {', '.join(map(str, missing))}", file=sys.stderr)
            return 1
        if not args.find and find_models() is None:
            print("OCR models not found", file=sys.stderr)
            return 1
        lib.set_folders(lib.settings()["folders"] + [str(f.resolve()) for f in folders])
        files = find(folders, lib)
        if args.find:
            return 0
        collect(files, lib)
    elif not args.merge and not args.list:
        ap.print_help()
        return 1
    show(lib)
    if folders and not lib.enabled:
        print("\nTo use it, turn on the glyph library in ReGlyph's Plugins panel.")
    if folders:
        print("To use it on another computer: copy the glyphs folder above, then in ReGlyph there choose "
              "Plugins > Glyph library > Merge a library from another computer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
