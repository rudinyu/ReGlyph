# ADR 0013: An OpenCV with only what the core uses

[繁體中文](../../adr/0013-slim-opencv.md)

Date: 2026-12-19 · Status: accepted

## Context

The opencv-python-headless wheel carries every OpenCV module: deep learning, video, photo, stitching, object detection, features, and on macOS FFmpeg and X11 libraries. In 0.1.38 it was 66 MB of the Mac core and 131 MB of the Windows folder (one 90 MB module and a 41 MB FFmpeg plugin). The core calls about 60 functions of three modules: core, imgproc (thresholds, morphology, blur, resizing, warps, contours, template matching, connected components) and imgcodecs (PNG, JPEG, TIFF, WebP, BMP). The Windows folder also carried packages that the Mac build already removed (networkx, psutil, PyYAML, tabulate, pymupdf4llm, ONNX Runtime's model tools) and Python's TLS module, which an offline app never uses.

## Decision

1. **The releases ship an OpenCV built from source with core, imgproc, imgcodecs and the Python module only** (`tools/build_opencv.py`). The same version as the wheel (5.1.0), the same bundled codecs, and the same accelerations, so results are the same: Intel IPP (IPPICV) and the SSE4/AVX2/AVX-512 dispatch on x86-64, KleidiCV, carotene and Accelerate on Apple Silicon. Static libraries in one module that replaces the wheel's `cv2` folder. Sources are fetched by hash; CMake and Ninja come from PyPI through uv; build folders are replaced by their roles in what the module records.
2. **Windows is cross-built in the existing container** with clang-cl and the SDK cargo-xwin already downloads, against the headers and `python312.lib` of the NuGet "python" package of the CPython the zip ships. clang-cl, unlike MSVC, compiles SSE4.1 and AVX2 intrinsics only in files built for them: libwebp's `*_sse41.c` and `*_avx2.c` get those flags, as libwebp's own build does elsewhere; its CPU check picks them at run time.
3. **Development and the tests keep the wheel.** `tools/compare_opencv.py` fingerprints what each call of the core returns; the two builds must agree on all of them. The Windows release check runs it on the zip's module and runs the core tests with that module.
4. **The Windows folder drops what the Mac core already dropped**, plus OpenCV's FFmpeg plugin and `_ssl.pyd` / `libssl-3.dll` (`_hashlib` keeps `libcrypto`).

## Measured

| | 0.1.38 | now |
| --- | --- | --- |
| OpenCV, Mac | 66 MB | 14 MB |
| Mac core folder | 527 MB | 474 MB |
| OpenCV, Windows | 131 MB | 65 MB |
| Windows folder / zip | 602 MB / 305 MB | 507 MB / 271 MB |

On a Mac the 46 fingerprinted results of `tools/compare_opencv.py` are the same as the wheel's (on scans of the quality set too), the 1087 core tests pass with the module, and the packaged core passes its smoke test.

## Not done

- **Without IPP on Windows** the module would be much smaller, but IPP's resizing, warping, blurring and morphology round differently from OpenCV's own code: results would change.
- **The wheel's Python loader and type stubs** are left out: the core imports `cv2` and nothing of it as files.

## Consequences

- A release build compiles OpenCV once per platform (about a minute on a Mac, a few minutes in the container); the result is kept in `packaging/build/opencv` and in the container's cache volume.
- Raising OpenCV in `core/uv.lock` means raising `OPENCV_VERSION` and its hash in `tools/build_opencv.py`.

Addition (2026-12-28): development and the tests use the full OpenCV, so a function the smaller build lacks goes unnoticed there (`cv2.inpaint` did, until the Windows release check stopped it). `tools/opencv_names.py` checks every name the core uses against the packaged module and records them in `core/tests/opencv_names.txt`; a test fails when the core uses a name not recorded, and the macOS packaging checks again.
