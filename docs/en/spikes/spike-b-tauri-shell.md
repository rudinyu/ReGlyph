# Spike B: Tauri 2 shell, Python sidecar and 300-page scrolling

[繁體中文](../../spikes/spike-b-tauri-shell.md)

Date: 2026-12-01 · Environment: Apple M5 Pro, macOS (Darwin 27.2), 2× display; Tauri 2 (Rust 1.100.1), React 19.3, @tanstack/react-virtual 3.14, Vite 8.4, Python 3.12.16, PyMuPDF 2.2

## Conclusion

**The combination Tauri 2 + React + Python sidecar scrolls a 300-page PDF smoothly; no need to fall back to PySide6 (fallback A of section 3).**

- **Normal reading and fast browsing**: 1,200 and 6,000 px/s both hold 60 fps, with no blank or blurry screen.
- **Scrolling all 300 pages**: at 8,000 px/s to the bottom, none of 3,326 frames dropped.
- **Fast flick (20,000 px/s, about 17 pages a second)**: the two measurements differ a lot. In run 1, 14% of frames exceeded 25 ms and 20% still showed low-resolution thumbnails; in run 2 only 0.3% exceeded 25 ms with no blur. Neither run had blank pages.
- **Page jumps**: after the fix all 15 jumps sharpened within 189 ms (p95 184 ms).
- **Still to change**: the tile cache needs a size limit; stability under fast flicks needs more measurements.

## What was built

| Place | Content |
| --- | --- |
| `core/src/reglyph_core/rpc/server.py` | JSON-RPC 2.0 server (stdin / stdout, one JSON per line). The message thread does only light work; rendering goes to a worker process pool (`spawn`, CPU cores minus 1, at most 8). A scheduler thread prioritises visible pages and thumbnails and drops requests scrolled more than ±2 pages away (error code −32001). stdout carries only JSON-RPC; all other output, including workers', goes to stderr. |
| `core/src/reglyph_core/workers/tiles.py` | Each worker process opens its own document (PyMuPDF is not thread safe). Renders 1024 px tiles or whole page thumbnails, writes atomically into the cache directory, JSON returns only the path. Cache key: "document hash + edit version + page + scale + tile position". |
| `src-tauri/` | Rust shell: starts the sidecar and routes replies to callers by id. The `rpc` command waits on a background thread; the asynchronous `tile://` protocol calls the core on its own thread, reads the cache file and returns 200, or 410 if the tile was dropped. |
| `ui/` | React + TypeScript: virtualised page list (mounts only 2 pages around the visible). Each page shows a low-resolution JPEG thumbnail underneath, then sharp PNG tiles. Notifies the core with `view.set_visible` on scroll range change. UI strings in Traditional Chinese, Simplified Chinese and English. |
| `tools/gen_testset/gen_spike_b.py` | 300-page synthetic document: about 25–40 lines of mixed Chinese–English text per page, an 8-row number table and a vector line chart, a photo-like image every 3 pages. 0.98 MB. |
| `core/tests/test_rpc.py` | 5 sidecar integration tests: error codes, tiles written to cache and hit, edge tiles cropped correctly, ping answered within 50 ms while rendering queues, scrolled-away tiles dropped, stdout only JSON. |
| `ui/src/bench.ts` | Automatic scroll measurement: enabled by environment variable `REGLYPH_BENCH_OUT`, driving `scrollTop` with `requestAnimationFrame`. |

All 43 `core` tests pass (38 of Spike A plus 5 RPC); front-end `tsc --noEmit` passes.

## Measurements

Window 1083×830 CSS px, pages fit to width (1.74×), render scale quantised to 3.5 device px / pt, so each page is 3×3 = 9 tiles plus a thumbnail. Both runs started with an empty tile cache. Run 1 was before the fix, run 2 added tile retry.

| Scenario | Frame p50 / p95 / p99 (ms) run 1 → run 2 | Frames over 25 ms | Frames with blank pages | Frames with blurry pages |
| --- | --- | --- | --- | --- |
| Reading 1,200 px/s, 10 s | 17/17/18 → 17/18/18 | 0% → 0% | 0% → 0% | 0% → 0% |
| Fast browsing 6,000 px/s, 10 s | 17/18/24 → 17/17/18 | 1.0% → 0% | 0% → 0% | 0% → 0% |
| Fast flick 20,000 px/s, 5 s | 17/34/51 → 17/18/18 | 14.4% → 0.3% | 0% → 0% | 20.1% → 0% |
| Whole document 8,000 px/s (443,415 px, 300 pages) | 17/17/18 → 17/17/18 | 0% → 0% | 0% → 0% | 0% → 0% |

The flick difference is not due to tile retry: retry only affects tiles dropped and then back on screen. More likely run 1 had other system load, for example a just-started window, cold disk cache, or the user working. Two measurements cannot establish real flick performance; many runs giving a distribution are needed.

| Item | Result |
| --- | --- |
| Frame interval when idle | 17 ms: WKWebView's rAF runs at 60 Hz even on a 120 Hz display |
| Single tile from mount to shown | Run 1 p50 13 ms, p95 107 ms (4,532 tiles); run 2 p50 10 ms, p95 103 ms (5,045) |
| Sharpening after random page jump | Run 1: at least once not sharp after 10 s (problem 1). Run 2: all 15 succeeded, p50 150 ms, p95 184 ms, max 189 ms |
| Core render statistics | Run 1: rendered 3,000, cache hits 554, dropped 538. Run 2: rendered 3,000, hits 1,154, dropped 419 (dropped tiles filled by retry from cache or re-rendering) |
| Cost of one 1024 px tile | About 1 ms render, 16–20 ms PNG encoding: the bottleneck is encoding, not MuPDF |
| Memory peak | Shell plus Python core and 8 workers 785 MB in total, shell itself 110 MB; all WebKit WebContent processes on the system 135 MB, possibly including other apps |
| Disk cache | One 300-page document at a single zoom takes 235 MB |
| Shell executable | 7.7 MB (release, stripped), without the Python runtime |

## Problems found

1. **Pages never sharpened after a jump.** The core returns 410 when dropping scrolled-away tiles, but the front end's `<img>` does not request again; jumping back, that tile stayed missing.
   - **Fixed and verified**: tiles still mounted retry on error after 50–250 ms, at most 5 times. In run 2 all 15 jumps sharpened within 189 ms.
2. **Stutter on fast flicks.** At about 17 pages a second React mounts many pages and WebKit decodes many PNGs. Improvement: mount only thumbnails above a speed threshold and fill sharp tiles on stopping. Note this measurement sets `scrollTop` from JS, harsher than real trackpad scrolling, which WebKit's compositor thread handles unaffected by busy JS.
3. **Tile encoding takes 95% of the time.** Could use zlib level 1, or let Rust read raw pixels and hand them to the WebView. Current latency is enough, so listed as optimisation.
4. **Worker memory.** Each worker opens its own document, about 70 MB. Eight is too many for scrolling; suggest 4 for rendering and a separate pool for OCR.
5. **Disk cache grows without bound.** Needs a size limit with LRU, for example 1 GB, and clearing low-priority tiles on close.
6. **The sidecar outlives the app by a few seconds.** After run 2, `uv` and the Python core remained a few seconds because Tauri's `app.exit` does not run destructors of managed objects and the core exits only when stdin closes. Changed to end the sidecar on `RunEvent::Exit`, not yet verified in a window. Also what is ended now is the `uv` process, Python still exits via stdin closing; packaged builds start the sidecar directly without `uv`.

## Does the architecture need changes

Option E (Tauri + Python core) stands, and the "scrolling large PDFs" risk of section 3 is resolved. These recommendations were written into `docs/architecture-plan.md` (sections 2, 14):

| Place | Recommendation |
| --- | --- |
| Section 2 "page image transfer" | State the protocol: core orders and drops tiles by visible range; `tile://` returns 410 when dropped, front end retries while mounted; low-resolution thumbnail first, then sharp tiles |
| Section 2 "process model" | Split worker pool into render pool (about 4) and OCR / font matching pool; no longer cores minus 1 |
| Section 2 "caches" | Size limit and LRU for the tile cache |
| Section 14 metrics | Add scroll metrics: p95 frame ≤ 20 ms at reading and browsing speed, 0% blank frames; sharpen after jump p95 < 300 ms |

## Not yet covered

- **Packaging and signing**: sidecar signing and notarization of section 18, and PyInstaller packaging not done. The shell currently starts the core from source with `uv run`.
- **Other platforms and input**: Windows (WebView2), zoom gestures, real trackpad scrolling untested.
- **Robustness**: automatic restart on core crash, open dialog (currently a path input box).
- **Real documents**: only synthetic documents; real scans or image-heavy PDFs render slower.
- **Memory measurement**: WebContent process memory not precisely attributed to ReGlyph.

## Reproducing

```bash
cd ui && pnpm install && pnpm build
cd ../src-tauri && cargo build --release --features custom-protocol
uv run --project ../core python ../tools/gen_testset/gen_spike_b.py /tmp/doc300.pdf
REGLYPH_OPEN=/tmp/doc300.pdf REGLYPH_BENCH_OUT=$HOME/reglyph-bench.json REGLYPH_CACHE_DIR=$(mktemp -d) ./target/release/reglyph
```

The last line opens a ReGlyph window that scrolls automatically for about 3 minutes and then closes; keep it visible. To open the document without measuring, omit `REGLYPH_BENCH_OUT`.
