# ADR 0004: The user can overrule the stamp check

[繁體中文](../../adr/0004-user-override-of-stamp-check.md)

Date: 2026-12-03 · Status: accepted (amends "editing text under a stamp is refused" in ADR 0002)

## Context

The stamp detector `_under_stamp()` guesses from colour and cannot tell stamps from watermarks, coloured underlines or nearby coloured graphics. The project owner reported ordinary text being blocked as stamped and asked for the user to decide.

## Decision

- This override applies only to "text lying under a stamp". **The content of the stamp itself can never be edited and there is no way to skip that** (altering a stamp is forgery): `seal_content()` in `ocr/seals.py` decides by "red or blue ink text with frame corners or a ring (a single straight line such as an underline does not count; a level rectangular frame is treated as a table or form and does not count either; tilted frames, circles, ellipses and square seals do count)", reporting `seal` on click and `seal_text` on image editing. This is a guess from colour and shape: ordinary red text inside a square or tilted red frame may still be misjudged; stamps without a frame, faded ones, or level rectangular ones are missed. (2026-12-28: [ADR 0026](0026-lifting-the-upper-layer.md) adds a way to take a stamp off; the text of a seal itself still cannot be edited.)
- When a possible stamp is detected the edit is still refused first, with an explanation; after the user presses "Not a stamp, edit anyway", preview and apply for that line skip the check.
- The override is valid only for the line currently open; it is not a global setting.
- The choice is written into the edit record (`ignore_stamp`), so replaying a project gives the same result.
- The UI warns that overlapping coloured graphics may be changed too and that the preview should be checked before applying.
