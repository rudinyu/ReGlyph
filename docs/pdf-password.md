# 有密碼的 PDF：設計、程式流程與程式碼解說

[English](en/pdf-password.md)｜決策紀錄：[ADR 0017](adr/0017-password-protected-pdfs.md)

狀態：2026-12-20 實作。

## 1. 設計

### 目標

使用者自己有密碼的 PDF（例如公司寄來、需要密碼才能開的報價單），在 ReGlyph 裡輸入密碼就能開啟、修改、另存。**這不是破解**：程式只做密碼本來就允許的事。

### 兩種密碼與權限

PDF 的加密有兩個密碼：

| 密碼 | 用途 | 用它打開後 |
| --- | --- | --- |
| 開啟密碼（user password） | 打開檔案 | 照檔案設定的權限，例如可列印、禁止修改 |
| 擁有者密碼（owner password） | 管理檔案 | 全部權限 |

只設擁有者密碼、不設開啟密碼的 PDF，不需要密碼就能打開，行為和之前一樣，這個功能不處理它。

### 規則

1. **問密碼**：開檔或開專案時，核心說「需要密碼」，介面就跳出密碼框；密碼錯了會說「密碼不對」並再問；按取消就什麼都不改。
2. **不寫使用者的檔案**：和其他文件一樣，只另存新檔。
3. **工作副本**：密碼正確後，把文件存成一份沒有加密的副本，之後都用它。只在文件開著時存在，關閉時刪掉，核心每次啟動也會清空。
4. **另存時加密**：另存的 PDF 用 AES-256 加密，密碼就是使用者輸入的那個，權限照原檔。
5. **尊重權限**：用開啟密碼打開、而原檔「禁止修改」時，可以看、搜尋、選取與複製，但不能修改，提示要用擁有者密碼開啟。
6. **密碼只在記憶體**：不寫入記錄檔、專案檔、復原檔或任何設定；ReGlyph 結束就沒了。

### 為什麼用工作副本

頁面渲染與 OCR 在其他 process 執行，它們依檔案路徑開檔（`workers/tiles.py`、`workers/ocr.py`）。如果不做副本，就得把密碼傳到每個 process，並修改每個開檔的地方。做一份副本，其他程式碼完全不用知道有密碼這件事。代價是文件開著時，快取資料夾裡有一份沒有加密的檔案；頁面的渲染圖本來就存在快取裡，所以沒有多暴露什麼。

## 2. 程式流程

### 開檔

```text
介面 openPath(p)
  └─ withPassword(name, open)                       ui/src/PasswordDialog.tsx
       ├─ core.open(p)                → session.open {path}
       │    └─ probe(path, None)      → needs_pass → NEEDS_PASSWORD {wrong:false}
       ├─ askPassword(name, false)    → 密碼框，使用者輸入
       ├─ core.open(p, pw)            → session.open {path, password}
       │    └─ probe(path, pw)        → authenticate 失敗 → NEEDS_PASSWORD {wrong:true}
       ├─ askPassword(name, true)     → 「密碼不對，請再試一次」
       └─ core.open(p, pw2)           → session.open {path, password}
            ├─ probe(path, pw2)       → 成功：locked=True、permissions
            ├─ content_key(path)      → 快取鍵（用原檔內容）
            ├─ unlock(path, pw2, 快取/unlocked/<doc_id>.pdf)
            └─ _Doc(path=副本, shown=原檔, password, permissions)
```

`doc_id` 由原檔的內容與路徑算出，所以復原檔與快取都對應到使用者的檔案，不是副本。

### 編輯

所有會改文件的請求都經過 `Server._session(doc_id)`：

```text
_session(doc_id, write=True)
  ├─ 有密碼、write、權限沒有 MODIFY → REFUSED「不允許修改：要修改請用擁有者密碼開啟」
  └─ 第一次：EditSession(source=副本, shown=原檔, password, permissions)
```

只讀的請求（`edit.select`、`edit.objects`、`edit.find`、`session.verify`、`fonts.document`、`ocr.at`、`ocr.find`）用 `write=False`，所以禁止修改的檔案仍然可以搜尋與選取。

### 另存

```text
session.save_as {doc_id, path}
  ├─ Server：path 不可以是任何開著的文件的副本或原檔
  └─ EditSession.save_as(out)
       ├─ out 不可以是 source（副本）或 shown（原檔）
       ├─ 一般存檔：d.save(tmp, garbage=3, deflate=True, **_encryption())
       │            _encryption() = AES-256、user_pw=owner_pw=密碼、permissions=原檔權限
       ├─ 有簽章又有密碼：不用增量儲存（解密時簽章已失效）
       └─ 回報 encrypted=True → 介面加上「已用原本的密碼加密。」
session.verify → compare(source, saved, …, password)：用同一個密碼開啟另存的檔案再比對
```

### 專案檔

```text
project.save → manifest.source_path = 原檔（相對路徑）、source_sha256 = 原檔的 SHA-256
project.open {path, password?}
  └─ session.open {path: 原檔, password} → 同樣會回 NEEDS_PASSWORD，介面同樣問密碼
     └─ 比對 s.project_sha256（原檔的雜湊）與 manifest
```

### 關閉與清理

```text
session.close → 背景執行：EditSession.close()，再刪除副本（Windows 上檔案還被佔用時，下次啟動再刪）
Server.__init__ → shutil.rmtree(快取/unlocked)：清掉沒有正常結束留下的副本
```

## 3. 程式碼解說

### `core/src/reglyph_core/document/opener.py`

- **`probe(path, password=None)`**：原本遇到 `doc.needs_pass` 就拒絕。現在：
  - 沒有密碼 → `RpcFailure(NEEDS_PASSWORD, "{name} is password protected", {"name", "wrong": False})`
  - `doc.authenticate(password)` 回 0 → 同一個錯誤碼，`wrong: True`
  - 成功時回傳多兩個欄位：`locked`（需要密碼）、`permissions`（用這個密碼得到的權限，`int(doc.permissions)`）
- **`unlock(path, password, out)`**：重新開檔、驗證，再 `doc.save(tmp, encryption=PDF_ENCRYPT_NONE)`，用 `os.replace` 換到 `out`，不會留下寫一半的檔案。

### `core/src/reglyph_core/rpc/protocol.py`

- `OpenParams.password`、`ProjectOpenParams.password`：選填，最長 1024 字。
- `ExportReport.encrypted`：另存的檔案是否加密。

### `core/src/reglyph_core/rpc/server.py`

- **`_Doc`** 多了 `shown`（使用者的檔案；空字串表示沒有密碼）、`password`、`permissions`。有密碼時 `path` 是副本，所以 `render_path`、OCR 與其他讀檔的地方都不用改。
- **`Server.__init__`**：`self.unlocked_dir = root.parent / "unlocked"`，啟動時整個刪掉。
- **`rpc_session_open`**：`probe(path, p.password)`；需要密碼、而且這份文件還沒開過時，以 0700 權限建立資料夾並 `unlock` 成 `<doc_id>.pdf`，再建立 `_Doc(..., shown=原檔, password, permissions)`。同一份文件已經開著時，直接用已有的副本。
- **`rpc_session_close`**：關閉工作階段之後刪除副本；刪不掉（Windows 檔案被佔用）時忽略，下次啟動再刪。
- **`_session(doc_id, write=True)`**：`write` 而且 `not d.permissions & PDF_PERM_MODIFY` 時拒絕；建立 `EditSession` 時傳入 `shown`、`password`、`permissions`。`PDF_PERM_MODIFY = 8` 就是 PyMuPDF 的常數，寫在這裡是為了不在模組載入時匯入 PyMuPDF。
- **`rpc_session_save_as`**：「不可以覆寫開著的文件」的檢查同時包含副本與原檔。
- **`rpc_project_open`**：把 `p.password` 傳給 `rpc_session_open`；比對雜湊改用 `s.project_sha256`。

### `core/src/reglyph_core/session/edit_session.py`

- **`EditSession.__init__(…, shown=None, password=None, permissions=-1)`**：`project_sha256` 是原檔的雜湊（沒有密碼時就是 `source_sha256`）。
- **`save_as`**：拒絕寫到 `source` 或 `shown`；`is_signed and not password` 才用增量儲存；一般存檔加上 `**self._encryption()`；回報 `encrypted`。
- **`_encryption()`**：沒有密碼時回 `{}`（行為不變）；有密碼時回 `encryption=PDF_ENCRYPT_AES_256`、`user_pw`、`owner_pw`、`permissions`。
- **`verify_saved`**：把密碼傳給 `compare`。
- **`save_project`**：`source_path` 用 `shown or source`，`source_sha256` 用 `project_sha256`。

### `core/src/reglyph_core/session/verify.py`

- **`compare(…, password=None)`**：另存的檔案 `needs_pass` 時用密碼 `authenticate`；不對時回報「無法讀取另存的檔案來檢查」，不會當成通過。

### `ui/src/PasswordDialog.tsx`

- **`withPassword(name, open, ask)`**：先不帶密碼呼叫 `open()`；收到 `NEEDS_PASSWORD` 就呼叫 `ask(name, wrong)` 取得密碼再試，直到成功、使用者取消（回 `null`），或出現其他錯誤（照樣丟出）。密碼只存在這個迴圈的區域變數裡。
- **`PasswordDialog`**：`type="password"`、`autoComplete="off"` 的輸入框；Enter 開啟、Esc 取消；密碼錯了顯示「密碼不對」；說明另存會用同一個密碼加密。

### `ui/src/App.tsx`、`ui/src/rpc/client.ts`

- `core.open(path, opts, password?)`：有密碼時才放進參數。
- `askPassword`：用 Promise 包裝密碼框，`passwordAsk` 狀態決定是否顯示。
- `openPath` 與 `openProject` 都用 `withPassword`；取消時直接返回，不顯示錯誤。
- 存檔訊息在 `r.encrypted` 時加上 `savedEncrypted`。

### 測試

- `core/tests/test_pdf_password.py`：問密碼與密碼錯誤、開啟密碼與擁有者密碼都能編輯並另存加密、不能存回原檔、存檔後檢查、專案檔記原檔、關閉後副本刪除、啟動時清掉舊副本、只有擁有者密碼的檔案照舊、禁止修改時只讀。
- `ui/src/PasswordDialog.test.ts`：重試直到密碼正確、取消、其他錯誤照樣丟出。
