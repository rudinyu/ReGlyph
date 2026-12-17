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
