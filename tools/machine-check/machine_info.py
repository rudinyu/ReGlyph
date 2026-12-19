"""This computer, as ReGlyph sees it: CPU, instruction sets, memory, graphics cards and
what the app decides from them. Windows, macOS and Linux.

Shared by reglyph-check.py, reglyph-ocr-diag.py and reglyph-speed.py, which run with
ReGlyph's own interpreter: ``reglyph-core.exe -c`` on Windows, the app's bundled
``runtime/bin/python3`` on macOS. Nothing here reads a document or a file name.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def bootstrap() -> None:
    """Make ``reglyph_core`` importable when started with the Mac app's bare Python
    (the Windows exe does this itself), as the app's own reglyph_core_main.py does."""
    try:
        import reglyph_core  # noqa: F401
        return
    except ImportError:
        pass
    core = Path(sys.executable).resolve().parents[2]  # reglyph-core/runtime/bin/python3
    site = core / "site-packages"
    if site.is_dir():
        sys.path.insert(0, str(site))
        os.environ["REGLYPH_BUNDLE_DIR"] = os.environ.get("REGLYPH_BUNDLE_DIR") or str(core)


def python_cmd(code: str) -> list[str]:
    """A command running ``code`` with this same interpreter, in a process of its own."""
    here = str(Path(__file__).resolve().parent)
    prefix = f"import sys; sys.path.insert(0, {here!r}); import machine_info; machine_info.bootstrap(); "
    flags = ["-E", "-s", "-B"] if sys.platform == "darwin" else []
    return [sys.executable, *flags, "-c", prefix + code]


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW).stdout.strip()
    except Exception:  # noqa: BLE001  any of these may be missing
        return ""


def _sysctl(*names: str) -> dict[str, str]:
    out = {}
    for n in names:
        v = _run(["sysctl", "-n", n])
        if v:
            out[n] = v
    return out


def _linux_cpuinfo() -> dict[str, str]:
    info: dict[str, str] = {}
    try:
        with open("/proc/cpuinfo", encoding="ascii", errors="replace") as f:
            for line in f:
                k, _, v = line.partition(":")
                info.setdefault(k.strip(), v.strip())
    except OSError:
        pass
    return info


def native_arch() -> tuple[str, str | None]:
    """(the CPU's own architecture, a note when ReGlyph runs translated on it)."""
    machine = platform.machine().lower()
    arm = machine in ("arm64", "aarch64")
    if sys.platform == "darwin":
        if _sysctl("sysctl.proc_translated").get("sysctl.proc_translated") == "1":
            return "arm64", "ReGlyph 的 Intel 版正透過 Rosetta 在 Apple 晶片上執行，會慢很多：請改裝 Apple 晶片版（arm64）"
    elif os.name == "nt":
        try:
            import ctypes

            proc, native = ctypes.c_ushort(), ctypes.c_ushort()
            if ctypes.windll.kernel32.IsWow64Process2(ctypes.windll.kernel32.GetCurrentProcess(),
                                                      ctypes.byref(proc), ctypes.byref(native)):
                if native.value == 0xAA64 and not arm:
                    return "arm64", "ReGlyph 的 x64 版正以模擬方式在 ARM 電腦上執行，會慢很多"
        except Exception:  # noqa: BLE001  older Windows: no IsWow64Process2
            pass
    return ("arm64" if arm else machine or "?"), None


def cpu_name() -> str:
    if sys.platform == "darwin":
        return _sysctl("machdep.cpu.brand_string").get("machdep.cpu.brand_string") or platform.processor() or "?"
    if os.name == "nt":
        return _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"]) \
            or platform.processor() or "?"
    info = _linux_cpuinfo()
    return info.get("model name") or info.get("Hardware") or platform.processor() or "?"


def memory() -> str:
    total = avail = None
    try:
        if os.name == "nt":
            import ctypes

            class M(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("total", "avail", "tp", "ap", "tv", "av", "ae")]
            m = M()
            m.dwLength = ctypes.sizeof(M)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            total, avail = m.total, m.avail
        elif sys.platform == "darwin":
            total = int(_sysctl("hw.memsize").get("hw.memsize", "0")) or None
        else:
            with open("/proc/meminfo", encoding="ascii") as f:
                kv = {ln.split(":")[0]: int(ln.split()[1]) * 1024 for ln in f if ln.split()[1:2]}
            total, avail = kv.get("MemTotal"), kv.get("MemAvailable")
    except Exception:  # noqa: BLE001
        pass
    if not total:
        return "?"
    return f"{total / 2**30:.1f} GB" + (f"（可用 {avail / 2**30:.1f} GB）" if avail else "")


# The instruction sets that matter to ONNX Runtime's CPU kernels, per architecture.
X86 = ["SSE4.1", "SSE4.2", "AVX", "FMA", "AVX2", "AVX-512F", "AVX-512 VNNI", "AVX-VNNI"]
ARM = ["NEON", "FP16", "DotProd", "I8MM", "BF16"]


def instruction_sets() -> list[tuple[str, bool | None]]:
    """(name, present); None when this system does not say."""
    arch, _ = native_arch()
    names = ARM if arch == "arm64" else X86
    have: dict[str, bool] = {}
    if os.name == "nt":
        try:
            import ctypes

            present = ctypes.windll.kernel32.IsProcessorFeaturePresent
            codes = {"SSE4.1": 37, "SSE4.2": 38, "AVX": 39, "AVX2": 40, "AVX-512F": 41,
                     "NEON": 19, "DotProd": 43}  # PF_*; NEON: PF_ARM_NEON_INSTRUCTIONS_AVAILABLE
            have = {k: bool(present(v)) for k, v in codes.items()}
        except Exception:  # noqa: BLE001
            pass
    elif sys.platform == "darwin":
        if arch == "arm64":
            s = _sysctl("hw.optional.neon", "hw.optional.arm.FEAT_FP16", "hw.optional.arm.FEAT_DotProd",
                        "hw.optional.arm.FEAT_I8MM", "hw.optional.arm.FEAT_BF16")
            have = {k: s.get(n) == "1" for k, n in (("NEON", "hw.optional.neon"), ("FP16", "hw.optional.arm.FEAT_FP16"),
                                                     ("DotProd", "hw.optional.arm.FEAT_DotProd"),
                                                     ("I8MM", "hw.optional.arm.FEAT_I8MM"),
                                                     ("BF16", "hw.optional.arm.FEAT_BF16")) if n in s}
        else:
            s = _sysctl("machdep.cpu.features", "machdep.cpu.leaf7_features")
            flags = " ".join(s.values()).upper().split()
            if flags:
                have = {"SSE4.1": "SSE4.1" in flags, "SSE4.2": "SSE4.2" in flags, "AVX": "AVX1.0" in flags,
                        "FMA": "FMA" in flags, "AVX2": "AVX2" in flags, "AVX-512F": "AVX512F" in flags,
                        "AVX-512 VNNI": "AVX512VNNI" in flags}
    else:
        info = _linux_cpuinfo()
        flags = (info.get("flags") or info.get("Features") or "").split()
        if flags:
            pairs = {"SSE4.1": "sse4_1", "SSE4.2": "sse4_2", "AVX": "avx", "FMA": "fma", "AVX2": "avx2",
                     "AVX-512F": "avx512f", "AVX-512 VNNI": "avx512_vnni", "AVX-VNNI": "avx_vnni",
                     "NEON": "asimd", "FP16": "fphp", "DotProd": "asimddp", "I8MM": "i8mm", "BF16": "bf16"}
            have = {k: v in flags for k, v in pairs.items()}
    return [(n, have.get(n)) for n in names]


def gpus() -> list[str]:
    if os.name == "nt":
        out = _run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name + '，驅動 ' + $_.DriverVersion }"])
        return [ln.strip() for ln in out.splitlines() if ln.strip()] or ["無法讀取"]
    if sys.platform == "darwin":
        out = _run(["system_profiler", "SPDisplaysDataType"])
        names = [ln.split(":", 1)[1].strip() for ln in out.splitlines() if ln.strip().startswith("Chipset Model:")]
        return names or ["無法讀取"]
    out = _run(["lspci"])
    return [ln.split(": ", 1)[-1] for ln in out.splitlines() if " VGA " in ln or "3D controller" in ln] or ["無法讀取"]


def app_choices() -> list[str]:
    """What ReGlyph itself decides on this computer, read from its own code."""
    bootstrap()
    lines = []
    try:
        from reglyph_core import __version__
        from reglyph_core.ocr import machine, models

        lines.append(f"ReGlyph {__version__}")
        avx2 = machine.has_avx2()
        lines.append("ReGlyph 讀到的 AVX2：" + {True: "有", False: "沒有", None: "不適用（非 Intel/AMD）"}[avx2])
        lines.append("事先辨識整頁：" + ("會" if machine.read_ahead() else "不會（這台被當成慢的電腦，要辨識時才做）"))
        found = models.find_models()
        lines.append("辨識模型：" + (found.rec.name if found else "找不到模型") +
                     ("（行動版，給沒有 AVX2 的電腦）" if found and "mobile" in found.rec.name else ""))
        lines.append("辨識使用：" + "、".join(models.rec_providers()))
    except Exception as x:  # noqa: BLE001
        lines.append(f"讀不到 ReGlyph 的設定：{x}")
    try:
        import onnxruntime as ort

        lines.append(f"ONNX Runtime {ort.__version__}，可用：" + "、".join(ort.get_available_providers()))
    except Exception as x:  # noqa: BLE001
        lines.append(f"ONNX Runtime 無法載入：{x}")
    return lines


def report() -> list[str]:
    arch, translated = native_arch()
    sets = instruction_sets()
    known = [f"{n} {'有' if v else '無'}" for n, v in sets if v is not None]
    unknown = [n for n, v in sets if v is None]
    lines = [f"系統：{platform.platform()}（{arch}）",
             f"CPU：{cpu_name()}，{os.cpu_count()} 個邏輯核心",
             "指令集：" + ("、".join(known) if known else "無法讀取") +
             (f"（無法得知：{'、'.join(unknown)}）" if known and unknown else ""),
             f"記憶體：{memory()}"]
    lines += [f"顯示卡：{g}" for g in gpus()]
    if translated:
        lines.append("注意：" + translated)
    lines += app_choices()
    have = dict(sets)
    if arch != "arm64" and have.get("AVX2") is False:
        lines.append("說明：沒有 AVX2，辨識會用較輕的行動版模型，也不會事先辨識整頁。")
    if (os.cpu_count() or 1) <= 2:
        lines.append("說明：只有 2 個以下的邏輯核心，不會事先辨識整頁。")
    return lines


def summary() -> str:
    """One line for the other tools' reports."""
    arch, translated = native_arch()
    avx2 = dict(instruction_sets()).get("AVX2")
    return (f"CPU：{cpu_name()}（{arch}），{os.cpu_count()} 個邏輯核心" +
            ("" if avx2 is None else f"，AVX2 {'有' if avx2 else '無'}") +
            f"；記憶體：{memory()}；{platform.platform()}" + (f"；{translated}" if translated else ""))
