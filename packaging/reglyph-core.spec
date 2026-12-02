# PyInstaller spec for the ReGlyph core sidecar (architecture plan section 15).
# onedir: starts fast, no unpacking to a temp folder, fewer antivirus false positives.
# Build with packaging/build_sidecar.sh, not directly.
# ruff: noqa
import os

block_cipher = None
HERE = os.path.dirname(os.path.abspath(SPEC))

a = Analysis(
    [os.path.join(HERE, "reglyph_core_main.py")],
    pathex=[],
    binaries=[],
    datas=[],
    # Worker processes are started with the spawn method and import these by name.
    hiddenimports=["reglyph_core.workers.tiles"],
    excludes=[
        # never part of the product
        "tkinter", "unittest", "pytest", "reportlab", "pypdfium2", "opencc",
        # OCR stack is not used by the phase 1 core; phase 3 adds it back explicitly
        "onnxruntime", "cv2",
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
