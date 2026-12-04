"""Local font index (architecture plan sections 6 and 16).

Fonts installed on this computer are read in place and recorded in a SQLite
database in the cache folder; none is ever copied or bundled. One row per
face (a TTC/OTC holds several). Rebuilding is incremental: files whose size
and modification time did not change are skipped.

Recorded per face: PostScript name, family/style, weight, italic, the OS/2
fsType embedding permission, unitsPerEm and vertical metrics, and the set of
Unicode code points it covers (zlib-compressed sorted uint32 array) for the
coverage filter of matching level 1.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import threading
import time
import zlib
from array import array
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

FONT_SUFFIXES = {".ttf", ".otf", ".ttc", ".otc"}
SCHEMA_VERSION = 3

# OS/2 ulCodePageRange1 bits: the code pages a font was made for
CP_JAPANESE, CP_SIMPLIFIED, CP_KOREAN, CP_TRADITIONAL = 1 << 17, 1 << 18, 1 << 19, 1 << 20
CP_CJK = CP_JAPANESE | CP_SIMPLIFIED | CP_KOREAN | CP_TRADITIONAL | (1 << 21)

# OS/2 fsType bits (OpenType spec)
FS_RESTRICTED = 0x0002  # must not be embedded
FS_NO_SUBSETTING = 0x0100
FS_BITMAP_ONLY = 0x0200


def bundled_font_dir() -> Path:
    """The open-licensed fonts shipped with the app (tools/fetch_fonts.py)."""
    if os.environ.get("REGLYPH_BUNDLE_DIR"):  # a packaged folder that is not "frozen" (ADR 0005)
        return Path(os.environ["REGLYPH_BUNDLE_DIR"]) / "fonts"
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "fonts"
    return Path(__file__).resolve().parents[4] / "fonts" / "bundled"


def default_font_dirs() -> list[Path]:
    if os.environ.get("REGLYPH_FONT_DIRS"):  # explicit list (tests, portable setups)
        return [Path(p) for p in os.environ["REGLYPH_FONT_DIRS"].split(os.pathsep) if p]
    return _system_font_dirs() + [bundled_font_dir()]


def _system_font_dirs() -> list[Path]:
    home = Path.home()
    if sys.platform == "darwin":
        dirs = [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library" / "Fonts"]
        assets = Path("/System/Library/AssetsV2")
        dirs += sorted(assets.glob("com_apple_MobileAsset_Font*")) if assets.exists() else []
        return dirs
    if os.name == "nt":
        win = Path(os.environ.get("WINDIR", "C:\\Windows")) / "Fonts"
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / "Microsoft" / "Windows" / "Fonts"
        return [win, local]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), home / ".local" / "share" / "fonts",
            home / ".fonts"]


@dataclass(frozen=True)
class FontFace:
    id: int
    path: str
    index: int  # face index in a collection
    postscript_name: str
    family: str
    style: str
    weight: int
    italic: bool
    fs_type: int
    units_per_em: int
    ascender: int
    descender: int
    cap_height: int
    x_height: int
    glyph_count: int
    is_cff: bool
    code_pages: int = 0  # OS/2 ulCodePageRange1

    @property
    def embeddable(self) -> bool:
        """May be embedded as a subset in an exported PDF (plan section 16)."""
        return not (self.fs_type & (FS_RESTRICTED | FS_NO_SUBSETTING | FS_BITMAP_ONLY)) or self.fs_type == 0


def _pack(cps: Iterable[int]) -> bytes:
    return zlib.compress(array("I", sorted(cps)).tobytes(), 6)


def _unpack(blob: bytes) -> set[int]:
    a = array("I")
    a.frombytes(zlib.decompress(blob))
    return set(a)


def read_faces(path: Path) -> list[dict]:
    """Every face in a font file, as index rows (no coverage decoding later)."""
    import logging

    from fontTools.ttLib import TTCollection, TTFont

    logging.getLogger("fontTools").setLevel(logging.ERROR)  # malformed-but-usable fonts are common
    is_collection = path.suffix.lower() in (".ttc", ".otc")
    holder = TTCollection(str(path), lazy=True) if is_collection else TTFont(str(path), lazy=True)
    fonts = holder.fonts if is_collection else [holder]
    rows = []
    for i, f in enumerate(fonts):
        try:
            name = f["name"]
            ps = name.getDebugName(6) or ""
            if not ps:
                continue
            family = name.getDebugName(16) or name.getDebugName(1) or ""
            style = name.getDebugName(17) or name.getDebugName(2) or ""
            os2 = f["OS/2"] if "OS/2" in f else None
            head, hhea = f["head"], f["hhea"]
            cmap = f.getBestCmap() or {}
            rows.append({
                "index": i, "postscript_name": ps, "family": family, "style": style,
                "weight": int(os2.usWeightClass) if os2 else 400,
                "italic": bool(head.macStyle & 2) or "italic" in style.lower() or "oblique" in style.lower(),
                "fs_type": int(os2.fsType) if os2 else 0,
                "units_per_em": int(head.unitsPerEm),
                "ascender": int(hhea.ascent), "descender": int(hhea.descent),
                "cap_height": int(getattr(os2, "sCapHeight", 0) or 0) if os2 else 0,
                "x_height": int(getattr(os2, "sxHeight", 0) or 0) if os2 else 0,
                "glyph_count": int(f["maxp"].numGlyphs),
                "is_cff": "CFF " in f or "CFF2" in f,
                "code_pages": int(getattr(os2, "ulCodePageRange1", 0) or 0) if os2 else 0,
                "coverage": _pack(cmap.keys()),
            })
        except Exception:  # noqa: BLE001  one broken face must not stop the scan
            continue
    holder.close()  # faces of a collection share one file: close it once, at the end
    return rows


class FontIndex:
    """SQLite-backed index of local fonts. Thread-safe for one writer, many readers."""

    def __init__(self, db_path: Path, dirs: list[Path] | None = None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.dirs = dirs if dirs is not None else default_font_dirs()
        self._lock = threading.Lock()
        self._coverage: dict[int, set[int]] = {}
        with self._db() as db:
            v = db.execute("PRAGMA user_version").fetchone()[0]
            if v != SCHEMA_VERSION:
                db.executescript("DROP TABLE IF EXISTS files; DROP TABLE IF EXISTS faces;")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, size INTEGER, mtime REAL);
                CREATE TABLE IF NOT EXISTS faces (
                    id INTEGER PRIMARY KEY, path TEXT, idx INTEGER, postscript_name TEXT, family TEXT,
                    style TEXT, weight INTEGER, italic INTEGER, fs_type INTEGER, units_per_em INTEGER,
                    ascender INTEGER, descender INTEGER, cap_height INTEGER, x_height INTEGER,
                    glyph_count INTEGER, is_cff INTEGER, code_pages INTEGER, coverage BLOB);
                CREATE INDEX IF NOT EXISTS faces_ps ON faces(postscript_name);
                CREATE INDEX IF NOT EXISTS faces_path ON faces(path);
            """)
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(str(self.db_path), timeout=30)
        db.row_factory = sqlite3.Row
        return db

    # ------------------------------------------------------------ build

    def font_files(self) -> list[Path]:
        out = []
        for d in self.dirs:
            if d.is_dir():
                for p in d.rglob("*"):
                    if p.suffix.lower() in FONT_SUFFIXES and p.is_file():
                        out.append(p)
        return sorted(set(out))

    def rebuild(self, progress: Callable[[int, int], None] | None = None,
                cancelled: Callable[[], bool] | None = None) -> dict:
        """Index new and changed files, drop removed ones. Returns counts."""
        t0 = time.perf_counter()
        files = self.font_files()
        with self._lock, self._db() as db:
            known = {r["path"]: (r["size"], r["mtime"]) for r in db.execute("SELECT * FROM files")}
            current = {str(p) for p in files}
            removed = [p for p in known if p not in current]
            for p in removed:
                db.execute("DELETE FROM faces WHERE path = ?", (p,))
                db.execute("DELETE FROM files WHERE path = ?", (p,))
            todo = []
            for p in files:
                st = p.stat()
                if known.get(str(p)) != (st.st_size, st.st_mtime):
                    todo.append((p, st))
            added = 0
            for i, (p, st) in enumerate(todo):
                if cancelled and cancelled():
                    break
                rows = read_faces(p)
                db.execute("DELETE FROM faces WHERE path = ?", (str(p),))
                for r in rows:
                    db.execute("""INSERT INTO faces (path, idx, postscript_name, family, style, weight, italic,
                                  fs_type, units_per_em, ascender, descender, cap_height, x_height, glyph_count,
                                  is_cff, code_pages, coverage) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                               (str(p), r["index"], r["postscript_name"], r["family"], r["style"], r["weight"],
                                int(r["italic"]), r["fs_type"], r["units_per_em"], r["ascender"], r["descender"],
                                r["cap_height"], r["x_height"], r["glyph_count"], int(r["is_cff"]),
                                r["code_pages"], r["coverage"]))
                    added += 1
                db.execute("INSERT OR REPLACE INTO files VALUES (?,?,?)", (str(p), st.st_size, st.st_mtime))
                if progress and (i % 10 == 0 or i == len(todo) - 1):
                    progress(i + 1, len(todo))
                    db.commit()
            self._coverage.clear()
            faces = db.execute("SELECT COUNT(*) FROM faces").fetchone()[0]
        return {"files": len(files), "scanned": len(todo), "removed": len(removed), "faces": faces,
                "ms": round((time.perf_counter() - t0) * 1000)}

    # ------------------------------------------------------------ queries

    @staticmethod
    def _face(r: sqlite3.Row) -> FontFace:
        return FontFace(r["id"], r["path"], r["idx"], r["postscript_name"], r["family"], r["style"], r["weight"],
                        bool(r["italic"]), r["fs_type"], r["units_per_em"], r["ascender"], r["descender"],
                        r["cap_height"], r["x_height"], r["glyph_count"], bool(r["is_cff"]), r["code_pages"])

    def count(self) -> int:
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM faces").fetchone()[0]

    def by_postscript_name(self, name: str) -> FontFace | None:
        with self._db() as db:
            r = db.execute("SELECT * FROM faces WHERE postscript_name = ? ORDER BY glyph_count DESC LIMIT 1",
                           (name,)).fetchone()
        return self._face(r) if r else None

    def faces_by_postscript_name(self, name: str) -> list[FontFace]:
        """All installed copies of a face, largest coverage first."""
        with self._db() as db:
            rows = db.execute("SELECT * FROM faces WHERE postscript_name = ? "
                              "ORDER BY glyph_count DESC, family, style, path, idx", (name,)).fetchall()
        return [self._face(r) for r in rows]

    def faces(self) -> list[FontFace]:
        with self._db() as db:
            return [self._face(r) for r in db.execute("SELECT * FROM faces")]

    def coverage(self, face_id: int) -> set[int]:
        cov = self._coverage.get(face_id)
        if cov is None:
            with self._db() as db:
                r = db.execute("SELECT coverage FROM faces WHERE id = ?", (face_id,)).fetchone()
            cov = _unpack(r["coverage"]) if r else set()
            self._coverage[face_id] = cov
        return cov

    def covers(self, face: FontFace, text: str) -> bool:
        cov = self.coverage(face.id)
        return all(ord(c) in cov or c.isspace() for c in text)

    def covering(self, text: str) -> list[FontFace]:
        """Faces that contain every character of ``text`` (matching level 1).
        Hidden system UI fonts (names starting with ".") are never candidates."""
        return [f for f in self.faces() if not f.family.startswith(".") and not f.postscript_name.startswith(".")
                and self.covers(f, text)]
