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
- `.gitignore` covers the usual names (`reglyph-corrections*.zip`, `private-eval-*/`, `index.jsonl`, `readings.json`, `lexicon.txt`) so they are not committed by mistake.
- Fully offline; nothing is uploaded.
- It uses the app's own OCR pipeline (same models, preparation, detection and recognition) and needs only `reglyph_core`, OpenCV and NumPy, so ReGlyph's own Python runs it without a development setup.

## 2. How to use

The tool is `tools/private-eval/`; the whole folder can be zipped for a user and, like the computer check, runs with ReGlyph's own Python with nothing to install. The user's guide is `HOW-TO-USE.txt` in the folder (Chinese: `使用說明.txt`).

| File | Use |
| --- | --- |
| `private-eval.bat` | Windows: double-click. Put the unzipped ReGlyph folder in the same folder; an exported zip can be dragged onto it |
| `private-eval.command` | macOS: double-click. Uses a ReGlyph.app in the same folder, else /Applications/ReGlyph.app |
| `private_eval.py` | The program (also runs from the command line) |
| `使用說明.txt`, `HOW-TO-USE.txt` | The user's guide |

### Steps

1. **Build up a record**: ReGlyph's Plugins panel → "Record of corrections" → tick "Keep corrected lines with their pictures". Then correct misread lines with "Correct reading" in the recognised-text box; each keeps its picture and both readings. A few dozen lines or more.
2. **Set up the tool's folder**: put the files of `tools/private-eval/` in a folder (for example `ReGlyph-private-eval` on the desktop). On Windows put the unzipped ReGlyph folder in it too.
3. **Run it**: double-click `private-eval.bat` on Windows, `private-eval.command` on macOS.
   - By default the record in this computer's ReGlyph data folder is read (macOS `~/Library/Application Support/ReGlyph/training`, Windows `%LOCALAPPDATA%\ReGlyph\training`).
   - For another computer's record: click "Export..." there and put `reglyph-corrections.zip` in the tool's folder, or on Windows drag it onto the `.bat`.
4. **Read the result**: a new `private-eval-<date>-<time>` folder appears in the tool's folder; `report.md` is the table, `report.json` all the numbers. From the second run on it is compared with the run before.

### From the command line

Development setup (repository root), with the report outside the repository:

```bash
uv run --offline --project core python tools/private-eval/private_eval.py ~/Desktop/reglyph-corrections.zip --out ~/Desktop/private-eval
```

| Option | Use |
| --- | --- |
| `DATA` (optional) | The exported zip, or a folder with `index.jsonl` and `lines/` |
| `--out FOLDER` | `report.json` and `report.md` go there |
| `--reports FOLDER` | Each run adds a `private-eval-<date>-<time>` folder there, compared with the run before; without DATA, the newest `reglyph-corrections*.zip` there comes first (the double-click starters use this) |
| `--lexicon FILE` | Use this word list; by default `lexicon.txt` in ReGlyph's data folder |
| `--no-lexicon` | Apply no word list |
| `--compare report.json` | Compare line by line with this report |

Give `--out` or `--reports`. An `--out` inside the repository is refused; a `--reports` inside it is moved to "ReGlyph private test set" in Documents.

Run it, besides the public quality measurement, whenever OCR code changes.

### Tested

- macOS: development setup and the app's Python (double-clicked `.command`, compared on the second run).
- Windows: GitHub's Windows runner runs the `.bat` with the Python in the Windows zip (zip dragged on, then double-clicked; a Chinese folder name); see `.github/workflows/windows-release-check.yml`.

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

### `tools/private-eval/private_eval.py` (new)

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
| `repo_root`, `inside`, `check_out` | Find the repository and refuse to write the report into it |
| `reports_home`, `last_report`, `newest_export` | `--reports`: where the runs go (Documents when the folder is in the repository), the run before, the newest export in the folder |
| `main` | Command line |

### `private-eval.bat`, `private-eval.command` (new)

- `.bat`: finds `reglyph-core.exe` (the Python in Windows ReGlyph) in its own folder, hands it the folder and a dragged zip through environment variables (so quotes or Chinese in a path do no harm), and runs `private_eval.py --reports FOLDER` through `runpy`.
- `.command`: finds the Python of a `ReGlyph.app` in its own folder, else the one in /Applications, and runs `private_eval.py --reports FOLDER`.

### `.github/workflows/windows-release-check.yml`

The Windows check before a release has one more step: with the zip's own Python it makes a record of three corrected lines and exports it, puts the tool and ReGlyph in a folder with a Chinese name, runs the `.bat` with the zip dragged on and then alone, and checks there are two reports, the error rates are sensible and the second run equals the first.

### `.gitignore`

The usual names of exported records, report folders, word lists and corrected readings.

### Tests: `core/tests/test_private_eval.py`

- Error rates ignore spaces; a zip and a folder give the same lines; lines without a picture are left out; no `index.jsonl` is an error.
- The report cannot be written into the repository.
- Line-by-line comparison counts.
- Buckets and the word list with a stand-in pipeline: `Nippon Palnt`, one letter wrong, becomes `Nippon Paint`.
- With the models, the full command line on the real pipeline, then again with `--compare`.
- `--reports`: a new folder each run, compared with the run before, the export in the folder first; Documents when the folder is in the repository.
