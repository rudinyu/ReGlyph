#!/usr/bin/env python3
"""Build the OpenCV module the packaged core ships: only what the core uses (ADR 0013).

    python3 tools/build_opencv.py --target macos-arm64 --python PY --numpy-include DIR --out FILE
    python3 tools/build_opencv.py --target windows-x64 --numpy-include DIR --out FILE

The opencv-python wheel carries every OpenCV module (deep learning, video, GUI,
stitching...) and on macOS FFmpeg: 66 MB on a Mac, 131 MB on Windows. The core
uses core, imgproc and imgcodecs. This builds the same OpenCV release with the
same options for those (codecs, IPP on x86-64, KleidiCV and carotene on arm64,
the CPU dispatch), as one Python module that replaces the wheel's cv2 folder.
Development and the tests keep the wheel; tools/compare_opencv.py checks that
the two give the same results.

Windows is cross-built with clang-cl and the Windows SDK that cargo-xwin
downloads (its CMake toolchain), against the headers and import library of the
NuGet "python" package of the embeddable CPython the zip ships.

Sources are pinned by hash. CMake and Ninja come from PyPI through uv. The
result is kept in --cache, keyed by everything that goes into it.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPENCV_VERSION = "5.1.0"  # the version of opencv-python-headless in core/uv.lock
OPENCV = (f"https://github.com/opencv/opencv/archive/refs/tags/{OPENCV_VERSION}.tar.gz",
          "638c1dae7e37e45afea21aa217dc667ad7cf57acc66cdf652c074f1e0e5ad6d2")
PYTHON_NUGET = ("https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg",
                "0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8")
TOOLS = ("cmake==4.5.1", "ninja==1.13.2")
MODULES = "core,imgproc,imgcodecs,python3"
SUFFIX = {"macos-arm64": "cv2.cpython-312-darwin.so", "windows-x64": "cv2.cp312-win_amd64.pyd"}

COMMON = [
    "-DCMAKE_BUILD_TYPE=Release", f"-DBUILD_LIST={MODULES}", "-DBUILD_SHARED_LIBS=OFF",
    "-DBUILD_opencv_python3=ON", "-DOPENCV_SKIP_PYTHON_LOADER=ON", "-DOPENCV_PYTHON3_INSTALL_PATH=py",
    # what the core never asks for: GPU, video, GUI, other formats
    "-DWITH_OPENCL=OFF", "-DWITH_FFMPEG=OFF", "-DWITH_GSTREAMER=OFF", "-DWITH_AVFOUNDATION=OFF",
    "-DWITH_MSMF=OFF", "-DWITH_DSHOW=OFF", "-DWITH_WIN32UI=OFF", "-DWITH_QT=OFF", "-DWITH_GTK=OFF",
    "-DWITH_PROTOBUF=OFF", "-DWITH_EIGEN=OFF", "-DWITH_OPENEXR=OFF", "-DWITH_AVIF=OFF",
    "-DWITH_JPEGXL=OFF", "-DWITH_GDAL=OFF", "-DWITH_GDCM=OFF", "-DWITH_IMGCODEC_HDR=OFF",
    "-DWITH_IMGCODEC_SUNRASTER=OFF", "-DWITH_IMGCODEC_PXM=OFF", "-DWITH_IMGCODEC_PFM=OFF",
    "-DBUILD_TESTS=OFF", "-DBUILD_PERF_TESTS=OFF", "-DBUILD_EXAMPLES=OFF", "-DBUILD_DOCS=OFF",
    "-DBUILD_JAVA=OFF", "-DBUILD_opencv_apps=OFF", "-DOPENCV_GENERATE_PKGCONFIG=OFF",
    # the images the app opens: PNG, JPEG, TIFF, WebP, BMP (and JPEG 2000, as the wheel)
    "-DBUILD_ZLIB=ON", "-DBUILD_JPEG=ON", "-DBUILD_PNG=ON", "-DBUILD_TIFF=ON", "-DBUILD_WEBP=ON",
    "-DBUILD_OPENJPEG=ON",
]


def fetch(url: str, sha256: str, cache: Path) -> Path:
    dest = cache / "downloads" / url.rsplit("/", 1)[1]
    if not dest.exists() or hashlib.sha256(dest.read_bytes()).hexdigest() != sha256:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        got = hashlib.sha256(tmp.read_bytes()).hexdigest()
        if got != sha256:
            tmp.unlink()
            sys.exit(f"{url}: sha256 {got}, expected {sha256}")
        tmp.replace(dest)
    return dest


def tool(name: str) -> list[str]:
    spec = next(t for t in TOOLS if t.startswith(name))
    return ["uv", "tool", "run", "--quiet", "--from", spec, name]


def ninja_path() -> str:
    out = subprocess.run([*tool("ninja")[:-1], "python", "-c",
                          "import ninja, os; print(os.path.join(ninja.BIN_DIR, 'ninja'))"],
                         check=True, capture_output=True, text=True)
    return out.stdout.strip()


def xwin_toolchain() -> Path:
    base = os.environ.get("XWIN_CACHE_DIR") or (
        Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache") / "cargo-xwin")
    tc = Path(base) / "cmake/clang-cl/x86_64-pc-windows-msvc-toolchain.cmake"
    if not tc.exists():
        sys.exit(f"no {tc}: build the Windows shell with cargo-xwin once first")
    # cargo-xwin's clang-cl is a link to clang in its cache folder
    os.environ["PATH"] = f"{base}{os.pathsep}{os.environ['PATH']}"
    return tc


# MSVC compiles SSE4.1 and AVX2 intrinsics anywhere; clang-cl only in files built for them, as
# libwebp's own build does for other compilers. Its CPU check picks them at run time.
CLANG_CL_SIMD = """include_guard(GLOBAL)
function(_reglyph_libwebp_simd)
  if(TARGET libwebp)
    get_target_property(dir libwebp SOURCE_DIR)
    file(GLOB sse41 "${dir}/src/dsp/*_sse41.c")
    file(GLOB avx2 "${dir}/src/dsp/*_avx2.c")
    set_source_files_properties(${sse41} TARGET_DIRECTORY libwebp PROPERTIES COMPILE_OPTIONS "/clang:-msse4.1")
    set_source_files_properties(${avx2} TARGET_DIRECTORY libwebp PROPERTIES COMPILE_OPTIONS "/clang:-mavx2")
  endif()
endfunction()
cmake_language(DEFER DIRECTORY "${CMAKE_SOURCE_DIR}" CALL _reglyph_libwebp_simd)
"""


def configure_args(a, src: Path, build: Path, cache: Path) -> list[str]:
    home = str(Path.home())
    maps = [f"{src}=/opencv", f"{build}=/build", f"{cache}=/cache"] + ([f"{home}=/home"] if home != "/" else [])
    args = [*COMMON, f"-DOPENCV_DOWNLOAD_PATH={cache / 'downloads/opencv'}",
            f"-DPYTHON3_NUMPY_INCLUDE_DIRS={a.numpy_include}"]
    if a.target == "macos-arm64":
        flags = " ".join(f"-ffile-prefix-map={m}" for m in maps)
        # OpenCV finds the headers from the interpreter; the module looks symbols up in it
        args += ["-DCMAKE_OSX_ARCHITECTURES=arm64", "-DCMAKE_OSX_DEPLOYMENT_TARGET=12.0",
                 f"-DPYTHON3_EXECUTABLE={a.python}",
                 f"-DCMAKE_C_FLAGS={flags}", f"-DCMAKE_CXX_FLAGS={flags}"]
    else:
        nuget = cache / "python-nuget"
        if not (nuget / "tools/libs/python312.lib").exists():
            with zipfile.ZipFile(fetch(*PYTHON_NUGET, cache)) as z:
                z.extractall(nuget)
        flags = " ".join(f"/clang:-ffile-prefix-map={m}" for m in maps)
        host = shutil.which("python3.12") or a.python
        (build / "clang_cl_simd.cmake").write_text(CLANG_CL_SIMD)
        args += [f"-DCMAKE_TOOLCHAIN_FILE={xwin_toolchain()}",
                 f"-DCMAKE_PROJECT_INCLUDE={build / 'clang_cl_simd.cmake'}",
                 # the toolchain links no system library unasked (cv::tempfile needs CoCreateGuid)
                 "-DCMAKE_MODULE_LINKER_FLAGS=ole32.lib oleaut32.lib advapi32.lib user32.lib", f"-DCMAKE_C_FLAGS={flags}",
                 f"-DCMAKE_CXX_FLAGS={flags}", "-DBUILD_WITH_STATIC_CRT=OFF",
                 f"-DPYTHON3_EXECUTABLE={host}", f"-DPYTHON3_INCLUDE_DIR={nuget / 'tools/include'}",
                 f"-DPYTHON3_LIBRARY={nuget / 'tools/libs/python312.lib'}",
                 "-DPYTHON3_VERSION_STRING=3.12.10", "-DPYTHON3_VERSION_MAJOR=3", "-DPYTHON3_VERSION_MINOR=12",
                 "-DCMAKE_SYSTEM_VERSION=10.0", "-DCMAKE_CROSSCOMPILING=ON"]
    return args


def scrub_build_info(build: Path, cache: Path, src: Path) -> None:
    """The build information and the data search path name the folders of the build: keep only
    their roles (the core loads no OpenCV data files)."""
    for inc in (build / "modules/core/version_string.inc", build / "opencv_data_config.hpp"):
        text = inc.read_text()
        for path, name in ((str(build), "/build"), (str(src), "/opencv"), (str(cache), "/cache"),
                           (str(Path.home()), "/home")):
            if path not in ("", "/"):
                text = text.replace(path, name)
        inc.write_text(text)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", required=True, choices=sorted(SUFFIX))
    ap.add_argument("--python", default=sys.executable, help="a Python 3.12 for the build's scripts")
    ap.add_argument("--numpy-include", required=True, type=Path, help="numpy/_core/include of the target's numpy")
    ap.add_argument("--cache", type=Path, default=ROOT / "packaging/build/opencv")
    ap.add_argument("--out", required=True, type=Path, help="the module file to write")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    a = ap.parse_args()
    lock = (ROOT / "core/uv.lock").read_text()
    locked = lock.split('name = "opencv-python-headless"\nversion = "', 1)[1].split('"', 1)[0]
    if not locked.startswith(OPENCV_VERSION + "."):
        sys.exit(f"core/uv.lock has opencv-python-headless {locked}: set OPENCV_VERSION and its hash here")
    cache = a.cache.resolve()
    a.numpy_include = a.numpy_include.resolve()
    key = hashlib.sha256(Path(__file__).read_bytes() + a.target.encode()
                         + str(sorted(p.name for p in a.numpy_include.rglob("*.h"))).encode()
                         + (a.numpy_include / "numpy/_numpyconfig.h").read_bytes()).hexdigest()[:16]
    done = cache / f"{a.target}-{key}" / SUFFIX[a.target]
    if not done.exists():
        src = cache / f"opencv-{OPENCV_VERSION}"
        if not (src / "CMakeLists.txt").exists():
            shutil.rmtree(src, ignore_errors=True)
            with tarfile.open(fetch(*OPENCV, cache)) as t:
                t.extractall(cache, filter="data")
        build = cache / f"build-{a.target}"
        shutil.rmtree(build, ignore_errors=True)
        build.mkdir(parents=True)
        log = build / "build.log"
        with open(log, "w") as lf:
            def run(cmd):
                if subprocess.run(cmd, cwd=build, stdout=lf, stderr=subprocess.STDOUT).returncode:
                    sys.exit(f"OpenCV build failed: {' '.join(map(str, cmd[:3]))}...; see {log}")
            run([*tool("cmake"), "-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={ninja_path()}", "-S", str(src),
                 "-B", str(build), *configure_args(a, src, build, cache)])
            scrub_build_info(build, cache, src)
            run([ninja_path(), "-k", "0", "-j", str(a.jobs), "opencv_python3"])
        # named for the build machine's Python; on Windows a cv2.pdb lies beside it
        built = next(f for f in (build / "lib/python3").glob("cv2*") if f.suffix in (".so", ".pyd"))
        done.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(built, done)
        if a.target == "macos-arm64":
            subprocess.run(["strip", "-x", str(done)], check=True)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(done, a.out)
    print(f"{a.out} ({a.out.stat().st_size / 1e6:.1f} MB, OpenCV {OPENCV_VERSION}: {MODULES})")


if __name__ == "__main__":
    main()
