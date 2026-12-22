# ADR 0017: Password-protected PDFs

[繁體中文](../../adr/0017-password-protected-pdfs.md)

Date: 2026-12-20 · Status: accepted

## Context

A PDF that needs a password to open was always refused with "password protected, not supported yet". The project owner asked for a way to type the password and open it. Section 13 of the architecture plan says that a "no changes" permission is respected by default and never broken.

## Decision

1. **Asking for the password**: `session.open` and `project.open` take a `password`. Without one the core answers `NEEDS_PASSWORD` (`data.wrong = false`), and with a wrong one as well (`data.wrong = true`); the UI asks for the password, says when it was wrong, and changes nothing when cancelled. The open (user) password and the owner password both work.
2. **An unlocked working copy**: once the password is checked, the document is written without its encryption to a copy (`unlocked/<core>/` in the cache folder, mode 0700; a folder for each running core, see ADR 0021), which is shown, read and edited from then on; the user's file is never written. The copy is removed when the document is closed, a core that ends deletes its folder, and one that starts clears what cores that ended left (for a run that did not end well). The password is kept in memory only, never in a log, a project or a setting.
3. **Encrypted again when saved**: a saved PDF is encrypted with AES-256, with the password the user typed as both the open and the owner password (the original owner password is not known), and the original's permissions. The save report says `encrypted`, and the UI says "Encrypted with the original password". The check after saving opens the saved copy with the same password.
4. **"No changes" is respected**: opened with the open password, a file that allows no changes can be viewed, searched, selected and copied, but edits are refused with a note to open it with the owner password. Opened with the owner password, nothing is limited.
5. **Projects**: a project records the user's file (path and SHA-256), not the copy; opening such a project asks for the password the same way.

## Not chosen

- **Decrypting in memory only**: rendering and OCR open files by path in other processes, so they need a file.
- **Opening the original with the password in every process**: the password would travel to every process and every place that opens a file would change; the copy is one more file, and the rendered pages are in the cache anyway.
- **Saving without encryption**: the user would get a copy without a password without knowing.

## Consequences

- While the document is open, an unencrypted copy is in the cache folder; rendered pages and OCR results are cached as for any document.
- A signed PDF with a password loses its signature when unlocked, so it is not saved incrementally.
- A PDF with only an owner password (it opens without one) behaves as before.
