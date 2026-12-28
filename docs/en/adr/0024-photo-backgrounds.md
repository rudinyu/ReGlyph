# ADR 0024: repairing photo backgrounds

[繁體中文](../../adr/0024-photo-backgrounds.md)

Date: 2026-12-26 · Status: accepted (2026-12-27, as recommended); step 1 is implemented

## Background

Text on a photo or a busy picture is mostly refused, because the place of the old text cannot be repaired. This document says which backgrounds are refused, which ways of repair there are and which are recommended. The figures come from the prototype `core/bench/eval_photo_background.py`; for the results of step 1 see "Step 1 as built".

**All figures come from pictures drawn by a program, not from real photos.** They tell which method is better, not how often a real photo comes out well.

### How it was judged

`render/inpaint.py` and `render/raster_edit.py` check in this order:

| Check | What is measured | Refused when |
|---|---|---|
| Possible stamp | vivid pixels that are not between the paper colour and the ink colour | they touch the text to change (the user may override, ADR 0004) |
| Plane | spread of the background once a slope is taken off | over 14 gray levels, or fewer than 60 clean pixels |
| Dark areas | area of "ink" much thicker than strokes | thicker than 0.2 line heights and larger than 0.05 line heights squared |
| Repair by copying | difference at the edge of the block moved in | over 1.6, or strength of detail off by 35% or more |
| PatchMatch | patch differences against those within the background | over 1.25, or strength of detail off by 40% or more |

### Problems found

10 photo-like backgrounds, 5 kinds of lettering (dark, white, large, outlined, with a shadow), 2 of each: 100 pictures. When the whole line is deleted:

| | Can be edited | Background too complex | Taken for a stamp |
|---|---|---|---|
| Pictures | 50 | 26 | 24 |

1. **"Can be edited" does not mean a good repair.** 40 of the 50 have a mark score over 1.5 (visible). One reason: when the texture repair failed, the program quietly used a plane with grain, which left the shapes of the letters as specks on wood.
2. **The old text is not found completely.** Ink is found with one brightness threshold; on photos only 17% is found at worst, and outlines and shadows are not known.
3. **Colourful photos are often taken for stamps**, all 10 of the pictures of coloured shapes.
4. **Security patterns are not reliably refused.** Of 8 made-up guilloches and rosettes with dark or large text, 6 were reported as editable, leaving a blank patch in the pattern.
5. Of the 50 that were refused, the three existing methods repair only 8 well (mark score up to 1) when given the right mask, the new ones below 14. So half of the problem is finding the old text, not only repairing the background.

## Methods compared

The mark score compares the repair with the real background, in tone and in strength of detail. Below about 0.9 it cannot be seen, above 1.5 it can. The table holds medians, all with the true mask; "—" means that the method itself refused.

| Background | Plane | Copy | PatchMatch | Smooth | Layered | OpenCV Telea | OpenCV NS |
|---|---|---|---|---|---|---|---|
| Gradient | 0.33 | — | 0.64 | 0.63 | 0.95 | 0.72 | 0.89 |
| Sky | 4.71 | — | 0.92 | 0.60 | 0.90 | 0.90 | 0.85 |
| Out of focus | — | 7.34 | 1.97 | 0.90 | 0.94 | 1.23 | 1.34 |
| Skin | 1.51 | 0.59 | 0.64 | 0.68 | 0.96 | 0.89 | 0.97 |
| Concrete | 1.85 | 2.08 | 1.43 | 1.40 | 1.46 | 1.88 | 1.73 |
| Wood | 2.70 | 1.86 | 1.00 | 1.44 | 1.09 | 1.52 | 1.41 |
| Leaves | — | 3.20 | 2.00 | 2.57 | 2.20 | 2.44 | 2.26 |
| Coloured shapes | — | — | 2.21 | 2.18 | 1.59 | 1.64 | 1.59 |
| City | — | 2.90 | 1.41 | 1.94 | 1.42 | 1.63 | 1.47 |
| Brick wall | — | 2.63 | 1.43 | 2.42 | 1.55 | 2.19 | 1.99 |
| Time for a line (s) | 0.007 | 0.013 | 3.9 | 0.06 | 4.0 | 0.009 | 0.011 |

- **Smooth** (new): colours are continued inwards from the edge of the hole (Laplace's equation), then the grain of the surroundings is added.
- **Layered** (new): colours by "smooth", detail by the existing PatchMatch.
- **OpenCV's `inpaint`** is not better. It is in the `photo` module, which the trimmed OpenCV of the releases does not have (ADR 0013); it is not worth adding back.
- For photos with clear edges of things, such as leaves, coloured shapes, a city or a brick wall, **no method repairs well**.

### Small neural networks

From their documents only: **nothing was downloaded or run**, so there are no figures of our own for quality or speed.

| | LaMa | MI-GAN |
|---|---|---|
| Licence of the code | [Apache-2.0](https://github.com/advimman/lama/blob/main/LICENSE) | [MIT](https://github.com/Picsart-AI-Research/MI-GAN), but some files are marked as NVIDIA proprietary |
| Licence of the weights | [Apache-2.0](https://huggingface.co/smartywu/big-lama) according to a page that rehosts them | [MIT](https://huggingface.co/andraniksargsyan/migan) |
| Training data | Places | Places2, FFHQ |
| ONNX size | [208 MB](https://huggingface.co/Carve/LaMa-ONNX); [OpenCV version 93 MB](https://huggingface.co/opencv/inpainting_lama) | 28–30 MB |
| Computers without AVX2 | not measured; tens of seconds, from the factor of about 40 in ADR 0011 | not measured |

- The [terms of Places](http://places2.csail.mit.edu/download-private.html) allow non-commercial research and education only. Whether that reaches the trained weights is not settled, so **it cannot be confirmed that they may be distributed with AGPL software**.
- MI-GAN's teacher, [Co-Mod-GAN](https://github.com/zsyzzsoft/co-mod-gan), holds code under a non-commercial NVIDIA licence, so its origin is not clean enough.
- No small repair model with clearly licensed training data was found.
- Such models fill in things that look plausible but are not there.

## Decision

1. **Built in, with classic methods; no AI model and no new package.** Only NumPy and the parts of OpenCV already shipped are used, so it need not be a plugin. Should a cleanly licensed model appear, it becomes a plugin (`docs/plugins.md`) that replaces only the repair of the background.
2. **The glyphs say where the old text is.** The old text is drawn with the matched font and place, the outline or shadow around it is measured, and both are repaired. In the trial this found over 99% on average and 95.6% at worst; now 17.5% at worst. Large or outlined text sometimes takes a little too much.
3. **Rehearse first, then decide.** The hole is moved to clean background nearby, repaired there and compared with the real pixels; what is under the old text need not be known. "Smooth" is rehearsed first and, when it scores over 0.7, "layered" too; the better one is used.
4. **Grades by the score of the rehearsal**:

   | Score | Replacing text | Deleting a line |
   |---|---|---|
   | up to 0.5 | preview, can be applied | same |
   | 0.5–1 | preview with "the repair may show"; applied only once confirmed | same |
   | over 1 | preview with "the repair will show"; applied only once confirmed | refused, with the reason |
   | no clean background nearby to rehearse on | refused, with the reason | same |

   Replacing is allowed more than deleting, as the new text covers most of the repair. Replacing in bulk does the first grade only and lists the others as skipped.
5. **Security patterns are looked for first, and refused without an override.** The share of blocks that repeat every 3.5–16 pixels is measured; over 0.2 is a pattern. This check also goes into the present flow, and the quiet fallback to a plane is removed.
6. **New text is drawn as the old one was**:
   - colour, softness, outline (width, colour) and shadow (offset, blur, strength) are measured in the picture;
   - it is laid over opaquely. Now the colour is multiplied with the paper, which makes light text on photos fade;
   - in a JPEG the same compression noise is made again on the changed pixels only.
7. **Plain, gradient and ordinary paper comes out as before.** The new repair is used only where the present one refuses or would fall back to a plane.

## Telling patterns from photos

How regular the pictures are (least to most):

| Photos | Brick wall | Guilloche | Rosette | Halftone | Woven paper |
|---|---|---|---|---|---|
| up to 0.12 | 0.12–0.46 | 0.47–0.58 | 0.55–0.75 | 1.00 | 1.00 |

What is not certain:

- **Refused too often**: photos of brick walls or cloth and halftone prints may be taken for a pattern. That is preferred to the opposite.
- **Missed**: at half size the rosette falls to 0.24–0.27, close to the limit, while wood rises to 0.68. Scans of low resolution are not reliable.
- Woven paper can be edited now and must stay so. Regularity alone does not tell it apart; contrast or lines have to be looked at too, which was **not tried yet**.
- The EURion marks on banknotes have no public specification, and no usable open detector was found.
- This is a reminder and a safeguard, not a security feature: it cannot promise to stop every document.

## Interface and API

- `RasterStatus` gets `security_pattern` (without an override).
- `RasterPreviewResult` gets `repair`: `plain` / `good` / `may_show` / `will_show`.
- `RasterEditParams` gets `accept_visible`, valid for this line only, like `ignore_stamp`. Without it `raster.commit` refuses the last two grades.
- The edit record keeps `accept_visible`, the repair used and its version, so that it replays the same; the project's `format_version` goes up by one when they are used.

| Use | zh-TW | zh-CN | en-US |
|---|---|---|---|
| May show | 這裡的背景是照片，修補的地方可能看得出來。請放大預覽確認。 | 这里的背景是照片，修补的地方可能看得出来。请放大预览确认。 | The background here is a photo, so the repair may show. Zoom in on the preview to check. |
| Will show | 這裡的背景很複雜，修補的地方會看得出來。 | 这里的背景很复杂，修补的地方会看得出来。 | The background here is complex, so the repair will show. |
| Confirm button | 仍要套用 | 仍要应用 | Apply anyway |
| Deleting refused | 這裡的背景太複雜，刪除後會留下明顯的痕跡。可以改成別的字，但不能只刪除。 | 这里的背景太复杂，删除后会留下明显的痕迹。可以改成别的字，但不能只删除。 | The background here is too complex: deleting this text would leave a clear mark. You can replace the text, but not just delete it. |
| Pattern | 這裡的背景有規則的細紋，可能是防偽底紋，所以不能修改。 | 这里的背景有规则的细纹，可能是防伪底纹，所以不能修改。 | The background here has a fine, regular pattern that may be security printing, so this text cannot be edited. |
| Skipped in bulk | 背景是照片，請逐一修改 | 背景是照片，请逐一修改 | On a photo: edit these one at a time |

## Not done

- Continuing security patterns; the content of seals (ADR 0002, 0004).
- Bringing back faces, things or text covered by the lettering.
- Lettering with gradients, relief, glow, curves or perspective.
- Cloud or generative retouching.

## Order

Each step can be released by itself. Line counts are rough and leave out tests.

1. **Honest answers** (about 400 lines): refuse patterns, no quiet fallback to a plane, find the old text by its glyphs, take fewer photos for stamps. After this step **more is refused**, as bad repairs become refusals.
2. **Smooth photos** (about 500 lines): the "smooth" repair, rehearsal, grades, warnings and opaque drawing. Sky, skin and out-of-focus backgrounds can be edited from here on.
3. **Photos with texture** (about 300 lines): the "layered" repair, and making it faster.
4. **Outlines, shadows, JPEG noise** (about 400 lines): until then outlined or shadowed text on photos stays refused.

Tests:

- Every step runs this prototype and the quality report again; plain colours and paper must come out the same pixel for pixel.
- The tests for woven, fibrous and blotchy paper in `test_raster_phase6.py` must pass; those for dark areas change to the new grades.
- Added: patterns always refused, replay gives the same result, no pixel changes outside the edited area.
- Before step 2 is released, the limits are set with **real photos**, and the time is measured on a Windows computer without AVX2.

## Step 1 as built

The code is in `render/ground.py`. Edit records carry a `ground` mark; older records without it replay as they did, so older projects keep their look.

| Check | What is measured | Refused when |
|---|---|---|
| Pattern | how many 64-pixel blocks around the line repeat at a short step; the pattern must fill the block and be coloured or strong (woven paper is pale and of one colour, so it does not count) | at least three blocks, over 2%, that repeat clearly; or at least six, over 20%, that repeat fairly well (pale or coloured text nearby repeats a little too). No override |
| Plane | a plane is tried on clean background that is known, and coarse tone and detail are compared | over 1.4; over 1.75 for small print |
| Remains | how many pixels still stand out from the background beside them where the old text was | over 3% of the erased area |
| Stamp | where over half of what is beside the text is not the paper colour, it is taken for a photo, not a stamp | — |

Where this differs from the design above:

- **The old text is not found by its glyphs.** Instead, what remains is checked after erasing. This step only needs to know whether the repair worked; the glyphs are needed once outlined and shadowed text is to become editable (step 4).
- Patterns are not told by the prototype's regularity, which cannot tell woven paper and gave false alarms for table lines and the edges of text in real scans.

The prototype's pictures (14 backgrounds, 5 kinds of lettering, 2 of each: 140). The limits were set with seeds 1 and 2; seeds 3 and 4 were not used for that:

| | Seeds 1, 2: before | after | Seeds 3, 4: before | after |
|---|---|---|---|---|
| Deleting: reported as fine | 66 | 15 | 62 | 15 |
| of these with visible marks (over 1.5) | 52 | 1 | 48 | 1 |
| Replacing: reported as fine | 75 | 35 | 74 | 42 |
| of these with visible marks | 38 | 6 | 36 | 12 |

Real scans and pictures (two scans and an image, 72 lines, each with an insertion, a character deleted and the line deleted): no line is refused that was not before, and the results are the same pixel for pixel.

Known limits:

- Some replaced text with visible marks is still reported as fine, mostly with an outline or a shadow: when only a few characters change, the new ones have no outline.
- Brick walls and halftone prints are taken for a pattern. (Corrected on 2026-12-28, see [ADR 0026](0026-lifting-the-upper-layer.md) point 7.)
- At very low resolution some are missed: of 15 rosettes, 9 at 0.6 times the size (none at full size or 1.5 times).
- A pale pattern without colour (for example a light wavy tint in a gray scan) cannot be told from woven paper and is not refused.

## Figures of the prototype

Run it with `uv run --offline --project core python core/bench/eval_photo_background.py OUT_DIR`; add `--edit-only` for replacing only.

**Does the rehearsal foretell the result?** (Deleting a line, one original of each kind; 45 pictures without the regular patterns.) Each was judged by eye with the names of method and background hidden, then compared with the score. The judge was an AI, not a person.

| Score | Not visible | Only when looking closely | Clear |
|---|---|---|---|
| up to 0.5 | 15 | 4 | 0 |
| 0.5–1 | 3 | 5 | 2 |
| over 1 | 1 | 0 | 15 |

- The limits were set on these 45 pictures; there was no other set to confirm them.
- Against the true error (all 100 photo-like pictures) the order is about right (rank correlation 0.86), but it is optimistic: the true score is 1.7 times the rehearsed one at the median and 5.3 times at worst. So the limits are lower than the score at which marks cannot be seen.
- Of the 100 photo-like pictures the three grades hold 37, 21 and 42. Gradient, sky and skin are all in the first; leaves, coloured shapes and city all in the third.

**Replacing five characters** (100 pictures): mean difference in gray levels from the ideal result. The first two columns count only the 59 now reported as editable.

| Lettering | Now | Proposed | Proposed (all 100) |
|---|---|---|---|
| Dark | 7.7 | 3.7 | 4.6 |
| White | 13.0 | 5.1 | 6.0 |
| Large | 10.3 | 5.4 | 5.9 |
| Outlined | 36.4 | 10.7 | 11.3 |
| Shadow | 18.6 | 6.9 | 8.1 |

- On gradients the proposal is a little worse than now (3.6 against 2.7), so plain colours and gradients keep the present way.
- Telling outline from shadow was wrong in 1 of 100. Outline colours come out too dark, the largest error at present.
- Time: about 0.4 s to measure the lettering, then 0.17 s at the median with "smooth" only and about 4.2 s, 8.9 s at worst, with "layered". Measured on the development Mac with other work running.

## Risks

- **Not tried on real photos**: the largest unknown.
- The prototype was given the right font and place, and the compression quality was known. In use they come from recognition and matching, which go wrong more often on photos, so results will be worse than above.
- "Layered" may take long on old computers; not measured. If need be only "smooth" is offered there.
- The rehearsal looks at the background nearby. Where the text stands right on the edge of something and the surroundings are smooth, it is too optimistic, so the user must always see the preview.
