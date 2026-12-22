# ADR 0015: Splitting the rest of a rebuilt picture into objects

[繁體中文](../../adr/0015-split-into-objects.md)

Date: 2026-12-19 · Status: accepted

## Context

Rebuild page (ADR 0012) turns body lines into PDF text, but table lines, logos, photos, seals and signatures stay on the one picture: they cannot be selected on their own, and the paper's tint stays. The project owner asked for them to become objects of their own, with the layout model on by default on macOS only, and on Windows off by default and downloaded separately.

## Decision

1. **An option**: Rebuild page asks whether what is not text is split into objects or kept as one picture. The split is part of the same edit as the rebuild and is undone with it; a project holding one is written as `format_version: 8`, which older versions refuse.
2. **Objects found with OpenCV** (`render/objects.py`, on both systems): ink is told from paper with the page's own threshold (Otsu, held between 24 and 96, so a faded fax is found too); long thin horizontal and vertical runs (at least 1/15 of the page's longer side, about 14 mm on A4) are table lines, drawn again as vector lines in their colour and width; the rest of the ink within a few millimetres forms one block, a block lying inside another joins it (a seal's ring and its text), and specks are dropped.
3. **Each block is an image object of its own**: cut from the picture with a soft mask, the paper transparent; kept JPEG when the scan was. The picture itself turns into white paper. The edit stores only where the objects are; they are cut from the current pixels each time, and the same contents reuse the same object, so replaying does not grow the file.
4. **The layout model** (`ocr/layout.py`): PaddlePaddle's PP-DocLayout_plus-L (Apache-2.0, converted to ONNX, about 130 MB). The ink inside the photos, charts and seals it finds forms one object. It is better than S (5 MB) and M (23 MB): on faxes S and M found next to nothing (best confidence 0.46–0.69), plus-L found the signature block and the table, in about 0.2 s a page (M1). "Image" regions covering more than 40% of the page are not used (a whole faxed page is often read as one image).
5. **Built in on macOS, a separate download on Windows**: the macOS core carries the model (`models/layout.json` gives its input and labels); the Windows zip does not, and the model comes as the layout plugin `ReGlyph-layout-1.0.0.rgplugin` (about 130 MB), installed and checked like the formula plugin. Without the model, OpenCV alone is used. The largest plugin file is raised to 256 MB for it. macOS does not list this plugin.
6. **Converting the model is not byte-reproducible**: paddle2onnx gives a different file each time. The plugin's SHA-256 is taken from the model kept in `models/` (`tools/build_plugin.py layout --write`); do not convert it again before a release.

## Not done

- **The S or M model**: small, but next to no results on scans and faxes.
- **Building the model into Windows too**: 130 MB more in the zip, and slow on old computers; whoever wants it installs it.
- **A table kept as one picture**: its lines as vector lines are sharper and smaller.

## Consequences

- Paper texture and scanning shadows are gone: the page looks like a clean digital document.
- A signature over a table line may be split, or a table line broken into pieces.
- In ReGlyph these objects can be picked, moved by dragging or with the arrow keys, and deleted with Delete (since 2026-12-22, see "Split objects can be moved and deleted" in `architecture-plan.md`); other PDF programs can select each too.
- The macOS download is about 130 MB larger.
