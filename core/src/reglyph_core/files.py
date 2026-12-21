"""Files the core makes for itself: working copies and previews."""

from __future__ import annotations

from pathlib import Path


def remove_scratch(path: Path) -> bool:
    """Delete a file of the core's own, or leave it for the next time.

    Windows does not delete a file that is open, and a render worker keeps the
    last documents it drew from open. That must never fail an edit: whoever asks
    looks for leftovers again after the next edit, and when the core starts.
    """
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def imwrite(path: Path | str, img, params: list[int] | None = None) -> bool:
    """``cv2.imwrite`` that works on any path.

    On Windows OpenCV opens files through the ANSI code page: a folder or file
    name with Chinese characters (a Chinese Windows user name puts them in the
    data folder itself) fails, and ``cv2.imwrite`` only returns False. Encoding
    in memory and writing with Python has no such limit."""
    import cv2

    path = Path(path)
    try:
        ok, buf = cv2.imencode(path.suffix, img, params or [])
    except cv2.error:  # no encoder for this extension
        return False
    if not ok:
        return False
    path.write_bytes(buf.tobytes())
    return True


def ft_face(path: str, index: int = 0):
    """A FreeType face for any path. FreeType opens files with C ``fopen``, which
    on Windows cannot open a path with Chinese characters ("cannot open
    resource"); such a font is read into memory instead."""
    import freetype

    if str(path).isascii():
        return freetype.Face(path, index=index)
    with open(path, "rb") as f:
        return freetype.Face(f, index=index)
