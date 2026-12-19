"""ReGlyph computer check: one tool for Windows and macOS.

Started by reglyph-check.bat (Windows) or reglyph-check.command (macOS) with
ReGlyph's own interpreter. CHECK_MODE picks what to run:

1  instruction sets and hardware, and what ReGlyph decides from them (seconds)
2  OCR engine diagnosis (reglyph-ocr-diag.py, minutes)
3  speed test of every ReGlyph beside the tool (reglyph-speed.py, 10-30 minutes)
4  all three

Each writes its own results file beside the tool; nothing in them names a document.
"""

import os
import runpy
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import machine_info  # noqa: E402

HOME = Path(os.environ.get("CHECK_HOME") or HERE)


def hardware() -> None:
    lines = [f"ReGlyph 電腦檢查 {time.strftime('%Y-%m-%d %H:%M')}", *machine_info.report()]
    text = "\n".join(lines) + "\n"
    print(text, flush=True)
    out = HOME / "reglyph-check-results.txt"
    out.write_text(text, encoding="utf-8-sig")
    print(f"結果已存成 {out.name}，放在這個工具旁邊。", flush=True)


def tool(name: str) -> None:
    sys.argv = [name]  # the diagnosis runs one case when given an argument
    runpy.run_path(str(HERE / name), run_name="__main__")


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    mode = os.environ.get("CHECK_MODE", "").strip() or "1"
    if mode not in ("1", "2", "3", "4"):
        print(f"沒有這個選項：{mode}")
        return
    if mode in ("1", "4"):
        hardware()
    if mode in ("2", "4"):
        print("\n—— 辨識引擎診斷 ——", flush=True)
        tool("reglyph-ocr-diag.py")
    if mode in ("3", "4"):
        print("\n—— 速度測試 ——", flush=True)
        tool("reglyph-speed.py")


if __name__ == "__main__":
    main()
