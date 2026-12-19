"""ReGlyph speed test for Windows: times the same steps in every ReGlyph version found.

Started by reglyph-speed.bat with the interpreter of one of the ReGlyph folders
(``reglyph-core.exe -c`` is a plain Python). Each ReGlyph folder beside the .bat
(``...\\ReGlyph\\reglyph-core\\reglyph-core.exe``, up to three folders deep) is
started as the app starts it, and the versions take turns, so that whatever else
the computer is doing falls on all of them alike.

Round 1 starts from an empty cache, as the first start after unzipping does; the
other rounds are the usual case. The report holds only step names and times, the
computer's CPU and memory: no file names and no text from any document.
Standard library only.
"""

import ctypes
import json
import os
import platform
import queue
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path

ROUNDS = 4
TIMEOUT_S = 900  # one reply; a slow computer OCRs a dense page for minutes
HOME = Path(os.environ.get("SPEED_HOME") or Path(__file__).parent)
OWN_FILE = os.environ.get("SPEED_FILE", "").strip('"')


def page_pdf(path: Path, seed: int) -> None:
    """One letter-size page with 28 lines of words and numbers: enough for OCR to work on.
    Each round gets other numbers, so that no round finds the page read before."""
    rows = [f"Item {i:02d}  Invoice total {1000 + 37 * i + 101 * seed:,}.{i:02d}  Paid 2026-{1 + i % 12:02d}-{1 + i % 28:02d}"
            for i in range(28)]
    body = b"BT /F1 14 Tf 18 TL 60 740 Td " + b" ".join(b"(%s) Tj T*" % r.encode() for r in rows) + b" ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(zlib.compress(body)) + zlib.compress(body) + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.7\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))


class Failed(Exception):
    pass


class Core:
    def __init__(self, exe: Path, env: dict, log: Path):
        self.log = log
        with log.open("wb") as err:
            self.p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, env=env,
                                      text=True, encoding="utf-8", bufsize=1,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.next_id = 0

    def _read(self) -> None:
        for line in self.p.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def read_until(self, pred, what: str) -> dict:
        end = time.monotonic() + TIMEOUT_S
        while True:
            try:
                line = self.lines.get(timeout=max(0.0, end - time.monotonic()))
            except queue.Empty:
                raise Failed(f"no answer to {what} within {TIMEOUT_S} s") from None
            if line is None:
                raise Failed(f"the core stopped during {what}")
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if pred(msg):
                return msg

    def call(self, method: str, **params):
        self.next_id += 1
        i = self.next_id
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        m = self.read_until(lambda m: m.get("id") == i, method)
        if "error" in m:
            raise Failed(f"{method}: {m['error'].get('message', '')[:200]}")
        return m["result"]

    def close(self) -> None:
        try:
            self.p.stdin.close()
            self.p.wait(timeout=30)
        except Exception:
            self.p.kill()


STEPS = [
    ("start", "啟動核心"),
    ("open", "開啟 PDF"),
    ("tile", "畫出第一頁"),
    ("plugins", "外掛清單"),
    ("fonts", "掃描已安裝字型"),
    ("find", "搜尋文字"),
    ("edit", "修改數字"),
    ("insert", "新增中文字預覽"),
    ("save", "另存 PDF"),
    ("img_open", "開啟圖片"),
    ("boxes", "框出圖片上的文字"),
    ("click", "點一行文字（辨識一行）"),
    ("ocr", "辨識整頁文字（28 行）"),
    ("img_edit", "圖片改字預覽"),
    ("own_open", "你的檔案：開啟"),
    ("own_tile", "你的檔案：畫出第一頁"),
    ("own_boxes", "你的檔案：框出第一頁文字"),
    ("own_ocr", "你的檔案：辨識第一頁"),
]


def one_round(exe: Path, cache: Path, work: Path, pdf: Path) -> dict:
    t: dict[str, float] = {}
    env = dict(os.environ, REGLYPH_CACHE_DIR=str(cache))
    t0 = time.perf_counter()
    core = Core(exe, env, work / "core.log")
    try:
        ready = core.read_until(lambda m: m.get("method") == "core.ready", "start")
        t["start"] = time.perf_counter() - t0

        def timed(step, method, **params):
            s = time.perf_counter()
            r = core.call(method, **params)
            t[step] = t.get(step, 0.0) + time.perf_counter() - s
            return r

        doc = timed("open", "session.open", path=str(pdf))["doc_id"]
        core.call("view.set_visible", doc_id=doc, first=0, last=0)
        timed("tile", "page.render_tile", doc_id=doc, page=0, scale=2.0, tx=0, ty=0)
        timed("plugins", "plugins.list")
        timed("fonts", "fonts.rebuild")
        found = timed("find", "edit.find", doc_id=doc, query="2026")["matches"]
        if found:
            timed("edit", "edit.commit", doc_id=doc, selection=found[0]["selection"], text="2027")
        timed("insert", "insert.preview", doc_id=doc, page=0, box={"x": 72, "y": 120, "size": 14, "formula": ""},
              text="新增文字 2030 合計金額")
        out = work / "saved.pdf"
        timed("save", "session.save_as", doc_id=doc, path=str(out))
        again = core.call("session.open", path=str(out))["doc_id"]
        core.call("view.set_visible", doc_id=again, first=0, last=0)
        png = core.call("page.render_tile", doc_id=again, page=0, scale=2.0, tx=0, ty=0)["file"]
        scan = work / "page.png"
        shutil.copyfile(png, scan)
        img = timed("img_open", "session.open", path=str(scan))["doc_id"]
        quads = timed("boxes", "ocr.boxes", doc_id=img, page=0)["quads"]
        if quads:
            q = quads[len(quads) // 2]
            xs, ys = [pt[0] for pt in q], [pt[1] for pt in q]
            timed("click", "ocr.at", doc_id=img, page=0, x=(min(xs) + max(xs)) / 2, y=(min(ys) + max(ys)) / 2)
        lines = timed("ocr", "ocr.page", doc_id=img, page=0)["lines"]
        line = next((ln for ln in lines if any(c.isdigit() for c in ln["text"])), None)
        if line is not None:
            k = next(i for i, c in enumerate(line["text"]) if c.isdigit())
            changed = line["text"][:k] + ("7" if line["text"][k] != "7" else "3") + line["text"][k + 1:]
            timed("img_edit", "raster.preview", doc_id=img, page=0, line=line, text=changed)
        if OWN_FILE and Path(OWN_FILE).is_file():
            own = timed("own_open", "session.open", path=OWN_FILE)["doc_id"]
            core.call("view.set_visible", doc_id=own, first=0, last=0)
            timed("own_tile", "page.render_tile", doc_id=own, page=0, scale=2.0, tx=0, ty=0)
            timed("own_boxes", "ocr.boxes", doc_id=own, page=0)
            timed("own_ocr", "ocr.page", doc_id=own, page=0)
        t["_version"] = ready.get("params", {}).get("version", "?")
        return t
    finally:
        core.close()


def find_versions() -> list[Path]:
    found = []
    for depth in ("*", "*/*", "*/*/*", "*/*/*/*"):
        found += HOME.glob(depth + "/reglyph-core/reglyph-core.exe")
    return sorted({p.absolute() for p in found})


def machine() -> str:
    cpu = platform.processor() or "?"
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                             capture_output=True, text=True, timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
        cpu = out or cpu
    except Exception:
        pass
    ram = "?"
    try:
        class M(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "avail", "tp", "ap", "tv", "av", "ae")]
        m = M()
        m.dwLength = ctypes.sizeof(M)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        ram = f"{m.total / 2**30:.1f} GB（可用 {m.avail / 2**30:.1f} GB）"
    except Exception:
        pass
    return f"CPU：{cpu}，{os.cpu_count()} 個邏輯核心；記憶體：{ram}；{platform.platform()}"


def fmt(x) -> str:
    return "-" if x is None else f"{x:.2f}"


def pad(text: str, width: int, right: bool = False) -> str:
    """Pad to a width on screen: a Chinese character takes two columns."""
    import unicodedata
    n = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
    fill = " " * max(0, width - n)
    return fill + text if right else text + fill


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    exes = find_versions()
    if not exes:
        print("找不到 ReGlyph。請把解壓後的 ReGlyph 資料夾（可以放好幾個版本）和這個 .bat 放在同一個資料夾裡。")
        return
    tmp = Path(tempfile.mkdtemp(prefix="reglyph-speed-"))
    print(machine())
    print(f"找到 {len(exes)} 個 ReGlyph，每個跑 {ROUNDS} 輪，輪流進行。第 1 輪從空的快取開始，會比較慢。")
    if OWN_FILE:
        print("也會測你拖進來的檔案（只記錄秒數）。")
    results: dict[Path, list[dict]] = {e: [] for e in exes}
    errors: dict[Path, str] = {}
    try:
        for r in range(1, ROUNDS + 1):
            for e in exes:
                if e in errors:
                    continue
                work = tmp / f"w{r}-{exes.index(e)}"
                work.mkdir()
                pdf = work / "page.pdf"
                page_pdf(pdf, r)
                print(f"第 {r}/{ROUNDS} 輪：{e.parent.parent.parent.name}\\ReGlyph …", flush=True)
                try:
                    t = one_round(e, tmp / f"v{exes.index(e)}" / "cache", work, pdf)
                    results[e].append(t)
                    print(f"  {t['_version']}：共 {sum(v for k, v in t.items() if not k.startswith('_')):.1f} 秒", flush=True)
                except Failed as x:
                    log = (work / "core.log").read_bytes()[-1500:].decode("utf-8", "replace")
                    errors[e] = f"{x}\n{log}"
                    print(f"  失敗：{x}", flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    names = [rs[0]["_version"] if rs else e.parent.parent.parent.name for e, rs in results.items()]
    report = [f"ReGlyph 速度測試 {time.strftime('%Y-%m-%d %H:%M')}", machine(), "",
              "單位：秒。「平常」是第 2 輪以後的中位數；「第一次」是第 1 輪（空的快取）。", ""]
    head = pad("步驟", 24) + "".join(pad(n + " 平常", 16, True) + pad(n + " 第一次", 18, True) for n in names)
    report += [head, "-" * (24 + 34 * len(names))]
    for key, label in STEPS:
        cells = []
        for rs in results.values():
            later = [x[key] for x in rs[1:] if key in x]
            cells.append((statistics.median(later) if later else None, rs[0].get(key) if rs else None))
        if all(a is None and b is None for a, b in cells):
            continue
        report.append(pad(label, 24) + "".join(pad(fmt(a), 16, True) + pad(fmt(b), 18, True) for a, b in cells))
    totals = []
    for rs in results.values():
        later = [sum(v for k, v in x.items() if not k.startswith("_")) for x in rs[1:]]
        totals.append((statistics.median(later) if later else None, sum(v for k, v in rs[0].items() if not k.startswith("_")) if rs else None))
    report.append(pad("合計", 24) + "".join(pad(fmt(a), 16, True) + pad(fmt(b), 18, True) for a, b in totals))
    for e, why in errors.items():
        report += ["", f"{e.parent.parent.parent.name} 失敗：", why]
    text = "\n".join(report) + "\n"
    out = HOME / "reglyph-speed-results.txt"
    out.write_text(text, encoding="utf-8-sig")
    print()
    print(text)
    print(f"結果已存成 {out.name}，放在這個 .bat 旁邊。")


if __name__ == "__main__":
    main()
