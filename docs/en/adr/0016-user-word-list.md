# ADR 0016: Personal word list

[繁體中文](../../adr/0016-user-word-list.md)

Date: 2026-12-20 · Status: accepted

## Context

A user's documents often carry the same company names, product names, part numbers and terms, and OCR misreads one or two characters of them on low-resolution faxes (Prepald, NIPP0N, 华霖). ReGlyph had only a small built-in lexicon (騰本 → 謄本). The project owner asked for a personal word list that is a file, and that fixes such misreadings (plan A1 in `docs/personal-data-plan.md`).

## Decision

1. **One text file**: `lexicon.txt` in the data folder (macOS `~/Library/Application Support/ReGlyph/`, Windows `%LOCALAPPDATA%\ReGlyph\`), UTF-8, one word per line; `wrong => right` names a known misreading (the same number of characters on both sides); lines starting with `#` are comments. The user edits it in any text editor; ReGlyph only creates it with an explanation and appends words.
2. **Matching** (`ocr/user_lexicon.py`): words of four or more characters, at most one differing character in four; each differing character must be uncertain: confidence below 0.95, the word's character among its alternatives, or a look-alike (0/O, 1/l, 5/S, Traditional/Simplified counterparts). A digit is never changed into another digit, no space is added or removed, and no part of a longer word is changed. Shorter words are fixed only by `=>` lines. Changed characters get the `lexicon` flag, the reading as an alternative and a confidence below 0.79, and are marked in the UI like the built-in lexicon.
3. **Applied after the cache**: the cache keeps the reading as recognised; whole-page results, cache reads and clicked lines get the list applied before they are served (`Server._lexed`), each time as a new copy. The file is read again when it changes (modification time or size), so editing the list needs no new recognition and no restart.
4. **RPC and UI**: `lexicon.info`, `lexicon.open` (opens the file in the system text editor, creating it first), `lexicon.add`. The Plugins panel has a "Personal word list" section; the recognised-text box has "Add to word list" and a "Changed by the word list" note.

## Not chosen

- **Applying it during recognition and caching the result**: a changed list would need a new recognition, and a removed word could not be undone.
- **A database or JSON file**: the user must be able to edit it in a text editor and paste from a spreadsheet.
- **Matching two- and three-character words too**: one character is half the word, and too much would be changed (立邦 would change any 立×).

## Consequences

- The list stays on the user's computer: not uploaded, not in the repository or the release files.
- Applying 1000 words to a page takes less than 0.2 s, text comparison only, on Windows as well.
- The list may change a character that really was different; since only uncertain or look-alike characters are changed and every change is marked, the user sees it and can change it back.
