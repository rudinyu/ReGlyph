# Spike C: converting PP-OCRv5 to ONNX and measuring Traditional / Simplified Chinese recognition

[繁體中文](../../spikes/spike-c-ppocrv5-onnx.md)

Date: 2026-12-01 · Environment: Apple M5 Pro, macOS (Darwin 27.2), Python 3.12.16, ONNX Runtime 1.32.0; conversion with PaddlePaddle 3.3.1, paddle2onnx 2.1.0

## Conclusion

**The PP-OCRv5 → ONNX route works; the choice in section 5 need not change.**

- **Faithful conversion**: the converted ONNX matches the original Paddle output. Recognition model argmax 100% identical per step, maximum error 7×10⁻⁵.
- **Recognition speed**: for a region of about 15 characters, the server recognition model on CPU has p50 50 ms, p95 78 ms; mobile p50 10 ms. Both far below the "one region OCR < 300 ms" budget of section 1.
- **Accuracy**: on the synthetic set, server character error rate (CER) is 1.09% Traditional, 0.95% Simplified; 0.90% / 0.87% at 300 dpi, 1.32% / 1.12% at 150 dpi, all meeting the MVP thresholds of section 14 (≤ 2% at 300 dpi, ≤ 6% at 150 dpi).

Three points need architecture adjustment:

1. **Model combination**: recommend "mobile detection + server recognition". Server detection is slow on CPU and large.
2. **Traditional / Simplified swaps**: the model itself swaps about 0.05% of characters, for example reading 「營」 as 「营」. This must be stopped in post-processing, never written into the document.
3. **Rare characters**: 44% of server errors come from one character, 「謄」 (as in 謄本); a test set and correction mechanism for Taiwanese official document characters are needed.

## What was built

| Place | Content |
| --- | --- |
| `tools/convert_models/` | Separate uv environment (build time only). `convert.py` downloads 4 models from the PaddlePaddle organisation on Hugging Face with pinned commits, converts to ONNX (opset 14), and writes source, version, input and output SHA-256 and license into `models/manifest.json`. `verify.py` compares Paddle and ONNX outputs. |
| `models/` | `PP-OCRv5_{server,mobile}_{rec,det}.onnx`, recognition dictionary and `manifest.json` (model files not committed) |
| `core/src/reglyph_core/ocr/ppocr_onnx.py` | `PpOcrRecognizer`: preprocessing and CTC decoding following PaddleOCR / PaddleX, outputting confidence and approximate horizontal position per character. `PpOcrDetector`: outputs only the detection probability map; DB post-processing is out of scope for Spike C. Only CPU and Core ML providers allowed. |
| `tools/gen_testset/gen_spike_c.py` | Synthetic lines: 60 Traditional sentences with parallel Simplified made by OpenCC t2s, so content is identical and only glyphs differ. Each line in 4 fonts at 10.5 pt rendered at 300, 200, 150 dpi, clean and degraded (blur, noise, JPEG 60–85, ±0.8° rotation): 2,880 images. |
| `core/bench/bench_spike_c.py` | Measures speed (CPU default threads, 4, 1, Core ML), CER, whole-line accuracy, swap counts and most common errors |
| `core/tests/test_ocr.py` | 6 tests: Traditional, Simplified, Song lines not converted; character positions ordered; grayscale and batch results identical; cloud provider refused |

All 49 `core` tests pass.

### Conversion

| Model | ONNX size | Difference from original Paddle |
| --- | --- | --- |
| PP-OCRv5_server_rec | 84.5 MB | Max error 7.3×10⁻⁵, argmax 100% identical |
| PP-OCRv5_mobile_rec | 16.6 MB | Max error 7.7×10⁻⁵, argmax 100% identical |
| PP-OCRv5_server_det | 88.1 MB | Max error 3.1×10⁻⁷ |
| PP-OCRv5_mobile_det | 4.8 MB | Max error 1.4×10⁻⁷ |

The recognition dictionary has 18,383 characters, 18,385 output classes (CTC blank + dictionary + space), covering both Traditional and Simplified. All 46 sampled Traditional / Simplified pairs are in the dictionary.

## Measurements: speed

Single-region recognition: text lines at 300 dpi, 10.5 pt, median about 15 characters, about 413 px wide scaled to 48 px high. 150 runs per setting.

| Recognition model | Provider | Load | First inference | p50 | p95 |
| --- | --- | --- | --- | --- | --- |
| server | CPU (default threads) | 127 ms | 41 ms | **50 ms** | 78 ms |
| server | CPU, 4 threads | 88 ms | 80 ms | 42 ms | 112 ms |
| server | CPU, 1 thread | 71 ms | 112 ms | 51 ms | 110 ms |
| server | Core ML | 1,083 ms | 640 ms | **27 ms** | 48 ms |
| mobile | CPU (default threads) | 46 ms | 11 ms | **10 ms** | 17 ms |
| mobile | CPU, 4 threads | 57 ms | 15 ms | 13 ms | 16 ms |
| mobile | CPU, 1 thread | 38 ms | 27 ms | 21 ms | 29 ms |
| mobile | Core ML | 350 ms | 115 ms | 46 ms | 84 ms |

Detection models: inference time only, without DB post-processing.

| Detection model | Provider | Click region 160×640 p50 / p95 | Whole page (long side 960) p50 / p95 |
| --- | --- | --- | --- |
| server | CPU | 202 / 376 ms | 957 / 1,252 ms |
| server | Core ML | 61 / 67 ms | 263 / 322 ms |
| mobile | CPU | **9 / 10 ms** | 90 / 125 ms |
| mobile | Core ML | 38 / 47 ms | 156 / 179 ms |

- **OCR latency from click to text**: mobile detection plus server recognition, about 60 ms on CPU, far below the image-mode "click to editable < 1.5 s" budget of section 14.
- **Core ML helps only server models**: recognition 1.9× faster, detection 3.6×, but first load plus compile about 1.7 s. Mobile is slower. Section 17 notes that Core ML and CPU floating point results may differ; consistency was not compared this time.

## Measurements: accuracy

CER is edit distance over reference characters. Spaces removed from both sides first, since PP-OCR omits spaces between Chinese and English and spacing is handled by layout, not OCR. Each figure covers 1,440 lines, 19,368 characters.

| Condition | server CER Trad. / Simp. | mobile CER Trad. / Simp. | MVP threshold |
| --- | --- | --- | --- |
| 300 dpi | 0.90% / 0.87% | 1.05% / 0.99% | ≤ 2% |
| 300 dpi degraded | 1.08% / 0.90% | 1.08% / 1.05% | — |
| 200 dpi | 1.05% / 0.87% | 1.52% / 1.72% | — |
| 150 dpi | 1.32% / 1.12% | 1.67% / 1.60% | ≤ 6% |
| 150 dpi degraded | 1.80% / 1.46% | 2.23% / 2.32% | — |
| All | **1.09% / 0.95%** | 1.41% / 1.44% | — |
| Whole line exactly right | 88.7% / 89.1% | 84.8% / 85.2% | — |

By font (server): Traditional TW-Sung 0.95%, TW-Kai 1.09%, Source Han Sans TC 1.12%, Heiti TC 1.20%; Simplified Heiti SC 0.87%, Source Han Sans SC 0.89%, Hiragino 0.97%, TW-Sung 1.07%. Differences among Song, Kai and Hei are small.

### Where errors come from (server, about 395 errors)

| Type | Count | Share | Examples |
| --- | --- | --- | --- |
| The single rare character 「謄」 | 172 | 44% | 謄→騰/腾, 誊→誉. 192 lines in the set contain 「謄本」, wrong almost every time |
| Full / half width punctuation | about 92 | 23% | ；→;, ）→), ,→. |
| Latin case and look-alikes | about 74 | 19% | I→i, S→s, O→o, $→S |
| Traditional / Simplified swaps | 20 | 5% | 營→营 (13), 戶→户 (6), 項→项 (1) |

### Traditional / Simplified swaps

- **server**: 20, 0.052% of characters, all Traditional read as Simplified.
- **mobile**: 24, 0.062%. Besides Trad.→Simp. (繳→缴 11 times), also Simp.→Trad. (户→戶 8 times).

The program performs no conversion; the model misreads the glyph: the dictionary has both and they look alike. By the rule "never silently swap Traditional and Simplified", this must be detected in post-processing.

## Does the architecture need changes

The choice in section 5 (PP-OCRv5 → ONNX, ONNX Runtime, no Paddle framework) stands. These recommendations were written into `docs/architecture-plan.md` (sections 5, 14, 15):

| Place | Recommendation | Basis |
| --- | --- | --- |
| Section 5 | Default model combination mobile detection (4.8 MB) + server recognition (84.5 MB), about 89 MB; mobile recognition (16.6 MB) as option for low-end computers | Server detection takes 202 ms on CPU for a click region, 957 ms per page, 88 MB; mobile detection 9 ms |
| Section 5 "vocabulary correction" | Add "glyph consistency check": determine the writing system of document or region first; characters of the other system always flagged low confidence, both candidates listed in UI, not written directly | Swaps about 0.05% |
| Section 5 | Providers always specified explicitly as CPU or Core ML, others refused by the program | The macOS ONNX Runtime package contains `AzureExecutionProvider` (cloud), violating the offline rule |
| Section 5 | Enable Core ML only for server models, warm up in background (first time about 1.7 s) | Speed table |
| Section 14 test set | Add a set of Taiwanese official, household and land administration characters (謄、戶、籍、繳、釐 etc.) and normalised comparison for full / half width punctuation and Latin case | Error sources |
| Section 15 | Lock all dependencies of the model conversion step (including onnx-graphsurgeon, sympy) and set `POLYGRAPHY_AUTOINSTALL_DEPS=0` | paddle2onnx and Polygraphy try to pip install missing packages at run time, including from NVIDIA's index, breaking offline reproducibility |
| Section 15 installer size | Change OCR model estimate from "20–80 MB" to "about 89 MB"; fp16 may bring about 45 MB, unverified | Model sizes |

## Not yet covered

- **Detection post-processing**: DB post-processing (binarisation, contours, expansion), detection accuracy (IoU), vertical and rotated text.
- **Real scans**: only synthetic lines. Section 14 requires acceptance with real scans and rephotographed documents.
- **Other backends and platforms**: accuracy after fp16 / int8 quantisation, whether Core ML and CPU results agree, Apple Vision cross-check, speed on Windows laptops without GPU (section 18).
- Implementation of the **Traditional / Simplified glyph consistency check**.

## Reproducing

```bash
cd tools/convert_models && uv sync && uv run python -I convert.py && uv run python -I verify.py
cd ../../core && uv run pytest -q tests/test_ocr.py
uv run python ../tools/gen_testset/gen_spike_c.py /tmp/ocrset
uv run python bench/bench_spike_c.py /tmp/ocrset --out /tmp/spike_c.json
```

Test fonts are read from `~/Library/Fonts` and `/System/Library/Fonts`; system fonts are used only to generate test images locally and are not distributed. The full measurement takes about 4 minutes and opens no window.
