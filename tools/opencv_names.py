#!/usr/bin/env python3
"""Check that the OpenCV the app ships has every cv2 name the core uses (ADR 0013).

    PYTHONPATH=<folder with the built cv2 module> python tools/opencv_names.py          check
    PYTHONPATH=<folder with the built cv2 module> python tools/opencv_names.py --write  check and record

Development and the tests use the wheel, which has more: cv2.inpaint worked there and failed in
the packaged app. The names found in the built module are recorded in core/tests/opencv_names.txt,
and a test fails when the core uses one that is not there. The packaging runs this too.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "core" / "tests" / "opencv_names.txt"


def used() -> set[str]:
    return {n for f in (ROOT / "core" / "src").rglob("*.py")
            for n in re.findall(r"\bcv2\.([A-Za-z_]\w*)", f.read_text(encoding="utf-8"))}


def main() -> int:
    import cv2

    names = used()
    print(f"# {cv2.__file__}", file=sys.stderr)
    if missing := sorted(n for n in names if not hasattr(cv2, n)):
        print(f"not in this OpenCV: {', '.join(missing)}")
        return 1
    if "--write" in sys.argv[1:]:
        if hasattr(cv2, "inpaint"):
            print("this is the wheel, not the module the app ships: set PYTHONPATH to the built one")
            return 1
        RECORD.write_text("\n".join(sorted(names)) + "\n", encoding="utf-8")
    print(f"all {len(names)} OpenCV names there")
    return 0


if __name__ == "__main__":
    sys.exit(main())
