# ADR 0003: Content-aware fill for textured backgrounds (PatchMatch, no AI models)

[繁體中文](../../adr/0003-content-aware-fill-without-ai.md)

Date: 2026-12-03 · Status: accepted

## Context

ADR 0002 handles textured paper by "repair by copying": it finds one clean patch with matching texture beside, above or below the text and covers the old characters. Paper with irregular speckles has no single matching patch, so the edit is refused.

The project owner asked whether the background could be filled like generative retouching does, offline and without AI. Generative models redraw the whole area, change surrounding pixels too, and give a different result each time. The Stable Diffusion family carries use restrictions and FLUX Fill forbids commercial use; both are incompatible with AGPL, and the app would grow by several GB.

## Decision

1. **Add PatchMatch exemplar-based repair after repair by copying** (`core/src/reglyph_core/render/patchmatch.py`), the traditional method behind "content-aware fill":
   - Fill ring by ring from the edge of the hole inwards. For each pixel, PatchMatch searches the clean surrounding background for the most similar 9×9 patch and takes its centre pixel. Search candidates include the sources of already filled neighbours, random jumps and random samples.
   - Only real and already filled pixels are compared. Continuing a neighbour's source (coherent copying) is preferred, to avoid speckle noise.
   - Then two more search rounds are run for patches touching the hole, and overlapping patches are averaged with weights to smooth seams.
   - Finally a healing brush corrects brightness at the hole edge and puts back the fine grain lost in averaging.
2. **Order of processing**: flat model → repair by copying → PatchMatch → refuse. Only NumPy and OpenCV are used, the result is fully deterministic (fixed seed), and only pixels inside the hole change.
3. **The edit is refused when**:
   - The hole is much thicker than strokes plus halo, meaning the background itself has large blotches as dark as ink; filling would wipe out the background.
   - The filled patches differ clearly more than background patches differ among themselves.
   - The strength of detail inside the hole differs too much from the surroundings.
4. **When choosing sources**, small dark specks above and below the text line count as part of the paper, not as ink. Otherwise only the lighter parts of the paper would be copied and the repaired area would look bright.
5. **Scope is unchanged**:
   - Not tuned for security backgrounds.
   - Stamp protection (ADR 0002, point 4) stays.
   - No new third-party packages.

## Consequences

- Irregularly speckled paper can now be edited. The filled texture is about 0.7–0.9 times as strong as real paper. The darkest specks are read as ink and not copied, so the result is slightly lighter, but within the paper's own speckle contrast.
- Large blotches as dark as ink, and photographic backgrounds, are still refused.
- Editing a whole number on textured paper takes about 1.4 s (300 dpi, M-series CPU); changing a single digit stays under 0.1 s.
- Plain and gradient backgrounds do not take this path; their results are unchanged.
