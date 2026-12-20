# Password-protected PDFs: design, program flow and code walkthrough

[繁體中文](../pdf-password.md) | Decision record: [ADR 0017](adr/0017-password-protected-pdfs.md)

Status: implemented 2026-12-20.

## 1. Design

### Goal

A PDF the user has the password for (a quotation that needs a password to open, say) opens in ReGlyph once the password is typed, and can be edited and saved. **This breaks nothing**: ReGlyph does only what the password allows.

### Two passwords, and permissions

PDF encryption has two passwords:

| Password | What it is for | Opened with it |
| --- | --- | --- |
| Open (user) password | opening the file | the permissions the file sets, such as printing allowed, changes not allowed |
| Owner password | managing the file | every permission |

A PDF with only an owner password opens without any password; it behaves as before, and this feature does not touch it.

### Rules

1. **Ask for the password**: when a file or project is opened and the core says it needs a password, the UI asks for it; a wrong one is said to be wrong and asked again; Cancel changes nothing.
2. **The user's file is never written**: saving is always to a new file, as for every document.
3. **A working copy**: once the password is right, the document is written without its encryption to a copy that is used from then on. It exists only while the document is open, is removed when it is closed, and the core empties its folder whenever it starts.
4. **Encrypted when saved**: a saved PDF is encrypted with AES-256, with the password the user typed, and with the original's permissions.
5. **Permissions are respected**: opened with the open password, a file that allows no changes can be viewed, searched, selected and copied, but not edited; the note says to open it with the owner password.
6. **The password stays in memory**: never in a log, a project, a recovery file or a setting; it is gone when ReGlyph quits.

### Why a working copy

Rendering and OCR run in other processes, which open files by path (`workers/tiles.py`, `workers/ocr.py`). Without a copy, the password would travel to every process and every place that opens a file would change. With a copy, no other code needs to know about passwords. The cost is an unencrypted file in the cache folder while the document is open; the rendered pages are cached anyway, so nothing more is exposed.

## 2. Program flow

### Opening

```text
UI openPath(p)
  └─ withPassword(name, open)                       ui/src/PasswordDialog.tsx
       ├─ core.open(p)                → session.open {path}
       │    └─ probe(path, None)      → needs_pass → NEEDS_PASSWORD {wrong:false}
       ├─ askPassword(name, false)    → the password box
       ├─ core.open(p, pw)            → session.open {path, password}
       │    └─ probe(path, pw)        → authenticate fails → NEEDS_PASSWORD {wrong:true}
       ├─ askPassword(name, true)     → "That password is not right. Try again."
       └─ core.open(p, pw2)           → session.open {path, password}
            ├─ probe(path, pw2)       → locked=True, permissions
            ├─ content_key(path)      → cache key (from the original's content)
            ├─ unlock(path, pw2, cache/unlocked/<doc_id>.pdf)
            └─ _Doc(path=copy, shown=original, password, permissions)
```

The `doc_id` comes from the original's content and path, so recovery files and caches belong to the user's file, not to the copy.

### Editing

Every request that changes the document goes through `Server._session(doc_id)`:

```text
_session(doc_id, write=True)
  ├─ password, write, no MODIFY permission → REFUSED "does not allow changes: open it with the owner password"
  └─ first time: EditSession(source=copy, shown=original, password, permissions)
```

Read-only requests (`edit.select`, `edit.objects`, `edit.find`, `session.verify`, `fonts.document`, `ocr.at`, `ocr.find`) pass `write=False`, so a file that allows no changes can still be searched and selected.

### Saving

```text
session.save_as {doc_id, path}
  ├─ Server: path is not the copy or the original of any open document
  └─ EditSession.save_as(out)
       ├─ out is not source (the copy) or shown (the original)
       ├─ ordinary save: d.save(tmp, garbage=3, deflate=True, **_encryption())
       │                 _encryption() = AES-256, user_pw = owner_pw = the password, the original's permissions
       ├─ signed and password-protected: not incremental (unlocking broke the signature already)
       └─ reports encrypted=True → the UI adds "Encrypted with the original password."
session.verify → compare(source, saved, …, password): the saved copy is opened with the same password
```

### Projects

```text
project.save → manifest.source_path = the original (relative), source_sha256 = the original's SHA-256
project.open {path, password?}
  └─ session.open {path: original, password} → NEEDS_PASSWORD as well, and the UI asks the same way
     └─ s.project_sha256 (the original's hash) is compared with the manifest
```

### Closing and cleaning up

```text
session.close → in the background: EditSession.close(), then the copy is deleted (on Windows, a file still in use goes at the next start)
Server.__init__ → shutil.rmtree(cache/unlocked): copies left by a run that did not end well
```

## 3. Code walkthrough

### `core/src/reglyph_core/document/opener.py`

- **`probe(path, password=None)`**: refused every `doc.needs_pass` before. Now:
  - no password → `RpcFailure(NEEDS_PASSWORD, "{name} is password protected", {"name", "wrong": False})`
  - `doc.authenticate(password)` returns 0 → the same code, `wrong: True`
  - on success two more fields: `locked` (it needs a password) and `permissions` (what this password grants, `int(doc.permissions)`)
- **`unlock(path, password, out)`**: opens and authenticates again, `doc.save(tmp, encryption=PDF_ENCRYPT_NONE)`, then `os.replace` to `out`, so no half-written file is left.

### `core/src/reglyph_core/rpc/protocol.py`

- `OpenParams.password`, `ProjectOpenParams.password`: optional, at most 1024 characters.
- `ExportReport.encrypted`: whether the saved file is encrypted.

### `core/src/reglyph_core/rpc/server.py`

- **`_Doc`** has `shown` (the user's file; empty without a password), `password` and `permissions`. With a password `path` is the copy, so `render_path`, OCR and every other reader stay as they were.
- **`Server.__init__`**: `self.unlocked_dir = root.parent / "unlocked"`, removed whole at start.
- **`rpc_session_open`**: `probe(path, p.password)`; when it needs a password and the document is not open yet, the folder is made with mode 0700 and `unlock` writes `<doc_id>.pdf`, then `_Doc(..., shown=original, password, permissions)`. A document open already keeps its copy.
- **`rpc_session_close`**: deletes the copy after closing the session; when it cannot (a file in use on Windows) it is left for the next start.
- **`_session(doc_id, write=True)`**: refuses when `write` and `not d.permissions & PDF_PERM_MODIFY`; passes `shown`, `password` and `permissions` to `EditSession`. `PDF_PERM_MODIFY = 8` is PyMuPDF's constant, written here so that loading the module does not import PyMuPDF.
- **`rpc_session_save_as`**: the "never overwrite an open document" check covers the copies and the originals.
- **`rpc_project_open`**: passes `p.password` to `rpc_session_open`; compares `s.project_sha256`.

### `core/src/reglyph_core/session/edit_session.py`

- **`EditSession.__init__(…, shown=None, password=None, permissions=-1)`**: `project_sha256` is the original's hash (`source_sha256` without a password).
- **`save_as`**: refuses `source` and `shown`; saves incrementally only when `is_signed and not password`; adds `**self._encryption()` to an ordinary save; reports `encrypted`.
- **`_encryption()`**: `{}` without a password (nothing changes); otherwise `encryption=PDF_ENCRYPT_AES_256`, `user_pw`, `owner_pw` and `permissions`.
- **`verify_saved`**: passes the password to `compare`.
- **`save_project`**: `source_path` is `shown or source`, `source_sha256` is `project_sha256`.

### `core/src/reglyph_core/session/verify.py`

- **`compare(…, password=None)`**: a saved file that `needs_pass` is authenticated with the password; a wrong one reports "the saved copy cannot be read for checking", never a pass.

### `ui/src/PasswordDialog.tsx`

- **`withPassword(name, open, ask)`**: calls `open()` without a password; on `NEEDS_PASSWORD` it calls `ask(name, wrong)` and tries again with the answer, until it opens, the user cancels (`null`) or another error comes (thrown as it is). The password lives only in this loop's local variable.
- **`PasswordDialog`**: an input with `type="password"` and `autoComplete="off"`; Enter opens and Esc cancels; says when the password was wrong, and that a saved copy is encrypted with the same password.

### `ui/src/App.tsx`, `ui/src/rpc/client.ts`

- `core.open(path, opts, password?)`: the password goes into the parameters only when there is one.
- `askPassword`: the password box wrapped in a Promise; the `passwordAsk` state shows it.
- `openPath` and `openProject` both use `withPassword`; Cancel returns without an error.
- The save message adds `savedEncrypted` when `r.encrypted`.

### Tests

- `core/tests/test_pdf_password.py`: asking and a wrong password; editing and saving encrypted with the open and the owner password; no saving over the original; the check after saving; the project names the original; the copy deleted on close; old copies removed at start; owner-password-only files as before; read-only when changes are not allowed.
- `ui/src/PasswordDialog.test.ts`: retrying until the password is right, cancelling, other errors passed on.
