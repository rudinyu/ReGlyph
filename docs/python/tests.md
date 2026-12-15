# 測試

[← 回索引](README.md)｜[導讀](guide.md) | [English](en/tests.md)

- [`core/tests/__init__.py`](#coretests__init__py)
- [`core/tests/conftest.py`](#coretestsconftestpy)
- [`core/tests/dotmatrix.py`](#coretestsdotmatrixpy)
- [`core/tests/test_cjk_cmaps.py`](#coreteststest_cjk_cmapspy)
- [`core/tests/test_cli_entry.py`](#coreteststest_cli_entrypy)
- [`core/tests/test_content_stream.py`](#coreteststest_content_streampy)
- [`core/tests/test_dot_matrix.py`](#coreteststest_dot_matrixpy)
- [`core/tests/test_edit_rpc.py`](#coreteststest_edit_rpcpy)
- [`core/tests/test_edit_session.py`](#coreteststest_edit_sessionpy)
- [`core/tests/test_fonts_phase4.py`](#coreteststest_fonts_phase4py)
- [`core/tests/test_fuzz.py`](#coreteststest_fuzzpy)
- [`core/tests/test_line_trim.py`](#coreteststest_line_trimpy)
- [`core/tests/test_local_paths.py`](#coreteststest_local_pathspy)
- [`core/tests/test_numbers.py`](#coreteststest_numberspy)
- [`core/tests/test_ocr.py`](#coreteststest_ocrpy)
- [`core/tests/test_ocr_commas.py`](#coreteststest_ocr_commaspy)
- [`core/tests/test_ocr_phase3.py`](#coreteststest_ocr_phase3py)
- [`core/tests/test_ocr_seals.py`](#coreteststest_ocr_sealspy)
- [`core/tests/test_page_cache.py`](#coreteststest_page_cachepy)
- [`core/tests/test_page_glyphs.py`](#coreteststest_page_glyphspy)
- [`core/tests/test_phase1_core.py`](#coreteststest_phase1_corepy)
- [`core/tests/test_picture_edit.py`](#coreteststest_picture_editpy)
- [`core/tests/test_raster_phase6.py`](#coreteststest_raster_phase6py)
- [`core/tests/test_raster_replay_cache.py`](#coreteststest_raster_replay_cachepy)
- [`core/tests/test_release_tools.py`](#coreteststest_release_toolspy)
- [`core/tests/test_render_phase5.py`](#coreteststest_render_phase5py)
- [`core/tests/test_rpc.py`](#coreteststest_rpcpy)
- [`core/tests/test_script.py`](#coreteststest_scriptpy)
- [`core/tests/test_search_phase7.py`](#coreteststest_search_phase7py)
- [`core/tests/test_search_regex.py`](#coreteststest_search_regexpy)
- [`core/tests/test_searchable_scan.py`](#coreteststest_searchable_scanpy)
- [`core/tests/test_send_behind.py`](#coreteststest_send_behindpy)
- [`core/tests/test_verify_saved.py`](#coreteststest_verify_savedpy)
- [`core/tests/test_session_safety.py`](#coreteststest_session_safetypy)
- [`core/tests/test_spike_a_edit.py`](#coreteststest_spike_a_editpy)
- [`core/tests/test_stdio_encoding.py`](#coreteststest_stdio_encodingpy)
- [`core/tests/test_type1_fonts.py`](#coreteststest_type1_fontspy)
- [`core/tests/test_type3_fonts.py`](#coreteststest_type3_fontspy)
- [`core/tests/test_windows_startup.py`](#coreteststest_windows_startuppy)
- [`core/tests/test_worker_exit.py`](#coreteststest_worker_exitpy)
- [`core/tests/test_word_pdf.py`](#coreteststest_word_pdfpy)

## core/tests/__init__.py

空的套件標記。

原始碼：[core/tests/__init__.py](../../core/tests/__init__.py)

## core/tests/conftest.py

pytest 共用 fixture：產生 Spike A 測試 PDF。

原始碼：[core/tests/conftest.py](../../core/tests/conftest.py)

### `_load_gen`

```python
def _load_gen()
```

載入產生器模組。

### `testset`

```python
def testset(tmp_path_factory) -> dict[str, tuple[Path, dict]]
```

fixture：產生測試 PDF（缺字型就略過）。

呼叫：`_load_gen`

### `char_point`

```python
def char_point(ann: dict, page: int, line_text: str, ch: str, nth: int=0) -> tuple[float, float]
```

某行第 n 個指定字元中心的座標。

## core/tests/dotmatrix.py

測試輔助：合成點陣印表機輸出的照片。

原始碼：[core/tests/dotmatrix.py](../../core/tests/dotmatrix.py)

### `dot_text`

```python
def dot_text(img: np.ndarray, text: str, x: float, y: float, size: float, pitch: float, rng, ink=(70, 68, 74), strength: float=0.78) -> None
```

在影像上以點格印出文字。

呼叫：`text_renderer.render`、`text_renderer.RenderParams`、`text_renderer.FaceRef`

### `page`

```python
def page(lines=LINES, size: float=34.0, seed: int=0) -> np.ndarray
```

一張送貨單照片。

呼叫：`dot_text`

### `tight_page`

```python
def tight_page(lines, spacing: float=44.0, tilt_deg: float=0.0, size: float=34.0, seed: int=0) -> np.ndarray
```

行距緊、可略歪的版本。

呼叫：`dot_text`

## core/tests/test_cjk_cmaps.py

中日韓文字不在「Identity-H、ToUnicode 正常」的 CID 字型時，尋找與編輯仍須照 MuPDF 畫出的樣子讀：PyMuPDF `insert_font` 寫入 OpenType/CFF（思源黑體）時 ToUnicode 的非 BMP 字元是 5 位十六進位；PyMuPDF 內建中日韓字型（`china-t`）用預先定義的 UniCNS-UTF16-H 且沒有字型程式；Acrobat／InDesign 用 90ms-RKSJ-H、ETen-B5-H 等預先定義 CMap（1、2 位元組字碼），`/DescendantFonts` 為獨立的陣列物件。

原始碼：[core/tests/test_cjk_cmaps.py](../../core/tests/test_cjk_cmaps.py)

### `_font_xref`

```python
def _font_xref(doc: pymupdf.Document) -> tuple[int, str]
```

第一頁第一個字型的 xref 與資源名。

### `_session`

```python
def _session(path: Path, tmp_path: Path) -> EditSession
```

開編輯工作階段。

呼叫：`edit_session.EditSession`

### `test_tounicode_code_points_outside_the_bmp_are_read`

```python
def test_tounicode_code_points_outside_the_bmp_are_read()
```

5 位碼位與代理對都讀成同一字元，bfrange 依碼位遞增；損壞的單一項目只跳過該項。

呼叫：`font_codec.parse_tounicode`

### `test_pymupdf_opentype_cff_font_is_found_and_edited`

```python
def test_pymupdf_opentype_cff_font_is_found_and_edited(tmp_path)
```

PyMuPDF 以思源黑體 OTF 寫入的文字找得到，且用字型本身的字形改得動。

呼叫：`_session`

### `test_builtin_cjk_font_without_a_program_is_found`

```python
def test_builtin_cjk_font_without_a_program_is_found(tmp_path)
```

`china-t`（UniCNS-UTF16-H、無字型程式）：找得到；代理對是一個 4 位元組字碼；CMap 沒對應的字碼不算字形；沒有字型索引時編輯以缺字拒絕並說明。

呼叫：`_font_xref`、`font_codec.load_codec`、`editor.PdfEditor`、`_session`

### `_cid_truetype_pdf`

```python
def _cid_truetype_pdf(path: Path, cmap: str, encode, text: str, spare: str, indirect_descendants: bool = False) -> Path
```

造一個用預先定義 CMap 的 Type0 字型，底下是嵌入的 TrueType CIDFont（TW-Sung，Adobe-CNS1）：`/CIDToGIDMap` 把 MuPDF 由 CMap 讀出的 CNS1 CID 對到字形，`/W` 給真實寬度，沒有 /ToUnicode。

### `test_predefined_cmap_with_embedded_program_is_found_and_edited`

```python
def test_predefined_cmap_with_embedded_program_is_found_and_edited(cmap, tmp_path)
```

UniCNS-UCS2-H 與 ETen-B5-H（混合 1、2 位元組）：字碼切分與寫回一致、寬度依 CID 從獨立的 `/DescendantFonts` 陣列讀到、未用到的字找得到字碼；尋找與編輯（含中文）都用字型本身的字形，後面的「元」不移動。

呼叫：`_cid_truetype_pdf`、`font_codec.load_codec`、`_session`

### `test_word_spacing_follows_single_byte_spaces`

```python
def test_word_spacing_follows_single_byte_spaces(tmp_path)
```

ETen-B5-H 的單一位元組空白套用字距（Tw）：在它之前的編輯不讓後面的文字移位。

呼叫：`_cid_truetype_pdf`、`editor.PdfEditor`、`editor.Anchor`

## core/tests/test_cli_entry.py

打包版 core 對 `reglyph_core.cli` 的每個子命令都執行命令列，否則是 app 的 JSON-RPC sidecar（macOS 的 packaging/reglyph_core_main.py；Windows 的 sitecustomize.py 由 test_windows_startup 透過 smoke_sidecar 測）。

原始碼：[core/tests/test_cli_entry.py](../../core/tests/test_cli_entry.py)

### `test_the_command_list_is_the_parsers`

```python
def test_the_command_list_is_the_parsers()
```

`COMMANDS` 正是命令列解析器的子命令。

呼叫：`cli.parser`

### `boxed`

```python
def boxed(tmp_path)
```

金額被白色色塊蓋住的 PDF。

### `run_main`

```python
def run_main(*args)
```

以子行程執行 macOS 的打包進入點（不給輸入）。

### `test_the_packaged_entry_runs_every_command`

```python
def test_the_packaged_entry_runs_every_command(cmd, boxed, tmp_path)
```

每個子命令都由進入點交給命令列，不會啟動 sidecar。

呼叫：`run_main`

### `test_without_a_command_the_entry_is_the_sidecar`

```python
def test_without_a_command_the_entry_is_the_sidecar()
```

沒有參數時進入點是 sidecar（宣告 core.ready）。

呼叫：`run_main`

## core/tests/test_content_stream.py

內容串流 tokenizer 與字型編碼解析。

原始碼：[core/tests/test_content_stream.py](../../core/tests/test_content_stream.py)

### `test_literal_string_escapes_and_nesting`

```python
def test_literal_string_escapes_and_nesting()
```

字面字串的跳脫與巢狀括號。

呼叫：`content_stream.tokenize`

### `test_hex_string_with_whitespace_and_odd_length`

```python
def test_hex_string_with_whitespace_and_odd_length()
```

含空白、奇數長度的十六進位字串。

呼叫：`content_stream.tokenize`

### `test_inline_image_data_is_skipped`

```python
def test_inline_image_data_is_skipped()
```

跳過行內影像資料。

呼叫：`content_stream.show_strings`

### `test_tj_array_font_state_and_q_restore`

```python
def test_tj_array_font_state_and_q_restore()
```

TJ 陣列、字型狀態與 q/Q 還原。

呼叫：`content_stream.show_strings`

### `test_font_state_carries_across_content_streams`

```python
def test_font_state_carries_across_content_streams()
```

字型狀態跨多個內容串流延續。

呼叫：`content_stream.show_strings`

### `test_token_spans_point_at_original_bytes`

```python
def test_token_spans_point_at_original_bytes()
```

token 位置對應原始位元組。

呼叫：`content_stream.show_strings`

### `test_encode_preserves_syntax`

```python
def test_encode_preserves_syntax()
```

重新編碼保持原語法。

呼叫：`content_stream.show_strings`、`content_stream.encode_string_token`

### `test_tounicode_bfchar_and_bfrange`

```python
def test_tounicode_bfchar_and_bfrange()
```

解析 ToUnicode。

呼叫：`font_codec.parse_tounicode`

### `test_damaged_streams_never_hang_or_crash`

```python
def test_damaged_streams_never_hang_or_crash()
```

損壞串流不會卡死或崩潰。

呼叫：`content_stream.tokenize`、`content_stream.text_ops`、`content_stream.show_strings`

### `test_damaged_width_arrays_are_read_up_to_the_damage`

```python
def test_damaged_width_arrays_are_read_up_to_the_damage()
```

損壞的寬度陣列讀到損壞處為止。

呼叫：`font_codec._parse_w_array`

## core/tests/test_dot_matrix.py

細字／點陣字：向同頁借字並匹配筆畫粗細與濃度。

原始碼：[core/tests/test_dot_matrix.py](../../core/tests/test_dot_matrix.py)

### `client`

```python
def client(tmp_path)
```

fixture：只含兩個字型的 core 客戶端。

呼叫：`test_rpc.Client`

### `_date_line`

```python
def _date_line(c, doc)
```

取日期那一行。

呼叫：`test_raster_phase6.ok`

### `test_a_digit_missing_from_the_line_is_borrowed_from_the_page`

```python
def test_a_digit_missing_from_the_line_is_borrowed_from_the_page(client, tmp_path)
```

本行沒有的數字向同頁借。

呼叫：`test_raster_phase6.write_png`、`dotmatrix.page`、`test_raster_phase6.ok`、`_date_line`、`test_rpc.Client`

### `test_a_substitute_glyph_takes_the_line_weight`

```python
def test_a_substitute_glyph_takes_the_line_weight()
```

替代字型字形採用本行粗細。

呼叫：`raster_edit._match_weight`、`raster_edit._stroke_width`

### `test_a_new_digit_keeps_the_line_size_on_a_tight_tilted_page`

```python
def test_a_new_digit_keeps_the_line_size_on_a_tight_tilted_page(client, tmp_path)
```

緊密傾斜頁面上新數字維持本行大小。

呼叫：`dotmatrix.tight_page`、`test_raster_phase6.write_png`、`test_raster_phase6.ok`

## core/tests/test_edit_rpc.py

原生 PDF 編輯的 JSON-RPC 流程。

原始碼：[core/tests/test_edit_rpc.py](../../core/tests/test_edit_rpc.py)

### `client`

```python
def client(tmp_path)
```

fixture：core 客戶端。

呼叫：`test_rpc.Client`

### `ok`

```python
def ok(m)
```

斷言成功並取結果。

### `test_edit_flow`

```python
def test_edit_flow(client, testset, tmp_path)
```

開檔、選取、編輯、存檔完整流程。

呼叫：`ok`、`conftest.char_point`、`test_rpc.Client`

### `test_signed_document_needs_acknowledgement`

```python
def test_signed_document_needs_acknowledgement(client, testset, tmp_path)
```

已簽章文件需先確認。

呼叫：`ok`、`conftest.char_point`

### `test_project_with_modified_source_is_refused`

```python
def test_project_with_modified_source_is_refused(client, testset, tmp_path)
```

原檔被改過的專案拒絕開啟。

呼叫：`ok`、`conftest.char_point`

### `test_images_have_no_native_text_selection`

```python
def test_images_have_no_native_text_selection(client, tmp_path)
```

影像沒有原生文字可選。

呼叫：`ok`

### `test_unsaved_edits_survive_a_core_that_was_killed`

```python
def test_unsaved_edits_survive_a_core_that_was_killed(testset, tmp_path)
```

core 被砍掉後未存編輯可復原。

呼叫：`test_rpc.Client`、`ok`、`conftest.char_point`

### `test_discarding_recovery`

```python
def test_discarding_recovery(testset, tmp_path)
```

捨棄復原資料。

呼叫：`test_rpc.Client`、`ok`、`conftest.char_point`

## core/tests/test_edit_session.py

EditSession 的原生 PDF 編輯行為。

原始碼：[core/tests/test_edit_session.py](../../core/tests/test_edit_session.py)

### `sess`

```python
def sess(request, testset, tmp_path)
```

fixture：開啟測試 PDF 的 session。

呼叫：`edit_session.EditSession`

### `select`

```python
def select(s: EditSession, line: str, ch: str, mode='word', nth=0)
```

在指定字上做選取。

呼叫：`conftest.char_point`

### `page_words`

```python
def page_words(path, pno=0)
```

取某頁單字與位置。

### `test_word_selection_takes_the_whole_number_with_currency`

```python
def test_word_selection_takes_the_whole_number_with_currency(sess)
```

選詞含整個金額與貨幣。

呼叫：`select`

### `test_isolated_number_cell_defaults_to_right_or_decimal_alignment`

```python
def test_isolated_number_cell_defaults_to_right_or_decimal_alignment(sess)
```

獨立數字欄預設靠右或小數點對齊。

呼叫：`select`

### `test_han_word_selection`

```python
def test_han_word_selection(sess)
```

中文選詞。

呼叫：`select`

### `test_number_edit_keeps_format_and_following_text_in_place`

```python
def test_number_edit_keeps_format_and_following_text_in_place(sess, tmp_path)
```

改數字保留格式且後面文字不動。

呼叫：`page_words`、`select`

### `test_wider_text_overflow_is_reported_not_applied`

```python
def test_wider_text_overflow_is_reported_not_applied(sess)
```

變寬超出時回報而不套用。

呼叫：`select`

### `test_missing_glyph_is_reported`

```python
def test_missing_glyph_is_reported(sess)
```

缺字回報。

呼叫：`select`

### `test_preview_does_not_change_the_document`

```python
def test_preview_does_not_change_the_document(sess, tmp_path)
```

預覽不改文件。

呼叫：`select`

### `test_undo_redo_and_toggle`

```python
def test_undo_redo_and_toggle(sess)
```

復原、重做、停用。

呼叫：`select`

### `test_editing_an_edit_amends_it`

```python
def test_editing_an_edit_amends_it(sess)
```

再改同一處是修訂原編輯。

呼叫：`select`

### `test_later_edit_in_same_operator_survives_disabling_earlier_one`

```python
def test_later_edit_in_same_operator_survives_disabling_earlier_one(sess)
```

停用較早編輯不影響同運算子的較晚編輯。

呼叫：`select`

### `test_save_as_refuses_the_original`

```python
def test_save_as_refuses_the_original(sess)
```

不可覆寫原檔。

### `test_save_as_writes_xmp_record_without_content`

```python
def test_save_as_writes_xmp_record_without_content(sess, tmp_path)
```

XMP 紀錄不含文件內容。

呼叫：`select`

### `test_signed_document_is_saved_incrementally`

```python
def test_signed_document_is_saved_incrementally(testset, tmp_path)
```

簽章文件用增量儲存。

呼叫：`edit_session.EditSession`、`select`

### `test_project_round_trip`

```python
def test_project_round_trip(sess, tmp_path)
```

專案檔存讀。

呼叫：`select`、`EditSession.read_project`、`edit_session.EditSession`

### `test_working_copy_reflects_edits`

```python
def test_working_copy_reflects_edits(sess)
```

工作副本反映編輯。

呼叫：`select`

### `test_save_as_leaves_the_live_document_editable`

```python
def test_save_as_leaves_the_live_document_editable(sess, tmp_path)
```

另存後仍可繼續編輯。

呼叫：`select`

## core/tests/test_fonts_phase4.py

字型索引、缺字替代嵌入、字型比對。

原始碼：[core/tests/test_fonts_phase4.py](../../core/tests/test_fonts_phase4.py)

### `font_dir`

```python
def font_dir(tmp_path_factory) -> Path
```

fixture：測試字型資料夾。

### `index`

```python
def index(font_dir, tmp_path_factory) -> FontIndex
```

fixture：建好的索引。

呼叫：`index.FontIndex`

### `test_index_records_faces_coverage_and_permissions`

```python
def test_index_records_faces_coverage_and_permissions(index)
```

索引記錄字型面、涵蓋與權限。

### `test_index_rebuild_is_incremental`

```python
def test_index_rebuild_is_incremental(font_dir, tmp_path)
```

重建是增量的。

呼叫：`index.FontIndex`

### `_restricted_copy`

```python
def _restricted_copy(src: Path, dst: Path) -> Path
```

做一份禁止嵌入的字型。

### `_session`

```python
def _session(testset, key, tmp_path, index)
```

用指定索引開 session。

呼叫：`edit_session.EditSession`

### `_sel`

```python
def _sel(s, line, ch, mode='word')
```

選取輔助。

呼叫：`conftest.char_point`

### `test_missing_digit_comes_from_the_installed_cff_font`

```python
def test_missing_digit_comes_from_the_installed_cff_font(testset, tmp_path, index)
```

缺的數字取自已安裝 CFF 字型。

呼叫：`_session`、`_sel`

### `test_missing_han_comes_from_the_installed_truetype_font`

```python
def test_missing_han_comes_from_the_installed_truetype_font(testset, tmp_path, index)
```

缺的漢字取自已安裝 TrueType。

呼叫：`_session`、`_sel`

### `test_fallback_survives_undo_redo_and_toggling`

```python
def test_fallback_survives_undo_redo_and_toggling(testset, tmp_path, index)
```

替代嵌入經復原重做仍正確。

呼叫：`_session`、`_sel`

### `test_restricted_fonts_are_not_embedded`

```python
def test_restricted_fonts_are_not_embedded(testset, tmp_path, font_dir)
```

受限字型不嵌入。

呼叫：`_restricted_copy`、`index.FontIndex`、`_session`、`_sel`

### `test_not_installed_font_is_reported`

```python
def test_not_installed_font_is_reported(testset, tmp_path)
```

未安裝字型回報。

呼叫：`index.FontIndex`、`_session`、`_sel`

### `_line`

```python
def _line(font_file: str, text: str, px: int=48)
```

用某字型畫一行影像。

呼叫：`match.CharBox`

### `test_matching_tells_sans_song_and_kai_apart`

```python
def test_matching_tells_sans_song_and_kai_apart(index, font_file, ps)
```

比對能分黑體、宋體、楷體。

呼叫：`_line`、`match.match`

### `test_latin_line_is_matched_word_by_word`

```python
def test_latin_line_is_matched_word_by_word(index)
```

拉丁行以詞比對。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.render`、`text_renderer.composite`、`match.CharBox`、`match.is_latin_line`、`match._Words`、`match.match`

### `test_quick_look_samples_different_letters`

```python
def test_quick_look_samples_different_letters()
```

快速比較取不同字母。

呼叫：`match._sample`

### `test_traditional_line_never_gets_a_simplified_font`

```python
def test_traditional_line_never_gets_a_simplified_font(index)
```

繁體行不給簡體字型。

呼叫：`_line`、`match.match`

### `test_fonts_rpc_rebuild_status_and_match`

```python
def test_fonts_rpc_rebuild_status_and_match(font_dir, tmp_path)
```

fonts.* RPC。

呼叫：`test_rpc.Client`、`test_ocr_phase3._scanned_pdf`

## core/tests/test_fuzz.py

模糊測試。

原始碼：[core/tests/test_fuzz.py](../../core/tests/test_fuzz.py)

### `test_damaged_pdfs_fail_cleanly`

```python
def test_damaged_pdfs_fail_cleanly(testset, tmp_path)
```

損壞 PDF 乾淨地失敗。

## core/tests/test_line_trim.py

OCR 框吃到旁邊符號的裁切、墨色加深、漢字搬用等。

原始碼：[core/tests/test_line_trim.py](../../core/tests/test_line_trim.py)

### `_line`

```python
def _line(symbol: bool)
```

合成一行（可加多餘符號）。

呼叫：`match.CharBox`

### `test_unread_symbol_is_cut_from_the_line`

```python
def test_unread_symbol_is_cut_from_the_line()
```

未讀符號從行框裁掉。

呼叫：`_line`、`match.trim_to_text`

### `test_a_quad_that_fits_its_characters_is_kept`

```python
def test_a_quad_that_fits_its_characters_is_kept()
```

貼合的框保持原樣。

呼叫：`_line`、`match.trim_to_text`

### `test_ink_boost_only_darkens_a_paler_rendering`

```python
def test_ink_boost_only_darkens_a_paler_rendering()
```

只有偏淡時才加深。

呼叫：`raster_edit._ink_boost`

### `test_a_chosen_font_is_fitted_alone`

```python
def test_a_chosen_font_is_fitted_alone(tmp_path)
```

指定字型時只擬合它。

呼叫：`test_type1_fonts._test_index`、`inverse.rerank`

### `test_a_han_character_the_line_shows_is_copied_to_its_new_cell`

```python
def test_a_han_character_the_line_shows_is_copied_to_its_new_cell()
```

本行已有漢字直接搬到新格。

呼叫：`raster_edit.LineGeometry`、`raster_edit._han_copies`

### `test_usual_faces_join_the_candidates_for_chinese_lines_only`

```python
def test_usual_faces_join_the_candidates_for_chinese_lines_only(tmp_path)
```

常用宋黑只加入中文行候選。

呼叫：`test_type1_fonts._test_index`、`substitute.usual_faces`

## core/tests/test_local_paths.py

發佈檔路徑檢查。

原始碼：[core/tests/test_local_paths.py](../../core/tests/test_local_paths.py)

### `test_paths_are_found_in_files_and_zips`

```python
def test_paths_are_found_in_files_and_zips(tmp_path)
```

能在檔案與 zip 中找到路徑。

呼叫：`check_local_paths.find`

### `test_build_service_accounts_are_not_looked_for`

```python
def test_build_service_accounts_are_not_looked_for(monkeypatch)
```

不查通用建置帳號。

呼叫：`check_local_paths.private_folders`

## core/tests/test_numbers.py

數字格式保留。

原始碼：[core/tests/test_numbers.py](../../core/tests/test_numbers.py)

### `test_reformat`

```python
def test_reformat(original, typed, expected)
```

各種格式改寫案例。

呼叫：`numbers.reformat`

### `test_rejects_non_numbers`

```python
def test_rejects_non_numbers(typed)
```

非數字拒絕。

呼叫：`numbers.parse_input`、`numbers.reformat`

### `test_find_number_covers_currency_and_unit`

```python
def test_find_number_covers_currency_and_unit()
```

範圍含貨幣與單位。

呼叫：`numbers.find_number`

## core/tests/test_ocr.py

PP-OCRv5 辨識器：繁簡照原樣讀。

原始碼：[core/tests/test_ocr.py](../../core/tests/test_ocr.py)

### `rec`

```python
def rec()
```

fixture：辨識器。

呼叫：`ppocr_onnx.PpOcrRecognizer`

### `line_image`

```python
def line_image(text: str, font: str, px: int=44) -> np.ndarray
```

畫一行影像。

### `test_recognises_line_without_script_conversion`

```python
def test_recognises_line_without_script_conversion(rec, text, font)
```

辨識且不轉換字體。

呼叫：`line_image`

### `test_char_extents_are_ordered_and_inside_image`

```python
def test_char_extents_are_ordered_and_inside_image(rec)
```

字元範圍有序且在影像內。

呼叫：`line_image`

### `test_grayscale_and_batch_match_single`

```python
def test_grayscale_and_batch_match_single(rec)
```

灰階與批次結果一致。

呼叫：`line_image`

### `test_cloud_execution_provider_is_refused`

```python
def test_cloud_execution_provider_is_refused()
```

拒絕雲端 provider。

呼叫：`ppocr_onnx.PpOcrRecognizer`

## core/tests/test_ocr_commas.py

千分位逗號還原。

原始碼：[core/tests/test_ocr_commas.py](../../core/tests/test_ocr_commas.py)

### `pipe`

```python
def pipe()
```

fixture：OCR pipeline。

呼叫：`pipeline.OcrPipeline`、`models.find_models`

### `_read`

```python
def _read(pipe, kind)
```

在指定紙面上讀測試行。

呼叫：`test_raster_phase6._paper`、`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`

### `_numbers`

```python
def _numbers(text: str) -> list[str]
```

取出數字字串。

### `test_thousands_commas_are_read`

```python
def test_thousands_commas_are_read(pipe, kind)
```

逗號讀得到。

呼叫：`_read`、`_numbers`

### `test_a_restored_comma_is_flagged`

```python
def test_a_restored_comma_is_flagged(pipe)
```

補回的逗號有標記。

呼叫：`_read`

## core/tests/test_ocr_phase3.py

OCR pipeline、繁簡旗標與 ocr.* RPC。

原始碼：[core/tests/test_ocr_phase3.py](../../core/tests/test_ocr_phase3.py)

### `cer`

```python
def cer(ref: str, hyp: str) -> float
```

字元錯誤率。

呼叫：`bench_spike_c.align`

### `scan_image`

```python
def scan_image(lines=LINES, font='SourceHanSansTC-Regular.otf', px=46, gap=40)
```

合成已知框位的掃描頁。

### `pipe`

```python
def pipe()
```

fixture：固定用 CPU 的 pipeline。

呼叫：`models.find_models`、`pipeline.OcrPipeline`

### `test_pipeline_finds_and_reads_every_line`

```python
def test_pipeline_finds_and_reads_every_line(pipe)
```

每行都找到並讀對。

呼叫：`scan_image`、`cer`、`pipeline.quad_iou`

### `_scanned_pdf`

```python
def _scanned_pdf(tmp_path, lines=LINES) -> Path
```

做掃描 PDF。

呼叫：`scan_image`

### `client`

```python
def client(tmp_path)
```

fixture：core 客戶端。

呼叫：`test_rpc.Client`

### `ok`

```python
def ok(m)
```

斷言成功。

### `test_ocr_page_and_click_on_a_scanned_pdf`

```python
def test_ocr_page_and_click_on_a_scanned_pdf(client, tmp_path)
```

整頁 OCR 與點擊。

呼叫：`ok`、`_scanned_pdf`、`cer`

### `test_click_without_page_cache_recognises_only_that_line`

```python
def test_click_without_page_cache_recognises_only_that_line(client, tmp_path)
```

無快取時點擊只讀那一行。

呼叫：`_scanned_pdf`、`ok`

### `test_cross_script_characters_are_flagged_not_converted`

```python
def test_cross_script_characters_are_flagged_not_converted(client, tmp_path)
```

異字體字只標記不轉換。

呼叫：`ok`、`_scanned_pdf`

### `test_no_ocr_on_native_pdf_text`

```python
def test_no_ocr_on_native_pdf_text(client, testset)
```

原生文字不做 OCR。

呼叫：`ok`

### `test_models_missing_is_reported`

```python
def test_models_missing_is_reported(tmp_path)
```

缺模型回報。

### `test_lexicon_fixes_misreadings_that_are_not_words_and_keeps_them_visible`

```python
def test_lexicon_fixes_misreadings_that_are_not_words_and_keeps_them_visible()
```

詞庫修正且保留可見。

呼叫：`pipeline.OcrChar`、`pipeline.apply_lexicon`

### `test_half_scale_reading_only_replaces_when_it_is_better`

```python
def test_half_scale_reading_only_replaces_when_it_is_better()
```

半尺寸讀法只在較好時取代。

呼叫：`ppocr_onnx.RecResult`、`pipeline.better_reading`

### `_reading`

```python
def _reading(text: str, starts: list[int], punct: dict[int, tuple[str, float]], frames: int=80)
```

造一個辨識結果。

呼叫：`ppocr_onnx.RecChar`、`ppocr_onnx.RecResult`

### `test_dropped_punctuation_is_restored_from_the_models_own_evidence`

```python
def test_dropped_punctuation_is_restored_from_the_models_own_evidence()
```

由模型證據補回標點。

呼叫：`pipeline.restore_punct`、`_reading`

### `test_a_dot_the_model_nearly_read_as_a_full_stop_becomes_one`

```python
def test_a_dot_the_model_nearly_read_as_a_full_stop_becomes_one()
```

近似句點的「·」改回「。」。

呼叫：`pipeline.restore_punct`、`_reading`

### `test_corrected_characters_pass_the_protocol`

```python
def test_corrected_characters_pass_the_protocol()
```

修正字元通過協定模型。

呼叫：`protocol.OcrChar`

### `test_line_boxes_hug_the_ink`

```python
def test_line_boxes_hug_the_ink()
```

行框貼合墨跡。

呼叫：`pipeline.ink_extent`、`pipeline.sub_quad`

### `_table_row`

```python
def _table_row(cells: list[tuple[str, int]], px: int=40, font: str='SourceHanSansTC-Regular.otf')
```

畫一列表格文字。

### `test_neighbouring_table_cells_are_separate_lines`

```python
def test_neighbouring_table_cells_are_separate_lines(pipe)
```

相鄰儲存格分成不同行。

呼叫：`_table_row`

### `test_word_spaces_and_spaced_out_words_stay_whole`

```python
def test_word_spaces_and_spaced_out_words_stay_whole(pipe)
```

詞間空格與寬字距詞不切開。

呼叫：`_table_row`

### `test_image_documents_are_read_at_their_own_resolution`

```python
def test_image_documents_are_read_at_their_own_resolution(tmp_path)
```

影像檔用原生解析度。

呼叫：`_table_row`、`ocr.run`、`ocr.OcrJob`

## core/tests/test_ocr_seals.py

讀印章下的文字。

原始碼：[core/tests/test_ocr_seals.py](../../core/tests/test_ocr_seals.py)

### `page`

```python
def page(color=None, shape: str='round', alpha: float=0.7) -> np.ndarray
```

合成蓋章頁。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`

### `pipe`

```python
def pipe()
```

fixture。

呼叫：`pipeline.OcrPipeline`、`models.find_models`

### `texts`

```python
def texts(lines) -> list[str]
```

取行文字。

### `test_text_under_a_seal_is_read`

```python
def test_text_under_a_seal_is_read(pipe, color, shape)
```

章下文字讀得到。

呼叫：`page`、`texts`、`seals.find`

### `test_without_the_filter_the_seal_spoils_the_line`

```python
def test_without_the_filter_the_seal_spoils_the_line(pipe)
```

不過濾時印章會干擾。

呼叫：`page`、`texts`

### `test_coloured_text_that_is_not_a_seal_is_left_alone`

```python
def test_coloured_text_that_is_not_a_seal_is_left_alone()
```

非印章的彩色字不動。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`、`seals.see_through`

### `test_the_document_is_not_changed`

```python
def test_the_document_is_not_changed(pipe)
```

文件不被修改。

呼叫：`page`

### `test_the_app_reads_through_a_seal`

```python
def test_the_app_reads_through_a_seal(tmp_path)
```

走 app 路徑也有效。

呼叫：`test_raster_phase6.write_png`、`page`、`test_rpc.Client`

## core/tests/test_page_cache.py

頁面解析快取上限。

原始碼：[core/tests/test_page_cache.py](../../core/tests/test_page_cache.py)

### `make`

```python
def make(path)
```

做多頁 PDF。

### `test_find_keeps_only_a_few_parsed_pages`

```python
def test_find_keeps_only_a_few_parsed_pages(tmp_path, monkeypatch)
```

搜尋只保留少量解析頁。

呼叫：`edit_session.EditSession`、`make`

### `test_replace_all_reaches_pages_no_longer_cached`

```python
def test_replace_all_reaches_pages_no_longer_cached(tmp_path, monkeypatch)
```

全部取代能處理已淘汰頁。

呼叫：`edit_session.EditSession`、`make`

## core/tests/test_page_glyphs.py

借用本頁字形、全形字元、取字品質、印章與彩色底。

原始碼：[core/tests/test_page_glyphs.py](../../core/tests/test_page_glyphs.py)

### `_page`

```python
def _page(cells) -> np.ndarray
```

合成多格數字頁。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`

### `test_a_digit_comes_from_the_page_when_only_the_line_was_read`

```python
def test_a_digit_comes_from_the_page_when_only_the_line_was_read(tmp_path, edited_first)
```

只 OCR 一行時仍能向本頁取字。

呼叫：`test_raster_phase6.write_png`、`_page`、`test_rpc.Client`、`test_raster_phase6.ok`、`click`

#### `test_a_digit_comes_from_the_page_when_only_the_line_was_read.click`

```python
def click(x, y)
```

在影像座標點一下（ocr.at）取回該行。

呼叫：`test_raster_phase6.ok`

### `test_a_digit_the_line_lacks_comes_from_the_page`

```python
def test_a_digit_the_line_lacks_comes_from_the_page(tmp_path)
```

本行沒有的數字取自本頁。

呼叫：`test_raster_phase6.write_png`、`_page`、`test_rpc.Client`、`test_raster_phase6.ok`

### `test_fullwidth_forms_render_with_the_halfwidth_glyph`

```python
def test_fullwidth_forms_render_with_the_halfwidth_glyph()
```

全形用半形字形渲染。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.render`

### `test_fullwidth_forms_do_not_shut_out_latin_fonts`

```python
def test_fullwidth_forms_do_not_shut_out_latin_fonts(tmp_path)
```

全形不排除拉丁字型。

呼叫：`index.FontIndex`、`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.render`、`text_renderer.composite`、`match.CharBox`、`match.match`

### `test_a_character_the_line_has_is_reused_even_when_read_uncertainly`

```python
def test_a_character_the_line_has_is_reused_even_when_read_uncertainly()
```

本行有的字即使信心低也重用。

呼叫：`page`、`text_renderer.render`、`text_renderer.RenderParams`、`text_renderer.FaceRef`、`raster_edit.apply`、`raster_edit.LineGeometry`

#### `test_a_character_the_line_has_is_reused_even_when_read_uncertainly.page`

```python
def page(t)
```

畫測試影像。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`

### `test_a_borrowed_glyph_leaves_the_neighbours_ink_behind`

```python
def test_a_borrowed_glyph_leaves_the_neighbours_ink_behind()
```

借字不帶鄰字墨跡。

呼叫：`raster_edit.donor_glyphs`、`raster_edit._donor_alpha`

### `test_a_digit_copied_along_a_level_line_stays_crisp_and_level`

```python
def test_a_digit_copied_along_a_level_line_stays_crisp_and_level()
```

水平行搬字保持清晰水平。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.render`、`text_renderer.composite`、`raster_edit.LineGeometry`、`raster_edit.apply`、`glyph`

#### `test_a_digit_copied_along_a_level_line_stays_crisp_and_level.glyph`

```python
def glyph(im, i)
```

取某字形影像。

### `test_a_digit_is_copied_whole_when_ocr_boxes_sit_half_a_character_off`

```python
def test_a_digit_is_copied_whole_when_ocr_boxes_sit_half_a_character_off(old, new)
```

OCR 框偏半字仍完整複製。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`page`、`text_renderer.render`、`raster_edit.LineGeometry`、`raster_edit.apply`

#### `test_a_digit_is_copied_whole_when_ocr_boxes_sit_half_a_character_off.page`

```python
def page(text)
```

畫測試影像。

呼叫：`text_renderer.composite`、`text_renderer.render`

### `test_new_digits_are_the_lines_own_even_when_the_font_fits`

```python
def test_new_digits_are_the_lines_own_even_when_the_font_fits()
```

字型吻合時仍優先用本行數字。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.render`、`text_renderer.composite`、`raster_edit.LineGeometry`、`raster_edit.apply`

### `test_a_donor_digit_leaves_stray_ink_above_it_behind`

```python
def test_a_donor_digit_leaves_stray_ink_above_it_behind(stray_y)
```

借字不帶上方雜墨。

呼叫：`raster_edit.donor_glyphs`

### `test_a_much_smaller_donor_is_not_blown_up`

```python
def test_a_much_smaller_donor_is_not_blown_up()
```

太小的來源不放大。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`、`raster_edit.LineGeometry`、`raster_edit.donor_glyphs`、`raster_edit.apply`

### `test_a_borrowed_glyph_of_the_wrong_height_is_not_drawn`

```python
def test_a_borrowed_glyph_of_the_wrong_height_is_not_drawn(face)
```

高度不對的借字不畫。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`、`raster_edit.LineGeometry`、`raster_edit.apply`、`height`

#### `test_a_borrowed_glyph_of_the_wrong_height_is_not_drawn.height`

```python
def height(im)
```

量字高。

### `test_a_digit_copied_from_over_a_colored_stamp_leaves_the_color_behind`

```python
def test_a_digit_copied_from_over_a_colored_stamp_leaves_the_color_behind()
```

彩章上的字複製時不帶顏色。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.render`、`text_renderer.composite`、`raster_edit.LineGeometry`、`raster_edit.apply`

### `test_colored_art_around_text_is_not_taken_for_a_stamp`

```python
def test_colored_art_around_text_is_not_taken_for_a_stamp(art)
```

彩色線與浮水印不算印章。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.render`、`text_renderer.composite`、`raster_edit.LineGeometry`、`raster_edit.apply`

### `test_clicking_a_slanted_line_reads_all_of_it`

```python
def test_clicking_a_slanted_line_reads_all_of_it(tmp_path, angle)
```

點傾斜行讀到整行。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`、`test_raster_phase6.write_png`、`test_rpc.Client`、`test_raster_phase6.ok`

### `test_print_that_is_a_sliver_of_the_crop_is_still_read_through_a_stamp`

```python
def test_print_that_is_a_sliver_of_the_crop_is_still_read_through_a_stamp()
```

裁切中佔比很小的黑字仍可讀。

呼叫：`raster_edit._ink_gray`

### `test_a_font_drawn_digit_on_a_clean_image_gets_no_grain`

```python
def test_a_font_drawn_digit_on_a_clean_image_gets_no_grain(tmp_path)
```

乾淨影像上不加顆粒。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`、`raster_edit.Ink`

## core/tests/test_phase1_core.py

協定驗證、開檔錯誤、取消、圖磚快取上限、行程生命週期。

原始碼：[core/tests/test_phase1_core.py](../../core/tests/test_phase1_core.py)

### `client`

```python
def client(tmp_path)
```

fixture。

呼叫：`test_rpc.Client`

### `_pdf`

```python
def _pdf(path: Path, pages: int=2, **save) -> Path
```

做簡單 PDF。

### `err`

```python
def err(m)
```

取錯誤碼。

### `test_every_method_has_a_handler_and_models`

```python
def test_every_method_has_a_handler_and_models()
```

每個方法都有 handler 與模型。

### `test_params_are_validated`

```python
def test_params_are_validated(client, tmp_path)
```

參數驗證。

呼叫：`err`、`_pdf`

### `test_open_reports_document_info`

```python
def test_open_reports_document_info(client, tmp_path)
```

開檔回傳資訊。

呼叫：`_pdf`

### `test_open_image`

```python
def test_open_image(client, tmp_path)
```

開影像檔。

### `test_open_errors`

```python
def test_open_errors(client, tmp_path)
```

各種開檔錯誤碼。

呼叫：`err`、`_pdf`

### `test_close_drops_queued_tiles`

```python
def test_close_drops_queued_tiles(client, tmp_path)
```

關檔丟棄排隊圖磚。

呼叫：`_pdf`、`err`

### `test_cancel_queued_tile`

```python
def test_cancel_queued_tile(client, tmp_path)
```

取消排隊中的圖磚。

呼叫：`_pdf`、`err`

### `test_content_key_progress_and_cancel`

```python
def test_content_key_progress_and_cancel(tmp_path)
```

內容雜湊的進度與取消。

呼叫：`opener.content_key`

### `_tile`

```python
def _tile(cache: TileCache, doc: str, name: str, size: int, age: float) -> Path
```

造一個指定年齡的快取檔。

### `test_tile_cache_evicts_least_recently_used`

```python
def test_tile_cache_evicts_least_recently_used(tmp_path)
```

淘汰最久未用。

呼叫：`tile_cache.TileCache`、`_tile`

### `test_tile_cache_keeps_open_documents_longest`

```python
def test_tile_cache_keeps_open_documents_longest(tmp_path)
```

開啟中文件最後淘汰。

呼叫：`tile_cache.TileCache`、`_tile`

### `test_tile_cache_background_eviction_and_tmp_sweep`

```python
def test_tile_cache_background_eviction_and_tmp_sweep(tmp_path)
```

背景淘汰與暫存清理。

呼叫：`tile_cache.TileCache`、`_tile`

### `test_worker_closes_least_recent_documents`

```python
def test_worker_closes_least_recent_documents(tmp_path)
```

worker 關閉最久未用文件。

呼叫：`_pdf`、`tiles.warm`

### `_alive`

```python
def _alive(pid: int) -> bool
```

行程是否存活。

### `_children`

```python
def _children(pid: int) -> list[int]
```

子行程清單。

### `test_render_workers_exit_when_the_core_is_killed`

```python
def test_render_workers_exit_when_the_core_is_killed(tmp_path)
```

core 被砍時 worker 跟著退出。

呼叫：`test_rpc.Client`、`_pdf`、`_children`、`_alive`

### `test_core_exits_cleanly_when_stdin_closes`

```python
def test_core_exits_cleanly_when_stdin_closes(tmp_path)
```

stdin 關閉時正常結束。

呼叫：`test_rpc.Client`、`_pdf`、`_children`、`_alive`

### `test_tile_png_is_lossless_gray_and_color`

```python
def test_tile_png_is_lossless_gray_and_color()
```

PNG 灰階與彩色無損。

呼叫：`tiles.encode_png`

## core/tests/test_picture_edit.py

原生 PDF 頁上的圖片（列印成 PDF 的網頁裡的 logo）中的文字：在圖片自己的像素上編輯，寫回它自己的影像物件，保留色彩空間、位元數與軟遮罩；不能就地修改的圖片說明原因。PDF 都在測試中產生。

原始碼：[core/tests/test_picture_edit.py](../../core/tests/test_picture_edit.py)

### `logo_png`

```python
def logo_png(text: str=LOGO_TEXT, alpha: bool=True) -> bytes
```

輔助：像網頁那樣的 logo，透明底上的彩色文字（`alpha=False` 時為白底不透明）。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`

### `web_page`

```python
def web_page(doc: pymupdf.Document, logo: bytes, rotate: int=0, text_over: bool=False, band=DARK) -> pymupdf.Page
```

輔助：一頁原生 PDF：色帶、一行原生文字和放在色帶上的 logo（可旋轉，或在 logo 上再畫一行原生文字）。

### `logo_line`

```python
def logo_line(text: str=LOGO_TEXT) -> dict
```

輔助：logo 上的一行 OCR 結果（使用者座標），供擬合前就拒絕的檢查用。

### `sha`

```python
def sha(p: Path) -> str
```

檔案雜湊。

### `ok`

```python
def ok(m)
```

確認成功並取出結果。

### `samples`

```python
def samples(doc: pymupdf.Document, xref: int) -> bytes
```

影像物件解碼後的樣本。

### `the_picture`

```python
def the_picture(doc: pymupdf.Document, pno: int=0) -> tuple[int, int]
```

輔助：頁上唯一圖片的影像物件與軟遮罩物件。

### `client`

```python
def client(tmp_path)
```

Fixture：只索引測試字型的 core。

呼叫：`test_rpc.Client`

### `_read_logo`

```python
def _read_logo(c, doc_id) -> dict
```

輔助：在 logo 上點一下（`ocr.at`）讀出那一行。

呼叫：`ok`

### `_ink`

```python
def _ink(path: Path, band) -> int
```

輔助：縮小渲染後 logo 的墨色像素數（MuPDF 分開縮放顏色與軟遮罩：留下被抹除像素的顏色時，會在這裡現出輪廓）。

### `test_a_logo_on_a_native_page_is_edited_in_its_own_image`

```python
def test_a_logo_on_a_native_page_is_edited_in_its_own_image(client, tmp_path, band, alpha)
```

深色底上的淺色字、淺色底上的深色字與不透明 logo：`ocr.at` 讀出 logo，`raster.preview`／`raster.commit` 在圖片自己的像素上改字；另存後只有那張圖片改變（檢查通過、原生文字仍在），色彩空間、位元數與軟遮罩保留，縮小顯示沒有舊字輪廓；關閉編輯後圖片逐樣本還原；專案檔重播結果相同；原檔不變。

呼叫：`web_page`、`logo_png`、`sha`、`the_picture`、`samples`、`ok`、`_read_logo`、`_ink`

### `test_light_text_on_a_dark_ground_is_told_apart`

```python
def test_light_text_on_a_dark_ground_is_told_apart()
```

`inverse.light_text` 分辨深色底上的淺色字與紙上的深色字。

呼叫：`inverse.light_text`

### `test_pictures_that_cannot_be_edited_in_place_are_refused_saying_why`

```python
def test_pictures_that_cannot_be_edited_in_place_are_refused_saying_why(client, tmp_path, case, reason)
```

同一張圖片也用在其他頁、旋轉的圖片、頁面自己畫在圖片上的文字，以及底下沒有圖片的原生文字：`raster.preview` 以 -32004 拒絕並說明原因，`raster.check` 事先給出同樣的原因。

呼叫：`logo_png`、`web_page`、`ok`、`logo_line`

### `_page_with`

```python
def _page_with(doc: pymupdf.Document, head: str, data: bytes, rect=pymupdf.Rect(100, 100, 300, 200)) -> int
```

輔助：一頁原生頁，畫一個以 `head` 與 `data` 建立的影像物件。

### `_edit_box`

```python
def _edit_box(im: raster.PageImage) -> None
```

輔助：把一塊像素塗黑（模擬一次編輯）。

### `_render`

```python
def _render(doc: pymupdf.Document) -> np.ndarray
```

輔助：以 72 dpi 渲染第一頁。

### `_write_and_check`

```python
def _write_and_check(doc, xref, keep_cs: str | None=None, keep_bpc: str | None=None)
```

輔助：找出並載入圖片，沒改時寫回的是同樣的位元組；改一塊後寫回，色彩空間與位元數不變，畫面只在那一塊改變；還原後位元組相同。

呼叫：`_render`、`raster.find_picture`、`raster.load`、`raster.write_back`、`_edit_box`、`raster.restore`

### `test_a_cmyk_picture_stays_cmyk_and_keeps_its_untouched_samples`

```python
def test_a_cmyk_picture_stays_cmyk_and_keeps_its_untouched_samples()
```

CMYK 圖片仍是 CMYK，沒改到的樣本完全相同。

呼叫：`_page_with`、`_write_and_check`、`_edit_box`、`raster.write_back`、`samples`

### `test_a_one_bit_picture_stays_one_bit`

```python
def test_a_one_bit_picture_stays_one_bit()
```

1 位元圖片（JBIG2、CCITT 或 Flate）仍是 1 位元，/Decode 只套用一次。

呼叫：`_page_with`、`_write_and_check`

### `test_a_palette_picture_is_written_in_the_colours_it_stands_for`

```python
def test_a_palette_picture_is_written_in_the_colours_it_stands_for()
```

調色盤圖片以它代表的顏色（DeviceRGB）寫回。

呼叫：`_page_with`、`_write_and_check`、`raster.load`、`_edit_box`、`raster.write_back`

### `test_a_jpeg_picture_is_written_back_losslessly`

```python
def test_a_jpeg_picture_is_written_back_losslessly()
```

JPEG 圖片無損寫回：沒改的像素完全相同。

呼叫：`_write_and_check`、`_edit_box`、`raster.write_back`

### `test_a_compressed_scan_survives_an_edit_and_its_undo`

```python
def test_a_compressed_scan_survives_an_edit_and_its_undo()
```

回歸：寫回或還原掃描頁影像時曾遺失 /Filter（MuPDF 對不壓縮的串流會刪掉它），JPEG 或 Flate 掃描頁在修改、復原或關閉編輯後變成全黑。

呼叫：`_render`、`raster.load`、`raster.write_back`、`raster.restore`

### `test_pictures_whose_form_cannot_be_kept_are_refused`

```python
def test_pictures_whose_form_cannot_be_kept_are_refused(key, value, reason)
```

色鍵遮罩、特別色與每色 16 位元的圖片以原因拒絕。

呼叫：`_page_with`、`raster.find_picture`

## core/tests/test_raster_phase6.py

影像與掃描 PDF 的文字編輯。

原始碼：[core/tests/test_raster_phase6.py](../../core/tests/test_raster_phase6.py)

### `scene`

```python
def scene(texture: float=0.0, neighbour: str | None=None, seed: int=0, blob: float=3) -> np.ndarray
```

合成掃描影像（漸層、顆粒、表格線、可加紋理）。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.composite`、`text_renderer.render`

### `write_png`

```python
def write_png(path: Path, img: np.ndarray) -> Path
```

寫 300 dpi PNG。

### `as_scanned_pdf`

```python
def as_scanned_pdf(png: Path, out: Path) -> Path
```

包成掃描 PDF。

### `sha`

```python
def sha(p: Path) -> str
```

檔案雜湊。

### `client`

```python
def client(tmp_path)
```

fixture。

呼叫：`test_rpc.Client`

### `ok`

```python
def ok(m)
```

斷言成功。

### `ocr_line`

```python
def ocr_line(c, doc)
```

取最長 OCR 行。

呼叫：`ok`

### `norm`

```python
def norm(t: str) -> str
```

去空白。

### `test_edit_image_text_end_to_end`

```python
def test_edit_image_text_end_to_end(client, tmp_path, kind)
```

影像改字端到端。

呼叫：`write_png`、`scene`、`as_scanned_pdf`、`sha`、`ok`、`ocr_line`、`norm`

### `_apply_scene`

```python
def _apply_scene(rotation: float, new_text: str, span: bool=True)
```

直接呼叫 `raster_edit.apply` 的場景與理想結果。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.render`、`text_renderer.composite`、`pen`、`raster_edit.apply`、`raster_edit.LineGeometry`

#### `_apply_scene.pen`

```python
def pen(d)
```

傾斜基線座標。

### `test_only_the_changed_characters_are_redrawn`

```python
def test_only_the_changed_characters_are_redrawn(rotation)
```

只重畫變更字元。

呼叫：`_apply_scene`、`centroid_y`

#### `test_only_the_changed_characters_are_redrawn.centroid_y`

```python
def centroid_y(x)
```

墨重心高度。

### `test_saved_png_has_the_edit_and_keeps_resolution`

```python
def test_saved_png_has_the_edit_and_keeps_resolution(client, tmp_path)
```

存出 PNG 含編輯且解析度不變。

呼叫：`write_png`、`scene`、`ok`、`ocr_line`

### `test_blotchy_background_is_repaired`

```python
def test_blotchy_background_is_repaired(client, tmp_path)
```

斑駁背景可修補。

呼叫：`write_png`、`scene`、`ok`、`ocr_line`

### `test_dark_blotches_are_refused`

```python
def test_dark_blotches_are_refused(client, tmp_path)
```

太深斑塊拒絕。

呼叫：`write_png`、`scene`、`ok`、`ocr_line`

### `test_overflow_into_the_next_column_is_reported`

```python
def test_overflow_into_the_next_column_is_reported(client, tmp_path)
```

超出到下一欄回報。

呼叫：`write_png`、`scene`、`ok`

### `test_raster_edits_round_trip_through_a_project`

```python
def test_raster_edits_round_trip_through_a_project(client, tmp_path)
```

影像編輯經專案檔重播。

呼叫：`write_png`、`scene`、`ok`、`ocr_line`

### `test_font_match_on_a_ruled_scan_finds_the_font`

```python
def test_font_match_on_a_ruled_scan_finds_the_font(tmp_path)
```

有表格線的掃描仍找到字型。

呼叫：`scene`、`pipeline.OcrPipeline`、`models.find_models`、`match.CharBox`、`match._snap_to_gaps`、`match._binarize`、`index.FontIndex`、`match.match`

### `_paper`

```python
def _paper(kind: str, H: int=300, W: int=1500) -> np.ndarray
```

合成各種紙面。

### `test_textured_paper_is_repaired`

```python
def test_textured_paper_is_repaired(kind, ok_)
```

紋理紙修補。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`_paper`、`text_renderer.render`、`text_renderer.composite`、`raster_edit.apply`、`raster_edit.LineGeometry`

### `test_text_under_a_seal_is_not_changed`

```python
def test_text_under_a_seal_is_not_changed(over_number)
```

章下要改的字拒絕。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.render`、`text_renderer.composite`、`raster_edit.apply`、`raster_edit.LineGeometry`

### `_red_text`

```python
def _red_text(frame)
```

合成紅字與各種框。

### `test_only_stamp_shaped_frames_make_red_text_a_seal`

```python
def test_only_stamp_shaped_frames_make_red_text_a_seal(frame, sealed)
```

只有印章形狀的框才算印章。

呼叫：`_red_text`、`seals.seal_content`

### `test_a_seals_own_text_is_known_and_not_edited`

```python
def test_a_seals_own_text_is_known_and_not_edited()
```

印章本身文字不編輯。

呼叫：`_red_text`、`seals.seal_content`、`raster_edit.LineGeometry`、`text_renderer.RenderParams`、`text_renderer.FaceRef`、`raster_edit.apply`

## core/tests/test_raster_replay_cache.py

重播快取、預覽中途取消、草稿不影響存檔。

原始碼：[core/tests/test_raster_replay_cache.py](../../core/tests/test_raster_replay_cache.py)

### `_page`

```python
def _page(kind: str='fibres') -> np.ndarray
```

合成紋理紙頁。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`test_raster_phase6._paper`、`text_renderer.composite`、`text_renderer.render`

### `_edits`

```python
def _edits(c, doc)
```

依 OCR 結果產生編輯。

呼叫：`test_raster_phase6.ok`

### `test_cached_replay_gives_the_same_image_as_a_fresh_one`

```python
def test_cached_replay_gives_the_same_image_as_a_fresh_one(client, tmp_path)
```

快取重播與重新計算相同。

呼叫：`test_raster_phase6.write_png`、`_page`、`test_raster_phase6.ok`、`_edits`、`test_rpc.Client`

### `_line`

```python
def _line(kind: str)
```

合成一行與幾何。

呼叫：`text_renderer.RenderParams`、`text_renderer.FaceRef`、`text_renderer.render`、`text_renderer.composite`、`test_raster_phase6._paper`、`raster_edit.LineGeometry`

### `test_a_cancelled_preview_stops_part_way`

```python
def test_a_cancelled_preview_stops_part_way()
```

取消的預覽中途停止。

呼叫：`_line`、`interrupt.scope`、`raster_edit.apply`

### `test_draft_gives_the_same_verdict`

```python
def test_draft_gives_the_same_verdict(kind)
```

草稿與全品質判定一致。

呼叫：`_line`、`raster_edit.apply`、`interrupt.scope`

## core/tests/test_release_tools.py

發佈工具。

原始碼：[core/tests/test_release_tools.py](../../core/tests/test_release_tools.py)

### `test_license_policy_follows_the_agpl_compatibility_table`

```python
def test_license_policy_follows_the_agpl_compatibility_table(expr, ok)
```

授權判定符合相容表。

呼叫：`license_audit.spdx_ok`

### `test_audit_needs_a_reason_to_accept_unknown_licenses`

```python
def test_audit_needs_a_reason_to_accept_unknown_licenses()
```

未知授權需寫理由。

呼叫：`license_audit.audit`

### `test_update_manifest_merges_platforms_of_one_version`

```python
def test_update_manifest_merges_platforms_of_one_version()
```

更新清單合併同版本平台。

呼叫：`updater_manifest.add`

### `test_every_component_has_the_same_version`

```python
def test_every_component_has_the_same_version()
```

各處版本一致。

呼叫：`version.read`

## core/tests/test_render_phase5.py

文字渲染、反向渲染、版面、重排名。

原始碼：[core/tests/test_render_phase5.py](../../core/tests/test_render_phase5.py)

### `face`

```python
def face(p=SANS)
```

測試字型參照。

呼叫：`text_renderer.FaceRef`

### `test_rendering_is_deterministic_and_scales`

```python
def test_rendering_is_deterministic_and_scales()
```

渲染可重現且隨字級縮放。

呼叫：`text_renderer.RenderParams`、`face`、`text_renderer.render`

### `test_rotation_and_blur_keep_the_ink`

```python
def test_rotation_and_blur_keep_the_ink()
```

旋轉與模糊保留墨量。

呼叫：`text_renderer.RenderParams`、`face`、`text_renderer.render`

### `_scene`

```python
def _scene(truth: RenderParams, at=(30.3, 72.6), noise=4.0, seed=1)
```

合成有雜訊的行。

呼叫：`text_renderer.render`、`text_renderer.composite`

### `test_inverse_rendering_recovers_the_parameters`

```python
def test_inverse_rendering_recovers_the_parameters(truth)
```

反向渲染找回參數。

呼叫：`_scene`、`inverse.fit`

### `test_level4_rerank_prefers_the_true_font`

```python
def test_level4_rerank_prefers_the_true_font(tmp_path)
```

重排名選中真字型。

呼叫：`index.FontIndex`、`_scene`、`text_renderer.RenderParams`、`face`、`inverse.rerank`

### `test_rerank_keeps_a_blurred_ming_face`

```python
def test_rerank_keeps_a_blurred_ming_face(tmp_path)
```

模糊明體不被黑體取代。

呼叫：`index.FontIndex`、`_scene`、`text_renderer.RenderParams`、`face`、`inverse.rerank`

### `test_rotation_ignores_centred_punctuation`

```python
def test_rotation_ignores_centred_punctuation()
```

量旋轉忽略置中標點。

呼叫：`text_renderer.RenderParams`、`face`、`text_renderer.render`、`text_renderer.composite`、`inverse.measure`

### `test_layout_modes`

```python
def test_layout_modes()
```

各版面模式。

呼叫：`text_renderer.RenderParams`、`face`、`layout.place`、`text_renderer.render`

### `test_render_fit_rpc_reproduces_a_scanned_line`

```python
def test_render_fit_rpc_reproduces_a_scanned_line(tmp_path)
```

render.fit RPC 重現掃描行。

呼叫：`test_rpc.Client`、`test_ocr_phase3._scanned_pdf`

### `test_tilted_long_line_starts_from_the_right_size`

```python
def test_tilted_long_line_starts_from_the_right_size()
```

傾斜長行初始字級正確。

呼叫：`text_renderer.RenderParams`、`face`、`text_renderer.render`、`text_renderer.composite`、`inverse.measure`、`inverse._line_extent`、`inverse._extent_per_em`

## core/tests/test_rpc.py

sidecar 的 JSON-RPC 與不阻塞派送。

原始碼：[core/tests/test_rpc.py](../../core/tests/test_rpc.py)

### `class Client`

測試用 RPC 客戶端。

#### `Client.__init__`

```python
def __init__(self, cache_dir: Path, extra_env: dict | None=None)
```

啟動 core。

呼叫：`self._read`、`self._read_log`

#### `Client._read_log`

```python
def _read_log(self)
```

持續讀 stderr。

#### `Client._read`

```python
def _read(self)
```

讀回覆。

#### `Client.send`

```python
def send(self, method, **params) -> int
```

送請求。

#### `Client.wait`

```python
def wait(self, pred, timeout=30)
```

等符合條件的訊息。

#### `Client.call`

```python
def call(self, method, timeout=30, **params)
```

送出並等回覆。

呼叫：`self.send`、`self.wait`

#### `Client.close`

```python
def close(self)
```

關閉。

### `client`

```python
def client(tmp_path)
```

fixture。

呼叫：`Client`

### `pdf`

```python
def pdf(testset)
```

fixture：測試 PDF 路徑。

### `test_ping_and_errors`

```python
def test_ping_and_errors(client)
```

ping 與錯誤碼。

### `test_open_and_render_tile_to_cache_file`

```python
def test_open_and_render_tile_to_cache_file(client, pdf)
```

開檔並渲染圖磚到快取。

### `test_dispatch_stays_responsive_while_rendering`

```python
def test_dispatch_stays_responsive_while_rendering(client, pdf)
```

渲染中派送仍回應。

### `test_tiles_for_pages_scrolled_away_are_dropped`

```python
def test_tiles_for_pages_scrolled_away_are_dropped(client, pdf)
```

捲走頁面的圖磚丟棄。

### `test_stdout_carries_only_json`

```python
def test_stdout_carries_only_json(client, pdf)
```

stdout 只有 JSON。

## core/tests/test_script.py

繁簡判定。

原始碼：[core/tests/test_script.py](../../core/tests/test_script.py)

### `test_script_specific_and_neutral_characters`

```python
def test_script_specific_and_neutral_characters()
```

專用字與中性字。

呼叫：`script.char_script`、`script.counterparts`

### `test_detect_needs_evidence_and_dominance`

```python
def test_detect_needs_evidence_and_dominance()
```

判定需足夠證據。

呼叫：`script.detect`

### `test_flags_only_the_other_script`

```python
def test_flags_only_the_other_script()
```

只標另一字體。

呼叫：`script.other_script_chars`

### `test_mixed_line_is_flagged_even_without_a_document_script`

```python
def test_mixed_line_is_flagged_even_without_a_document_script()
```

混用行即使無文件字體也標記。

呼叫：`script.detect`、`script.suspect_chars`、`script.other_script_chars`

## core/tests/test_search_phase7.py

搜尋、批次取代、CLI。

原始碼：[core/tests/test_search_phase7.py](../../core/tests/test_search_phase7.py)

### `test_normalisation_is_one_to_one_and_matching_only`

```python
def test_normalisation_is_one_to_one_and_matching_only()
```

正規化一對一且僅用於比對。

呼叫：`normalize.for_matching`

### `sess`

```python
def sess(request, testset, tmp_path)
```

fixture。

呼叫：`edit_session.EditSession`

### `test_find_across_pages_case_insensitive`

```python
def test_find_across_pages_case_insensitive(sess)
```

跨頁不分大小寫。

### `test_replace_all_previews_then_applies_as_one_undo_step`

```python
def test_replace_all_previews_then_applies_as_one_undo_step(sess, tmp_path)
```

全部取代為一個復原步驟。

### `test_several_matches_in_one_operator`

```python
def test_several_matches_in_one_operator(sess)
```

同運算子多筆命中。

### `test_missing_glyph_matches_are_reported_not_applied`

```python
def test_missing_glyph_matches_are_reported_not_applied(testset, tmp_path)
```

缺字的命中回報不套用。

呼叫：`edit_session.EditSession`

### `run_cli`

```python
def run_cli(*args)
```

執行 CLI。

### `test_cli_find_and_replace`

```python
def test_cli_find_and_replace(testset, tmp_path)
```

CLI 搜尋取代。

呼叫：`run_cli`

### `test_cli_reports_skipped_matches`

```python
def test_cli_reports_skipped_matches(testset, tmp_path)
```

CLI 回報略過項。

呼叫：`run_cli`

### `test_find_and_replace_over_rpc`

```python
def test_find_and_replace_over_rpc(testset, tmp_path)
```

RPC 搜尋取代。

呼叫：`test_rpc.Client`

## core/tests/test_search_regex.py

規則運算式搜尋、逐處取代、命令列批次。

原始碼：[core/tests/test_search_regex.py](../../core/tests/test_search_regex.py)

### `_expand`

```python
def _expand(pattern, template, original, case_sensitive=True)
```

輔助：展開第一處符合的範本。

呼叫：`pattern.compile_pattern`、`normalize.for_matching`、`pattern.expand`

### `test_groups_come_from_the_original_text`

```python
def test_groups_come_from_the_original_text()
```

群組取自原始文字（全形數字維持全形）。

呼叫：`_expand`

### `test_full_width_pattern_characters_are_literals`

```python
def test_full_width_pattern_characters_are_literals()
```

樣式中的全形括號是字面字元，不是群組。

呼叫：`pattern.compile_pattern`、`normalize.for_matching`

### `test_case_is_handled_by_the_flag`

```python
def test_case_is_handled_by_the_flag()
```

大小寫由 IGNORECASE 旗標處理。

呼叫：`pattern.compile_pattern`

### `test_bad_patterns_and_templates_are_refused`

```python
def test_bad_patterns_and_templates_are_refused(pattern, template)
```

無效的樣式與範本丟出 PatternError。

呼叫：`pattern.compile_pattern`、`pattern.check_template`

### `sess`

```python
def sess(request, testset, tmp_path)
```

測試夾具。

呼叫：`edit_session.EditSession`

### `test_regex_find_and_per_match_replace`

```python
def test_regex_find_and_per_match_replace(sess)
```

以群組範本做規則運算式搜尋，逐處取代並併成一個復原步驟。

### `test_regex_without_replacement_and_empty_matches`

```python
def test_regex_without_replacement_and_empty_matches(sess)
```

沒有範本時沒有取代文字；略過長度為零的符合。

### `test_invalid_regex_and_mismatched_texts_are_refused`

```python
def test_invalid_regex_and_mismatched_texts_are_refused(sess)
```

無效樣式與數量不符的 texts 會被拒絕。

### `run_cli`

```python
def run_cli(*args)
```

以子行程執行命令列。

### `test_cli_regex_find_and_edit`

```python
def test_cli_regex_find_and_edit(testset, tmp_path)
```

`--regex` 的 `find` 與 `edit`；無效樣式結束碼為 1。

呼叫：`run_cli`

### `test_cli_batch_over_a_folder`

```python
def test_cli_batch_over_a_folder(testset, tmp_path)
```

資料夾批次以原檔名寫出每個 PDF，絕不寫回原檔，並拒絕重複的檔名。

呼叫：`run_cli`

### `test_cli_batch_reports_files_without_a_match`

```python
def test_cli_batch_reports_files_without_a_match(testset, tmp_path)
```

找不到的檔案使結束碼為 2。

呼叫：`run_cli`

### `test_cli_batch_refuses_names_differing_only_in_case`

```python
def test_cli_batch_refuses_names_differing_only_in_case(testset, tmp_path)
```

只差大小寫的輸入檔名視為衝突而拒絕，什麼都不寫。

呼叫：`run_cli`

### `test_cli_batch_names_outputs_after_links_not_targets`

```python
def test_cli_batch_names_outputs_after_links_not_targets(testset, tmp_path)
```

符號連結的輸出用連結本身的名稱，不是目標的。

呼叫：`run_cli`

### `test_cli_output_into_an_existing_folder`

```python
def test_cli_output_into_an_existing_folder(testset, tmp_path)
```

單一檔案時，`-o` 指向已存在的資料夾，副本以輸入的檔名寫進其中。

呼叫：`run_cli`

### `test_cli_checks_the_pattern_before_any_file`

```python
def test_cli_checks_the_pattern_before_any_file(testset, tmp_path)
```

無效的樣式在開啟任何檔案（包括影像）之前回報一次，什麼都不寫。

呼叫：`run_cli`

### `test_escaped_full_width_characters_are_literals`

```python
def test_escaped_full_width_characters_are_literals()
```

跳脫的全形括號也是字面字元；跳脫的反斜線仍是反斜線。

呼叫：`pattern.compile_pattern`

### `test_a_runaway_pattern_times_out_instead_of_freezing`

```python
def test_a_runaway_pattern_times_out_instead_of_freezing()
```

災難性回溯的樣式會逾時，下一次搜尋換新的 worker，取消的搜尋會停止。不需要測試字型，所以在 Windows 執行器上也會跑。

呼叫：`regex_worker.search`

### `helv_sess`

```python
def helv_sess(tmp_path)
```

用內建字型做成單頁 PDF 的工作階段。

呼叫：`EditSession`

### `test_a_session_regex_search_runs_in_the_worker`

```python
def test_a_session_regex_search_runs_in_the_worker(helv_sess, monkeypatch)
```

工作階段的規則運算式搜尋（含逐處取代）經由 worker 執行；失控的樣式會以訊息拒絕，之後仍能繼續搜尋。不需要測試字型。

呼叫：`EditSession.find`

### `test_regex_over_rpc`

```python
def test_regex_over_rpc(testset, tmp_path)
```

經 JSON-RPC 做規則運算式搜尋與逐處取代；無效樣式回傳錯誤。

呼叫：`test_rpc.Client`

## core/tests/test_searchable_scan.py

可搜尋掃描頁（整頁影像上疊隱形 OCR 文字層）：命令列與 App 的尋找／取代不再只改隱形文字；點那一行改影像時隱形文字跟著改。

原始碼：[core/tests/test_searchable_scan.py](../../core/tests/test_searchable_scan.py)

### `searchable_scan`

```python
def searchable_scan(tmp_path: Path, visible: str='', name: str='searchable.pdf') -> Path
```

輔助：整頁影像上疊同樣兩行的隱形文字（描繪模式 3）；給 `visible` 時下方再畫一行看得見的字（混合頁）。

### `hidden_only`

```python
def hidden_only(tmp_path: Path) -> Path
```

輔助：底下沒有影像的隱形文字。

### `test_a_searchable_scan_counts_as_a_scan`

```python
def test_a_searchable_scan_counts_as_a_scan(tmp_path)
```

可搜尋掃描頁算掃描頁（`page_is_scan`、`reglyph info`）；有畫出來的字或沒有影像時不算。

### `test_cli_refuses_to_edit_only_the_hidden_text`

```python
def test_cli_refuses_to_edit_only_the_hidden_text(tmp_path)
```

`reglyph edit` 不只改隱形文字：該處 `unsupported` 並附原因，結束碼 2，不寫出檔案。

### `test_cli_still_edits_invisible_text_with_no_image_under_it`

```python
def test_cli_still_edits_invisible_text_with_no_image_under_it(tmp_path)
```

底下沒有影像的隱形文字照常修改。

### `test_cli_edits_drawn_text_beside_a_searchable_scan`

```python
def test_cli_edits_drawn_text_beside_a_searchable_scan(tmp_path)
```

混合頁：看得見的字照常修改，影像上的隱形文字以 `HIDDEN_ON_MIXED` 拒絕。

### `test_the_changed_words_of_a_line`

```python
def test_the_changed_words_of_a_line(old, new, want)
```

`_changed_words` 把改動擴大到整個詞（含插入、刪除、相同時回傳 None）。

### `test_the_hidden_text_over_the_edited_line_is_found`

```python
def test_the_hidden_text_over_the_edited_line_is_found(tmp_path)
```

`_text_layer_edit` 在改的那一行上找到隱形文字；別行讀法不同時說明，沒有文字層時不說明。

### `test_the_hidden_text_follows_when_the_reading_has_no_spaces`

```python
def test_the_hidden_text_follows_when_the_reading_has_no_spaces(tmp_path, read, new, want_old, want_new, result)
```

OCR 讀法沒有文字層的空格時，文字層仍跟著改：只換不同的字，保留文字層自己的空格；只增加或只刪除字時連同旁邊一個字。

### `test_only_spaces_changed_leaves_the_layer_alone`

```python
def test_only_spaces_changed_leaves_the_layer_alone(tmp_path)
```

只改了空格時不動文字層。

### `test_a_layer_that_splits_the_words_is_reported`

```python
def test_a_layer_that_splits_the_words_is_reported(tmp_path)
```

文字層把要改的詞拆在兩個運算子時，不改並說明。

### `test_app_treats_a_searchable_scan_as_an_image`

```python
def test_app_treats_a_searchable_scan_as_an_image(client, tmp_path)
```

RPC：`page.kind` 為掃描、搜尋仍找得到但標為不可編輯、`edit.select` 不回傳選取、全部取代／提交／預覽都拒絕且不留紀錄。

### `test_app_explains_hidden_text_on_a_page_that_also_has_drawn_text`

```python
def test_app_explains_hidden_text_on_a_page_that_also_has_drawn_text(client, tmp_path)
```

RPC 混合頁：點隱形文字得到唯讀選取與原因，看得見的字可編輯。

### `test_editing_the_image_keeps_the_hidden_text_in_step`

```python
def test_editing_the_image_keeps_the_hidden_text_in_step(tmp_path)
```

RPC 端到端（需 OCR 模型與測試字型）：`ocr.at` 讀出該行、`raster.commit` 改影像，隱形文字跟著改且仍隱形；另存的檔案通過檢查，復原兩者一起還原。

## core/tests/test_send_behind.py

把蓋住文字的繪圖移到文字後面：zorder 模組的各種情況（以手寫內容串流與內建字型建頁，不需測試字型）、工作階段的編輯流程與 RPC。

原始碼：[core/tests/test_send_behind.py](../../core/tests/test_send_behind.py)

### `photo`

```python
def photo(w=60, h=20)
```

產生一張不透明的彩色測試影像。

### `page_with`

```python
def page_with(stream: bytes, *, rotate=0, extra=None, forms=None)
```

用手寫的內容串流建一頁（內建字型、一張影像、可加表單與其他資源）。

呼叫：`photo`

### `res`

```python
def res(d, p)
```

頁面資源字典的 xref。

### `add_gs`

```python
def add_gs(d, p)
```

加一個半透明的 ExtGState。

呼叫：`res`

### `add_multiply`

```python
def add_multiply(d, p)
```

加一個混合模式為 Multiply 的 ExtGState。

呼叫：`res`

### `add_oc`

```python
def add_oc(d, p)
```

加一個選用內容群組（圖層）。

呼叫：`res`

### `add_mask`

```python
def add_mask(d, p)
```

加一張遮罩影像（以填色繪製）。

呼叫：`res`

### `add_form`

```python
def add_form(d, p)
```

用 show_pdf_page 加一個包著影像的表單。

呼叫：`photo`

### `render`

```python
def render(d, pno=0, dpi=96)
```

渲染一頁成像素陣列。

### `move_all`

```python
def move_all(doc, pno=0, limit=20)
```

一次一個，搬動所有可搬的 cover（每次重新分析頁面）。

呼叫：`zorder.find_covers`、`zorder.send_behind`

### `test_send_behind_case`

```python
def test_send_behind_case(case)
```

每個情況：搬動後讀回的頁面與手寫的預期結果逐像素相同、字相同、不再有 cover；不該搬的沒有 cover，該拒絕的有原因。

呼叫：`page_with`、`zorder.find_covers`、`move_all`、`render`

### `test_a_cover_names_the_text_it_hides_and_its_colour`

```python
def test_a_cover_names_the_text_it_hides_and_its_colour()
```

cover 說出被蓋住的字、種類與填色。

呼叫：`zorder.find_covers`、`page_with`

### `test_a_target_still_names_its_drawing_after_another_move`

```python
def test_a_target_still_names_its_drawing_after_another_move()
```

另一次搬動之後，目標仍指得到原本的繪圖；已搬過或改過的目標回 conflict。

呼叫：`zorder.find_covers`、`zorder.send_behind`

### `test_a_form_other_pages_draw_is_not_changed`

```python
def test_a_form_other_pages_draw_is_not_changed()
```

其他頁也畫的表單不會被改（拒絕並說明）。

呼叫：`page_with`、`zorder.find_covers`、`zorder.send_behind`

### `test_keep_is_told_each_stream_before_it_changes`

```python
def test_keep_is_told_each_stream_before_it_changes()
```

寫入前會用原本的位元組呼叫 keep。

呼叫：`page_with`、`zorder.find_covers`、`zorder.send_behind`

### `boxed`

```python
def boxed(tmp_path)
```

工作階段：一頁的金額被之後畫的白色方塊蓋住（字型已嵌入，可編輯）。

呼叫：`EditSession`

### `_user`

```python
def _user(s, x, y)
```

MuPDF 頁面座標轉成使用者空間。

### `_visible_text`

```python
def _visible_text(path_or_doc, clip=pymupdf.Rect(70, 100, 300, 128)) -> int
```

方塊範圍內的深色像素數；方塊蓋住字時為零。

### `test_session_lists_moves_previews_and_undoes`

```python
def test_session_lists_moves_previews_and_undoes(boxed, tmp_path)
```

工作階段列出 cover、預覽不保留、搬動成為一筆編輯，可復原、重做、關閉。

呼叫：`_user`、`_visible_text`

### `test_a_text_edit_and_a_move_on_one_page_replay_together`

```python
def test_a_text_edit_and_a_move_on_one_page_replay_together(boxed, tmp_path)
```

同一頁的文字編輯與搬動一起重播；復原文字編輯時搬動保留。

呼叫：`_user`、`_visible_text`

### `test_a_saved_copy_shows_the_text_and_passes_the_check`

```python
def test_a_saved_copy_shows_the_text_and_passes_the_check(boxed, tmp_path)
```

另存的檔案看得到字，並通過存檔後的檢查。

呼叫：`_user`、`_visible_text`

### `test_a_project_keeps_the_move`

```python
def test_a_project_keeps_the_move(boxed, tmp_path)
```

專案檔保留搬動，重新開啟後重播成功。

呼叫：`_user`、`_visible_text`、`EditSession.read_project`

### `test_a_bad_target_is_refused`

```python
def test_a_bad_target_is_refused(boxed)
```

壞掉的目標被拒絕或回 conflict。

### `test_send_behind_over_rpc`

```python
def test_send_behind_over_rpc(tmp_path)
```

介面走的流程：點選被蓋住的字列出 cover、預覽、搬動、歷史紀錄。

呼叫：`Client`

### `annotated`

```python
def annotated(kind='square', *, rotate=0, clip=False)
```

金額被註解蓋住的頁面：方形、文字方塊、螢光筆、半透明、鎖定或隱藏的註解；可旋轉頁面，或像 Word 一樣把內容包在頁面裁切裡。

### `_changed_outside`

```python
def _changed_outside(before, after, rects, dpi=96) -> int
```

在給定的框（MuPDF 頁面空間）之外改變的像素數；確定確實有改變。

### `test_an_annotation_hiding_text_is_drawn_into_the_page_behind_it`

```python
def test_an_annotation_hiding_text_is_drawn_into_the_page_behind_it(kind)
```

蓋住文字的方形與文字方塊註解：列出種類、顏色與附註；搬動後註解仍在但被隱藏（先告知 `keep_key`），讀回的頁面除了露出的字以外完全相同，不再有 cover。

呼叫：`annotated`、`render`、`zorder.find_covers`、`zorder.send_behind`、`_changed_outside`

### `test_an_annotation_moves_on_a_turned_or_clipped_page`

```python
def test_an_annotation_moves_on_a_turned_or_clipped_page(setup)
```

旋轉的頁面與內容包在頁面裁切裡的頁面，註解也能移到文字後面，字露出來。

呼叫：`annotated`、`zorder.find_covers`、`zorder.send_behind`、`text_pixels`

#### `test_an_annotation_moves_on_a_turned_or_clipped_page.text_pixels`

```python
def text_pixels()
```

黑色或灰色的像素數（不算黃色填色與藍色邊框）。

呼叫：`render`

### `test_an_annotation_that_lets_the_text_show_hides_nothing`

```python
def test_an_annotation_that_lets_the_text_show_hides_nothing(kind)
```

螢光筆（Multiply）、半透明與隱藏的註解不算蓋住。

呼叫：`zorder.find_covers`、`annotated`

### `test_a_locked_annotation_is_listed_but_not_moved`

```python
def test_a_locked_annotation_is_listed_but_not_moved()
```

鎖定的註解會列出原因，不會被搬動。

呼叫：`annotated`、`zorder.find_covers`、`zorder.send_behind`

### `test_a_page_with_an_annotation_drawn_into_it_can_still_be_edited`

```python
def test_a_page_with_an_annotation_drawn_into_it_can_still_be_edited(tmp_path)
```

工作階段：文字方塊註解移到文字後面（預覽不留痕跡），之後頁面上的字仍能編輯（註解自己的字不算頁面文字）；存檔通過檢查，復原把註解的旗標還原，專案檔重播得到相同結果。

呼叫：`EditSession`、`_visible_text`、`_user`、`EditSession.read_project`

### `run_cli`

```python
def run_cli(*args)
```

以子行程執行命令列。

### `three_covers`

```python
def three_covers(tmp_path)
```

白色色塊、粗黑線與註解各蓋住一行字的 PDF。

### `test_cli_lists_what_hides_text`

```python
def test_cli_lists_what_hides_text(three_covers)
```

`covers` 依序列出色塊、線條與註解及被蓋住的字；頁碼超出範圍是錯誤。

呼叫：`run_cli`

### `test_cli_sends_the_chosen_drawings_behind_their_text`

```python
def test_cli_sends_the_chosen_drawings_behind_their_text(three_covers, tmp_path)
```

`send-behind`：依文字（忽略空白）搬一個並通過檢查；`--all --kind` 只搬指定種類；`--dry-run` 不寫檔；沒找到結束碼 2；不能覆寫原檔；`--text` 與 `--all` 必須擇一。

呼叫：`run_cli`、`EditSession`

## core/tests/test_verify_saved.py

檢查另存的檔案（session.verify、edit --verify、compare）。

原始碼：[core/tests/test_verify_saved.py](../../core/tests/test_verify_saved.py)

### `edited`

```python
def edited(request, testset, tmp_path)
```

測試夾具：把每個「Price」取代後另存。

呼叫：`edit_session.EditSession`

### `test_a_clean_save_passes`

```python
def test_a_clean_save_passes(edited)
```

正常另存通過檢查。

### `test_a_change_outside_the_edits_is_found`

```python
def test_a_change_outside_the_edits_is_found(edited, tmp_path)
```

修改以外畫上的記號會被找到，位置以使用者空間座標回報。

### `test_text_that_did_not_change_is_found`

```python
def test_text_that_did_not_change_is_found(edited)
```

未修改的副本：舊文字仍在、新文字找不到。

### `test_a_band_is_its_area_with_a_margin`

```python
def test_a_band_is_its_area_with_a_margin()
```

修改區域加上邊距後的範圍：上下各四分之一行高、左右各半個行高，至少 2 pt。

呼叫：`verify.Band`

### `_price_rect`

```python
def _price_rect(path)
```

輔助：第一頁「Price」所在的位置。

### `test_changes_near_an_edit_are_still_found`

```python
def test_changes_near_an_edit_are_still_found(edited, tmp_path, where)
```

只有修改本身的區域預期會改變：穿過該行的直條、同一行更右邊的記號與淺色方塊都會被找到。

呼叫：`_price_rect`

### `test_the_check_uses_the_edits_of_the_save`

```python
def test_the_check_uses_the_edits_of_the_save(edited)
```

另存之後再復原，不會讓另存的副本看起來有錯。

### `test_no_edits_is_reported_as_such`

```python
def test_no_edits_is_reported_as_such(testset, tmp_path)
```

沒有修改就另存的副本通過檢查，據以檢查的修改數為 0。

呼叫：`edit_session.EditSession`

### `test_an_unreadable_copy_is_unchecked_not_mismatched`

```python
def test_an_unreadable_copy_is_unchecked_not_mismatched(testset, tmp_path)
```

讀不了的副本回報為未檢查，而不是不相符。

呼叫：`verify.compare`

### `test_compare_refuses_another_page_count`

```python
def test_compare_refuses_another_page_count(testset, tmp_path)
```

頁數不同時不比對。

呼叫：`verify.compare`

### `run_cli`

```python
def run_cli(*args)
```

以子行程執行命令列。

### `test_cli_edit_verify_and_compare`

```python
def test_cli_edit_verify_and_compare(testset, tmp_path)
```

命令列的 `edit --verify` 與 `compare`。

呼叫：`run_cli`

### `test_verify_an_edited_image_over_rpc`

```python
def test_verify_an_edited_image_over_rpc(tmp_path)
```

影像修改另存為 PNG、JPEG、PDF 與 WebP 後，經 JSON-RPC 檢查通過。

呼叫：`test_rpc.Client`

## core/tests/test_session_safety.py

編輯安全：同檔副本、關閉等待、RPC 不可覆寫文件。

原始碼：[core/tests/test_session_safety.py](../../core/tests/test_session_safety.py)

### `client`

```python
def client(tmp_path)
```

fixture。

呼叫：`test_rpc.Client`

### `_edit`

```python
def _edit(c, doc, ann, text)
```

做一次編輯。

呼叫：`conftest.char_point`、`test_edit_rpc.ok`

### `test_a_copy_of_the_same_file_is_a_document_of_its_own`

```python
def test_a_copy_of_the_same_file_is_a_document_of_its_own(client, testset, tmp_path)
```

同內容副本是獨立文件。

呼叫：`test_edit_rpc.ok`、`_edit`

### `test_closing_waits_for_work_in_progress_then_refuses`

```python
def test_closing_waits_for_work_in_progress_then_refuses(testset, tmp_path)
```

關閉等工作完成後拒絕新操作。

呼叫：`edit_session.EditSession`、`busy`

#### `test_closing_waits_for_work_in_progress_then_refuses.busy`

```python
def busy()
```

持有文件的模擬工作。

### `test_bench_report_never_overwrites_a_document`

```python
def test_bench_report_never_overwrites_a_document(client, testset, tmp_path)
```

bench 報告不覆寫文件。

呼叫：`test_edit_rpc.ok`

### `test_bench_report_goes_to_the_file_named_at_start`

```python
def test_bench_report_goes_to_the_file_named_at_start(testset, tmp_path)
```

報告寫到啟動時指定檔。

呼叫：`test_rpc.Client`、`test_edit_rpc.ok`

## core/tests/test_spike_a_edit.py

Spike A：點擊、換一個數字、另存。

原始碼：[core/tests/test_spike_a_edit.py](../../core/tests/test_spike_a_edit.py)

### `_edit`

```python
def _edit(testset, kind, tmp_path, new='5')
```

執行一次單字元編輯。

呼叫：`mupdf_backend.PdfDocument`、`conftest.char_point`

### `test_hit_test_digit_reports_char_font_and_style`

```python
def test_hit_test_digit_reports_char_font_and_style(testset, kind)
```

命中回報字元、字型、樣式。

呼叫：`mupdf_backend.PdfDocument`、`conftest.char_point`

### `test_hit_test_mixed_script`

```python
def test_hit_test_mixed_script(testset, kind, ch)
```

中英混排命中。

呼叫：`mupdf_backend.PdfDocument`、`conftest.char_point`

### `test_hit_test_simplified_line_uses_its_own_font`

```python
def test_hit_test_simplified_line_uses_its_own_font(testset, kind)
```

簡體行用其字型。

呼叫：`mupdf_backend.PdfDocument`、`conftest.char_point`

### `test_hit_test_outside_text_returns_none`

```python
def test_hit_test_outside_text_returns_none(testset, kind)
```

點空白回 None。

呼叫：`mupdf_backend.PdfDocument`

### `test_edited_text_is_extractable_by_two_parsers`

```python
def test_edited_text_is_extractable_by_two_parsers(testset, kind, tmp_path)
```

兩種解析器都抽得到新字。

呼叫：`_edit`

### `test_edit_reuses_original_font_and_glyph`

```python
def test_edit_reuses_original_font_and_glyph(testset, kind, tmp_path)
```

沿用原字型與字形。

呼叫：`_edit`

### `_render_mupdf`

```python
def _render_mupdf(path, page)
```

用 MuPDF 渲染。

### `_render_pdfium`

```python
def _render_pdfium(path, page)
```

用 PDFium 渲染。

### `test_only_edited_glyph_pixels_change`

```python
def test_only_edited_glyph_pixels_change(testset, kind, render, tmp_path)
```

只有改的字像素改變。

呼叫：`_edit`

### `test_only_the_operand_bytes_change`

```python
def test_only_the_operand_bytes_change(testset, kind, tmp_path)
```

只有運算元位元組改變。

呼叫：`_edit`

### `test_images_and_font_programs_byte_identical`

```python
def test_images_and_font_programs_byte_identical(testset, kind, tmp_path)
```

影像與字型資料完全相同。

呼叫：`_edit`

### `test_missing_glyph_in_subset_is_refused_and_doc_untouched`

```python
def test_missing_glyph_in_subset_is_refused_and_doc_untouched(testset)
```

子集缺字拒絕且文件不變。

呼叫：`mupdf_backend.PdfDocument`、`conftest.char_point`

### `test_empty_glyph_slot_in_subset_is_not_treated_as_present`

```python
def test_empty_glyph_slot_in_subset_is_not_treated_as_present(testset)
```

空字形槽不算存在。

呼叫：`mupdf_backend.PdfDocument`、`conftest.char_point`

### `test_truetype_simple_subset_has_all_ascii`

```python
def test_truetype_simple_subset_has_all_ascii(testset)
```

ReportLab 子集含全部 ASCII。

呼叫：`mupdf_backend.PdfDocument`、`conftest.char_point`

### `test_wider_glyph_reports_overflow_and_is_not_applied`

```python
def test_wider_glyph_reports_overflow_and_is_not_applied(testset)
```

過寬回報不套用。

呼叫：`mupdf_backend.PdfDocument`、`conftest.char_point`

### `test_save_as_refuses_to_overwrite_original`

```python
def test_save_as_refuses_to_overwrite_original(testset, kind)
```

拒絕覆寫原檔。

呼叫：`mupdf_backend.PdfDocument`

## core/tests/test_stdio_encoding.py

stdio 一律 UTF-8。

原始碼：[core/tests/test_stdio_encoding.py](../../core/tests/test_stdio_encoding.py)

### `test_a_chinese_file_name_arrives_whole_under_a_western_code_page`

```python
def test_a_chinese_file_name_arrives_whole_under_a_western_code_page(tmp_path)
```

西歐 code page 下中文檔名完整。

### `test_workers_are_not_handed_the_rpc_pipe`

```python
def test_workers_are_not_handed_the_rpc_pipe()
```

worker 拿不到 RPC 管線。

### `test_the_command_line_writes_utf8_under_a_western_code_page`

```python
def test_the_command_line_writes_utf8_under_a_western_code_page(tmp_path)
```

系統字碼頁是 cp1252 時（Windows 輸出到管線的情況），命令列的 JSON 報告與訊息裡的中文檔名仍以 UTF-8 完整輸出：send-behind 與 edit。

呼叫：`cli`

#### `test_the_command_line_writes_utf8_under_a_western_code_page.cli`

```python
def cli(*args)
```

在 cp1252 下以子行程執行命令列，回傳結束碼與以 UTF-8 讀回的輸出。

## core/tests/test_type1_fonts.py

Type 1 字型編輯、替代字型、字型偏好、尺寸匹配。

原始碼：[core/tests/test_type1_fonts.py](../../core/tests/test_type1_fonts.py)

### `make`

```python
def make(fontname='tiro', text='Total 109,800 due')
```

做使用標準字型的 PDF。

### `embed_cff`

```python
def embed_cff(doc, encoding='/WinAnsiEncoding')
```

把標準字型換成嵌入 CFF。

### `replace`

```python
def replace(doc, old, new)
```

替換一段文字。

呼叫：`editor.PdfEditor`、`editor.Anchor`

### `test_standard_font_text_is_edited_in_place`

```python
def test_standard_font_text_is_edited_in_place(fontname)
```

標準字型原地編輯。

呼叫：`make`、`replace`

### `test_embedded_cff_type1_is_edited`

```python
def test_embedded_cff_type1_is_edited(encoding)
```

嵌入 CFF Type1 可編輯。

呼叫：`embed_cff`、`make`、`replace`

### `test_standard_widths_match_the_renderer`

```python
def test_standard_widths_match_the_renderer()
```

標準寬度與渲染器一致。

呼叫：`make`、`font_codec.load_codec`

### `test_standard_encoding_quotes`

```python
def test_standard_encoding_quotes()
```

StandardEncoding 引號。

呼叫：`make`、`font_codec.load_codec`

### `test_missing_character_is_reported`

```python
def test_missing_character_is_reported()
```

缺字回報。

呼叫：`replace`、`make`

### `test_other_non_embedded_type1_is_refused`

```python
def test_other_non_embedded_type1_is_refused()
```

其他未嵌入 Type1 拒絕。

呼叫：`make`、`font_codec.load_codec`

### `test_characters_a_font_cannot_get_are_drawn_by_a_substitute`

```python
def test_characters_a_font_cannot_get_are_drawn_by_a_substitute(tmp_path)
```

原字型沒有的字由替代字型畫。

呼叫：`index.FontIndex`、`make`、`editor.PdfEditor`、`embed.FallbackFonts`、`editor.Anchor`

### `_make_test_font`

```python
def _make_test_font(path: Path, postscript_name: str, chars: str='Ω', fs_type: int=0, box: tuple[int, int]=(0, 700)) -> Path
```

造可嵌入的小測試字型。

### `_test_index`

```python
def _test_index(tmp_path, fonts: list[tuple[str, str, int]])
```

用測試字型建索引。

呼叫：`_make_test_font`、`index.FontIndex`

### `test_preferred_installed_face_wins_over_automatic_list`

```python
def test_preferred_installed_face_wins_over_automatic_list(tmp_path)
```

使用者偏好勝過自動清單。

呼叫：`_test_index`、`embed.FallbackFonts`

### `test_installed_copy_of_original_still_precedes_user_preference`

```python
def test_installed_copy_of_original_still_precedes_user_preference(tmp_path)
```

原字型完整版仍優先。

呼叫：`_test_index`、`embed.FallbackFonts`

### `test_unusable_preference_falls_through_to_automatic`

```python
def test_unusable_preference_falls_through_to_automatic(tmp_path, preferred_chars, fs_type)
```

偏好不可用時走自動。

呼叫：`_test_index`、`embed.FallbackFonts`

### `test_replay_and_project_keep_the_preferred_face`

```python
def test_replay_and_project_keep_the_preferred_face(tmp_path)
```

重播與專案保留偏好。

呼叫：`_test_index`、`make`、`edit_session.EditSession`、`edit_session.Selection`、`EditSession.read_project`、`edit_session.EditRecord`

### `test_pdf_edit_rpcs_pass_and_record_the_preferred_face`

```python
def test_pdf_edit_rpcs_pass_and_record_the_preferred_face(tmp_path)
```

RPC 傳遞並記錄偏好。

呼叫：`_make_test_font`、`make`、`test_rpc.Client`

### `test_fonts_covering_rpc_lists_sorted_embeddable_unique_faces`

```python
def test_fonts_covering_rpc_lists_sorted_embeddable_unique_faces(tmp_path)
```

fonts.covering 回排序、可嵌入、不重複。

呼叫：`_make_test_font`、`test_rpc.Client`

### `test_the_substitute_keeps_the_class_of_the_original`

```python
def test_the_substitute_keeps_the_class_of_the_original(base, want)
```

替代字型保持類別。

呼叫：`substitute._classify`

### `test_substitute_preference_order`

```python
def test_substitute_preference_order(tmp_path, base, text, installed, want)
```

替代優先順序。

呼叫：`_test_index`、`substitute.substitute`

### `_box`

```python
def _box(x0, y0, x1, y1)
```

矩形輪廓。

### `test_size_match_scales_and_shifts_to_the_original`

```python
def test_size_match_scales_and_shifts_to_the_original()
```

尺寸匹配縮放與位移。

呼叫：`shape.match_size`、`_box`

### `test_class_is_read_from_stroke_contrast`

```python
def test_class_is_read_from_stroke_contrast(horizontal, want)
```

由筆畫對比判類別。

呼叫：`_box`、`shape.class_from_strokes`

### `test_a_name_that_says_nothing_follows_the_strokes`

```python
def test_a_name_that_says_nothing_follows_the_strokes()
```

名稱無資訊時依筆畫。

呼叫：`substitute._classify`

### `test_text_rise_is_tracked`

```python
def test_text_rise_is_tracked()
```

追蹤 text rise。

呼叫：`content_stream.text_ops`

### `test_a_substitute_is_drawn_at_the_size_of_the_original`

```python
def test_a_substitute_is_drawn_at_the_size_of_the_original(tmp_path, rise)
```

替代字以原字大小畫且後文不動。

呼叫：`_make_test_font`、`index.FontIndex`、`make`、`editor.PdfEditor`、`embed.FallbackFonts`、`editor.Anchor`

### `test_resized_full_width_characters_keep_their_pitch`

```python
def test_resized_full_width_characters_keep_their_pitch(tmp_path, layout)
```

縮放全形字保持字距。

呼叫：`_test_index`、`make`、`editor.PdfEditor`、`embed.FallbackFonts`、`shape.SizeMatch`、`editor.Anchor`、`editor.Layout`

### `test_bundled_faces_stand_in`

```python
def test_bundled_faces_stand_in(tmp_path, base, text, installed, want)
```

內建字型可充當替代。

呼叫：`_test_index`、`substitute.substitute`

### `test_bundled_fonts_are_indexed_unless_folders_are_given`

```python
def test_bundled_fonts_are_indexed_unless_folders_are_given(monkeypatch)
```

未指定資料夾時索引內建字型。

呼叫：`index.default_font_dirs`、`index.bundled_font_dir`

## core/tests/test_type3_fonts.py

Type3 字型（Chrome／Skia 寫入無法嵌入的字型）：讀取字碼、字元、寬度與字形，頁上其他文字不再被擋，Type3 字形可用字型自己的字形編輯，缺字時說明；Chrome 的單字形運算子合併後畫面不變，整個數字可以搜尋和編輯。字型用手工建立（每個字形是一個方塊），不依賴 Chrome 或已安裝字型。

原始碼：[core/tests/test_type3_fonts.py](../../core/tests/test_type3_fonts.py)

### `type3_pdf`

```python
def type3_pdf(path, matrix='0.01 0 0 0.01 0 0', extra_glyphs=(), with_helv=True, image_glyph=False)
```

輔助：像 Chrome 一樣每個字形一個 Tj、用 Td 定位的 Type3 文字，下方一行 Helvetica。

### `test_a_type3_font_is_read`

```python
def test_a_type3_font_is_read(tmp_path)
```

字元、經 `/FontMatrix` 換算的寬度、字形有無（.notdef 沒有）、外框與字型名稱。

### `test_a_flipped_font_matrix_keeps_outlines_upright`

```python
def test_a_flipped_font_matrix_keeps_outlines_upright(tmp_path)
```

Chrome 的 y 向下 `/FontMatrix`：外框仍是 y 向上。

### `test_a_skewed_font_matrix_is_refused_with_the_reason`

```python
def test_a_skewed_font_matrix_is_refused_with_the_reason(tmp_path)
```

傾斜的 `/FontMatrix` 拒絕並說明是 Type 3。

### `test_a_glyph_drawn_only_as_an_image_counts_as_no_glyph`

```python
def test_a_glyph_drawn_only_as_an_image_counts_as_no_glyph(tmp_path)
```

只畫影像的字形算沒有字形。

### `test_a_type3_font_no_longer_blocks_the_page`

```python
def test_a_type3_font_no_longer_blocks_the_page(tmp_path)
```

同一頁的 Helvetica 文字可以編輯。

### `test_a_type3_glyph_is_edited_with_the_font_s_own_glyph`

```python
def test_a_type3_glyph_is_edited_with_the_font_s_own_glyph(tmp_path)
```

Type3 字形換成字型裡的另一個字形，仍以 Type3 畫出。

### `test_a_character_the_type3_font_lacks_is_reported`

```python
def test_a_character_the_type3_font_lacks_is_reported(tmp_path)
```

沒有字型索引時，缺字拒絕並說明字型名稱。

### `test_a_run_of_one_glyph_operators_is_joined_and_draws_the_same`

```python
def test_a_run_of_one_glyph_operators_is_joined_and_draws_the_same(tmp_path)
```

Chrome 式的單字形運算子合併成一個，畫面逐像素相同，接在後面（沒有 Td、或從行首 Td）的字形也在原處。

### `test_a_joined_run_is_edited_whole`

```python
def test_a_joined_run_is_edited_whole(tmp_path)
```

整個數字一起改：較寬的字把後面的字推開，段落之後的內容與 Helvetica 那行不動。

### `test_find_sees_a_joined_run`

```python
def test_find_sees_a_joined_run(tmp_path)
```

搜尋找得到合併後的整個數字。

### `test_runs_whose_widths_are_not_whole_are_left_alone`

```python
def test_runs_whose_widths_are_not_whole_are_left_alone(tmp_path)
```

字寬不是整數時不合併。

### `test_runs_mupdf_would_draw_otherwise_are_left_alone`

```python
def test_runs_mupdf_would_draw_otherwise_are_left_alone(tmp_path)
```

MuPDF 算出的字寬（`/FontMatrix` 0.01、寬 60 得 599）和實際不同時不合併。

## core/tests/test_windows_startup.py

Windows 資料夾啟動方式（以本機直譯器模擬）。

原始碼：[core/tests/test_windows_startup.py](../../core/tests/test_windows_startup.py)

### `test_the_core_starts_from_sitecustomize_with_working_workers`

```python
def test_the_core_starts_from_sitecustomize_with_working_workers(tmp_path)
```

由 sitecustomize 啟動且 worker 正常。

### `test_a_core_that_cannot_load_exits_instead_of_reading_requests`

```python
def test_a_core_that_cannot_load_exits_instead_of_reading_requests(tmp_path)
```

載入失敗時退出並說明缺什麼。

## core/tests/test_worker_exit.py

core 以 `os._exit` 結束時（Windows 的 core 一律如此），渲染與 OCR 工作程序也跟著結束。

原始碼：[core/tests/test_worker_exit.py](../../core/tests/test_worker_exit.py)

### `alive`

```python
def alive(pid: int) -> bool
```

行程是否還在；Windows 用行程 handle 查結束碼。

### `test_worker_exits_when_its_core_leaves_with_os_exit`

```python
def test_worker_exits_when_its_core_leaves_with_os_exit(tmp_path, pool)
```

父行程在工作池運作中以 `os._exit` 結束，工作程序須在 15 秒內結束。

### `test_regex_worker_exits_when_its_core_leaves_mid_search`

```python
def test_regex_worker_exits_when_its_core_leaves_mid_search(tmp_path)
```

規則運算式子行程卡在回溯的比對中時，父行程以 `os._exit` 結束；子行程須在 Windows 上 5 秒內（job object）、POSIX 上 15 秒內（alarm）結束。

## core/tests/test_word_pdf.py

Word 匯出的 PDF（無 ToUnicode、寬度 0）。

原始碼：[core/tests/test_word_pdf.py](../../core/tests/test_word_pdf.py)

### `_word_like_pdf`

```python
def _word_like_pdf(path: Path) -> Path
```

造類似 Word 的 PDF。

### `word_pdf`

```python
def word_pdf(tmp_path_factory) -> Path
```

fixture。

呼叫：`_word_like_pdf`

### `test_glyphs_are_found_through_the_encoding`

```python
def test_glyphs_are_found_through_the_encoding(word_pdf)
```

經編碼找到字形。

呼叫：`font_codec.load_codec`

### `_render`

```python
def _render(page) -> np.ndarray
```

渲染頁面。

### `test_new_digits_get_their_real_width`

```python
def test_new_digits_get_their_real_width(word_pdf)
```

新數字用實際寬度。

呼叫：`edit_session.EditSession`、`_render`
