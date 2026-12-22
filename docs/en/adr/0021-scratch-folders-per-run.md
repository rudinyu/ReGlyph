# ADR 0021: scratch folders of each running core

[繁體中文](../../adr/0021-scratch-folders-per-run.md)

Date: 2026-12-22 · Status: accepted

## Context

The core keeps the working copy of a document being edited in `work/` of the cache folder, previews in `previews/`, and the unlocked copy of a password-protected PDF in `unlocked/`. Every core used to empty these folders when it started, taking what it found for the leftovers of a run that did not end well.

But several cores can use one cache folder at once: two ReGlyph windows, the ReGlyph Glyph Library tool, or the maintainer's test run on the same computer. A core that started later deleted the working copies another core was using, and that core's next edit or page drawing failed: "FileNotFoundError: no such file … work/w…_7.pdf". The user met this in 0.1.56; a test had started a core on the default cache folder.

## Decision

1. **A folder for each core**: a core picks a name when it starts (its process id and 8 random hex digits) and keeps its scratch files in `work/<name>/`, `previews/<name>/` and `unlocked/<name>/`. The shell asks `core.paths` for the preview folder, so it needs no change.
2. **A lock**: the core holds an exclusive lock on `runs/<name>.lock` until its process ends (`flock` on macOS, `msvcrt.locking` on Windows). However the process ends, the system drops the lock.
3. **At start, only what ended is cleared**: a core that starts deletes, from the folders whose lock nobody holds (or that have no lock file), only the files the core names, then the empty folders and the lock files. What another core uses stays.
4. **Files of older versions**: versions up to 0.1.56 put their files in `work/` and `previews/` themselves, and such a version may still be running, so only files more than a day old go. Old files in `unlocked/` are unlocked copies and still go when a core starts.
5. **At the end**: a core that ends deletes its scratch files and folders and gives up its lock. On Windows, files a render worker still holds open cannot be deleted; the next core to start clears them.
6. **Tests**: `core/tests/conftest.py` sets `REGLYPH_CACHE_DIR` to a temporary folder for the whole test run, so no test, nor any core or command line a test starts, touches the cache of the ReGlyph in use. The command line's font index follows `REGLYPH_CACHE_DIR` too.

## Not chosen

- **Clearing by file age**: a document can stay open untouched for a long time; age does not tell whether it is in use.
- **Checking whether a process id still runs**: process ids are reused, and Windows needs another system call; a lock is simple and reliable on both.

## Consequences

- Two ReGlyph windows, or ReGlyph with the Glyph Library tool, no longer delete each other's working copies or previews.
- The cache folder has one more folder, `runs/`. Files older versions left in `work/` and `previews/` stay up to a day longer.
