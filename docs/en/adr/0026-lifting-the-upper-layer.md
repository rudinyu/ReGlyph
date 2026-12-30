# ADR 0026: Taking off what lies over the text, putting it back, and letting the user waive a refusal

[繁體中文](../../adr/0026-lifting-the-upper-layer.md)

Date: 2026-12-28 · Status: accepted, implemented (amends ADR 0002 point 4 and ADR 0004)

## Background

Stamps, watermarks and pictures often lie over text. Until now they could only be erased together with the text, or the stamp check be skipped. The user asked for:

- a way to take a stamp or the upper layer off, and to put it back;
- their own judgement on whether something is a seal or a watermark;
- a way past refusals, at their own risk.

The user agreed that two things stay closed, changing the text of a seal and changing text on a security pattern, and asked for the reasons to be written in the source.

## Decision

### 1. Taking the upper layer off (Copy part, `upper`)

- **Scans** (`render/lift.py`): how much darker a pixel is than the paper is the sum of what each ink takes away. Black print darkens all three channels alike and a coloured ink does not, so the two can be told apart. The coloured part goes and the black print stays.
  - Whether a pixel is coloured is judged by its light too (`MIN_GAP`), not by the density of the ink alone: near black a little scanner noise is a large density, and black print would pass for coloured. A part without colour is told so (`no_colour`).
  - A piece of a photo would be left grey or lose a corner without its colour. A new edit is checked first (`over_picture`: a wide place still grey after it, a filled place the frame cuts, a wide place of uneven colour) and refused as `complex_background`, which can be forced (2026-12-29). A replay is not checked, so older projects open as they were.
  - Black print and thin rules the ink does not reach, only stands close to, keep every pixel.
  - How dark a place under the ink must be to be print depends on how black that ink itself seems, measured where it stands on bare paper. Before, every ink was held to the measure of the darkest one and strokes a pixel wide were cleaned away, so small print under a stamp broke on scans of 200 dpi or less.
  - A stamp with very thick ink (`WET`) has spots that are nearly black by themselves. A piece there is print only when it is large enough and has some real black in it (`PIECE_WET`, `BLACK_WET`), or goes on outside the stamp.
  - Most JPEGs keep colour at half the size, so a stroke and the ink beside it run together in colour while light and dark stay sharp. Where the colour is coarser than the light (`_coarse_colour`), print in an ink that is thick enough (`THICK`) is told by its light: what is darker than the ink around it (`_by_light`, 2026-12-30). Fine print can still miss a little where a thick ink ends; the user is then asked to compare it with the original (`print_in_doubt`).
- **Pages of PDF text**: comments, form objects, pictures, shapes that are coloured or cover text, and text that is coloured, pale or written over other text are taken off. Black text and black table rules stay.
  - Coloured text and shapes count only where they lie over something else, together with what is of one colour and joined with them. A form's own coloured title, labels and rules stay.
  - A stamp in the form's own ink cannot be told from it by what touches what alone. So the order of drawing counts too: shapes and text of one ink drawn one after the other inside a ring or a frame are one stamp (`_units`), and more than 6 lines joined to each other are a form's grid (`_grids`). Whether something lies over text is judged by where its line really runs, not by the box around it.
  - Where nothing in the part lies over text, a stamp on bare paper (a ring, a frame, a comment, an object, a see-through picture) is looked for first. If there is one, only that goes, and the next point holds for it too. If not, the coloured text is what the user framed, and all of it goes; words in Latin letters go or stay whole.
  - A frame drawn by hand often cuts the edge of the stamp. What lies over the text and is at least half in the frame counts as framed and goes whole. With less than half in it, it stays, the coloured text in the frame stays too, and the user is asked for a larger frame. Letters and digits end at their base line here, not at the font's full box, so that a watermark word framed closely does not count as cut. Anything larger than a quarter of the page (a watermark across it) counts only when all of it is framed.
  - A stamp that is one object used by other pages too cannot be taken off one page alone; the reason is given.
- The invisible text layer is not touched.

### 2. Putting it back

- Turning that edit off in the history restores what was there. What came off in one step (a seal's ring and its words) is one thing: it goes back together, and "This is a seal" holds for all of it.
- Where print under it changed on a scan, the ink goes back as ink over the new content.
- What was taken off is never kept as a picture that could be pasted elsewhere.

### 3. The user decides what is a seal

The program guesses by colour. "This is a seal" in the history changes the answer, which is kept in the project.

- Not a seal: it goes back over changed text too.
- A seal: it does not go back over changed text until those changes are undone. Putting it back would make its owner approve what they never saw.

### 4. Edit anyway (`force`)

Where the background cannot be repaired well, an outline or shadow would stay, or a character was not read, the user can choose "Edit anyway". It holds for that edit only and is recorded in it.

### 5. What is locked

No option, setting or RPC parameter goes past these. The reasons and the places they are checked are in `render/locked.py`, and `tests/test_locked.py` fails when a way round is made:

- `seal_text`: the text of a seal itself.
- `security_pattern`: text on a security pattern; the pattern itself cannot be taken off either.
- `SEAL_BACK`: a seal put back over changed text.

These three harm other people, not the one who presses the button, so "at my own risk" does not answer them.

### 6. Text drawn more than once is changed together

PDF pages sometimes draw the same text twice or more (false bold, a shadow, an outline, an invisible copy). Copies within 0.15 of the font size are changed with it, and Find counts them once. Text covered by a picture of the whole page counts as not visible, and the picture is what gets edited.

### 7. The judgement behind a lock has to be right

A lock cannot be waived, so a wrong one leaves the user with nothing to do. The judgement is what has to improve.

- **Seals**: any red frame or ring within 8 line heights used to count. The frame now has to stand around the line: seen from the middle of the text, it shows in 55% of the directions or more (60% for all pieces of a broken frame together). Tables, lists, notice boxes and page borders are not seals, also when scanned up to 3° askew.
- **Security patterns**: the fine lines of security printing bend, so their direction differs from place to place. Halftone screens, squared and ruled paper, hatching and bricks run the same way everywhere and no longer count. Straight lines in colour less than 10 pixels apart stay locked, since cheques have those too.

| Made-up test pages | Before | Now |
|---|---|---|
| Ordinary coloured text taken for a seal (88) | 26 | 0 |
| Seals missed (256, worn ones included) | 34 | 12 |
| Ordinary grounds taken for a security pattern (94) | 48 | 3 |
| Security patterns missed (42) | 7 | 7 |

On 900 random pages not used for tuning, ordinary coloured text taken for a seal went from about 30% to 3%, and seals missed from about 30% to 4%. A few very worn seals that were told before are not told now.

In an older project, an edit of text that is only now told as a seal's own shows as one that cannot be applied.

## Limits

- A black stamp on black print cannot be told apart; the reason is given.
- Two stamps of different colours over the same text leave smudges.
- On a page of PDF text, text under a seal drawn as its own object can be edited without taking the seal off, as before.
- Projects that use any of this cannot be opened in earlier versions.
