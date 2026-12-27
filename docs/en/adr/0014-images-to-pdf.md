# ADR 0014: Images to PDF (searchable text, adding text and rebuilding)

[繁體中文](../../adr/0014-images-to-pdf.md)

Date: 2026-12-19 · Status: accepted

## Context

An image (PNG, JPG and so on) could be saved as a PDF, but the PDF held only a picture: it could not be searched and its text could not be copied. An image file could not take Add text or Rebuild page either: both work on PDFs only (ADR 0009, 0012). The project owner asked for both, with old Windows computers in mind: on a computer with too little CPU or memory, some features are not offered.

## Decision

1. **An image saved as a PDF carries an invisible text layer** (`render/text_layer.py`): what OCR read is written in render mode 3 (invisible) over the same place in the picture, so the PDF can be searched, selected and copied while it still shows only the picture.
2. **The layer uses a font with no letter shapes**: each character gets a code, the font's ToUnicode table maps the code back to the character, and the font itself has one empty glyph (as Tesseract's GlyphLessFont does). No font with real letters is embedded, so the layer is a few kilobytes and takes some tens of milliseconds, with no font subsetting (embedding Noto Sans CJK added 13.7 MB and could not be subset). Everything is written as read: Traditional and Simplified are never converted. PyMuPDF's built-in CJK fonts cannot be used: they drop Simplified characters and Korean.
3. **Places**: in lines with spaces (English and the like) each word is placed where its characters were read; lines without spaces (Chinese) are spread evenly over the line. Each run is scaled horizontally to the width of what was read.
4. **A slow computer does not read while saving** (the test of ADR 0011: no AVX2, or two logical CPUs): a fast computer reads a page not read yet when saving it as a PDF, with progress and Cancel (cancelled, nothing is written); a slow one only uses a page read before, and otherwise saves the picture PDF as before and says to press Text boxes to read the page first. `session.save_as` takes `text_layer`: `off`, `cached`, `read`.
5. **Adding text or rebuilding on an image first turns it into a PDF** (`session.to_pdf`): after asking, a PDF copy with the edits so far is made in ReGlyph's cache (`converted/`) and opened, and the asked-for action runs on it. The image itself does not change; the copy is kept with Save As, and copies untouched for a week are deleted from the cache. A copy made to be rebuilt gets no text layer, so search does not find its text twice.

## Not done

- **Adding text or rebuilding in the image file itself**: edits to images change pixels, while added and rebuilt text is PDF text; doing it in images needs a second way of drawing text and saving. Turned into a PDF, every PDF feature works with one set of code.
- **Embedding a font with letter shapes**: 13.7 MB or more per file, and subsetting is slow on old computers.
- **Several images into one PDF**: later.

## Consequences

- The text layer is what OCR read: a letter read wrong is wrong in search and copy too; the message asks the user to check.
- The layer is added only when an image is saved as a PDF; a scanned PDF saved again gets none.
- A copy turned into a PDF lives only in the cache folder until the user saves it.

**Addendum (2026-12-27)**: when the text of the picture is edited, the invisible layer follows (`EditSession._text_layer_edit`, `_loose_layer_edit`). Where the layer has the words in several operators, without the spaces, or with a character read another way, aligning the whole line tells the place, and each word stays in its own. New text is written with the same kind of font without letter shapes (`render/text_layer.LayerFont`), so no real font is embedded, and it does not run over the text after it. When the two readings have too little in common (under six characters in ten), the layer is left alone and the user is told.
