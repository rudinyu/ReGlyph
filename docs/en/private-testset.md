# Private test set: design, program flow and code walkthrough

[繁體中文](../private-testset.md) | Plan: [personal data plan A3](../personal-data-plan.md) | Data: [corrected readings and the record of corrections](ocr-corrections.md) (ADR 0018)

Status: implemented 2026-12-20.

## 1. Design

### What it is for

The public quality measurement (`docs/quality-report.md`) uses made-up test data and cannot see the mistakes on your own documents: fax fonts, company names, part numbers. The private test set measures with the lines you corrected in the app:

- Each line has its picture and the right text you typed, so the current OCR pipeline can read it again and the character error rate can be counted.
- After a change to the OCR code, a new model (A4 fine-tuning) or a new word list, run it again to see whether your documents read better or worse.

### Where the data comes from

- With the record of corrections (A2) on, each correction keeps the line's picture and both readings.
- "Export..." in the Plugins panel writes a zip (`index.jsonl` and `lines/`); without a path the tool reads the record in ReGlyph's data folder.

### What it measures

Each line has three readings, each compared with the right text:

| Column | Meaning |
| --- | --- |
| Recorded | What OCR read when the line was corrected; always wrong (that is why it was corrected) |
| Now | What the current pipeline reads |
| With word list | "Now" with the personal word list applied: what the app shows |

- Character error rate = edit distance / characters of the right text, spaces ignored (OCR often drops spaces between scripts; the layout puts them back).
- For all lines, and for fax, scan and photo lines apart.
- Also the lines read exactly right, and the median time per line.
- With `--compare`, an earlier report is compared line by line: better, worse, the same, new, with the lines that got worse.

### Principles

- **The report is written only to the folder you name**, which must be outside the repository; the tool refuses a place inside it. The report holds your own text.
- `.gitignore` covers the usual names (`reglyph-corrections*.zip`, `private-eval*/`, `index.jsonl`, `readings.json`, `lexicon.txt`) so they are not committed by mistake.
- Fully offline; nothing is uploaded.
- It uses the app's own OCR pipeline (same models, preparation, detection and recognition) and needs only `reglyph_core`, OpenCV and NumPy, so ReGlyph's own Python runs it without a development setup.

## 2. How to run it

Development setup (repository root):

```bash
uv run --offline --project core python tools/private_eval.py ~/Desktop/reglyph-corrections.zip --out ~/Desktop/private-eval
```

A Mac with only ReGlyph installed (the app's own Python):

```bash
/Applications/ReGlyph.app/Contents/Resources/reglyph-core/runtime/bin/python3 -E -s -B tools/private_eval.py --out ~/Desktop/private-eval
```

Options:

| Option | Use |
| --- | --- |
| `DATA` (optional) | The exported zip, or a folder with `index.jsonl` and `lines/`; without it, the record in ReGlyph's data folder |
| `--out FOLDER` | Required; `report.json` and `report.md` go there |
| `--lexicon FILE` | Use this word list; by default `lexicon.txt` in ReGlyph's data folder |
| `--no-lexicon` | Apply no word list |
| `--compare report.json` | Compare line by line with an earlier report |

Windows: run it in the development setup for now; it has not been tried with the Windows build's own Python.

Run it, besides the public quality measurement, whenever OCR code changes, with `--compare` against the last report.

## 3. Program flow

1. **Check where the report goes** (`check_out`): `git rev-parse --show-toplevel` finds the repository this script is in; an `--out` inside it ends the run with the reason.
2. **Make `reglyph_core` importable** (`bootstrap`): with the app's Python, the app's `site-packages` is put on the path, as the app's own `reglyph_core_main.py` does.
3. **Read the data** (`load`): from a zip or a folder, `index.jsonl` and `lines/<id>.png`; lines without a picture or right text are left out; an unknown kind counts as a scan.
4. **Read the word list** (`load_lexicon`): the app's `user_lexicon.parse`, the same rules.
5. **Read each line again** (`read_line`): `OcrPipeline.run` (preparation, detection, recognition) on the picture; when nothing is detected the whole picture is recognised as one line. The pieces are put left to right and joined with spaces.
6. **Apply the word list**: each piece in the form the app receives (`as_dict`), through `user_lexicon.apply_line`.
7. **Score** (`evaluate`): edit distance of the three readings, added to "all" and to the line's kind.
8. **Compare** (`compare`): by line id, the "with word list" errors against the earlier report.
9. **Write the report**: `report.json` (all numbers and every line) and `report.md` (the table, and up to 50 lines still read wrong).

## 4. Code walkthrough

### `tools/private_eval.py` (new)

| Function | What it does |
| --- | --- |
| `levenshtein`, `squash`, `edits` | Edit distance, after taking out all spaces |
| `bootstrap` | Makes `reglyph_core` importable with the app's Python |
| `default_record` | `training/` in ReGlyph's data folder (the record of corrections) |
| `load` | Reads a zip or folder into `Entry` (id, right text, recorded reading, kind, dpi, picture) |
| `load_lexicon` | Reads the word list; an empty one when there is no file |
| `as_dict` | An `OcrLine` in the form the OCR worker hands the app (the form the word list works on) |
| `read_line` | Reads one line picture again; pieces left to right |
| `evaluate` | Error rates of the three readings, lines exactly right, median time per line |
| `compare` | Line by line against an earlier report |
| `markdown` | Writes `report.md` |
| `repo_root`, `check_out` | Find the repository and refuse to write the report into it |
| `main` | Command line |

### `.gitignore`

The usual names of exported records, report folders, word lists and corrected readings.

### Tests: `core/tests/test_private_eval.py`

- Error rates ignore spaces; a zip and a folder give the same lines; lines without a picture are left out; no `index.jsonl` is an error.
- The report cannot be written into the repository.
- Line-by-line comparison counts.
- Buckets and the word list with a stand-in pipeline: `Nippon Palnt`, one letter wrong, becomes `Nippon Paint`.
- With the models, the full command line on the real pipeline, then again with `--compare`.
