"""ReGlyph OCR engine diagnosis for Windows: why text recognition is slow on this computer.

Started by reglyph-ocr-diag.bat with ReGlyph's own interpreter (``reglyph-core.exe -c``),
so it uses the same ONNX Runtime and models as the app. It reads one generated line and
one generated page (no document of yours), with the Intel denormal setting on and off and
with 1, 2 and the default number of threads, and prints each time as soon as it has it.
The report holds the CPU, its instruction sets, memory and the times: nothing else.
"""

import ctypes
import os
import platform
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

BUDGET_S = 40  # per setting: stop repeating once it has taken this long
OUT = Path(os.environ.get("DIAG_HOME") or Path(__file__).parent) / "reglyph-ocr-diag-results.txt"
lines_out: list[str] = []


def say(text: str = "") -> None:
    print(text, flush=True)
    lines_out.append(text)


def cpu_info() -> list[str]:
    name = platform.processor() or "?"
    try:
        name = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                              capture_output=True, text=True, timeout=30,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip() or name
    except Exception:
        pass
    feats = []
    try:
        present = ctypes.windll.kernel32.IsProcessorFeaturePresent
        for label, code in (("SSE3", 13), ("SSE4.1", 37), ("SSE4.2", 38), ("AVX", 39), ("AVX2", 40), ("AVX-512", 41)):
            feats.append(f"{label} {'有' if present(code) else '無'}")
    except Exception:
        feats.append("無法讀取")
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
    return [f"CPU：{name}，{os.cpu_count()} 個邏輯核心", "指令集：" + "、".join(feats),
            f"記憶體：{ram}；{platform.platform()}"]


def images():
    import cv2
    import numpy as np

    page = np.full((2200, 1700, 3), 255, np.uint8)
    for i in range(28):
        text = f"Item {i:02d}  Invoice total {1000 + 37 * i:,}.{i:02d}  Paid 2026-{1 + i % 12:02d}-{1 + i % 28:02d}"
        cv2.putText(page, text, (120, 160 + 70 * i), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (20, 20, 20), 2, cv2.LINE_AA)
    line = page[160 + 70 * 5 - 45:160 + 70 * 5 + 20, 100:1500].copy()
    return page, line


def session(model: Path, denormal: bool, threads: int):
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    if threads:
        so.intra_op_num_threads = threads
    so.log_severity_level = 3
    if denormal:
        so.add_session_config_entry("session.set_denormal_as_zero", "1")
    return ort.InferenceSession(str(model), so, providers=["CPUExecutionProvider"])


def timed_runs(run) -> tuple[float, float, int]:
    """First run (includes warming up), then the median of the next ones within the budget."""
    s = time.perf_counter()
    run()
    first = time.perf_counter() - s
    times, start = [], time.perf_counter()
    while len(times) < 5 and time.perf_counter() - start < BUDGET_S and first < BUDGET_S:
        s = time.perf_counter()
        run()
        times.append(time.perf_counter() - s)
    return first, (statistics.median(times) if times else first), len(times)


def case(name: str) -> str:
    """One measurement, in a process of its own: once a session of a process has turned
    the denormal setting on, it stays on for that thread, so "off" would mean nothing."""
    kind, *rest = name.split(":")
    if kind == "gpu":  # before anything imports ReGlyph's own ONNX Runtime
        return gpu_case(rest[0])
    from reglyph_core.ocr.models import find_models
    from reglyph_core.ocr.ppocr_onnx import PpOcrDetector, PpOcrRecognizer

    if rest and rest[-1] in ("zeroed", "mobile"):  # other models, in a folder of their own
        os.environ["REGLYPH_MODEL_DIR"] = str(Path(__file__).resolve().parent / rest[-1])
        rest = rest[:-1]
    models = find_models()
    page, line = images()
    if kind == "rec":
        denormal, threads = rest[0] == "on", int(rest[1])
        s = time.perf_counter()
        r = PpOcrRecognizer(models.rec, models.dictionary, ["CPUExecutionProvider"], threads or None)
        if not denormal:  # the same recogniser, its session made without the setting
            r.sess = session(models.rec, False, threads)
            r.input_name = r.sess.get_inputs()[0].name
        load = time.perf_counter() - s
        first, later, n = timed_runs(lambda: r.recognize(line))
        return f"載入 {load:.2f}，第一次 {first:.2f}，之後 {later:.2f}（{n} 次）　讀到「{r.recognize(line).text[:30]}」|{later}"
    if kind == "thread":
        r = PpOcrRecognizer(models.rec, models.dictionary, ["CPUExecutionProvider"])
        r.recognize(line)
        box = {}
        t = threading.Thread(target=lambda: box.update(res=timed_runs(lambda: r.recognize(line))))
        t.start()
        t.join()
        first, later, n = box["res"]
        return f"第一次 {first:.2f}，之後 {later:.2f}（{n} 次）|{later}"
    if kind == "det":
        d = PpOcrDetector(models.det, ["CPUExecutionProvider"])
        if rest[0] == "off":
            d.sess = session(models.det, False, 0)
            d.input_name = d.sess.get_inputs()[0].name
        first, later, n = timed_runs(lambda: d.prob_map(page))
        return f"第一次 {first:.2f}，之後 {later:.2f}（{n} 次）|{later}"
    from reglyph_core.ocr.pipeline import OcrPipeline

    pipe = OcrPipeline(models)
    s = time.perf_counter()
    quads = pipe.detect(page)
    det_s = time.perf_counter() - s
    s = time.perf_counter()
    got = pipe.recognize_quads(page, quads)
    rec_s = time.perf_counter() - s
    return f"找位置 {det_s:.2f}，辨識 {rec_s:.2f}（{len(got)} 行，每行 {rec_s / max(1, len(got)):.2f}）|{rec_s}"


DML_DIR = Path(__file__).resolve().parent / "directml"


def dml_session(model: Path):
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    so.enable_mem_pattern = False  # DirectML needs these two
    so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    so.log_severity_level = 3
    sess = ort.InferenceSession(str(model), so, providers=["DmlExecutionProvider", "CPUExecutionProvider"])
    if sess.get_providers()[0] != "DmlExecutionProvider":
        raise RuntimeError("顯卡無法使用（DirectML 沒有啟動）")
    return sess


def gpu_case(what: str) -> str:
    """With the graphics card (DirectML), in a process that loads the DirectML build of
    ONNX Runtime brought with this tool instead of ReGlyph's own."""
    sys.path.insert(0, str(DML_DIR))
    if "onnxruntime" in sys.modules:
        raise RuntimeError("ReGlyph 的 ONNX Runtime 已經載入，無法換成顯示卡版")
    import onnxruntime as ort

    if "DmlExecutionProvider" not in ort.get_available_providers():
        raise RuntimeError(f"這個 ONNX Runtime 沒有 DirectML：{ort.get_available_providers()}")
    from reglyph_core.ocr.models import find_models
    from reglyph_core.ocr.ppocr_onnx import PpOcrDetector, PpOcrRecognizer

    models = find_models()
    page, line = images()
    if what == "rec":
        s = time.perf_counter()
        r = PpOcrRecognizer(models.rec, models.dictionary, ["CPUExecutionProvider"])
        r.sess = dml_session(models.rec)
        r.input_name = r.sess.get_inputs()[0].name
        load = time.perf_counter() - s
        first, later, n = timed_runs(lambda: r.recognize(line))
        return f"載入 {load:.2f}，第一次 {first:.2f}，之後 {later:.2f}（{n} 次）　讀到「{r.recognize(line).text[:30]}」|{later}"
    if what == "det":
        d = PpOcrDetector(models.det, ["CPUExecutionProvider"])
        d.sess = dml_session(models.det)
        d.input_name = d.sess.get_inputs()[0].name
        first, later, n = timed_runs(lambda: d.prob_map(page))
        return f"第一次 {first:.2f}，之後 {later:.2f}（{n} 次）|{later}"
    from reglyph_core.ocr.pipeline import OcrPipeline

    pipe = OcrPipeline(models)
    for part, model in ((pipe.det, models.det), (pipe.rec, models.rec)):
        part.sess = dml_session(model)
        part.input_name = part.sess.get_inputs()[0].name
    pipe.detect(page)  # once to warm up: the first run on a graphics card prepares it
    s = time.perf_counter()
    quads = pipe.detect(page)
    det_s = time.perf_counter() - s
    s = time.perf_counter()
    got = pipe.recognize_quads(page, quads)
    rec_s = time.perf_counter() - s
    return f"找位置 {det_s:.2f}，辨識 {rec_s:.2f}（{len(got)} 行，每行 {rec_s / max(1, len(got)):.2f}）|{rec_s}"


def gpus() -> list[str]:
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name + '，驅動 ' + $_.DriverVersion }"],
                             capture_output=True, text=True, timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return [ln.strip() for ln in out.splitlines() if ln.strip()] or ["?"]
    except Exception:
        return ["無法讀取"]


def run_case(name: str, label: str) -> float | None:
    code = ("import runpy, sys; sys.argv = ['diag', %r]; runpy.run_path(%r, run_name='__main__')"
            % (name, str(Path(__file__).resolve())))
    try:
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=900, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = [ln for ln in p.stdout.splitlines() if ln.startswith("RESULT ")]
        if not out:
            tail = [ln for ln in (p.stderr or p.stdout).strip().splitlines() if ln.strip()][-2:]
            say(f"{label}：失敗 " + " / ".join(tail)[:300])
            return None
        text, value = out[-1][7:].rsplit("|", 1)
        say(f"{label}：{text}")
        return float(value)
    except subprocess.TimeoutExpired:
        say(f"{label}：超過 15 分鐘，停止")
        return None


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    if len(sys.argv) > 1:  # one case, in its own process
        print("RESULT " + case(sys.argv[1]), flush=True)
        return
    import onnxruntime as ort

    from reglyph_core import __version__
    from reglyph_core.ocr.models import find_models

    say(f"ReGlyph 辨識引擎診斷 {time.strftime('%Y-%m-%d %H:%M')}，ReGlyph {__version__}，ONNX Runtime {ort.__version__}")
    for ln in cpu_info():
        say(ln)
    for ln in gpus():
        say("顯示卡：" + ln)
    if find_models() is None:
        say("找不到辨識模型：請把這個 .bat 放在解壓後的 ReGlyph 資料夾旁邊。")
        return
    say("")
    say("單位：秒。「第一次」含暖機；「之後」是接著再跑幾次的中位數。每一項各自開一個程序。")
    say("")
    say("一、辨識一行文字（伺服器版辨識模型，和 App 相同）")
    cores = os.cpu_count() or 1
    rec = {}
    for threads in [0, 1] + ([2] if cores > 2 else []):
        for on in (True, False):
            rec[(on, threads)] = run_case(f"rec:{'on' if on else 'off'}:{threads}",
                                          f"  Intel 修正{'開' if on else '關'}，執行緒 {threads or '預設'}")
    say("")
    say("二、在另一個執行緒辨識一行（Intel 修正開）")
    run_case("thread", "  另一個執行緒")
    say("")
    say("三、找出整頁文字的位置（行動版偵測模型，和 App 相同）")
    det = {on: run_case(f"det:{'on' if on else 'off'}", f"  Intel 修正{'開' if on else '關'}") for on in (True, False)}
    say("")
    say("四、整頁 28 行，和 App 的做法相同（找位置＋逐行辨識）")
    run_case("pipe", "  整頁")
    say("")
    say("五、同樣的模型，但把極小的權重改成 0（讀出的文字相同）")
    zeroed = run_case("rec:off:0:zeroed", "  辨識一行，Intel 修正關，執行緒預設")
    run_case("rec:on:0:zeroed", "  辨識一行，Intel 修正開，執行緒預設")
    run_case("det:off:zeroed", "  找整頁位置，Intel 修正關")
    run_case("pipe:zeroed", "  整頁 28 行")
    say("")
    say("六、行動版辨識模型（較輕，App 目前用伺服器版）")
    mobile = run_case("rec:on:0:mobile", "  辨識一行")
    run_case("pipe:mobile", "  整頁 28 行")
    say("")
    say("七、用顯示卡（DirectML）")
    gpu = None
    if DML_DIR.is_dir() and os.name == "nt":
        gpu = run_case("gpu:rec", "  辨識一行")
        run_case("gpu:det", "  找整頁位置")
        run_case("gpu:pipe", "  整頁 28 行（先暖機一次）")
    else:
        say("  略過：不是 Windows，或缺少 directml 資料夾")
    say("")
    on, off = rec.get((True, 0)), rec.get((False, 0))
    if mobile and on:
        say(f"辨識一行：行動版模型比伺服器版快了 {on / mobile:.1f} 倍。")
    if gpu and on:
        say(f"辨識一行：顯示卡比 CPU 快了 {on / gpu:.1f} 倍。" if on > gpu * 1.5 else
            ("辨識一行：顯示卡比 CPU 慢。" if gpu > on * 1.5 else "辨識一行：顯示卡和 CPU 差不多。"))
    if on and off:
        say(f"辨識一行：Intel 修正讓它快了 {off / on:.1f} 倍。" if off > on * 1.5 else "辨識一行：Intel 修正在這台電腦上沒有明顯差別。")
    if zeroed and on:
        say(f"辨識一行：權重改成 0 之後快了 {on / zeroed:.1f} 倍。" if on > zeroed * 1.5 else "辨識一行：權重改成 0 也沒有明顯差別。")
    if det.get(True) and det.get(False):
        d_on, d_off = det[True], det[False]
        say(f"找位置：Intel 修正讓它快了 {d_off / d_on:.1f} 倍。" if d_off > d_on * 1.5 else "找位置：Intel 修正在這台電腦上沒有明顯差別。")
    OUT.write_text("\n".join(lines_out) + "\n", encoding="utf-8-sig")
    say(f"結果已存成 {OUT.name}，放在這個 .bat 旁邊。")


if __name__ == "__main__":
    main()
