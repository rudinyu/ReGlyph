import os


def file_state(path: str) -> tuple:
    """Tells one content of a file from the next under the same name. A worker
    keeps documents open between jobs; a file saved again and reopened must not
    be drawn, or read by OCR, as it was before."""
    st = os.stat(path)
    return path, st.st_ino, st.st_size, st.st_mtime_ns
