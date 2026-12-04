# PyInstaller spec for the ReGlyph core sidecar (architecture plan section 15).
# onedir: starts fast, no unpacking to a temp folder, fewer antivirus false positives.
# Build with packaging/build_sidecar.sh, not directly.
# ruff: noqa
import json
import os

block_cipher = None
HERE = os.path.dirname(os.path.abspath(SPEC))
ROOT = os.path.dirname(HERE)
MODELS = os.path.join(ROOT, "models")
# OCR models bundled with the app (plan section 15): mobile detector + server recogniser.
MODEL_FILES = ["PP-OCRv5_mobile_det.onnx", "PP-OCRv5_server_rec.onnx", "PP-OCRv5_server_rec.dict.txt"]
for f in MODEL_FILES:
    if not os.path.isfile(os.path.join(MODELS, f)):
        raise SystemExit(f"missing models/{f}: run tools/convert_models/convert.py first")
# Open-licensed substitute fonts bundled with the app (fonts/manifest.json).
FONTS = os.path.join(ROOT, "fonts", "bundled")
FONT_FILES = [f["name"] for s in json.load(open(os.path.join(ROOT, "fonts", "manifest.json"), encoding="utf-8"))["sources"]
              for f in s["files"]]
for f in FONT_FILES:
    if not os.path.isfile(os.path.join(FONTS, f)):
        raise SystemExit(f"missing fonts/bundled/{f}: run tools/fetch_fonts.py first")
SCRIPT_TABLES = os.path.join(ROOT, "core", "src", "reglyph_core", "text", "script_tables.json")

from PyInstaller.utils.hooks import collect_dynamic_libs

# freetype-py loads its bundled FreeType library with ctypes; PyInstaller cannot see that import.
FREETYPE_LIBS = collect_dynamic_libs("freetype")

a = Analysis(
    [os.path.join(HERE, "reglyph_core_main.py")],
    pathex=[],
    binaries=FREETYPE_LIBS,
    datas=[(os.path.join(MODELS, f), "models") for f in MODEL_FILES]
          + [(os.path.join(FONTS, f), "fonts") for f in FONT_FILES]
          + [(SCRIPT_TABLES, "reglyph_core/text")],
    # Worker processes are started with the spawn method and import these by name.
    hiddenimports=["reglyph_core.workers.tiles", "reglyph_core.workers.ocr"],
    excludes=[
        # never part of the product
        "tkinter", "unittest", "pytest", "reportlab", "pypdfium2", "opencc",
        # optional imports of PyMuPDF / fontTools that the core does not use
        "PIL", "yaml", "psutil", "charset_normalizer", "setuptools", "pymupdf.layout",
    ],
    noarchive=False,
)

# PyMuPDF ships its optional "layout" ML package and C headers as data files.
DROP = (os.sep + "pymupdf" + os.sep + "layout", os.sep + "pymupdf" + os.sep + "mupdf-devel")
a.datas = [d for d in a.datas if not any(x in os.sep + d[0] for x in DROP)]
a.binaries = [b for b in a.binaries if not any(x in os.sep + b[0] for x in DROP)]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="reglyph-core",
    console=True,  # stdio is the JSON-RPC channel; the shell never shows a console window
    strip=False,
    upx=False,
    codesign_identity=os.environ.get("REGLYPH_CODESIGN_IDENTITY") or None,
    entitlements_file=os.path.join(HERE, "macos", "entitlements.plist"),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="reglyph-core")
