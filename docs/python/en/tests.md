# Tests

[← Index](README.md) | [Guide](guide.md) | [中文](../tests.md)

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

Empty package marker.

Source: [core/tests/__init__.py](../../../core/tests/__init__.py)

## core/tests/conftest.py

Shared pytest fixture: generates the Spike A test PDFs.

Source: [core/tests/conftest.py](../../../core/tests/conftest.py)

### `_load_gen`

```python
def _load_gen()
```

Load the generator module.

### `testset`

```python
def testset(tmp_path_factory) -> dict[str, tuple[Path, dict]]
```

Fixture: generate the test PDFs (skipped if fonts are missing).

Calls: `_load_gen`

### `char_point`

```python
def char_point(ann: dict, page: int, line_text: str, ch: str, nth: int=0) -> tuple[float, float]
```

Centre of the nth occurrence of a character in a line.

## core/tests/dotmatrix.py

Test helper: synthetic photographs of dot-matrix printouts.

Source: [core/tests/dotmatrix.py](../../../core/tests/dotmatrix.py)

### `dot_text`

```python
def dot_text(img: np.ndarray, text: str, x: float, y: float, size: float, pitch: float, rng, ink=(70, 68, 74), strength: float=0.78) -> None
```

Print text on an image as a dot grid.

Calls: `text_renderer.render`, `text_renderer.RenderParams`, `text_renderer.FaceRef`

### `page`

```python
def page(lines=LINES, size: float=34.0, seed: int=0) -> np.ndarray
```

A photographed delivery note.

Calls: `dot_text`

### `tight_page`

```python
def tight_page(lines, spacing: float=44.0, tilt_deg: float=0.0, size: float=34.0, seed: int=0) -> np.ndarray
```

Version with close lines, optionally askew.

Calls: `dot_text`

## core/tests/test_cjk_cmaps.py

CJK text in fonts other than an Identity-H CID font with a well-formed /ToUnicode: find and edit must read it as MuPDF draws it. PyMuPDF's `insert_font` with an OpenType/CFF font (Source Han) writes characters outside the BMP into /ToUnicode as five hex digits; PyMuPDF's built-in CJK fonts (`china-t`) use the predefined UniCNS-UTF16-H with no font program; Acrobat and InDesign use predefined CMaps such as 90ms-RKSJ-H or ETen-B5-H (1- and 2-byte codes) and write /DescendantFonts as an array object of its own.

Source: [core/tests/test_cjk_cmaps.py](../../../core/tests/test_cjk_cmaps.py)

### `_font_xref`

```python
def _font_xref(doc: pymupdf.Document) -> tuple[int, str]
```

The xref and resource name of the first font on page 1.

### `_session`

```python
def _session(path: Path, tmp_path: Path) -> EditSession
```

Open an edit session.

Calls: `edit_session.EditSession`

### `test_tounicode_code_points_outside_the_bmp_are_read`

```python
def test_tounicode_code_points_outside_the_bmp_are_read()
```

Five-digit code points and surrogate pairs read as the same character, bfrange counts code points; a damaged entry is skipped on its own.

Calls: `font_codec.parse_tounicode`

### `test_pymupdf_opentype_cff_font_is_found_and_edited`

```python
def test_pymupdf_opentype_cff_font_is_found_and_edited(tmp_path)
```

Text PyMuPDF wrote in Source Han Sans (OTF) is found and edited with the font's own glyphs.

Calls: `_session`

### `test_builtin_cjk_font_without_a_program_is_found`

```python
def test_builtin_cjk_font_without_a_program_is_found(tmp_path)
```

`china-t` (UniCNS-UTF16-H, no font program): found; a surrogate pair is one 4-byte code; a code the CMap maps nowhere is no glyph; without a font index an edit is refused as a missing glyph, with the reason.

Calls: `_font_xref`, `font_codec.load_codec`, `editor.PdfEditor`, `_session`

### `_cid_truetype_pdf`

```python
def _cid_truetype_pdf(path: Path, cmap: str, encode, text: str, spare: str, indirect_descendants: bool = False) -> Path
```

A Type0 font with a predefined CMap over an embedded TrueType CIDFont (TW-Sung, Adobe-CNS1): its /CIDToGIDMap sends the CNS1 CIDs MuPDF reads from the CMap to the font's glyphs, /W gives real advances, and there is no /ToUnicode.

### `test_predefined_cmap_with_embedded_program_is_found_and_edited`

```python
def test_predefined_cmap_with_embedded_program_is_found_and_edited(cmap, tmp_path)
```

UniCNS-UCS2-H and ETen-B5-H (mixed 1- and 2-byte codes): codes split and write back unchanged, widths are read by CID through a separate /DescendantFonts array, unused characters get a code; find and edit (Chinese too) use the font's own glyphs, and the "元" after them does not move.

Calls: `_cid_truetype_pdf`, `font_codec.load_codec`, `_session`

### `test_word_spacing_follows_single_byte_spaces`

```python
def test_word_spacing_follows_single_byte_spaces(tmp_path)
```

Word spacing (Tw) applies to ETen-B5-H's single-byte space: an edit before it does not move the text after it.

Calls: `_cid_truetype_pdf`, `editor.PdfEditor`, `editor.Anchor`

## core/tests/test_cli_entry.py

The packaged core runs the command line for every subcommand of `reglyph_core.cli`, and is the app's JSON-RPC sidecar otherwise (packaging/reglyph_core_main.py on macOS; Windows' sitecustomize.py is run by test_windows_startup through smoke_sidecar).

Source: [core/tests/test_cli_entry.py](../../../core/tests/test_cli_entry.py)

### `test_the_command_list_is_the_parsers`

```python
def test_the_command_list_is_the_parsers()
```

`COMMANDS` are exactly the parser's subcommands.

Calls: `cli.parser`

### `boxed`

```python
def boxed(tmp_path)
```

A PDF whose amount is under a white box.

### `run_main`

```python
def run_main(*args)
```

Run the macOS packaged entry point in a child process (with no input).

### `test_the_packaged_entry_runs_every_command`

```python
def test_the_packaged_entry_runs_every_command(cmd, boxed, tmp_path)
```

The entry point hands every subcommand to the command line and starts no sidecar.

Calls: `run_main`

### `test_without_a_command_the_entry_is_the_sidecar`

```python
def test_without_a_command_the_entry_is_the_sidecar()
```

Without arguments the entry point is the sidecar (it announces core.ready).

Calls: `run_main`

## core/tests/test_content_stream.py

Content stream tokenizer and font encoding parsing.

Source: [core/tests/test_content_stream.py](../../../core/tests/test_content_stream.py)

### `test_literal_string_escapes_and_nesting`

```python
def test_literal_string_escapes_and_nesting()
```

Literal string escapes and nested parentheses.

Calls: `content_stream.tokenize`

### `test_hex_string_with_whitespace_and_odd_length`

```python
def test_hex_string_with_whitespace_and_odd_length()
```

Hex strings with whitespace and odd length.

Calls: `content_stream.tokenize`

### `test_inline_image_data_is_skipped`

```python
def test_inline_image_data_is_skipped()
```

Inline image data skipped.

Calls: `content_stream.show_strings`

### `test_tj_array_font_state_and_q_restore`

```python
def test_tj_array_font_state_and_q_restore()
```

TJ arrays, font state and q/Q restore.

Calls: `content_stream.show_strings`

### `test_font_state_carries_across_content_streams`

```python
def test_font_state_carries_across_content_streams()
```

Font state carries across content streams.

Calls: `content_stream.show_strings`

### `test_token_spans_point_at_original_bytes`

```python
def test_token_spans_point_at_original_bytes()
```

Token spans match original bytes.

Calls: `content_stream.show_strings`

### `test_encode_preserves_syntax`

```python
def test_encode_preserves_syntax()
```

Re-encoding keeps the syntax.

Calls: `content_stream.show_strings`, `content_stream.encode_string_token`

### `test_tounicode_bfchar_and_bfrange`

```python
def test_tounicode_bfchar_and_bfrange()
```

ToUnicode parsing.

Calls: `font_codec.parse_tounicode`

### `test_damaged_streams_never_hang_or_crash`

```python
def test_damaged_streams_never_hang_or_crash()
```

Damaged streams never hang or crash.

Calls: `content_stream.tokenize`, `content_stream.text_ops`, `content_stream.show_strings`

### `test_damaged_width_arrays_are_read_up_to_the_damage`

```python
def test_damaged_width_arrays_are_read_up_to_the_damage()
```

Damaged width arrays read up to the damage.

Calls: `font_codec._parse_w_array`

## core/tests/test_dot_matrix.py

Thin / dot-matrix print: borrowing glyphs from the page and matching stroke weight and density.

Source: [core/tests/test_dot_matrix.py](../../../core/tests/test_dot_matrix.py)

### `client`

```python
def client(tmp_path)
```

Fixture: core client with only two fonts.

Calls: `test_rpc.Client`

### `_date_line`

```python
def _date_line(c, doc)
```

Get the date line.

Calls: `test_raster_phase6.ok`

### `test_a_digit_missing_from_the_line_is_borrowed_from_the_page`

```python
def test_a_digit_missing_from_the_line_is_borrowed_from_the_page(client, tmp_path)
```

A digit missing from the line is borrowed from the page.

Calls: `test_raster_phase6.write_png`, `dotmatrix.page`, `test_raster_phase6.ok`, `_date_line`, `test_rpc.Client`

### `test_a_substitute_glyph_takes_the_line_weight`

```python
def test_a_substitute_glyph_takes_the_line_weight()
```

A substitute glyph takes the line's weight.

Calls: `raster_edit._match_weight`, `raster_edit._stroke_width`

### `test_a_new_digit_keeps_the_line_size_on_a_tight_tilted_page`

```python
def test_a_new_digit_keeps_the_line_size_on_a_tight_tilted_page(client, tmp_path)
```

A new digit keeps the line size on a tight tilted page.

Calls: `dotmatrix.tight_page`, `test_raster_phase6.write_png`, `test_raster_phase6.ok`

## core/tests/test_edit_rpc.py

Native PDF editing over JSON-RPC.

Source: [core/tests/test_edit_rpc.py](../../../core/tests/test_edit_rpc.py)

### `client`

```python
def client(tmp_path)
```

Fixture: core client.

Calls: `test_rpc.Client`

### `ok`

```python
def ok(m)
```

Assert success and return the result.

### `test_edit_flow`

```python
def test_edit_flow(client, testset, tmp_path)
```

Full open, select, edit, save flow.

Calls: `ok`, `conftest.char_point`, `test_rpc.Client`

### `test_signed_document_needs_acknowledgement`

```python
def test_signed_document_needs_acknowledgement(client, testset, tmp_path)
```

Signed documents need acknowledgement.

Calls: `ok`, `conftest.char_point`

### `test_project_with_modified_source_is_refused`

```python
def test_project_with_modified_source_is_refused(client, testset, tmp_path)
```

A project whose source changed is refused.

Calls: `ok`, `conftest.char_point`

### `test_images_have_no_native_text_selection`

```python
def test_images_have_no_native_text_selection(client, tmp_path)
```

Images have no native text selection.

Calls: `ok`

### `test_unsaved_edits_survive_a_core_that_was_killed`

```python
def test_unsaved_edits_survive_a_core_that_was_killed(testset, tmp_path)
```

Unsaved edits survive a killed core.

Calls: `test_rpc.Client`, `ok`, `conftest.char_point`

### `test_discarding_recovery`

```python
def test_discarding_recovery(testset, tmp_path)
```

Discarding recovery data.

Calls: `test_rpc.Client`, `ok`, `conftest.char_point`

## core/tests/test_edit_session.py

Native PDF editing behaviour of EditSession.

Source: [core/tests/test_edit_session.py](../../../core/tests/test_edit_session.py)

### `sess`

```python
def sess(request, testset, tmp_path)
```

Fixture: session on a test PDF.

Calls: `edit_session.EditSession`

### `select`

```python
def select(s: EditSession, line: str, ch: str, mode='word', nth=0)
```

Select at a given character.

Calls: `conftest.char_point`

### `page_words`

```python
def page_words(path, pno=0)
```

Words and positions of a page.

### `test_word_selection_takes_the_whole_number_with_currency`

```python
def test_word_selection_takes_the_whole_number_with_currency(sess)
```

Word selection takes the whole number with currency.

Calls: `select`

### `test_isolated_number_cell_defaults_to_right_or_decimal_alignment`

```python
def test_isolated_number_cell_defaults_to_right_or_decimal_alignment(sess)
```

Isolated number cells default to right / decimal alignment.

Calls: `select`

### `test_han_word_selection`

```python
def test_han_word_selection(sess)
```

Chinese word selection.

Calls: `select`

### `test_number_edit_keeps_format_and_following_text_in_place`

```python
def test_number_edit_keeps_format_and_following_text_in_place(sess, tmp_path)
```

Number edits keep format and following text.

Calls: `page_words`, `select`

### `test_wider_text_overflow_is_reported_not_applied`

```python
def test_wider_text_overflow_is_reported_not_applied(sess)
```

Overflow is reported, not applied.

Calls: `select`

### `test_missing_glyph_is_reported`

```python
def test_missing_glyph_is_reported(sess)
```

Missing glyph reported.

Calls: `select`

### `test_preview_does_not_change_the_document`

```python
def test_preview_does_not_change_the_document(sess, tmp_path)
```

Preview leaves the document unchanged.

Calls: `select`

### `test_undo_redo_and_toggle`

```python
def test_undo_redo_and_toggle(sess)
```

Undo, redo, toggle.

Calls: `select`

### `test_editing_an_edit_amends_it`

```python
def test_editing_an_edit_amends_it(sess)
```

Editing an edit amends it.

Calls: `select`

### `test_later_edit_in_same_operator_survives_disabling_earlier_one`

```python
def test_later_edit_in_same_operator_survives_disabling_earlier_one(sess)
```

Disabling an earlier edit keeps a later one in the same operator.

Calls: `select`

### `test_save_as_refuses_the_original`

```python
def test_save_as_refuses_the_original(sess)
```

The original cannot be overwritten.

### `test_save_as_writes_xmp_record_without_content`

```python
def test_save_as_writes_xmp_record_without_content(sess, tmp_path)
```

The XMP record holds no content.

Calls: `select`

### `test_signed_document_is_saved_incrementally`

```python
def test_signed_document_is_saved_incrementally(testset, tmp_path)
```

Signed documents are saved incrementally.

Calls: `edit_session.EditSession`, `select`

### `test_project_round_trip`

```python
def test_project_round_trip(sess, tmp_path)
```

Project save and load.

Calls: `select`, `EditSession.read_project`, `edit_session.EditSession`

### `test_working_copy_reflects_edits`

```python
def test_working_copy_reflects_edits(sess)
```

The working copy reflects edits.

Calls: `select`

### `test_save_as_leaves_the_live_document_editable`

```python
def test_save_as_leaves_the_live_document_editable(sess, tmp_path)
```

Still editable after save as.

Calls: `select`

## core/tests/test_fonts_phase4.py

Font index, missing-glyph embedding, font matching.

Source: [core/tests/test_fonts_phase4.py](../../../core/tests/test_fonts_phase4.py)

### `font_dir`

```python
def font_dir(tmp_path_factory) -> Path
```

Fixture: test font folder.

### `index`

```python
def index(font_dir, tmp_path_factory) -> FontIndex
```

Fixture: built index.

Calls: `index.FontIndex`

### `test_index_records_faces_coverage_and_permissions`

```python
def test_index_records_faces_coverage_and_permissions(index)
```

Index records faces, coverage, permissions.

### `test_index_rebuild_is_incremental`

```python
def test_index_rebuild_is_incremental(font_dir, tmp_path)
```

Rebuild is incremental.

Calls: `index.FontIndex`

### `_restricted_copy`

```python
def _restricted_copy(src: Path, dst: Path) -> Path
```

Make a copy that forbids embedding.

### `_session`

```python
def _session(testset, key, tmp_path, index)
```

Open a session with a given index.

Calls: `edit_session.EditSession`

### `_sel`

```python
def _sel(s, line, ch, mode='word')
```

Selection helper.

Calls: `conftest.char_point`

### `test_missing_digit_comes_from_the_installed_cff_font`

```python
def test_missing_digit_comes_from_the_installed_cff_font(testset, tmp_path, index)
```

Missing digit from an installed CFF font.

Calls: `_session`, `_sel`

### `test_missing_han_comes_from_the_installed_truetype_font`

```python
def test_missing_han_comes_from_the_installed_truetype_font(testset, tmp_path, index)
```

Missing Han character from installed TrueType.

Calls: `_session`, `_sel`

### `test_fallback_survives_undo_redo_and_toggling`

```python
def test_fallback_survives_undo_redo_and_toggling(testset, tmp_path, index)
```

Fallback survives undo / redo / toggle.

Calls: `_session`, `_sel`

### `test_restricted_fonts_are_not_embedded`

```python
def test_restricted_fonts_are_not_embedded(testset, tmp_path, font_dir)
```

Restricted fonts are not embedded.

Calls: `_restricted_copy`, `index.FontIndex`, `_session`, `_sel`

### `test_not_installed_font_is_reported`

```python
def test_not_installed_font_is_reported(testset, tmp_path)
```

Uninstalled font reported.

Calls: `index.FontIndex`, `_session`, `_sel`

### `_line`

```python
def _line(font_file: str, text: str, px: int=48)
```

Draw a line image in a font.

Calls: `match.CharBox`

### `test_matching_tells_sans_song_and_kai_apart`

```python
def test_matching_tells_sans_song_and_kai_apart(index, font_file, ps)
```

Matching tells Hei, Song and Kai apart.

Calls: `_line`, `match.match`

### `test_latin_line_is_matched_word_by_word`

```python
def test_latin_line_is_matched_word_by_word(index)
```

Latin lines matched word by word.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.render`, `text_renderer.composite`, `match.CharBox`, `match.is_latin_line`, `match._Words`, `match.match`

### `test_quick_look_samples_different_letters`

```python
def test_quick_look_samples_different_letters()
```

Quick pass samples different letters.

Calls: `match._sample`

### `test_traditional_line_never_gets_a_simplified_font`

```python
def test_traditional_line_never_gets_a_simplified_font(index)
```

Traditional lines never get a Simplified font.

Calls: `_line`, `match.match`

### `test_fonts_rpc_rebuild_status_and_match`

```python
def test_fonts_rpc_rebuild_status_and_match(font_dir, tmp_path)
```

fonts.* RPC.

Calls: `test_rpc.Client`, `test_ocr_phase3._scanned_pdf`

## core/tests/test_fuzz.py

Fuzzing.

Source: [core/tests/test_fuzz.py](../../../core/tests/test_fuzz.py)

### `test_damaged_pdfs_fail_cleanly`

```python
def test_damaged_pdfs_fail_cleanly(testset, tmp_path)
```

Damaged PDFs fail cleanly.

## core/tests/test_line_trim.py

Trimming OCR boxes that took in symbols, ink boost, Han copying and more.

Source: [core/tests/test_line_trim.py](../../../core/tests/test_line_trim.py)

### `_line`

```python
def _line(symbol: bool)
```

Synthesise a line (optionally with an extra symbol).

Calls: `match.CharBox`

### `test_unread_symbol_is_cut_from_the_line`

```python
def test_unread_symbol_is_cut_from_the_line()
```

An unread symbol is cut off.

Calls: `_line`, `match.trim_to_text`

### `test_a_quad_that_fits_its_characters_is_kept`

```python
def test_a_quad_that_fits_its_characters_is_kept()
```

A fitting quad is kept.

Calls: `_line`, `match.trim_to_text`

### `test_ink_boost_only_darkens_a_paler_rendering`

```python
def test_ink_boost_only_darkens_a_paler_rendering()
```

Boost only darkens paler renderings.

Calls: `raster_edit._ink_boost`

### `test_a_chosen_font_is_fitted_alone`

```python
def test_a_chosen_font_is_fitted_alone(tmp_path)
```

A chosen font is fitted alone.

Calls: `test_type1_fonts._test_index`, `inverse.rerank`

### `test_a_han_character_the_line_shows_is_copied_to_its_new_cell`

```python
def test_a_han_character_the_line_shows_is_copied_to_its_new_cell()
```

A Han character on the line is copied to the new cell.

Calls: `raster_edit.LineGeometry`, `raster_edit._han_copies`

### `test_usual_faces_join_the_candidates_for_chinese_lines_only`

```python
def test_usual_faces_join_the_candidates_for_chinese_lines_only(tmp_path)
```

Usual faces join candidates for Chinese lines only.

Calls: `test_type1_fonts._test_index`, `substitute.usual_faces`

## core/tests/test_local_paths.py

Local path check of published files.

Source: [core/tests/test_local_paths.py](../../../core/tests/test_local_paths.py)

### `test_paths_are_found_in_files_and_zips`

```python
def test_paths_are_found_in_files_and_zips(tmp_path)
```

Paths found in files and zips.

Calls: `check_local_paths.find`

### `test_build_service_accounts_are_not_looked_for`

```python
def test_build_service_accounts_are_not_looked_for(monkeypatch)
```

Generic build accounts ignored.

Calls: `check_local_paths.private_folders`

## core/tests/test_numbers.py

Number format preservation.

Source: [core/tests/test_numbers.py](../../../core/tests/test_numbers.py)

### `test_reformat`

```python
def test_reformat(original, typed, expected)
```

Reformatting cases.

Calls: `numbers.reformat`

### `test_rejects_non_numbers`

```python
def test_rejects_non_numbers(typed)
```

Non-numbers rejected.

Calls: `numbers.parse_input`, `numbers.reformat`

### `test_find_number_covers_currency_and_unit`

```python
def test_find_number_covers_currency_and_unit()
```

Range includes currency and unit.

Calls: `numbers.find_number`

## core/tests/test_ocr.py

PP-OCRv5 recogniser reads Traditional and Simplified as seen.

Source: [core/tests/test_ocr.py](../../../core/tests/test_ocr.py)

### `rec`

```python
def rec()
```

Fixture: recogniser.

Calls: `ppocr_onnx.PpOcrRecognizer`

### `line_image`

```python
def line_image(text: str, font: str, px: int=44) -> np.ndarray
```

Draw a line image.

### `test_recognises_line_without_script_conversion`

```python
def test_recognises_line_without_script_conversion(rec, text, font)
```

Recognises without script conversion.

Calls: `line_image`

### `test_char_extents_are_ordered_and_inside_image`

```python
def test_char_extents_are_ordered_and_inside_image(rec)
```

Character extents ordered and inside.

Calls: `line_image`

### `test_grayscale_and_batch_match_single`

```python
def test_grayscale_and_batch_match_single(rec)
```

Grayscale and batch match single.

Calls: `line_image`

### `test_cloud_execution_provider_is_refused`

```python
def test_cloud_execution_provider_is_refused()
```

Cloud provider refused.

Calls: `ppocr_onnx.PpOcrRecognizer`

## core/tests/test_ocr_commas.py

Restoring thousands commas.

Source: [core/tests/test_ocr_commas.py](../../../core/tests/test_ocr_commas.py)

### `pipe`

```python
def pipe()
```

Fixture: OCR pipeline.

Calls: `pipeline.OcrPipeline`, `models.find_models`

### `_read`

```python
def _read(pipe, kind)
```

Read test lines on a given paper.

Calls: `test_raster_phase6._paper`, `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`

### `_numbers`

```python
def _numbers(text: str) -> list[str]
```

Extract number strings.

### `test_thousands_commas_are_read`

```python
def test_thousands_commas_are_read(pipe, kind)
```

Commas are read.

Calls: `_read`, `_numbers`

### `test_a_restored_comma_is_flagged`

```python
def test_a_restored_comma_is_flagged(pipe)
```

Restored commas are flagged.

Calls: `_read`

## core/tests/test_ocr_phase3.py

OCR pipeline, script flags and ocr.* RPC.

Source: [core/tests/test_ocr_phase3.py](../../../core/tests/test_ocr_phase3.py)

### `cer`

```python
def cer(ref: str, hyp: str) -> float
```

Character error rate.

Calls: `bench_spike_c.align`

### `scan_image`

```python
def scan_image(lines=LINES, font='SourceHanSansTC-Regular.otf', px=46, gap=40)
```

Synthetic scan page with known boxes.

### `pipe`

```python
def pipe()
```

Fixture: CPU-only pipeline.

Calls: `models.find_models`, `pipeline.OcrPipeline`

### `test_pipeline_finds_and_reads_every_line`

```python
def test_pipeline_finds_and_reads_every_line(pipe)
```

Every line found and read.

Calls: `scan_image`, `cer`, `pipeline.quad_iou`

### `_scanned_pdf`

```python
def _scanned_pdf(tmp_path, lines=LINES) -> Path
```

Make a scanned PDF.

Calls: `scan_image`

### `client`

```python
def client(tmp_path)
```

Fixture: core client.

Calls: `test_rpc.Client`

### `ok`

```python
def ok(m)
```

Assert success.

### `test_ocr_page_and_click_on_a_scanned_pdf`

```python
def test_ocr_page_and_click_on_a_scanned_pdf(client, tmp_path)
```

Page OCR and click.

Calls: `ok`, `_scanned_pdf`, `cer`

### `test_click_without_page_cache_recognises_only_that_line`

```python
def test_click_without_page_cache_recognises_only_that_line(client, tmp_path)
```

A click without cache reads only that line.

Calls: `_scanned_pdf`, `ok`

### `test_cross_script_characters_are_flagged_not_converted`

```python
def test_cross_script_characters_are_flagged_not_converted(client, tmp_path)
```

Other-script characters flagged, not converted.

Calls: `ok`, `_scanned_pdf`

### `test_no_ocr_on_native_pdf_text`

```python
def test_no_ocr_on_native_pdf_text(client, testset)
```

No OCR on native text.

Calls: `ok`

### `test_models_missing_is_reported`

```python
def test_models_missing_is_reported(tmp_path)
```

Missing models reported.

### `test_lexicon_fixes_misreadings_that_are_not_words_and_keeps_them_visible`

```python
def test_lexicon_fixes_misreadings_that_are_not_words_and_keeps_them_visible()
```

Lexicon fixes stay visible.

Calls: `pipeline.OcrChar`, `pipeline.apply_lexicon`

### `test_half_scale_reading_only_replaces_when_it_is_better`

```python
def test_half_scale_reading_only_replaces_when_it_is_better()
```

Half-size reading replaces only when better.

Calls: `ppocr_onnx.RecResult`, `pipeline.better_reading`

### `_reading`

```python
def _reading(text: str, starts: list[int], punct: dict[int, tuple[str, float]], frames: int=80)
```

Construct a recognition result.

Calls: `ppocr_onnx.RecChar`, `ppocr_onnx.RecResult`

### `test_dropped_punctuation_is_restored_from_the_models_own_evidence`

```python
def test_dropped_punctuation_is_restored_from_the_models_own_evidence()
```

Dropped punctuation restored from model evidence.

Calls: `pipeline.restore_punct`, `_reading`

### `test_a_dot_the_model_nearly_read_as_a_full_stop_becomes_one`

```python
def test_a_dot_the_model_nearly_read_as_a_full_stop_becomes_one()
```

A near-full-stop dot becomes "。".

Calls: `pipeline.restore_punct`, `_reading`

### `test_corrected_characters_pass_the_protocol`

```python
def test_corrected_characters_pass_the_protocol()
```

Corrected characters pass protocol models.

Calls: `protocol.OcrChar`

### `test_line_boxes_hug_the_ink`

```python
def test_line_boxes_hug_the_ink()
```

Line boxes hug the ink.

Calls: `pipeline.ink_extent`, `pipeline.sub_quad`

### `_table_row`

```python
def _table_row(cells: list[tuple[str, int]], px: int=40, font: str='SourceHanSansTC-Regular.otf')
```

Draw a table row.

### `test_neighbouring_table_cells_are_separate_lines`

```python
def test_neighbouring_table_cells_are_separate_lines(pipe)
```

Neighbouring cells are separate lines.

Calls: `_table_row`

### `test_word_spaces_and_spaced_out_words_stay_whole`

```python
def test_word_spaces_and_spaced_out_words_stay_whole(pipe)
```

Word spaces and spaced words stay whole.

Calls: `_table_row`

### `test_image_documents_are_read_at_their_own_resolution`

```python
def test_image_documents_are_read_at_their_own_resolution(tmp_path)
```

Images read at native resolution.

Calls: `_table_row`, `ocr.run`, `ocr.OcrJob`

## core/tests/test_ocr_seals.py

Reading text under seals.

Source: [core/tests/test_ocr_seals.py](../../../core/tests/test_ocr_seals.py)

### `page`

```python
def page(color=None, shape: str='round', alpha: float=0.7) -> np.ndarray
```

Synthetic stamped page.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`

### `pipe`

```python
def pipe()
```

Fixture.

Calls: `pipeline.OcrPipeline`, `models.find_models`

### `texts`

```python
def texts(lines) -> list[str]
```

Line texts.

### `test_text_under_a_seal_is_read`

```python
def test_text_under_a_seal_is_read(pipe, color, shape)
```

Text under a seal is read.

Calls: `page`, `texts`, `seals.find`

### `test_without_the_filter_the_seal_spoils_the_line`

```python
def test_without_the_filter_the_seal_spoils_the_line(pipe)
```

Without filtering the seal interferes.

Calls: `page`, `texts`

### `test_coloured_text_that_is_not_a_seal_is_left_alone`

```python
def test_coloured_text_that_is_not_a_seal_is_left_alone()
```

Coloured non-seal text untouched.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`, `seals.see_through`

### `test_the_document_is_not_changed`

```python
def test_the_document_is_not_changed(pipe)
```

Document unchanged.

Calls: `page`

### `test_the_app_reads_through_a_seal`

```python
def test_the_app_reads_through_a_seal(tmp_path)
```

The app path works too.

Calls: `test_raster_phase6.write_png`, `page`, `test_rpc.Client`

## core/tests/test_page_cache.py

Limit on parsed page cache.

Source: [core/tests/test_page_cache.py](../../../core/tests/test_page_cache.py)

### `make`

```python
def make(path)
```

Make a multi-page PDF.

### `test_find_keeps_only_a_few_parsed_pages`

```python
def test_find_keeps_only_a_few_parsed_pages(tmp_path, monkeypatch)
```

Find keeps only a few parsed pages.

Calls: `edit_session.EditSession`, `make`

### `test_replace_all_reaches_pages_no_longer_cached`

```python
def test_replace_all_reaches_pages_no_longer_cached(tmp_path, monkeypatch)
```

Replace-all reaches evicted pages.

Calls: `edit_session.EditSession`, `make`

## core/tests/test_page_glyphs.py

Borrowing page glyphs, full-width characters, cut quality, seals and coloured grounds.

Source: [core/tests/test_page_glyphs.py](../../../core/tests/test_page_glyphs.py)

### `_page`

```python
def _page(cells) -> np.ndarray
```

Synthetic page of number cells.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`

### `test_a_digit_comes_from_the_page_when_only_the_line_was_read`

```python
def test_a_digit_comes_from_the_page_when_only_the_line_was_read(tmp_path, edited_first)
```

Borrowing works when only one line was OCRed.

Calls: `test_raster_phase6.write_png`, `_page`, `test_rpc.Client`, `test_raster_phase6.ok`, `click`

#### `test_a_digit_comes_from_the_page_when_only_the_line_was_read.click`

```python
def click(x, y)
```

Click at image coordinates (ocr.at) and get the line.

Calls: `test_raster_phase6.ok`

### `test_a_digit_the_line_lacks_comes_from_the_page`

```python
def test_a_digit_the_line_lacks_comes_from_the_page(tmp_path)
```

A missing digit comes from the page.

Calls: `test_raster_phase6.write_png`, `_page`, `test_rpc.Client`, `test_raster_phase6.ok`

### `test_fullwidth_forms_render_with_the_halfwidth_glyph`

```python
def test_fullwidth_forms_render_with_the_halfwidth_glyph()
```

Full-width forms render with half-width glyphs.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.render`

### `test_fullwidth_forms_do_not_shut_out_latin_fonts`

```python
def test_fullwidth_forms_do_not_shut_out_latin_fonts(tmp_path)
```

Full-width forms do not exclude Latin fonts.

Calls: `index.FontIndex`, `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.render`, `text_renderer.composite`, `match.CharBox`, `match.match`

### `test_a_character_the_line_has_is_reused_even_when_read_uncertainly`

```python
def test_a_character_the_line_has_is_reused_even_when_read_uncertainly()
```

A character on the line is reused even at low confidence.

Calls: `page`, `text_renderer.render`, `text_renderer.RenderParams`, `text_renderer.FaceRef`, `raster_edit.apply`, `raster_edit.LineGeometry`

#### `test_a_character_the_line_has_is_reused_even_when_read_uncertainly.page`

```python
def page(t)
```

Draw the test image.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`

### `test_a_borrowed_glyph_leaves_the_neighbours_ink_behind`

```python
def test_a_borrowed_glyph_leaves_the_neighbours_ink_behind()
```

Borrowed glyph leaves neighbour ink behind.

Calls: `raster_edit.donor_glyphs`, `raster_edit._donor_alpha`

### `test_a_digit_copied_along_a_level_line_stays_crisp_and_level`

```python
def test_a_digit_copied_along_a_level_line_stays_crisp_and_level()
```

A digit copied on a level line stays crisp.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.render`, `text_renderer.composite`, `raster_edit.LineGeometry`, `raster_edit.apply`, `glyph`

#### `test_a_digit_copied_along_a_level_line_stays_crisp_and_level.glyph`

```python
def glyph(im, i)
```

Extract a glyph image.

### `test_a_digit_is_copied_whole_when_ocr_boxes_sit_half_a_character_off`

```python
def test_a_digit_is_copied_whole_when_ocr_boxes_sit_half_a_character_off(old, new)
```

Copied whole even with offset OCR boxes.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `page`, `text_renderer.render`, `raster_edit.LineGeometry`, `raster_edit.apply`

#### `test_a_digit_is_copied_whole_when_ocr_boxes_sit_half_a_character_off.page`

```python
def page(text)
```

Draw the test image.

Calls: `text_renderer.composite`, `text_renderer.render`

### `test_new_digits_are_the_lines_own_even_when_the_font_fits`

```python
def test_new_digits_are_the_lines_own_even_when_the_font_fits()
```

The line's own digits preferred even when the font fits.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.render`, `text_renderer.composite`, `raster_edit.LineGeometry`, `raster_edit.apply`

### `test_a_donor_digit_leaves_stray_ink_above_it_behind`

```python
def test_a_donor_digit_leaves_stray_ink_above_it_behind(stray_y)
```

Donor leaves stray ink behind.

Calls: `raster_edit.donor_glyphs`

### `test_a_much_smaller_donor_is_not_blown_up`

```python
def test_a_much_smaller_donor_is_not_blown_up()
```

A much smaller donor is not enlarged.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`, `raster_edit.LineGeometry`, `raster_edit.donor_glyphs`, `raster_edit.apply`

### `test_a_borrowed_glyph_of_the_wrong_height_is_not_drawn`

```python
def test_a_borrowed_glyph_of_the_wrong_height_is_not_drawn(face)
```

Wrong-height donor not drawn.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`, `raster_edit.LineGeometry`, `raster_edit.apply`, `height`

#### `test_a_borrowed_glyph_of_the_wrong_height_is_not_drawn.height`

```python
def height(im)
```

Measure glyph height.

### `test_a_digit_copied_from_over_a_colored_stamp_leaves_the_color_behind`

```python
def test_a_digit_copied_from_over_a_colored_stamp_leaves_the_color_behind()
```

Copy over a coloured stamp drops the colour.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.render`, `text_renderer.composite`, `raster_edit.LineGeometry`, `raster_edit.apply`

### `test_colored_art_around_text_is_not_taken_for_a_stamp`

```python
def test_colored_art_around_text_is_not_taken_for_a_stamp(art)
```

Coloured art is not a stamp.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.render`, `text_renderer.composite`, `raster_edit.LineGeometry`, `raster_edit.apply`

### `test_clicking_a_slanted_line_reads_all_of_it`

```python
def test_clicking_a_slanted_line_reads_all_of_it(tmp_path, angle)
```

Clicking a slanted line reads all of it.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`, `test_raster_phase6.write_png`, `test_rpc.Client`, `test_raster_phase6.ok`

### `test_print_that_is_a_sliver_of_the_crop_is_still_read_through_a_stamp`

```python
def test_print_that_is_a_sliver_of_the_crop_is_still_read_through_a_stamp()
```

Small print in a crop still read through a stamp.

Calls: `raster_edit._ink_gray`

### `test_a_font_drawn_digit_on_a_clean_image_gets_no_grain`

```python
def test_a_font_drawn_digit_on_a_clean_image_gets_no_grain(tmp_path)
```

No grain on clean images.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`, `raster_edit.Ink`

## core/tests/test_phase1_core.py

Protocol validation, open errors, cancellation, tile cache cap, process lifetime.

Source: [core/tests/test_phase1_core.py](../../../core/tests/test_phase1_core.py)

### `client`

```python
def client(tmp_path)
```

Fixture.

Calls: `test_rpc.Client`

### `_pdf`

```python
def _pdf(path: Path, pages: int=2, **save) -> Path
```

Make a simple PDF.

### `err`

```python
def err(m)
```

Get the error code.

### `test_every_method_has_a_handler_and_models`

```python
def test_every_method_has_a_handler_and_models()
```

Every method has handler and models.

### `test_params_are_validated`

```python
def test_params_are_validated(client, tmp_path)
```

Parameters validated.

Calls: `err`, `_pdf`

### `test_open_reports_document_info`

```python
def test_open_reports_document_info(client, tmp_path)
```

Open reports info.

Calls: `_pdf`

### `test_open_image`

```python
def test_open_image(client, tmp_path)
```

Open an image.

### `test_open_errors`

```python
def test_open_errors(client, tmp_path)
```

Open error codes.

Calls: `err`, `_pdf`

### `test_close_drops_queued_tiles`

```python
def test_close_drops_queued_tiles(client, tmp_path)
```

Close drops queued tiles.

Calls: `_pdf`, `err`

### `test_cancel_queued_tile`

```python
def test_cancel_queued_tile(client, tmp_path)
```

Cancel a queued tile.

Calls: `_pdf`, `err`

### `test_content_key_progress_and_cancel`

```python
def test_content_key_progress_and_cancel(tmp_path)
```

Hash progress and cancel.

Calls: `opener.content_key`

### `_tile`

```python
def _tile(cache: TileCache, doc: str, name: str, size: int, age: float) -> Path
```

Make a cache file of a given age.

### `test_tile_cache_evicts_least_recently_used`

```python
def test_tile_cache_evicts_least_recently_used(tmp_path)
```

LRU eviction.

Calls: `tile_cache.TileCache`, `_tile`

### `test_tile_cache_keeps_open_documents_longest`

```python
def test_tile_cache_keeps_open_documents_longest(tmp_path)
```

Open documents evicted last.

Calls: `tile_cache.TileCache`, `_tile`

### `test_tile_cache_background_eviction_and_tmp_sweep`

```python
def test_tile_cache_background_eviction_and_tmp_sweep(tmp_path)
```

Background eviction and tmp sweep.

Calls: `tile_cache.TileCache`, `_tile`

### `test_worker_closes_least_recent_documents`

```python
def test_worker_closes_least_recent_documents(tmp_path)
```

Workers close least recent documents.

Calls: `_pdf`, `tiles.warm`

### `_alive`

```python
def _alive(pid: int) -> bool
```

Whether a process is alive.

### `_children`

```python
def _children(pid: int) -> list[int]
```

Child process list.

### `test_render_workers_exit_when_the_core_is_killed`

```python
def test_render_workers_exit_when_the_core_is_killed(tmp_path)
```

Workers exit when the core is killed.

Calls: `test_rpc.Client`, `_pdf`, `_children`, `_alive`

### `test_core_exits_cleanly_when_stdin_closes`

```python
def test_core_exits_cleanly_when_stdin_closes(tmp_path)
```

Clean exit when stdin closes.

Calls: `test_rpc.Client`, `_pdf`, `_children`, `_alive`

### `test_tile_png_is_lossless_gray_and_color`

```python
def test_tile_png_is_lossless_gray_and_color()
```

PNG lossless in gray and colour.

Calls: `tiles.encode_png`

## core/tests/test_picture_edit.py

Text in a picture on an ordinary PDF page (a logo in a web page printed to PDF): edited at the picture's own pixels and written back to its own image object, keeping its colour space, bits per component and soft mask; pictures that cannot be edited in place are refused with the reason. The PDFs are generated by the tests.

Source: [core/tests/test_picture_edit.py](../../../core/tests/test_picture_edit.py)

### `logo_png`

```python
def logo_png(text: str=LOGO_TEXT, alpha: bool=True) -> bytes
```

Helper: a logo as a web page has it, coloured text on a transparent background (opaque on white with `alpha=False`).

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`

### `web_page`

```python
def web_page(doc: pymupdf.Document, logo: bytes, rotate: int=0, text_over: bool=False, band=DARK) -> pymupdf.Page
```

Helper: a native page: a coloured band, a line of native text and the logo on the band (rotated, or with native text drawn over it, if asked).

### `logo_line`

```python
def logo_line(text: str=LOGO_TEXT) -> dict
```

Helper: an OCR line over the logo (user space), for checks that refuse before any fit.

### `sha`

```python
def sha(p: Path) -> str
```

File hash.

### `ok`

```python
def ok(m)
```

Assert success and take the result.

### `samples`

```python
def samples(doc: pymupdf.Document, xref: int) -> bytes
```

An image object's decoded samples.

### `the_picture`

```python
def the_picture(doc: pymupdf.Document, pno: int=0) -> tuple[int, int]
```

Helper: the image object and soft mask object of the page's one picture.

### `client`

```python
def client(tmp_path)
```

Fixture: a core indexing the test font alone.

Calls: `test_rpc.Client`

### `_read_logo`

```python
def _read_logo(c, doc_id) -> dict
```

Helper: read the logo's line with a click on it (`ocr.at`).

Calls: `ok`

### `_ink`

```python
def _ink(path: Path, band) -> int
```

Helper: pixels of the logo in a scaled-down rendering (MuPDF scales colour and soft mask apart: an edit that left the colour of erased pixels behind shows their outline there).

### `test_a_logo_on_a_native_page_is_edited_in_its_own_image`

```python
def test_a_logo_on_a_native_page_is_edited_in_its_own_image(client, tmp_path, band, alpha)
```

Light text on a dark band, dark text on a light one, and an opaque logo: `ocr.at` reads the logo, `raster.preview` / `raster.commit` edit its own pixels; after Save As only that picture changed (the check passes, the native text is still there), its colour space, bits and soft mask are kept, and a scaled-down rendering shows no outline of the old digit; turned off, the picture is the original sample for sample; a project replays it the same; the original never changes.

Calls: `web_page`, `logo_png`, `sha`, `the_picture`, `samples`, `ok`, `_read_logo`, `_ink`

### `test_light_text_on_a_dark_ground_is_told_apart`

```python
def test_light_text_on_a_dark_ground_is_told_apart()
```

`inverse.light_text` tells light text on a dark ground from dark text on paper.

Calls: `inverse.light_text`

### `test_pictures_that_cannot_be_edited_in_place_are_refused_saying_why`

```python
def test_pictures_that_cannot_be_edited_in_place_are_refused_saying_why(client, tmp_path, case, reason)
```

A picture other pages use too, a rotated picture, text the page draws over the picture, and native text with no picture under it: `raster.preview` refuses with -32004 and the reason, and `raster.check` gives the same reason up front.

Calls: `logo_png`, `web_page`, `ok`, `logo_line`

### `_page_with`

```python
def _page_with(doc: pymupdf.Document, head: str, data: bytes, rect=pymupdf.Rect(100, 100, 300, 200)) -> int
```

Helper: a native page drawing one image object made from `head` and `data`.

### `_edit_box`

```python
def _edit_box(im: raster.PageImage) -> None
```

Helper: paint a box black (an edit).

### `_render`

```python
def _render(doc: pymupdf.Document) -> np.ndarray
```

Helper: render the first page at 72 dpi.

### `_write_and_check`

```python
def _write_and_check(doc, xref, keep_cs: str | None=None, keep_bpc: str | None=None)
```

Helper: find and load the picture; written back unchanged it is the same bytes; with a box edited, colour space and bits are kept and the rendering changes in that box alone; restored, the same bytes again.

Calls: `_render`, `raster.find_picture`, `raster.load`, `raster.write_back`, `_edit_box`, `raster.restore`

### `test_a_cmyk_picture_stays_cmyk_and_keeps_its_untouched_samples`

```python
def test_a_cmyk_picture_stays_cmyk_and_keeps_its_untouched_samples()
```

A CMYK picture stays CMYK, its untouched samples exactly as they were.

Calls: `_page_with`, `_write_and_check`, `_edit_box`, `raster.write_back`, `samples`

### `test_a_one_bit_picture_stays_one_bit`

```python
def test_a_one_bit_picture_stays_one_bit()
```

A 1-bit picture (JBIG2, CCITT or Flate) stays 1-bit, its /Decode applied once.

Calls: `_page_with`, `_write_and_check`

### `test_a_palette_picture_is_written_in_the_colours_it_stands_for`

```python
def test_a_palette_picture_is_written_in_the_colours_it_stands_for()
```

A palette picture is written back in the colours it stands for (DeviceRGB).

Calls: `_page_with`, `_write_and_check`, `raster.load`, `_edit_box`, `raster.write_back`

### `test_a_jpeg_picture_is_written_back_losslessly`

```python
def test_a_jpeg_picture_is_written_back_losslessly()
```

A JPEG picture is written back losslessly: untouched pixels stay exactly as they were.

Calls: `_write_and_check`, `_edit_box`, `raster.write_back`

### `test_a_compressed_scan_survives_an_edit_and_its_undo`

```python
def test_a_compressed_scan_survives_an_edit_and_its_undo()
```

Regression: writing back or restoring a scan's image used to lose its /Filter (MuPDF drops it from a stream it is not to compress), so a JPEG or Flate scan rendered black after an edit, an undo or turning an edit off.

Calls: `_render`, `raster.load`, `raster.write_back`, `raster.restore`

### `test_pictures_whose_form_cannot_be_kept_are_refused`

```python
def test_pictures_whose_form_cannot_be_kept_are_refused(key, value, reason)
```

Pictures with a colour-key mask, spot colours or 16 bits per component are refused with the reason.

Calls: `_page_with`, `raster.find_picture`

## core/tests/test_raster_phase6.py

Editing text in images and scanned PDFs.

Source: [core/tests/test_raster_phase6.py](../../../core/tests/test_raster_phase6.py)

### `scene`

```python
def scene(texture: float=0.0, neighbour: str | None=None, seed: int=0, blob: float=3) -> np.ndarray
```

Synthetic scan (gradient, grain, table rule, optional texture).

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.composite`, `text_renderer.render`

### `write_png`

```python
def write_png(path: Path, img: np.ndarray) -> Path
```

Write a 300 dpi PNG.

### `as_scanned_pdf`

```python
def as_scanned_pdf(png: Path, out: Path) -> Path
```

Wrap as a scanned PDF.

### `sha`

```python
def sha(p: Path) -> str
```

File hash.

### `client`

```python
def client(tmp_path)
```

Fixture.

Calls: `test_rpc.Client`

### `ok`

```python
def ok(m)
```

Assert success.

### `ocr_line`

```python
def ocr_line(c, doc)
```

Longest OCR line.

Calls: `ok`

### `norm`

```python
def norm(t: str) -> str
```

Drop spaces.

### `test_edit_image_text_end_to_end`

```python
def test_edit_image_text_end_to_end(client, tmp_path, kind)
```

Image edit end to end.

Calls: `write_png`, `scene`, `as_scanned_pdf`, `sha`, `ok`, `ocr_line`, `norm`

### `_apply_scene`

```python
def _apply_scene(rotation: float, new_text: str, span: bool=True)
```

Scene calling `raster_edit.apply` directly, with the ideal result.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.render`, `text_renderer.composite`, `pen`, `raster_edit.apply`, `raster_edit.LineGeometry`

#### `_apply_scene.pen`

```python
def pen(d)
```

Point on a tilted baseline.

### `test_only_the_changed_characters_are_redrawn`

```python
def test_only_the_changed_characters_are_redrawn(rotation)
```

Only changed characters redrawn.

Calls: `_apply_scene`, `centroid_y`

#### `test_only_the_changed_characters_are_redrawn.centroid_y`

```python
def centroid_y(x)
```

Ink centroid height.

### `test_saved_png_has_the_edit_and_keeps_resolution`

```python
def test_saved_png_has_the_edit_and_keeps_resolution(client, tmp_path)
```

Saved PNG has the edit and resolution.

Calls: `write_png`, `scene`, `ok`, `ocr_line`

### `test_blotchy_background_is_repaired`

```python
def test_blotchy_background_is_repaired(client, tmp_path)
```

Blotchy background repaired.

Calls: `write_png`, `scene`, `ok`, `ocr_line`

### `test_dark_blotches_are_refused`

```python
def test_dark_blotches_are_refused(client, tmp_path)
```

Dark blotches refused.

Calls: `write_png`, `scene`, `ok`, `ocr_line`

### `test_overflow_into_the_next_column_is_reported`

```python
def test_overflow_into_the_next_column_is_reported(client, tmp_path)
```

Overflow into next column reported.

Calls: `write_png`, `scene`, `ok`

### `test_raster_edits_round_trip_through_a_project`

```python
def test_raster_edits_round_trip_through_a_project(client, tmp_path)
```

Image edits replay from a project.

Calls: `write_png`, `scene`, `ok`, `ocr_line`

### `test_font_match_on_a_ruled_scan_finds_the_font`

```python
def test_font_match_on_a_ruled_scan_finds_the_font(tmp_path)
```

Font found on a ruled scan.

Calls: `scene`, `pipeline.OcrPipeline`, `models.find_models`, `match.CharBox`, `match._snap_to_gaps`, `match._binarize`, `index.FontIndex`, `match.match`

### `_paper`

```python
def _paper(kind: str, H: int=300, W: int=1500) -> np.ndarray
```

Synthesise paper kinds.

### `test_textured_paper_is_repaired`

```python
def test_textured_paper_is_repaired(kind, ok_)
```

Textured paper repaired.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `_paper`, `text_renderer.render`, `text_renderer.composite`, `raster_edit.apply`, `raster_edit.LineGeometry`

### `test_text_under_a_seal_is_not_changed`

```python
def test_text_under_a_seal_is_not_changed(over_number)
```

Text under a seal refused.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.render`, `text_renderer.composite`, `raster_edit.apply`, `raster_edit.LineGeometry`

### `_red_text`

```python
def _red_text(frame)
```

Red text with various frames.

### `test_only_stamp_shaped_frames_make_red_text_a_seal`

```python
def test_only_stamp_shaped_frames_make_red_text_a_seal(frame, sealed)
```

Only stamp-shaped frames make a seal.

Calls: `_red_text`, `seals.seal_content`

### `test_a_seals_own_text_is_known_and_not_edited`

```python
def test_a_seals_own_text_is_known_and_not_edited()
```

A seal's own text is not edited.

Calls: `_red_text`, `seals.seal_content`, `raster_edit.LineGeometry`, `text_renderer.RenderParams`, `text_renderer.FaceRef`, `raster_edit.apply`

## core/tests/test_raster_replay_cache.py

Replay cache, mid-way preview cancellation, drafts not affecting saves.

Source: [core/tests/test_raster_replay_cache.py](../../../core/tests/test_raster_replay_cache.py)

### `_page`

```python
def _page(kind: str='fibres') -> np.ndarray
```

Synthetic textured page.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `test_raster_phase6._paper`, `text_renderer.composite`, `text_renderer.render`

### `_edits`

```python
def _edits(c, doc)
```

Build edits from OCR results.

Calls: `test_raster_phase6.ok`

### `test_cached_replay_gives_the_same_image_as_a_fresh_one`

```python
def test_cached_replay_gives_the_same_image_as_a_fresh_one(client, tmp_path)
```

Cached replay equals fresh.

Calls: `test_raster_phase6.write_png`, `_page`, `test_raster_phase6.ok`, `_edits`, `test_rpc.Client`

### `_line`

```python
def _line(kind: str)
```

Synthesise a line and geometry.

Calls: `text_renderer.RenderParams`, `text_renderer.FaceRef`, `text_renderer.render`, `text_renderer.composite`, `test_raster_phase6._paper`, `raster_edit.LineGeometry`

### `test_a_cancelled_preview_stops_part_way`

```python
def test_a_cancelled_preview_stops_part_way()
```

Cancelled preview stops part way.

Calls: `_line`, `interrupt.scope`, `raster_edit.apply`

### `test_draft_gives_the_same_verdict`

```python
def test_draft_gives_the_same_verdict(kind)
```

Draft and full quality agree.

Calls: `_line`, `raster_edit.apply`, `interrupt.scope`

## core/tests/test_release_tools.py

Release tooling.

Source: [core/tests/test_release_tools.py](../../../core/tests/test_release_tools.py)

### `test_license_policy_follows_the_agpl_compatibility_table`

```python
def test_license_policy_follows_the_agpl_compatibility_table(expr, ok)
```

License policy follows the table.

Calls: `license_audit.spdx_ok`

### `test_audit_needs_a_reason_to_accept_unknown_licenses`

```python
def test_audit_needs_a_reason_to_accept_unknown_licenses()
```

Unknown licenses need a reason.

Calls: `license_audit.audit`

### `test_update_manifest_merges_platforms_of_one_version`

```python
def test_update_manifest_merges_platforms_of_one_version()
```

Manifest merges platforms.

Calls: `updater_manifest.add`

### `test_every_component_has_the_same_version`

```python
def test_every_component_has_the_same_version()
```

Versions agree.

Calls: `version.read`

## core/tests/test_render_phase5.py

Text renderer, inverse rendering, layout, re-ranking.

Source: [core/tests/test_render_phase5.py](../../../core/tests/test_render_phase5.py)

### `face`

```python
def face(p=SANS)
```

Test face reference.

Calls: `text_renderer.FaceRef`

### `test_rendering_is_deterministic_and_scales`

```python
def test_rendering_is_deterministic_and_scales()
```

Deterministic and scales with size.

Calls: `text_renderer.RenderParams`, `face`, `text_renderer.render`

### `test_rotation_and_blur_keep_the_ink`

```python
def test_rotation_and_blur_keep_the_ink()
```

Rotation and blur keep ink.

Calls: `text_renderer.RenderParams`, `face`, `text_renderer.render`

### `_scene`

```python
def _scene(truth: RenderParams, at=(30.3, 72.6), noise=4.0, seed=1)
```

Synthetic noisy line.

Calls: `text_renderer.render`, `text_renderer.composite`

### `test_inverse_rendering_recovers_the_parameters`

```python
def test_inverse_rendering_recovers_the_parameters(truth)
```

Inverse rendering recovers parameters.

Calls: `_scene`, `inverse.fit`

### `test_level4_rerank_prefers_the_true_font`

```python
def test_level4_rerank_prefers_the_true_font(tmp_path)
```

Re-rank picks the true font.

Calls: `index.FontIndex`, `_scene`, `text_renderer.RenderParams`, `face`, `inverse.rerank`

### `test_rerank_keeps_a_blurred_ming_face`

```python
def test_rerank_keeps_a_blurred_ming_face(tmp_path)
```

A blurred Ming face is not replaced by a sans.

Calls: `index.FontIndex`, `_scene`, `text_renderer.RenderParams`, `face`, `inverse.rerank`

### `test_rotation_ignores_centred_punctuation`

```python
def test_rotation_ignores_centred_punctuation()
```

Rotation ignores centred punctuation.

Calls: `text_renderer.RenderParams`, `face`, `text_renderer.render`, `text_renderer.composite`, `inverse.measure`

### `test_layout_modes`

```python
def test_layout_modes()
```

Layout modes.

Calls: `text_renderer.RenderParams`, `face`, `layout.place`, `text_renderer.render`

### `test_render_fit_rpc_reproduces_a_scanned_line`

```python
def test_render_fit_rpc_reproduces_a_scanned_line(tmp_path)
```

render.fit reproduces a scan line.

Calls: `test_rpc.Client`, `test_ocr_phase3._scanned_pdf`

### `test_tilted_long_line_starts_from_the_right_size`

```python
def test_tilted_long_line_starts_from_the_right_size()
```

Tilted long line starts at the right size.

Calls: `text_renderer.RenderParams`, `face`, `text_renderer.render`, `text_renderer.composite`, `inverse.measure`, `inverse._line_extent`, `inverse._extent_per_em`

## core/tests/test_rpc.py

JSON-RPC of the sidecar and non-blocking dispatch.

Source: [core/tests/test_rpc.py](../../../core/tests/test_rpc.py)

### `class Client`

Test RPC client.

#### `Client.__init__`

```python
def __init__(self, cache_dir: Path, extra_env: dict | None=None)
```

Start the core.

Calls: `self._read`, `self._read_log`

#### `Client._read_log`

```python
def _read_log(self)
```

Drain stderr.

#### `Client._read`

```python
def _read(self)
```

Read replies.

#### `Client.send`

```python
def send(self, method, **params) -> int
```

Send a request.

#### `Client.wait`

```python
def wait(self, pred, timeout=30)
```

Wait for a matching message.

#### `Client.call`

```python
def call(self, method, timeout=30, **params)
```

Send and wait for the reply.

Calls: `self.send`, `self.wait`

#### `Client.close`

```python
def close(self)
```

Close.

### `client`

```python
def client(tmp_path)
```

Fixture.

Calls: `Client`

### `pdf`

```python
def pdf(testset)
```

Fixture: test PDF path.

### `test_ping_and_errors`

```python
def test_ping_and_errors(client)
```

Ping and error codes.

### `test_open_and_render_tile_to_cache_file`

```python
def test_open_and_render_tile_to_cache_file(client, pdf)
```

Open and render a tile to the cache.

### `test_dispatch_stays_responsive_while_rendering`

```python
def test_dispatch_stays_responsive_while_rendering(client, pdf)
```

Dispatch stays responsive.

### `test_tiles_for_pages_scrolled_away_are_dropped`

```python
def test_tiles_for_pages_scrolled_away_are_dropped(client, pdf)
```

Scrolled-away tiles dropped.

### `test_stdout_carries_only_json`

```python
def test_stdout_carries_only_json(client, pdf)
```

stdout carries only JSON.

## core/tests/test_script.py

Script detection.

Source: [core/tests/test_script.py](../../../core/tests/test_script.py)

### `test_script_specific_and_neutral_characters`

```python
def test_script_specific_and_neutral_characters()
```

Specific and neutral characters.

Calls: `script.char_script`, `script.counterparts`

### `test_detect_needs_evidence_and_dominance`

```python
def test_detect_needs_evidence_and_dominance()
```

Detection needs evidence.

Calls: `script.detect`

### `test_flags_only_the_other_script`

```python
def test_flags_only_the_other_script()
```

Only the other script flagged.

Calls: `script.other_script_chars`

### `test_mixed_line_is_flagged_even_without_a_document_script`

```python
def test_mixed_line_is_flagged_even_without_a_document_script()
```

Mixed lines flagged without a document script.

Calls: `script.detect`, `script.suspect_chars`, `script.other_script_chars`

## core/tests/test_search_phase7.py

Find, batch replace, CLI.

Source: [core/tests/test_search_phase7.py](../../../core/tests/test_search_phase7.py)

### `test_normalisation_is_one_to_one_and_matching_only`

```python
def test_normalisation_is_one_to_one_and_matching_only()
```

Normalisation is one to one, matching only.

Calls: `normalize.for_matching`

### `sess`

```python
def sess(request, testset, tmp_path)
```

Fixture.

Calls: `edit_session.EditSession`

### `test_find_across_pages_case_insensitive`

```python
def test_find_across_pages_case_insensitive(sess)
```

Case-insensitive find across pages.

### `test_replace_all_previews_then_applies_as_one_undo_step`

```python
def test_replace_all_previews_then_applies_as_one_undo_step(sess, tmp_path)
```

Replace-all is one undo step.

### `test_several_matches_in_one_operator`

```python
def test_several_matches_in_one_operator(sess)
```

Several matches in one operator.

### `test_missing_glyph_matches_are_reported_not_applied`

```python
def test_missing_glyph_matches_are_reported_not_applied(testset, tmp_path)
```

Missing-glyph matches reported.

Calls: `edit_session.EditSession`

### `run_cli`

```python
def run_cli(*args)
```

Run the CLI.

### `test_cli_find_and_replace`

```python
def test_cli_find_and_replace(testset, tmp_path)
```

CLI find and replace.

Calls: `run_cli`

### `test_cli_reports_skipped_matches`

```python
def test_cli_reports_skipped_matches(testset, tmp_path)
```

CLI reports skips.

Calls: `run_cli`

### `test_find_and_replace_over_rpc`

```python
def test_find_and_replace_over_rpc(testset, tmp_path)
```

Find and replace over RPC.

Calls: `test_rpc.Client`

## core/tests/test_search_regex.py

Regular-expression search, per-match replacements, CLI batches.

Source: [core/tests/test_search_regex.py](../../../core/tests/test_search_regex.py)

### `_expand`

```python
def _expand(pattern, template, original, case_sensitive=True)
```

Helper: expand a template for the first match.

Calls: `pattern.compile_pattern`, `normalize.for_matching`, `pattern.expand`

### `test_groups_come_from_the_original_text`

```python
def test_groups_come_from_the_original_text()
```

Groups are taken from the original text (full-width digits stay full-width).

Calls: `_expand`

### `test_full_width_pattern_characters_are_literals`

```python
def test_full_width_pattern_characters_are_literals()
```

Full-width brackets in a pattern are literals, not groups.

Calls: `pattern.compile_pattern`, `normalize.for_matching`

### `test_case_is_handled_by_the_flag`

```python
def test_case_is_handled_by_the_flag()
```

Case is handled by the IGNORECASE flag.

Calls: `pattern.compile_pattern`

### `test_bad_patterns_and_templates_are_refused`

```python
def test_bad_patterns_and_templates_are_refused(pattern, template)
```

Invalid patterns and templates raise PatternError.

Calls: `pattern.compile_pattern`, `pattern.check_template`

### `sess`

```python
def sess(request, testset, tmp_path)
```

Fixture.

Calls: `edit_session.EditSession`

### `test_regex_find_and_per_match_replace`

```python
def test_regex_find_and_per_match_replace(sess)
```

A regex find with a group template, replaced per match as one undo step.

### `test_regex_without_replacement_and_empty_matches`

```python
def test_regex_without_replacement_and_empty_matches(sess)
```

Without a template, no replacement; empty matches are skipped.

### `test_invalid_regex_and_mismatched_texts_are_refused`

```python
def test_invalid_regex_and_mismatched_texts_are_refused(sess)
```

Invalid patterns and a wrong number of texts are refused.

### `run_cli`

```python
def run_cli(*args)
```

Run the CLI in a subprocess.

### `test_cli_regex_find_and_edit`

```python
def test_cli_regex_find_and_edit(testset, tmp_path)
```

`find` and `edit` with `--regex`; an invalid pattern exits with 1.

Calls: `run_cli`

### `test_cli_batch_over_a_folder`

```python
def test_cli_batch_over_a_folder(testset, tmp_path)
```

A folder batch writes each PDF under its own name, never into the originals, and refuses colliding names.

Calls: `run_cli`

### `test_cli_batch_reports_files_without_a_match`

```python
def test_cli_batch_reports_files_without_a_match(testset, tmp_path)
```

Files without a match give exit status 2.

Calls: `run_cli`

### `test_cli_batch_refuses_names_differing_only_in_case`

```python
def test_cli_batch_refuses_names_differing_only_in_case(testset, tmp_path)
```

Inputs whose names differ only in case are refused as colliding, before anything is written.

Calls: `run_cli`

### `test_cli_batch_names_outputs_after_links_not_targets`

```python
def test_cli_batch_names_outputs_after_links_not_targets(testset, tmp_path)
```

A symbolic link's output takes the link's name, not its target's.

Calls: `run_cli`

### `test_cli_output_into_an_existing_folder`

```python
def test_cli_output_into_an_existing_folder(testset, tmp_path)
```

With one file, `-o` naming an existing folder puts the copy in it under the input's name.

Calls: `run_cli`

### `test_cli_checks_the_pattern_before_any_file`

```python
def test_cli_checks_the_pattern_before_any_file(testset, tmp_path)
```

An invalid pattern is reported once, before any file (an image included) is opened, and nothing is written.

Calls: `run_cli`

### `test_escaped_full_width_characters_are_literals`

```python
def test_escaped_full_width_characters_are_literals()
```

Escaped full-width brackets are literals too; an escaped backslash stays a backslash.

Calls: `pattern.compile_pattern`

### `test_a_runaway_pattern_times_out_instead_of_freezing`

```python
def test_a_runaway_pattern_times_out_instead_of_freezing()
```

A catastrophically backtracking pattern times out, the next search gets a fresh worker, and a cancelled search stops. Needs no test fonts, so it also runs on the Windows runner.

Calls: `regex_worker.search`

### `helv_sess`

```python
def helv_sess(tmp_path)
```

A session on a one-page PDF in a built-in font.

Calls: `EditSession`

### `test_a_session_regex_search_runs_in_the_worker`

```python
def test_a_session_regex_search_runs_in_the_worker(helv_sess, monkeypatch)
```

A session's regex search, with per-match replacements, runs through the worker; a runaway pattern is refused with a message, and the session still searches afterwards. Needs no test fonts.

Calls: `EditSession.find`

### `test_regex_over_rpc`

```python
def test_regex_over_rpc(testset, tmp_path)
```

Regex find and per-match replace over JSON-RPC; an invalid pattern is an error.

Calls: `test_rpc.Client`

## core/tests/test_searchable_scan.py

Searchable scans (an invisible OCR text layer over a whole-page image): find and replace in the CLI and the app no longer change only the hidden text; editing the line as an image keeps the hidden text in step.

Source: [core/tests/test_searchable_scan.py](../../../core/tests/test_searchable_scan.py)

### `searchable_scan`

```python
def searchable_scan(tmp_path: Path, visible: str='', name: str='searchable.pdf') -> Path
```

Helper: the same two lines in invisible text (render mode 3) over a whole-page image; with `visible`, a drawn line below them (a mixed page).

### `hidden_only`

```python
def hidden_only(tmp_path: Path) -> Path
```

Helper: invisible text with no image under it.

### `test_a_searchable_scan_counts_as_a_scan`

```python
def test_a_searchable_scan_counts_as_a_scan(tmp_path)
```

A searchable scan counts as a scan (`page_is_scan`, `reglyph info`); drawn text or no image means it does not.

### `test_cli_refuses_to_edit_only_the_hidden_text`

```python
def test_cli_refuses_to_edit_only_the_hidden_text(tmp_path)
```

`reglyph edit` does not change only the hidden text: the match is `unsupported` with the reason, exit status 2, nothing written.

### `test_cli_still_edits_invisible_text_with_no_image_under_it`

```python
def test_cli_still_edits_invisible_text_with_no_image_under_it(tmp_path)
```

Invisible text with no image under it is edited as usual.

### `test_cli_edits_drawn_text_beside_a_searchable_scan`

```python
def test_cli_edits_drawn_text_beside_a_searchable_scan(tmp_path)
```

Mixed page: drawn text is edited as usual; the invisible text over the image is refused with `HIDDEN_ON_MIXED`.

### `test_the_changed_words_of_a_line`

```python
def test_the_changed_words_of_a_line(old, new, want)
```

`_changed_words` widens the change to whole words (insertions and deletions too; None when the same).

### `test_the_hidden_text_over_the_edited_line_is_found`

```python
def test_the_hidden_text_over_the_edited_line_is_found(tmp_path)
```

`_text_layer_edit` finds the invisible text over the edited line; over a line that reads otherwise it says so, and with no layer there it says nothing.

### `test_the_hidden_text_follows_when_the_reading_has_no_spaces`

```python
def test_the_hidden_text_follows_when_the_reading_has_no_spaces(tmp_path, read, new, want_old, want_new, result)
```

When the OCR reading lacks the layer's spaces, the layer still follows: only the differing characters change and the layer keeps its spacing; characters only added or only removed take a neighbour along.

### `test_only_spaces_changed_leaves_the_layer_alone`

```python
def test_only_spaces_changed_leaves_the_layer_alone(tmp_path)
```

A change of spaces alone leaves the layer as it is.

### `test_a_layer_that_splits_the_words_is_reported`

```python
def test_a_layer_that_splits_the_words_is_reported(tmp_path)
```

A layer that splits the changed words over two operators is left alone, with a note.

### `test_app_treats_a_searchable_scan_as_an_image`

```python
def test_app_treats_a_searchable_scan_as_an_image(client, tmp_path)
```

RPC: `page.kind` says scanned, search still finds the text but marks it not editable, `edit.select` gives no selection, and replace all, commit and preview refuse it and record nothing.

### `test_app_explains_hidden_text_on_a_page_that_also_has_drawn_text`

```python
def test_app_explains_hidden_text_on_a_page_that_also_has_drawn_text(client, tmp_path)
```

RPC mixed page: a click on the invisible text gives a read-only selection with the reason; drawn text stays editable.

### `test_editing_the_image_keeps_the_hidden_text_in_step`

```python
def test_editing_the_image_keeps_the_hidden_text_in_step(tmp_path)
```

RPC end to end (needs the OCR models and test fonts): `ocr.at` reads the line, `raster.commit` edits the image, and the hidden text follows and stays invisible; the saved copy passes the check, and undo puts both back.

## core/tests/test_send_behind.py

Sending a drawing behind the text it covers: the zorder module's cases (pages built from hand-written content streams in a built-in font, so no test fonts are needed), the session's edits, and the RPC.

Source: [core/tests/test_send_behind.py](../../../core/tests/test_send_behind.py)

### `photo`

```python
def photo(w=60, h=20)
```

Make an opaque colourful test image.

### `page_with`

```python
def page_with(stream: bytes, *, rotate=0, extra=None, forms=None)
```

Build a page from a hand-written content stream (built-in font, one image, optional forms and other resources).

Calls: `photo`

### `res`

```python
def res(d, p)
```

The xref of the page's resource dictionary.

### `add_gs`

```python
def add_gs(d, p)
```

Add a half-transparent ExtGState.

Calls: `res`

### `add_multiply`

```python
def add_multiply(d, p)
```

Add an ExtGState with the Multiply blend mode.

Calls: `res`

### `add_oc`

```python
def add_oc(d, p)
```

Add an optional-content group (a layer).

Calls: `res`

### `add_mask`

```python
def add_mask(d, p)
```

Add a stencil mask image (painted in the fill colour).

Calls: `res`

### `add_form`

```python
def add_form(d, p)
```

Add a form holding an image, through show_pdf_page.

Calls: `photo`

### `render`

```python
def render(d, pno=0, dpi=96)
```

Render a page to a pixel array.

### `move_all`

```python
def move_all(doc, pno=0, limit=20)
```

Move every movable cover, one at a time (each move looks at the page again).

Calls: `zorder.find_covers`, `zorder.send_behind`

### `test_send_behind_case`

```python
def test_send_behind_case(case)
```

Each case: the page read back after the moves matches the hand-written result pixel for pixel, with the same words and no cover left; a case with nothing hidden has no cover, a refused one gives a reason.

Calls: `page_with`, `zorder.find_covers`, `move_all`, `render`

### `test_a_cover_names_the_text_it_hides_and_its_colour`

```python
def test_a_cover_names_the_text_it_hides_and_its_colour()
```

A cover names the text it hides, its kind and its colour.

Calls: `zorder.find_covers`, `page_with`

### `test_a_target_still_names_its_drawing_after_another_move`

```python
def test_a_target_still_names_its_drawing_after_another_move()
```

A target still names its drawing after another move; a moved or altered target gives conflict.

Calls: `zorder.find_covers`, `zorder.send_behind`

### `test_a_form_other_pages_draw_is_not_changed`

```python
def test_a_form_other_pages_draw_is_not_changed()
```

A form that other pages draw is not changed (refused with a reason).

Calls: `page_with`, `zorder.find_covers`, `zorder.send_behind`

### `test_keep_is_told_each_stream_before_it_changes`

```python
def test_keep_is_told_each_stream_before_it_changes()
```

keep is called with each stream's bytes before it changes.

Calls: `page_with`, `zorder.find_covers`, `zorder.send_behind`

### `boxed`

```python
def boxed(tmp_path)
```

A session on a page whose amount is hidden under a white box drawn after it (embedded font, so it can be edited).

Calls: `EditSession`

### `_user`

```python
def _user(s, x, y)
```

MuPDF page coordinates to user space.

### `_visible_text`

```python
def _visible_text(path_or_doc, clip=pymupdf.Rect(70, 100, 300, 128)) -> int
```

Dark pixels in the box: none while the box hides the text.

### `test_session_lists_moves_previews_and_undoes`

```python
def test_session_lists_moves_previews_and_undoes(boxed, tmp_path)
```

The session lists covers, previews without keeping, and the move is an edit that can be undone, redone and turned off.

Calls: `_user`, `_visible_text`

### `test_a_text_edit_and_a_move_on_one_page_replay_together`

```python
def test_a_text_edit_and_a_move_on_one_page_replay_together(boxed, tmp_path)
```

A text edit and a move on one page replay together; undoing the text edit keeps the move.

Calls: `_user`, `_visible_text`

### `test_a_saved_copy_shows_the_text_and_passes_the_check`

```python
def test_a_saved_copy_shows_the_text_and_passes_the_check(boxed, tmp_path)
```

A saved copy shows the text and passes the check after saving.

Calls: `_user`, `_visible_text`

### `test_a_project_keeps_the_move`

```python
def test_a_project_keeps_the_move(boxed, tmp_path)
```

A project keeps the move and replays it when opened again.

Calls: `_user`, `_visible_text`, `EditSession.read_project`

### `test_a_bad_target_is_refused`

```python
def test_a_bad_target_is_refused(boxed)
```

A bad target is refused or gives conflict.

### `test_send_behind_over_rpc`

```python
def test_send_behind_over_rpc(tmp_path)
```

The flow the UI uses: a click on hidden text lists what hides it, a preview, the move, the history.

Calls: `Client`

### `annotated`

```python
def annotated(kind='square', *, rotate=0, clip=False)
```

A page whose amount is under an annotation: a square, a text box, a highlight, a half-transparent, locked or hidden one; the page can be turned, or its content put in a Word-like page clip.

### `_changed_outside`

```python
def _changed_outside(before, after, rects, dpi=96) -> int
```

Pixels that changed outside the given boxes (MuPDF page space); something must have changed.

### `test_an_annotation_hiding_text_is_drawn_into_the_page_behind_it`

```python
def test_an_annotation_hiding_text_is_drawn_into_the_page_behind_it(kind)
```

A square and a text-box annotation hiding text: listed with kind, colour and note; after the move the annotation is still there but hidden (`keep_key` told first), the page read back is the same except for the text that now shows, and nothing hides it any more.

Calls: `annotated`, `render`, `zorder.find_covers`, `zorder.send_behind`, `_changed_outside`

### `test_an_annotation_moves_on_a_turned_or_clipped_page`

```python
def test_an_annotation_moves_on_a_turned_or_clipped_page(setup)
```

On a turned page, and on one whose content is in a page clip, the annotation moves too and the text shows.

Calls: `annotated`, `zorder.find_covers`, `zorder.send_behind`, `text_pixels`

#### `test_an_annotation_moves_on_a_turned_or_clipped_page.text_pixels`

```python
def text_pixels()
```

Black or grey pixels (neither the yellow fill nor the blue border).

Calls: `render`

### `test_an_annotation_that_lets_the_text_show_hides_nothing`

```python
def test_an_annotation_that_lets_the_text_show_hides_nothing(kind)
```

A highlight (Multiply), a half-transparent and a hidden annotation hide nothing.

Calls: `zorder.find_covers`, `annotated`

### `test_a_locked_annotation_is_listed_but_not_moved`

```python
def test_a_locked_annotation_is_listed_but_not_moved()
```

A locked annotation is listed with its reason and not moved.

Calls: `annotated`, `zorder.find_covers`, `zorder.send_behind`

### `test_a_page_with_an_annotation_drawn_into_it_can_still_be_edited`

```python
def test_a_page_with_an_annotation_drawn_into_it_can_still_be_edited(tmp_path)
```

In a session: a text-box annotation goes behind the text (a preview keeps nothing), the page's text can still be edited afterwards (the annotation's own text is not page text), the saved copy passes the check, undo puts the annotation's flags back, and a project replays to the same result.

Calls: `EditSession`, `_visible_text`, `_user`, `EditSession.read_project`

### `run_cli`

```python
def run_cli(*args)
```

Run the command line in a child process.

### `three_covers`

```python
def three_covers(tmp_path)
```

A PDF with a white box, a thick black line and an annotation, each over a line of text.

### `test_cli_lists_what_hides_text`

```python
def test_cli_lists_what_hides_text(three_covers)
```

`covers` lists the shape, the line and the annotation with the text each hides; a page out of range is an error.

Calls: `run_cli`

### `test_cli_sends_the_chosen_drawings_behind_their_text`

```python
def test_cli_sends_the_chosen_drawings_behind_their_text(three_covers, tmp_path)
```

`send-behind`: by text (spaces ignored) moves one and passes the check; `--all --kind` moves only those kinds; `--dry-run` writes nothing; nothing found exits 2; the original is never overwritten; one of `--text` and `--all` is required.

Calls: `run_cli`, `EditSession`

## core/tests/test_verify_saved.py

Checking a saved copy (session.verify, edit --verify, compare).

Source: [core/tests/test_verify_saved.py](../../../core/tests/test_verify_saved.py)

### `edited`

```python
def edited(request, testset, tmp_path)
```

Fixture: every "Price" replaced and saved.

Calls: `edit_session.EditSession`

### `test_a_clean_save_passes`

```python
def test_a_clean_save_passes(edited)
```

A clean save passes.

### `test_a_change_outside_the_edits_is_found`

```python
def test_a_change_outside_the_edits_is_found(edited, tmp_path)
```

A mark drawn outside the edits is found, at its place in user space.

### `test_text_that_did_not_change_is_found`

```python
def test_text_that_did_not_change_is_found(edited)
```

An unedited copy: old text remains, new text missing.

### `test_a_band_is_its_area_with_a_margin`

```python
def test_a_band_is_its_area_with_a_margin()
```

A band's padded area: a quarter of the line height up and down, half of it sideways, at least 2 pt.

Calls: `verify.Band`

### `_price_rect`

```python
def _price_rect(path)
```

Helper: where "Price" is on the first page.

### `test_changes_near_an_edit_are_still_found`

```python
def test_changes_near_an_edit_are_still_found(edited, tmp_path, where)
```

Only the edit's own area is expected to change: a column through its row, a mark further along the same row and a pale box are all found.

Calls: `_price_rect`

### `test_the_check_uses_the_edits_of_the_save`

```python
def test_the_check_uses_the_edits_of_the_save(edited)
```

An undo after Save As does not make the saved copy look wrong.

### `test_no_edits_is_reported_as_such`

```python
def test_no_edits_is_reported_as_such(testset, tmp_path)
```

A copy saved without edits passes with zero edits checked.

Calls: `edit_session.EditSession`

### `test_an_unreadable_copy_is_unchecked_not_mismatched`

```python
def test_an_unreadable_copy_is_unchecked_not_mismatched(testset, tmp_path)
```

A copy that cannot be read is reported as unchecked, not as a mismatch.

Calls: `verify.compare`

### `test_compare_refuses_another_page_count`

```python
def test_compare_refuses_another_page_count(testset, tmp_path)
```

Another page count is a mismatch.

Calls: `verify.compare`

### `run_cli`

```python
def run_cli(*args)
```

Run the CLI in a subprocess.

### `test_cli_edit_verify_and_compare`

```python
def test_cli_edit_verify_and_compare(testset, tmp_path)
```

`edit --verify` and `compare` on the command line.

Calls: `run_cli`

### `test_verify_an_edited_image_over_rpc`

```python
def test_verify_an_edited_image_over_rpc(tmp_path)
```

An image edit saved as PNG, JPEG, PDF and WebP passes the check over JSON-RPC.

Calls: `test_rpc.Client`

## core/tests/test_session_safety.py

Safety: copies of one file, closing waits, RPC cannot overwrite documents.

Source: [core/tests/test_session_safety.py](../../../core/tests/test_session_safety.py)

### `client`

```python
def client(tmp_path)
```

Fixture.

Calls: `test_rpc.Client`

### `_edit`

```python
def _edit(c, doc, ann, text)
```

Make one edit.

Calls: `conftest.char_point`, `test_edit_rpc.ok`

### `test_a_copy_of_the_same_file_is_a_document_of_its_own`

```python
def test_a_copy_of_the_same_file_is_a_document_of_its_own(client, testset, tmp_path)
```

A copy is its own document.

Calls: `test_edit_rpc.ok`, `_edit`

### `test_closing_waits_for_work_in_progress_then_refuses`

```python
def test_closing_waits_for_work_in_progress_then_refuses(testset, tmp_path)
```

Closing waits then refuses new work.

Calls: `edit_session.EditSession`, `busy`

#### `test_closing_waits_for_work_in_progress_then_refuses.busy`

```python
def busy()
```

Simulated work holding the document.

### `test_bench_report_never_overwrites_a_document`

```python
def test_bench_report_never_overwrites_a_document(client, testset, tmp_path)
```

Bench report never overwrites a document.

Calls: `test_edit_rpc.ok`

### `test_bench_report_goes_to_the_file_named_at_start`

```python
def test_bench_report_goes_to_the_file_named_at_start(testset, tmp_path)
```

Report goes to the file named at start.

Calls: `test_rpc.Client`, `test_edit_rpc.ok`

## core/tests/test_spike_a_edit.py

Spike A: click, change one digit, save as.

Source: [core/tests/test_spike_a_edit.py](../../../core/tests/test_spike_a_edit.py)

### `_edit`

```python
def _edit(testset, kind, tmp_path, new='5')
```

Perform one single-character edit.

Calls: `mupdf_backend.PdfDocument`, `conftest.char_point`

### `test_hit_test_digit_reports_char_font_and_style`

```python
def test_hit_test_digit_reports_char_font_and_style(testset, kind)
```

Hit test reports character, font, style.

Calls: `mupdf_backend.PdfDocument`, `conftest.char_point`

### `test_hit_test_mixed_script`

```python
def test_hit_test_mixed_script(testset, kind, ch)
```

Mixed script hit test.

Calls: `mupdf_backend.PdfDocument`, `conftest.char_point`

### `test_hit_test_simplified_line_uses_its_own_font`

```python
def test_hit_test_simplified_line_uses_its_own_font(testset, kind)
```

Simplified line uses its own font.

Calls: `mupdf_backend.PdfDocument`, `conftest.char_point`

### `test_hit_test_outside_text_returns_none`

```python
def test_hit_test_outside_text_returns_none(testset, kind)
```

Blank area returns None.

Calls: `mupdf_backend.PdfDocument`

### `test_edited_text_is_extractable_by_two_parsers`

```python
def test_edited_text_is_extractable_by_two_parsers(testset, kind, tmp_path)
```

Two parsers extract the new text.

Calls: `_edit`

### `test_edit_reuses_original_font_and_glyph`

```python
def test_edit_reuses_original_font_and_glyph(testset, kind, tmp_path)
```

Original font and glyph reused.

Calls: `_edit`

### `_render_mupdf`

```python
def _render_mupdf(path, page)
```

Render with MuPDF.

### `_render_pdfium`

```python
def _render_pdfium(path, page)
```

Render with PDFium.

### `test_only_edited_glyph_pixels_change`

```python
def test_only_edited_glyph_pixels_change(testset, kind, render, tmp_path)
```

Only edited pixels change.

Calls: `_edit`

### `test_only_the_operand_bytes_change`

```python
def test_only_the_operand_bytes_change(testset, kind, tmp_path)
```

Only operand bytes change.

Calls: `_edit`

### `test_images_and_font_programs_byte_identical`

```python
def test_images_and_font_programs_byte_identical(testset, kind, tmp_path)
```

Images and fonts byte-identical.

Calls: `_edit`

### `test_missing_glyph_in_subset_is_refused_and_doc_untouched`

```python
def test_missing_glyph_in_subset_is_refused_and_doc_untouched(testset)
```

Missing subset glyph refused.

Calls: `mupdf_backend.PdfDocument`, `conftest.char_point`

### `test_empty_glyph_slot_in_subset_is_not_treated_as_present`

```python
def test_empty_glyph_slot_in_subset_is_not_treated_as_present(testset)
```

Empty glyph slot is not present.

Calls: `mupdf_backend.PdfDocument`, `conftest.char_point`

### `test_truetype_simple_subset_has_all_ascii`

```python
def test_truetype_simple_subset_has_all_ascii(testset)
```

ReportLab subset has all ASCII.

Calls: `mupdf_backend.PdfDocument`, `conftest.char_point`

### `test_wider_glyph_reports_overflow_and_is_not_applied`

```python
def test_wider_glyph_reports_overflow_and_is_not_applied(testset)
```

Wider glyph reports overflow.

Calls: `mupdf_backend.PdfDocument`, `conftest.char_point`

### `test_save_as_refuses_to_overwrite_original`

```python
def test_save_as_refuses_to_overwrite_original(testset, kind)
```

Refuses to overwrite.

Calls: `mupdf_backend.PdfDocument`

## core/tests/test_stdio_encoding.py

stdio is always UTF-8.

Source: [core/tests/test_stdio_encoding.py](../../../core/tests/test_stdio_encoding.py)

### `test_a_chinese_file_name_arrives_whole_under_a_western_code_page`

```python
def test_a_chinese_file_name_arrives_whole_under_a_western_code_page(tmp_path)
```

Chinese file name intact under a Western code page.

### `test_workers_are_not_handed_the_rpc_pipe`

```python
def test_workers_are_not_handed_the_rpc_pipe()
```

Workers do not get the RPC pipe.

### `test_the_command_line_writes_utf8_under_a_western_code_page`

```python
def test_the_command_line_writes_utf8_under_a_western_code_page(tmp_path)
```

With a cp1252 system code page (Windows output to a pipe), the command line still writes the Chinese file names in its JSON reports and messages whole, as UTF-8: send-behind and edit.

Calls: `cli`

#### `test_the_command_line_writes_utf8_under_a_western_code_page.cli`

```python
def cli(*args)
```

Run the command line in a child process under cp1252; return the exit code and the output read back as UTF-8.

## core/tests/test_type1_fonts.py

Type 1 editing, substitutes, font preference, size matching.

Source: [core/tests/test_type1_fonts.py](../../../core/tests/test_type1_fonts.py)

### `make`

```python
def make(fontname='tiro', text='Total 109,800 due')
```

Make a PDF using standard fonts.

### `embed_cff`

```python
def embed_cff(doc, encoding='/WinAnsiEncoding')
```

Replace a standard font with embedded CFF.

### `replace`

```python
def replace(doc, old, new)
```

Replace some text.

Calls: `editor.PdfEditor`, `editor.Anchor`

### `test_standard_font_text_is_edited_in_place`

```python
def test_standard_font_text_is_edited_in_place(fontname)
```

Standard font edited in place.

Calls: `make`, `replace`

### `test_embedded_cff_type1_is_edited`

```python
def test_embedded_cff_type1_is_edited(encoding)
```

Embedded CFF Type1 edited.

Calls: `embed_cff`, `make`, `replace`

### `test_standard_widths_match_the_renderer`

```python
def test_standard_widths_match_the_renderer()
```

Standard widths match renderer.

Calls: `make`, `font_codec.load_codec`

### `test_standard_encoding_quotes`

```python
def test_standard_encoding_quotes()
```

StandardEncoding quotes.

Calls: `make`, `font_codec.load_codec`

### `test_missing_character_is_reported`

```python
def test_missing_character_is_reported()
```

Missing character reported.

Calls: `replace`, `make`

### `test_other_non_embedded_type1_is_refused`

```python
def test_other_non_embedded_type1_is_refused()
```

Other non-embedded Type1 refused.

Calls: `make`, `font_codec.load_codec`

### `test_characters_a_font_cannot_get_are_drawn_by_a_substitute`

```python
def test_characters_a_font_cannot_get_are_drawn_by_a_substitute(tmp_path)
```

Substitute draws missing characters.

Calls: `index.FontIndex`, `make`, `editor.PdfEditor`, `embed.FallbackFonts`, `editor.Anchor`

### `_make_test_font`

```python
def _make_test_font(path: Path, postscript_name: str, chars: str='Ω', fs_type: int=0, box: tuple[int, int]=(0, 700)) -> Path
```

Make a tiny embeddable test font.

### `_test_index`

```python
def _test_index(tmp_path, fonts: list[tuple[str, str, int]])
```

Index of test fonts.

Calls: `_make_test_font`, `index.FontIndex`

### `test_preferred_installed_face_wins_over_automatic_list`

```python
def test_preferred_installed_face_wins_over_automatic_list(tmp_path)
```

Preference beats automatic list.

Calls: `_test_index`, `embed.FallbackFonts`

### `test_installed_copy_of_original_still_precedes_user_preference`

```python
def test_installed_copy_of_original_still_precedes_user_preference(tmp_path)
```

Full copy of original still first.

Calls: `_test_index`, `embed.FallbackFonts`

### `test_unusable_preference_falls_through_to_automatic`

```python
def test_unusable_preference_falls_through_to_automatic(tmp_path, preferred_chars, fs_type)
```

Unusable preference falls through.

Calls: `_test_index`, `embed.FallbackFonts`

### `test_replay_and_project_keep_the_preferred_face`

```python
def test_replay_and_project_keep_the_preferred_face(tmp_path)
```

Replay and project keep preference.

Calls: `_test_index`, `make`, `edit_session.EditSession`, `edit_session.Selection`, `EditSession.read_project`, `edit_session.EditRecord`

### `test_pdf_edit_rpcs_pass_and_record_the_preferred_face`

```python
def test_pdf_edit_rpcs_pass_and_record_the_preferred_face(tmp_path)
```

RPC passes and records preference.

Calls: `_make_test_font`, `make`, `test_rpc.Client`

### `test_fonts_covering_rpc_lists_sorted_embeddable_unique_faces`

```python
def test_fonts_covering_rpc_lists_sorted_embeddable_unique_faces(tmp_path)
```

fonts.covering sorted, embeddable, unique.

Calls: `_make_test_font`, `test_rpc.Client`

### `test_the_substitute_keeps_the_class_of_the_original`

```python
def test_the_substitute_keeps_the_class_of_the_original(base, want)
```

Substitute keeps the class.

Calls: `substitute._classify`

### `test_substitute_preference_order`

```python
def test_substitute_preference_order(tmp_path, base, text, installed, want)
```

Substitute preference order.

Calls: `_test_index`, `substitute.substitute`

### `_box`

```python
def _box(x0, y0, x1, y1)
```

Rectangle outline.

### `test_size_match_scales_and_shifts_to_the_original`

```python
def test_size_match_scales_and_shifts_to_the_original()
```

Size match scales and shifts.

Calls: `shape.match_size`, `_box`

### `test_class_is_read_from_stroke_contrast`

```python
def test_class_is_read_from_stroke_contrast(horizontal, want)
```

Class from stroke contrast.

Calls: `_box`, `shape.class_from_strokes`

### `test_a_name_that_says_nothing_follows_the_strokes`

```python
def test_a_name_that_says_nothing_follows_the_strokes()
```

Uninformative name follows strokes.

Calls: `substitute._classify`

### `test_text_rise_is_tracked`

```python
def test_text_rise_is_tracked()
```

Text rise tracked.

Calls: `content_stream.text_ops`

### `test_a_substitute_is_drawn_at_the_size_of_the_original`

```python
def test_a_substitute_is_drawn_at_the_size_of_the_original(tmp_path, rise)
```

Substitute drawn at original size.

Calls: `_make_test_font`, `index.FontIndex`, `make`, `editor.PdfEditor`, `embed.FallbackFonts`, `editor.Anchor`

### `test_resized_full_width_characters_keep_their_pitch`

```python
def test_resized_full_width_characters_keep_their_pitch(tmp_path, layout)
```

Resized full-width keep pitch.

Calls: `_test_index`, `make`, `editor.PdfEditor`, `embed.FallbackFonts`, `shape.SizeMatch`, `editor.Anchor`, `editor.Layout`

### `test_bundled_faces_stand_in`

```python
def test_bundled_faces_stand_in(tmp_path, base, text, installed, want)
```

Bundled faces stand in.

Calls: `_test_index`, `substitute.substitute`

### `test_bundled_fonts_are_indexed_unless_folders_are_given`

```python
def test_bundled_fonts_are_indexed_unless_folders_are_given(monkeypatch)
```

Bundled fonts indexed by default.

Calls: `index.default_font_dirs`, `index.bundled_font_dir`

## core/tests/test_type3_fonts.py

Type3 fonts (Chrome and Skia write fonts they cannot embed this way): codes, characters, widths and glyphs are read, the rest of the page is no longer blocked, a Type3 glyph is edited with the font's own glyphs, and a missing one is reported; Chrome's one-glyph operators are joined without changing the page, so a whole number is found and edited. The fonts are built by hand (every glyph a box), so nothing depends on Chrome or installed fonts.

Source: [core/tests/test_type3_fonts.py](../../../core/tests/test_type3_fonts.py)

### `type3_pdf`

```python
def type3_pdf(path, matrix='0.01 0 0 0.01 0 0', extra_glyphs=(), with_helv=True, image_glyph=False)
```

Helper: Type3 text drawn as Chrome does (one Tj per glyph, placed with Td), and a Helvetica line below.

### `test_a_type3_font_is_read`

```python
def test_a_type3_font_is_read(tmp_path)
```

Characters, widths through `/FontMatrix`, glyph presence (.notdef has none), outlines and the font's name.

### `test_a_flipped_font_matrix_keeps_outlines_upright`

```python
def test_a_flipped_font_matrix_keeps_outlines_upright(tmp_path)
```

Chrome's y-down `/FontMatrix`: outlines still come out y up.

### `test_a_skewed_font_matrix_is_refused_with_the_reason`

```python
def test_a_skewed_font_matrix_is_refused_with_the_reason(tmp_path)
```

A skewed `/FontMatrix` is refused, saying it is a Type 3 font.

### `test_a_glyph_drawn_only_as_an_image_counts_as_no_glyph`

```python
def test_a_glyph_drawn_only_as_an_image_counts_as_no_glyph(tmp_path)
```

A glyph drawn only as an image counts as no glyph.

### `test_a_type3_font_no_longer_blocks_the_page`

```python
def test_a_type3_font_no_longer_blocks_the_page(tmp_path)
```

The Helvetica text on the same page can be edited.

### `test_a_type3_glyph_is_edited_with_the_font_s_own_glyph`

```python
def test_a_type3_glyph_is_edited_with_the_font_s_own_glyph(tmp_path)
```

A Type3 glyph is replaced by another glyph of the font, still drawn in the Type3 font.

### `test_a_character_the_type3_font_lacks_is_reported`

```python
def test_a_character_the_type3_font_lacks_is_reported(tmp_path)
```

Without a font index, a missing character is refused, naming the font.

### `test_a_run_of_one_glyph_operators_is_joined_and_draws_the_same`

```python
def test_a_run_of_one_glyph_operators_is_joined_and_draws_the_same(tmp_path)
```

Chrome-style one-glyph operators are joined into one; the page renders pixel for pixel the same, and the glyphs after the run (with no Td, or placed from the line start) stay where they were.

### `test_a_joined_run_is_edited_whole`

```python
def test_a_joined_run_is_edited_whole(tmp_path)
```

The whole number is edited: a wider character pushes the rest along; what follows the run and the Helvetica line do not move.

### `test_find_sees_a_joined_run`

```python
def test_find_sees_a_joined_run(tmp_path)
```

Search finds the whole number in the joined run.

### `test_runs_whose_widths_are_not_whole_are_left_alone`

```python
def test_runs_whose_widths_are_not_whole_are_left_alone(tmp_path)
```

Runs whose widths are not whole numbers are not joined.

### `test_runs_mupdf_would_draw_otherwise_are_left_alone`

```python
def test_runs_mupdf_would_draw_otherwise_are_left_alone(tmp_path)
```

Runs MuPDF would draw with another width (`/FontMatrix` 0.01, width 60 giving 599) are not joined.

## core/tests/test_windows_startup.py

Startup of the Windows folder (simulated with the local interpreter).

Source: [core/tests/test_windows_startup.py](../../../core/tests/test_windows_startup.py)

### `test_the_core_starts_from_sitecustomize_with_working_workers`

```python
def test_the_core_starts_from_sitecustomize_with_working_workers(tmp_path)
```

Starts from sitecustomize with workers.

### `test_a_core_that_cannot_load_exits_instead_of_reading_requests`

```python
def test_a_core_that_cannot_load_exits_instead_of_reading_requests(tmp_path)
```

A core that cannot load exits and says why.

## core/tests/test_worker_exit.py

Render and OCR workers end when their core leaves with `os._exit` (as the Windows core always does).

Source: [core/tests/test_worker_exit.py](../../../core/tests/test_worker_exit.py)

### `alive`

```python
def alive(pid: int) -> bool
```

Whether the process is still running; on Windows from its exit code through a process handle.

### `test_worker_exits_when_its_core_leaves_with_os_exit`

```python
def test_worker_exits_when_its_core_leaves_with_os_exit(tmp_path, pool)
```

The parent leaves with `os._exit` while its pool runs; the worker must end within 15 s.

### `test_regex_worker_exits_when_its_core_leaves_mid_search`

```python
def test_regex_worker_exits_when_its_core_leaves_mid_search(tmp_path)
```

The parent leaves with `os._exit` while the regex child is stuck in a backtracking match; the child must end within 5 s on Windows (the job object) and 15 s on POSIX (the alarm).

## core/tests/test_word_pdf.py

PDFs exported by Word (no ToUnicode, width 0).

Source: [core/tests/test_word_pdf.py](../../../core/tests/test_word_pdf.py)

### `_word_like_pdf`

```python
def _word_like_pdf(path: Path) -> Path
```

Make a Word-like PDF.

### `word_pdf`

```python
def word_pdf(tmp_path_factory) -> Path
```

Fixture.

Calls: `_word_like_pdf`

### `test_glyphs_are_found_through_the_encoding`

```python
def test_glyphs_are_found_through_the_encoding(word_pdf)
```

Glyphs found through the encoding.

Calls: `font_codec.load_codec`

### `_render`

```python
def _render(page) -> np.ndarray
```

Render a page.

### `test_new_digits_get_their_real_width`

```python
def test_new_digits_get_their_real_width(word_pdf)
```

New digits get real widths.

Calls: `edit_session.EditSession`, `_render`
