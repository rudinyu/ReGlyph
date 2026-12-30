"""JSON-RPC method catalogue shared by the core and the UI.

Every method is declared once here with Pydantic models for its params and
result. The server validates incoming params against them, and
``reglyph_core.rpc.schema`` turns the same models into the TypeScript types
the UI uses (architecture plan section 10: one definition, no hand-written
copies on either side).

Notifications (core -> UI, no id):
  core.ready      CoreReady
  rpc.progress    Progress      long-running request reports progress
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ErrorCode(IntEnum):
    PARSE = -32700
    INVALID_REQUEST = -32600  # not a JSON-RPC request object, or an id that is neither a string nor an integer
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602
    INTERNAL = -32603
    # application errors (-32000 .. -32099)
    STALE = -32001  # tile scrolled out of view; dropped without rendering
    CANCELLED = -32002
    NOT_FOUND = -32003  # file or document id does not exist
    UNSUPPORTED = -32004  # file type the core cannot open
    NEEDS_PASSWORD = -32005  # encrypted document
    SIGNATURE_NOT_ACKNOWLEDGED = -32006  # editing a signed PDF needs the user's confirmation
    SOURCE_CHANGED = -32007  # project file: the original file is missing or was modified
    REFUSED = -32008  # e.g. Save As onto the original file


class RpcFailure(Exception):
    """Raised by handlers to answer with a specific JSON-RPC error."""

    def __init__(self, code: ErrorCode, message: str, data: dict | None = None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


class Model(BaseModel):
    # Results always carry every field, so defaults are "required" in the
    # serialization schema the TypeScript types are generated from.
    model_config = ConfigDict(extra="forbid", frozen=True, json_schema_serialization_defaults_required=True)


class Empty(Model):
    pass


# ---------------------------------------------------------------- notifications


class CoreReady(Model):
    pid: int
    version: str
    render_workers: int


class Progress(Model):
    id: int | str
    done: int
    total: int
    stage: str = ""


# ---------------------------------------------------------------- core.*


class Pong(Model):
    pong: bool
    t: float


class CoreStats(Model):
    rendered: int
    cached: int
    dropped: int
    queued: int
    inflight: int
    open_documents: int
    tile_cache_bytes: int
    tile_cache_limit_bytes: int


class CorePaths(Model):
    tile_dir: str
    preview_dir: str
    work_dir: str


class CancelParams(Model):
    id: int | str = Field(description="id of the request to cancel")


class Cancelled(Model):
    cancelled: bool


class LogParams(Model):
    message: str
    level: Literal["debug", "info", "warn", "error"] = "info"


class Ok(Model):
    ok: bool = True


# ---------------------------------------------------------------- session.*


class OpenParams(Model):
    path: str
    password: str | None = Field(None, max_length=1024,
                                 description="for a PDF that needs one to open (NEEDS_PASSWORD); kept in memory only")


class PageSize(Model):
    w: float = Field(description="page width in PDF points (rotation applied)")
    h: float
    to_user: list[float] = Field(default_factory=lambda: [1, 0, 0, 1, 0, 0],
                                 description="view (pt, top-left origin) -> PDF user space, [a b c d e f]")
    to_view: list[float] = Field(default_factory=lambda: [1, 0, 0, 1, 0, 0],
                                 description="PDF user space -> view (pt, top-left origin)")


DocumentKind = Literal["pdf", "image"]


class DocumentInfo(Model):
    doc_id: str
    name: str
    kind: DocumentKind
    page_count: int
    pages: list[PageSize]
    is_signed: bool
    file_bytes: int
    recovery_edits: int = Field(0, description="unsaved edits from an earlier session that can be restored")


class DocParams(Model):
    doc_id: str


# ---------------------------------------------------------------- view.* / page.*


class VisibleParams(Model):
    doc_id: str
    first: int
    last: int


class TileParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    scale: float = Field(gt=0, le=16)
    tx: int = Field(-1, ge=-1, description="tile column, -1 = whole page thumbnail")
    ty: int = Field(-1, ge=-1)
    tile_px: int = Field(1024, ge=64, le=4096)
    rev: int = Field(0, ge=0, description="page revision the UI expects (bumped by edits); 0 = the page as opened")
    fmt: Literal["png", "jpeg"] = "png"


class TileResult(Model):
    file: str
    cached: bool
    w: int | None = None
    h: int | None = None


# ---------------------------------------------------------------- edit.* (phase 2)

LayoutName = Literal["align_left", "align_right", "align_center", "align_decimal", "fit_box"]


class Selection(Model):
    page: int
    op: int
    start: int
    end: int
    text: str
    kind: Literal["text", "number"]
    rect: list[float] = Field(description="PDF user space [x0, y0, x1, y1]")
    font: str
    font_size: float
    embedded: bool
    editable: bool
    reason: str = ""
    default_layout: LayoutName = "align_left"
    direction: list[float] = Field(default_factory=lambda: [1.0, 0.0], min_length=2, max_length=2,
                                   description="user space: the way the text runs, [0, -1] for vertical text")
    end_op: int | None = Field(None, description="the last operator, when several draw the text; end counts on "
                                                 "through their glyphs")
    color: list[float] | None = Field(None, description="the text's fill colour as drawn, r, g, b each 0-1, when known")


class SelectParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    x: float = Field(description="PDF user space")
    y: float
    mode: Literal["char", "word", "line"] = "word"


class Cover(Model):
    target: str = Field(description="names the drawing for edit.send_behind (opaque)")
    kind: Literal["image", "shape", "line", "annotation"]
    colour: list[float] | None = Field(None, description="a shape's fill or a line's colour, RGB 0..1")
    rect: list[float] = Field(description="PDF user space: what the drawing covers")
    text_rect: list[float] = Field(description="PDF user space: the text it hides")
    text: str = Field(description="the hidden characters, in drawing order")
    movable: bool
    reason: str = Field("", description="why it cannot be moved")
    notes: list[str] = Field(default_factory=list,
                             description="what else moves: form, form_text, outline, tag, shared_form, annotation")


class AddedBox(Model):
    """Where and how a text added to a page stands (upright as the page is seen)."""
    x: float = Field(description="PDF user space: start of the first line's baseline")
    y: float
    size: float = Field(ge=1, le=1000, description="points")
    font: str = Field("", description="installed PostScript name; empty = chosen for the text")
    color: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0], min_length=3, max_length=3, description="RGB 0..1")
    width: float | None = Field(None, gt=0, le=20000, description="points: longer lines are broken; null = one line")
    formula: Literal["", "simple", "math", "chem"] = Field(
        "", description="the text is a formula: written the simple way, LaTeX (math), or mhchem (chem)")
    hide: int | None = Field(None, ge=1, description="the picture this stands in place of (opaque)")


class AddedText(Model):
    edit_id: str
    page: int
    text: str
    box: AddedBox
    rect: list[float] = Field(description="PDF user space")


class SplitObject(Model):
    edit_id: str = Field(description="the rebuild's split record (ADR 0015)")
    page: int
    part: str = Field(description="which object of the split: b<n> a picture, r<n> a line")
    kind: Literal["picture", "line"]
    rect: list[float] = Field(description="PDF user space, where it stands now")


class SelectResult(Model):
    selection: Selection | None
    added: AddedText | None = Field(None, description="a text added in ReGlyph under the point (then no selection)")
    object: SplitObject | None = Field(None, description="a picture or line a rebuilt page was split into, "
                                       "under the point where there is no text")
    covers: list[Cover] = Field(default_factory=list,
                                description="drawings hiding the text under the point (also without a selection)")


class SplitObjects(Model):
    objects: list[SplitObject]


class ObjectEditParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    edit_id: str
    part: str
    dx: float = Field(0.0, description="how far to move it, PDF user space pt")
    dy: float = 0.0
    remove: bool = Field(False, description="take it off the page instead")
    acknowledge_signature: bool = False


class ObjectEditResult(Model):
    status: EditStatusName
    edit_id: str
    changes: Changes


class TextObjectsParams(Model):
    doc_id: str
    page: int = Field(ge=0)


class TextObject(Model):
    rect: list[float] = Field(description="PDF user space [x0, y0, x1, y1]")
    editable: bool


class TextObjects(Model):
    objects: list[TextObject] = Field(description="the visible pieces of text of a page, in drawing order")


class TextStyle(Model):
    width: float = Field(1.0, ge=0.2, le=5, description="width of the glyphs on the screen, 1 = as the old text")
    height: float = Field(1.0, ge=0.2, le=5, description="height of the glyphs on the screen, 1 = as the old text")
    box_width_pt: float | None = Field(None, gt=0, le=20000,
                                       description="break the text into lines (or columns) no longer than this (PDF points)")
    dx_pt: float = Field(0.0, ge=-20000, le=20000, description="move the text to the right, as seen on the screen")
    dy_pt: float = Field(0.0, ge=-20000, le=20000, description="... and down")
    push: bool = Field(False, description="without enough room, move the text beside it on the line along")
    align: Literal["align_left", "align_center", "align_right"] | None = Field(
        None, description="with box_width_pt: the side of the box its lines stand at; null: the side that stays")
    color: list[float] | None = Field(None, min_length=3, max_length=3, description=(
        "the fill colour of the new text, r, g, b each 0-1; null: the old text's"))


class EditParams(Model):
    doc_id: str
    selection: Selection
    text: str = Field(description="line breaks start a new line")
    style: TextStyle | None = Field(None, description="another size or a text box; PDF text only")
    layout: LayoutName | None = Field(None, description="both at once, for callers that do not tell grow and align "
                                                        "apart: what stays in place")
    grow: Literal["left", "right"] | None = Field(None, description="the way the box gets longer when the text needs "
                                                                    "more room; null: the side with room")
    align: LayoutName | None = Field(None, description="the side of the box the text stands at when it is shorter than "
                                                       "the box; null: automatic")
    allow_overflow: bool = False
    preferred_font: str | None = Field(None, description="preferred installed fallback face (PostScript name)")


class PreviewParams(EditParams):
    scale: float = Field(2.0, gt=0, le=16)


EditStatusName = Literal["ok", "missing_glyph", "overflow", "unsupported", "conflict"]


class EditCheck(Model):
    status: EditStatusName
    layout: LayoutName | None = Field(None, description="the layout used, also when it was chosen automatically")
    detail: str
    text: str = Field(description="text that will be written")
    suggested: str = Field("", description="a number as the document writes them, if it was typed otherwise; only a hint")
    width_delta_pt: float
    overflow_pt: float
    missing: list[str]
    fallback_font: str = Field("", description="installed font supplying glyphs the embedded subset lacks")
    substituted: bool = Field(False, description="the fallback font is a stand-in, not the original's own")
    overflow_axis: Literal["x", "y"] = Field("x", description="y: it reaches into the lines above or below")
    room_pt: float = Field(0, description="free width beside the old text, where the new text grows to")
    lines: int = Field(1, description="lines the new text takes")
    in_cell: bool = Field(False, description="with an overflow: it would go over the side of its table cell")
    pushed_pt: float = Field(0, description="how far the text after it on the line moves to make room; negative: the text before it moves back")


class PreviewResult(EditCheck):
    file: str | None = None
    rect: list[float] | None = Field(None, description="PDF user space area the image covers")
    w: int | None = None
    h: int | None = None


class EditInfo(Model):
    id: str
    timestamp: str
    page: int
    old_text: str
    new_text: str
    layout: LayoutName
    allow_overflow: bool
    enabled: bool
    kind: Literal["text", "number", "image", "shape", "line", "annotation"]
    status: str
    engine: Literal["pdf_text", "raster", "outline", "send_behind", "insert", "objects", "paste", "drop"] = "pdf_text"
    colour: list[float] | None = Field(None, description="send_behind of a shape or line: its colour, RGB 0..1")
    style: TextStyle | None = None
    lifted: bool = Field(False, description="took what lies over the text off (a stamp, a watermark, a picture)")
    seal: bool = Field(False, description="lifted: it is a seal (guessed, or the user's word: edit.set_seal); a seal goes "
                                          "back only while nothing under it changed")
    rebuilt: bool = Field(False, description="a page's text lines taken off the picture to be written again as text")


class History(Model):
    edits: list[EditInfo]
    can_undo: bool
    can_redo: bool


class Changes(Model):
    page_revs: dict[str, int] = Field(description="page index (as string) -> new revision")
    history: History


class CommitParams(EditParams):
    acknowledge_signature: bool = False


class CommitResult(EditCheck):
    edit_id: str | None
    changes: Changes


class InsertField(Model):
    kind: Literal["rule", "gap"] = Field(description="rule: the blank above a ruled line; gap: between two texts on a row")
    rect: list[float] = Field(description="PDF user space")


class InsertFields(Model):
    fields: list[InsertField]


class InsertSuggestParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    x: float = Field(description="PDF user space")
    y: float
    look: bool = Field(False, description="on a scan, also read the text beside it to match font, size and colour "
                                          "(takes a moment)")


class InsertSuggestion(Model):
    box: AddedBox
    field: list[float] | None = Field(None, description="the blank the point lies in (user space)")
    seal: bool = Field(False, description="the point lies in a seal: no text can be added there")


class InsertPreviewParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    box: AddedBox
    text: str
    scale: float = Field(2.0, gt=0, le=16)
    edit_id: str | None = Field(None, description="the added text being changed")


class InsertCheck(Model):
    status: Literal["ok", "missing_glyph", "seal", "conflict", "formula", "no_plugin"]
    detail: str = ""
    text: str = Field("", description="as it is written")
    font: str = Field("", description="the installed font used")
    missing: list[str] = Field(default_factory=list)
    lines: int = 0
    latex: str = Field("", description="a formula as LaTeX")


class InsertPreviewResult(InsertCheck):
    file: str | None = None
    rect: list[float] | None = Field(None, description="PDF user space area the image covers")
    w: int | None = None
    h: int | None = None
    text_rect: list[float] | None = Field(None, description="PDF user space: the text itself")
    off_page: bool = Field(False, description="part of it lies beyond the edge of the page")
    formula_file: str | None = Field(None, description="the formula alone, enlarged")


class InsertCommitParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    box: AddedBox
    text: str
    edit_id: str | None = None
    acknowledge_signature: bool = False
    whole_page: bool = Field(False, description="give the box's font to every other added text of the page too "
                             "(a rebuilt page, ADR 0012); those it cannot draw keep theirs")


class InsertCommitResult(InsertCheck):
    edit_id: str | None = None
    restyled: int = Field(0, description="other added texts of the page that took the font")
    changes: Changes


class PictureFormulaParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    line: OcrLine = Field(description="what was read in the picture")


class PictureFormula(Model):
    text: str = Field(description="a draft of the formula, to be checked by the user")
    box: AddedBox
    rect: list[float] = Field(description="PDF user space: the picture")


class PluginKey(Model):
    label: str
    types: str = Field(description="what the button types; | is where the caret goes")


class PluginNotation(Model):
    id: str = Field(description="also the key of its name in the plugin's texts")
    keys: list[list[PluginKey]]


class PluginExample(Model):
    notation: str
    text: str
    result: str = ""


class PluginUi(Model):
    """What a plugin adds to the interface. The app draws it, with its own controls."""

    notations: list[PluginNotation] = Field(default_factory=list, description="the formula plugin's ways of writing")
    usage: list[str] = Field(description="keys of the steps that say how to use it")
    after: str = Field("", description="key of what is said after the examples")
    examples: list[PluginExample] = Field(default_factory=list)


class PluginLanguage(Model):
    texts: dict[str, str]
    messages: dict[str, str] = Field(description="the plugin's English messages and their translations")


class Plugin(Model):
    name: str
    installed: bool
    built_in: bool = Field(False, description="part of this app already: nothing to install (the layout model on macOS)")
    enabled: bool
    available: bool = Field(description="it can be used, or could be when turned on")
    version: str = Field(description="the version installed, or \"\" when it is not installed")
    latest: str = Field("", description="the latest version this version of ReGlyph takes: the one to download")
    license: str
    reason: str = Field("", description="why it cannot be used")
    file: str = Field("", description="the file to install it from, as it is named on the download page")
    ui: PluginUi | None = Field(None, description="None when it is not installed")
    languages: dict[str, PluginLanguage] = Field(default_factory=dict, description="by language, en-US at least")


class PluginParams(Model):
    name: str


class LexiconInfo(Model):
    path: str = Field(description="the word list file (plain text, edited by the user)")
    exists: bool
    words: int = Field(description="words in the list")
    pairs: int = Field(description="\"wrong => right\" lines")
    skipped: list[str] = Field(description="lines that could not be used, as written")
    error: str = Field("", description="why the file could not be read")


class LexiconAddParams(Model):
    word: str = Field(min_length=2, max_length=200, description="a word, or \"wrong => right\"")


class LexiconAddResult(LexiconInfo):
    added: bool = Field(description="false when the word was in the list already")


class PluginInstallParams(Model):
    path: str = Field(description="a .rgplugin file")


class PluginList(Model):
    plugins: list[Plugin]


class PluginToggleParams(Model):
    name: str
    enabled: bool


class SendBehindParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    target: str = Field(description="a Cover's target")


class SendBehindPreviewParams(SendBehindParams):
    scale: float = Field(2.0, gt=0, le=16)


class SendBehindPreview(Model):
    status: EditStatusName
    detail: str
    file: str | None = None
    rect: list[float] | None = Field(None, description="PDF user space area the image covers")
    w: int | None = None
    h: int | None = None


class SendBehindCommitParams(SendBehindParams):
    acknowledge_signature: bool = False


class SendBehindResult(Model):
    status: EditStatusName
    detail: str
    edit_id: str | None
    changes: Changes


# Traditional <-> Simplified, only when the user asks: s = Simplified, tw = Traditional as
# written in Taiwan; p = the words are changed too (軟體 / 软件), not only the characters
ConversionName = Literal["tw2s", "tw2sp", "s2tw", "s2twp"]


class FindParams(Model):
    doc_id: str
    query: str = Field("", description="needed unless convert is given")
    case_sensitive: bool = False
    pages: list[int] | None = Field(None, description="0-based pages; None = whole document")
    regex: bool = Field(False, description="query is a regular expression (matched on normalised text)")
    replacement: str | None = Field(None, description="with regex: a template (\\1, \\g<name>) expanded per match")
    convert: ConversionName | None = Field(None, description="instead of query: what this conversion would change")


class FindMatch(Model):
    selection: Selection
    context: str
    context_start: int = Field(0, description="where in context the match is")
    replacement: str | None = Field(None, description="the new text for this match (regex template, or convert)")


class FindResult(Model):
    matches: list[FindMatch]
    truncated: bool


class ReplaceAllParams(Model):
    doc_id: str
    selections: list[Selection]
    text: str
    texts: list[str] | None = Field(None, description="one new text per selection (regex replacement); overrides text")
    layout: LayoutName | None = None
    allow_overflow: bool = False
    dry_run: bool = True
    acknowledge_signature: bool = False
    preferred_font: str | None = Field(None, description="preferred installed fallback face (PostScript name)")


class ReplaceOutcome(Model):
    index: int
    status: EditStatusName
    detail: str
    text: str
    fallback_font: str = ""
    substituted: bool = False
    edit_id: str | None = None


class ReplaceAllResult(Model):
    results: list[ReplaceOutcome]
    changes: Changes | None


class ToggleParams(Model):
    doc_id: str
    edit_id: str
    enabled: bool


class SetSealParams(Model):
    doc_id: str
    edit_id: str
    seal: bool = Field(description="what the edit took off the page is a seal (true) or not (a watermark, a logo)")


class SaveAsParams(Model):
    doc_id: str
    path: str
    xmp: bool = Field(True, description="record the edit in the file's XMP metadata")
    text_layer: Literal["off", "cached", "read"] = Field(
        "off", description="an image saved as a PDF: add what OCR read as invisible text, so the PDF can be "
        "searched; cached = only from a page read before, read = read the page first if it was not (slow)")


class ExportReport(Model):
    path: str
    edits: int
    conflicts: list[str]
    overflow: list[str]
    incremental: bool
    xmp: bool
    is_signed: bool
    text_lines: int = Field(0, description="lines written as invisible, searchable text")
    encrypted: bool = Field(False, description="written with the password the original was opened with")
    ms: float


class ToPdfParams(Model):
    doc_id: str
    searchable: bool = Field(True, description="add what OCR read on the page before as invisible text "
                             "(never reads the page: off when the page is about to be rebuilt)")


class VerifyParams(Model):
    doc_id: str
    path: str = Field(description="a file written by session.save_as")


class ChangedArea(Model):
    page: int
    rect: list[float] = Field(description="PDF user space [x0, y0, x1, y1]")


class TextIssue(Model):
    page: int
    text: str
    issue: Literal["old_remains", "new_missing"]


class VerifyResult(Model):
    ok: bool
    pages: int
    changed_pages: list[int] = Field(description="0-based pages whose rendering differs from the original")
    outside: list[ChangedArea] = Field(description="changes outside the areas of the applied edits")
    text: list[TextIssue]
    mismatch: str = Field(description="why the pixels were not compared (another page count or page shape)")
    unchecked: str = Field("", description="why nothing was compared: a file could not be read back")
    cancelled: bool
    edits: int = Field(0, description="applied edits the saved copy was checked against")


class ProjectSaveParams(Model):
    doc_id: str
    path: str


class PathResult(Model):
    path: str


class ProjectOpenParams(Model):
    path: str
    source_path: str | None = Field(None, description="use this file if the original moved")
    password: str | None = Field(None, max_length=1024, description="the original's password, when it needs one")


class ProjectOpened(Model):
    info: DocumentInfo
    changes: Changes


# ---------------------------------------------------------------- ocr.* (phase 3)

UserQuad = list[list[float]]  # 4 points [x, y], PDF user space: top-left, top-right, bottom-right, bottom-left
ScriptName = Literal["zh-Hant", "zh-Hans", "und"]


class OcrChar(Model):
    char: str
    quad: UserQuad
    confidence: float
    # cross_script: read in the other script; lexicon: a look-alike fixed by the
    # lexicon; restored_punctuation: a mark the model nearly dropped or misread;
    # other_reading: not the model's first reading but the next, which fits the page's
    # language (alternatives: the first); corrected: the reading the user corrected (``ocr.correct``)
    flags: list[Literal["low_confidence", "cross_script", "lexicon", "restored_punctuation", "other_reading",
                        "corrected"]] = Field(
        default_factory=list)
    alternatives: list[str] = Field(default_factory=list, description="candidates, e.g. the other script's form")
    apart: UserQuad | None = Field(None, description="where it stands if a character of the line was not read; "
                                                     "passed back as it is with the line")


class OcrLine(Model):
    text: str
    quad: UserQuad
    confidence: float
    chars: list[OcrChar]
    orientation: Literal[0, 90] = 0
    reading_order: int = 0


class OcrCorrectParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    line: OcrLine = Field(description="the line as shown (after the word list and earlier corrections)")
    text: str = Field(max_length=2000, description="the right reading of the whole line; the line's own text undoes")


class WordListSuggestion(Model):
    wrong: str
    right: str
    count: int = Field(description="times this misreading was corrected")
    line: str = Field(description="the line to add to the word list")


class OcrCorrectResult(Model):
    line: OcrLine = Field(description="the line with its corrected reading")
    recorded: bool = Field(description="the line's picture was kept in the record of corrections")
    ask_record: bool = Field(description="the user was never asked whether to keep the record")
    suggestions: list[WordListSuggestion]


class CorrectionsInfo(Model):
    enabled: bool = Field(description="corrected lines are kept with their pictures")
    asked: bool
    lines: int = Field(description="lines in the record")
    bytes: int
    limit_bytes: int
    readings: int = Field(description="corrected readings kept (used by search, copy and searchable PDFs)")
    folder: str


class CorrectionsSetParams(Model):
    enabled: bool


class CorrectionsExportParams(Model):
    path: str = Field(description="the zip to write")


class CorrectionsExportResult(Model):
    lines: int


class GlyphsInfo(Model):
    enabled: bool = Field(description="letters of scanned pages are kept, for characters a page lacks")
    groups: int = Field(description="styles (a fax machine, a typeface at one size)")
    chars: int = Field(description="different characters kept")
    samples: int
    bytes: int
    limit_bytes: int
    pages: int = Field(description="pages collected")
    folder: str
    folders: list[str] = Field(description="folders of old documents to read (kept for the next time)")


class GlyphsSetParams(Model):
    enabled: bool | None = None
    folders: list[str] | None = Field(None, description="the folders of old documents to read")


class GlyphsMergeParams(Model):
    folder: str = Field(description="a glyph library made elsewhere (the batch tool's folder, or its glyphs folder)")


class GlyphsFindParams(Model):
    folders: list[str] = Field(min_length=1, description="folders (or files) to look in, subfolders included")


class GlyphsFile(Model):
    path: str
    pages: int = Field(description="scanned pages (every page of a picture)")
    new: int = Field(description="pages not collected yet")


class GlyphsSkipped(Model):
    native: int = Field(description="PDFs of text: their letters are a font's")
    locked: int = Field(description="PDFs that need a password")
    small: int = Field(description="pictures too small to be a page")
    unreadable: int


class GlyphsFindResult(Model):
    files: list[GlyphsFile]
    skipped: GlyphsSkipped
    ms: float


class GlyphsScanParams(Model):
    files: list[str] = Field(min_length=1, description="files to read (from glyphs.find)")


class GlyphsScanResult(Model):
    pages: int = Field(description="pages read")
    kept: int = Field(description="glyphs kept")
    failed: int = Field(description="pages that could not be read")
    info: GlyphsInfo
    ms: float


class GlyphsStyle(Model):
    id: str
    samples: int
    chars: str = Field(description="its digits, Latin letters and punctuation: what a font of it would hold")
    digits: int
    upper: int
    lower: int
    ready: bool = Field(description="enough characters for a font")


class GlyphsFont(Model):
    path: str
    family: str
    group: str = Field(description="the style it was made from")
    chars: str


class GlyphsFonts(Model):
    styles: list[GlyphsStyle]
    fonts: list[GlyphsFont] = Field(description="personal fonts made so far")
    folder: str = Field(description="where they are kept; the font index reads it")


class GlyphsMakeFontParams(Model):
    group: str = Field(description="a style of the glyph library (GlyphsStyle.id)")


class GlyphsDeleteFontParams(Model):
    path: str = Field(description="a personal font (GlyphsFont.path)")


class OcrAtParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    x: float = Field(description="PDF user space")
    y: float


OcrAtReason = Literal["ok", "no_text", "native_text", "models_missing", "seal"]  # seal: a seal's own content


class OcrAtResult(Model):
    line: OcrLine | None
    native_at: list[float] | None = Field(None, description="with reason native_text: a point on the page's own text "
                                                            "that the line was read from (edit.select it instead)")
    reason: OcrAtReason
    script: ScriptName
    cached: bool
    ms: float


class OcrFindParams(Model):
    doc_id: str
    query: str = Field("", description="needed unless convert is given")
    convert: ConversionName | None = Field(None, description="instead of query: what this conversion would change")
    case_sensitive: bool = False
    regex: bool = False
    uncertain: bool = Field(False, description="also match the other possible readings of doubtful characters")
    pages: list[int] | None = Field(None, description="0-based pages; None = whole document")
    recognise: bool = Field(False, description="read pages that were not recognised yet (slow) instead of "
                                               "listing them in pending")


class OcrFindMatch(Model):
    page: int
    line: OcrLine
    start: int = Field(description="in line.text")
    end: int
    rect: list[float] = Field(description="PDF user space [x0, y0, x1, y1]")
    confidence: float = Field(description="of the least certain character of the match")
    uncertain: bool = Field(description="matched only by another possible reading; with convert: a character of it "
                                        "was read doubtfully")
    replacement: str | None = Field(None, description="with convert: the new text for this match")


class OcrFindResult(Model):
    matches: list[OcrFindMatch]
    truncated: bool
    pending: list[int] = Field(description="pages with images that were not recognised yet")
    pages: int = Field(description="pages with images whose text only OCR can read")
    script: ScriptName


class PageParams(Model):
    doc_id: str
    page: int = Field(ge=0)


class PageDifferences(Model):
    rev: int = Field(description="the page revision compared with the page as opened")
    areas: list[list[float]] = Field(description="places that look different, top to bottom; PDF user space")


class PageKind(Model):
    scanned: bool = Field(description="the page is one image without a text layer (images: always)")


class OcrPageParams(Model):
    doc_id: str
    page: int = Field(ge=0)


class OcrBoxesResult(Model):
    quads: list[UserQuad] = Field(description="where the text stands; the lines read later may be joined or split otherwise")


class OcrPageResult(Model):
    lines: list[OcrLine]
    script: ScriptName
    cached: bool
    ms: float


class FontsStatus(Model):
    faces: int
    building: bool
    last_ms: int
    error: str = ""


class FontCoveringParams(Model):
    text: str


class FontChoice(Model):
    postscript_name: str
    family: str
    style: str


class FontsCoveringResult(Model):
    faces: list[FontChoice]


class DocFont(Model):
    name: str
    kind: str
    embedded: bool
    subset: bool
    pages: list[int]
    status: Literal["installed", "missing", "builtin"]
    installed_as: str = ""
    embeddable: bool = True
    stand_in: str = ""
    free: bool = False


class DocFontsResult(Model):
    fonts: list[DocFont]
    kind: str  # pdf or image
    scanned: bool  # no font resources on any page: the document is pictures only


class FontsRebuilt(Model):
    files: int
    scanned: int
    removed: int
    faces: int
    ms: int


class FontMatchParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    line: OcrLine


class FontCandidate(Model):
    postscript_name: str
    family: str
    style: str
    score: float
    embeddable: bool


class FontMatchResult(Model):
    candidates: list[FontCandidate]
    margin: float = Field(description="score gap between the first and second candidate")
    close: bool = Field(description="the top candidates look practically the same")
    considered: int
    size_pt: float = Field(description="measured font size")
    ms: float


class RenderFitParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    line: OcrLine
    fonts: list[str] = Field(description="PostScript names to try, best first (from fonts.match)")


class RankedFont(Model):
    postscript_name: str
    residual: float


class RenderFitResult(Model):
    file: str = Field(description="the line re-rendered with the fitted parameters over the background")
    rect: list[float] = Field(description="PDF user space area the image covers")
    w: int
    h: int
    font: str
    size_pt: float
    h_scale: float
    tracking_pt: float
    rotation_deg: float
    blur_px: float
    color: str = Field(description="#rrggbb")
    residual: float
    quality: Literal["good", "fair", "poor"]
    ranked: list[RankedFont]
    ms: float


PageGlyphs = Literal["read", "auto", "off"]


class PickedGlyph(Model):
    char: str = Field(min_length=1, max_length=2, description="the character it shows")
    rect: list[float] = Field(min_length=4, max_length=4, description="x0, y0, x1, y1, PDF user space, around it")


class ColorRun(Model):
    start: int = Field(ge=0, description="first character of the new text in this colour (code points)")
    end: int = Field(ge=0, description="... and the one after the last")
    color: list[float] = Field(min_length=3, max_length=3, description="r, g, b each 0-1")


class RasterEditParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    line: OcrLine = Field(description="the recognised line being replaced")
    text: str = Field(description="new text for the whole line")
    page_glyphs: PageGlyphs = Field("read", description=(
        "characters the line lacks, cut from other lines of the page: read = read the page first if it was not "
        "(which takes a minute on a slow computer); auto = only from a page read before, else drawn with the font; "
        "off = never (a commit after a preview that did not use them)"))
    picked_glyphs: list[PickedGlyph] = Field(default_factory=list, description=(
        "characters the user framed on the page to draw new text with; ahead of any found by OCR"))
    copy_glyphs: bool = Field(False, description=(
        "draw nothing: every character that changes is the page's own (this line's, a picked one, another "
        "line's of the same height), copied into the line's cells; unchanged ones stay where they are"))
    cells: Literal["auto", "left", "right"] = Field("auto", description="copy_glyphs: what stays put when the text "
                                                      "gets longer or shorter (auto: the right for numbers)")
    layout: LayoutName | None = Field(None, description="both at once, for callers that do not tell grow and align "
                                                        "apart: what stays in place")
    grow: Literal["left", "right"] | None = Field(None, description="the way the box gets longer when the text needs "
                                                                    "more room; null: the side with room")
    align: LayoutName | None = Field(None, description="the side of the box the text stands at when it is shorter than "
                                                       "the box; null: automatic")
    allow_overflow: bool = False
    fonts: list[str] = Field(default_factory=list, description="font candidates; empty = match first")
    ignore_stamp: bool = Field(False, description="the user judged that no stamp or seal covers the text "
                                                  "(the check is a guess): edit anyway")
    force: bool = Field(False, description="the user takes how it looks: edit although the background cannot be repaired "
                                           "well (complex_background) or print there was not read (unread). Text of a "
                                           "seal or on a security pattern stays refused (LOCKED: render/locked.py)")
    font: str = Field("", description="installed PostScript name the user chose for the new glyphs; "
                                      "empty = automatic")
    style: TextStyle | None = Field(None, description="move or resize the line (box_width_pt and push: PDF text only)")
    reflow: Literal["off", "push", "pull"] = Field("off", description=(
        "text in an image, and the lines after it in its paragraph: push = what no longer fits goes to the next line, "
        "and so on; pull = room left at the end is filled from the next line too. Only when asked for; refused where "
        "the lines around do not make a paragraph"))
    colors: list[ColorRun] = Field(default_factory=list, description=(
        "characters of the new text in another colour (the ones the user selected); the others keep the colour "
        "they have. Not for a line drawn as shapes or moved"))


class RasterCheckParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    line: OcrLine = Field(description="the recognised line")


class RasterCheck(Model):
    editable: bool = Field(description="the line can be edited: the image it is in (a scan, an image document, or a "
                                        "picture of a native page), or the shapes it is drawn with")
    reason: str = Field("", description="why not, as the core words it (raster.preview fails with the same reason)")


class RasterPreviewParams(RasterEditParams):
    draft: bool = Field(False, description="quicker, slightly rougher background repair while typing "
                                           "(commits are always full quality)")


class RebuildParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    acknowledge_signature: bool = False
    objects: bool = Field(False, description="also split what is left of the picture into objects: "
                          "each block a picture of its own, table lines as vector lines (ADR 0015)")


class RebuildResult(Model):
    status: RasterStatus
    lines: int = Field(description="lines rebuilt as text")
    objects: int = Field(0, description="objects the rest of the picture was split into")
    skipped: int = Field(description="lines left in the picture (a seal, a ground that cannot be rebuilt)")
    font: str = Field("", description="the monospaced face used for typewritten lines, if any")
    changes: Changes


class ClipParams(Model):
    doc_id: str
    page: int = Field(ge=0)
    src: list[float] = Field(min_length=4, max_length=4, description="x0, y0, x1, y1, PDF user space: the part to copy")
    dst: list[float] = Field(min_length=4, max_length=4, description="where it goes: the same box moved, user space")
    from_page: int | None = Field(None, ge=0, description=(
        "the page src is on, when it is not page: the part is taken from that page (as it shows now) and pasted on "
        "this one; with cut, its own place there is erased in the same step"))
    cut: bool = Field(False, description="the part's own place is filled like the paper around it")
    lines: bool = Field(False, description=(
        "cut or erase: the lines and shapes wholly in the part are taken off too (by default they stay, as a "
        "table's rules)"))
    erase: bool = Field(False, description=(
        "nothing is pasted: src is only filled like the paper around it (cut and not pasted, or erased); dst is not used"))
    upper: bool = Field(False, description=(
        "nothing is pasted: what lies over the text in src is taken off (a stamp, a watermark, a picture, coloured "
        "ink on a scan) and the text stays; it goes back with edit.set_enabled. dst is not used"))
    force: bool = Field(False, description="upper: also where the part looks like a picture (the user's risk)")
    replace: bool = Field(False, description=(
        "one character for another: src and dst frame one each; the one in dst is removed and the copy set on "
        "its bottom, centred where it stood"))
    align: Literal["left", "center", "right"] = Field("center", description="replace: where on the old ones the copy stands")
    shift: list[float] = Field(default_factory=lambda: [0.0, 0.0], min_length=2, max_length=2,
                               description="replace: the copy moved by this much afterwards (user space, the user's nudges)")


class ClipCommitParams(ClipParams):
    acknowledge_signature: bool = False


class RasterCommitParams(RasterEditParams):
    acknowledge_signature: bool = False


# stamp: the text lies under a seal; seal_text: it is the seal's own content; vertical: half of a cell of
# a column would change; paragraph: the lines after it cannot be moved (detail says why); unread: a character
# the reading left out is printed where the text changes, and cannot be placed in the new text;
# security_pattern: the ground is a fine regular pattern, as on certificates and cheques; no_colour (clip,
# upper): nothing lies over the text that can be told from it; no_change: the print of the characters to change
# was not found, and the page would stay as it is.
# ``force`` ("edit anyway") goes past complex_background and unread. LOCKED: nothing goes past seal_text and
# security_pattern (the reasons are in render/locked.py)
RasterStatus = Literal["ok", "overflow", "complex_background", "stamp", "seal_text", "vertical", "paragraph", "unread",
                       "security_pattern", "no_colour", "no_change"]


class ImageReplaceMatch(Model):
    page: int = Field(ge=0)
    line: OcrLine = Field(description="the recognised line, as ocr.find gave it")
    start: int = Field(ge=0, description="in line.text")
    end: int = Field(ge=0)
    uncertain: bool = Field(False, description="matched only by another possible reading: skipped")


class ImageReplaceParams(Model):
    doc_id: str
    matches: list[ImageReplaceMatch]
    text: str = Field(description="put in place of every match")
    texts: list[str] | None = Field(None, description="one new text per match (a conversion); overrides text")
    dry_run: bool = True
    acknowledge_signature: bool = False


# uncertain: matched by another possible reading; overlap: another match of the line
# takes its place; shapes: the line is drawn as shapes (edit it on its own); failed:
# the line could not be fitted (unsupported: there is no image to edit); unreadable:
# read back after the edit, the line does not show the new text (detail: what was read)
ImageReplaceStatus = Literal["ok", "overflow", "complex_background", "stamp", "seal_text", "uncertain", "overlap",
                             "shapes", "vertical", "unread", "security_pattern", "unsupported", "failed", "unreadable",
                             "no_change"]


class ImageReplaceOutcome(Model):
    index: int
    status: ImageReplaceStatus
    detail: str
    edit_id: str | None = None


class ImageReplaceResult(Model):
    results: list[ImageReplaceOutcome]
    changes: Changes | None


class RasterPreviewResult(Model):
    status: RasterStatus
    page_glyphs: Literal["used", "available", "none"] = Field("none", description=(
        "used: characters cut from other lines (commit with page_glyphs=read); available: the line lacks some, "
        "and reading the page might find them (preview again with page_glyphs=read); none: not needed or not found"))
    layout: LayoutName | None = Field(None, description="the layout used, also when it was chosen automatically")
    detail: str
    overflow_px: float
    in_cell: bool = Field(False, description="with an overflow: it would go over the side of its table cell")
    banked: int = Field(0, description="characters copied from the image itself (glyph bank)")
    can_push: bool = Field(False, description="the text runs past the edge of its paragraph, or into something: "
                                              "reflow=push may put the rest on the next line")
    can_pull: bool = Field(False, description="the line got shorter and others follow it in its paragraph (reflow=pull)")
    library: str = Field("", description="copy_glyphs: the characters taken from the glyph library")
    doubtful: bool = Field(False, description="the line, read again as the edit leaves it, does not say what it "
                                              "should: worth a look (not told for a draft)")
    file: str | None = None
    rect: list[float] | None = None
    w: int | None = None
    h: int | None = None


class RasterCommitResult(Model):
    status: str
    detail: str
    edit_id: str | None
    overflow_px: float
    doubtful: bool = Field(False, description="as in raster.preview")
    changes: Changes


class OcrStatus(Model):
    available: bool
    models: str
    providers: list[str]
    warm: bool
    read_ahead: bool = Field(True, description="quick enough to box, read and look for blanks on a scanned page "
                                                 "unasked; false on a computer without AVX2 or with two CPUs")


# ---------------------------------------------------------------- bench.*


class BenchReportParams(Model):
    path: str
    report: dict


# ---------------------------------------------------------------- catalogue

Kind = Literal["inline", "thread", "tile"]


@dataclass(frozen=True)
class Method:
    name: str
    params: type[Model]
    result: type[Model]
    kind: Kind  # inline: cheap, answered on the dispatch thread; thread: I/O or
    #             moderate work on the request thread pool; tile: render queue
    doc: str


METHODS: dict[str, Method] = {m.name: m for m in [
    Method("ping", Empty, Pong, "inline", "liveness check"),
    Method("core.stats", Empty, CoreStats, "inline", "scheduler and cache counters"),
    Method("core.paths", Empty, CorePaths, "inline", "cache folders (the shell serves previews from here)"),
    Method("rpc.cancel", CancelParams, Cancelled, "inline", "cancel a pending request"),
    Method("ui.log", LogParams, Ok, "inline", "write a UI message to the core log"),
    Method("session.open", OpenParams, DocumentInfo, "thread", "open a PDF or image"),
    Method("session.close", DocParams, Ok, "inline", "forget an open document"),
    Method("view.set_visible", VisibleParams, Ok, "inline", "pages currently on screen"),
    Method("page.render_tile", TileParams, TileResult, "tile", "render one tile into the cache"),
    Method("page.differences", PageParams, PageDifferences, "thread", "where an edited page differs from the page as opened"),
    Method("page.kind", PageParams, PageKind, "thread", "whether a page is a scanned image"),
    Method("bench.write_report", BenchReportParams, Ok, "thread", "write a benchmark report"),
    Method("edit.select", SelectParams, SelectResult, "thread", "selection under a point"),
    Method("edit.objects", TextObjectsParams, TextObjects, "thread", "the pieces of text on a page"),
    Method("edit.preview", PreviewParams, PreviewResult, "thread", "render an edit without keeping it"),
    Method("edit.commit", CommitParams, CommitResult, "thread", "apply an edit"),
    Method("edit.send_behind_preview", SendBehindPreviewParams, SendBehindPreview, "thread",
           "render a drawing moved behind the text it hides, without keeping it"),
    Method("edit.send_behind", SendBehindCommitParams, SendBehindResult, "thread",
           "move a drawing behind the text it hides"),
    Method("objects.list", TextObjectsParams, SplitObjects, "thread",
           "the pictures and lines a rebuilt page was split into (ADR 0015)"),
    Method("objects.edit", ObjectEditParams, ObjectEditResult, "thread", "move or delete a split object"),
    Method("edit.undo", DocParams, Changes, "thread", "undo the last change"),
    Method("edit.redo", DocParams, Changes, "thread", "redo"),
    Method("edit.set_enabled", ToggleParams, Changes, "thread", "turn one edit on or off"),
    Method("edit.set_seal", SetSealParams, Changes, "thread",
           "say whether what an edit took off the page (EditInfo.lifted) is a seal"),
    Method("edit.history", DocParams, History, "thread", "list of edits"),
    Method("insert.fields", TextObjectsParams, InsertFields, "thread", "the places of a page to fill in"),
    Method("insert.suggest", InsertSuggestParams, InsertSuggestion, "thread", "how a text added at a point would stand"),
    Method("insert.preview", InsertPreviewParams, InsertPreviewResult, "thread", "render an added text without keeping it"),
    Method("insert.commit", InsertCommitParams, InsertCommitResult, "thread", "add a text, or change an added one"),
    Method("insert.formula_for_picture", PictureFormulaParams, PictureFormula, "thread",
           "a formula in place of a picture of one"),
    Method("plugins.list", Empty, PluginList, "thread", "the optional parts and whether they are on"),
    Method("plugins.install", PluginInstallParams, PluginList, "thread", "install a plugin from its file"),
    Method("plugins.remove", PluginParams, PluginList, "thread", "remove a plugin"),
    Method("plugins.set_enabled", PluginToggleParams, PluginList, "thread", "turn a plugin on or off"),
    Method("edit.find", FindParams, FindResult, "thread", "find native text (normalised matching)"),
    Method("edit.replace_all", ReplaceAllParams, ReplaceAllResult, "thread", "check or apply a batch replace"),
    Method("session.save_as", SaveAsParams, ExportReport, "thread", "export to a new file"),
    Method("session.to_pdf", ToPdfParams, PathResult, "thread",
           "a PDF copy of an image document with its edits, in ReGlyph's cache, to go on editing as a PDF"),
    Method("session.verify", VerifyParams, VerifyResult, "thread",
           "compare a saved copy with the original: changes outside the edits, text that did not change"),
    Method("project.save", ProjectSaveParams, PathResult, "thread", "save edits as a .reglyph project"),
    Method("project.open", ProjectOpenParams, ProjectOpened, "thread", "open a .reglyph project"),
    Method("project.recover", DocParams, Changes, "thread", "restore unsaved edits from an earlier session"),
    Method("project.discard_recovery", DocParams, Ok, "thread", "forget unsaved edits from an earlier session"),
    Method("ocr.status", Empty, OcrStatus, "inline", "OCR models and execution provider"),
    Method("fonts.status", Empty, FontsStatus, "inline", "local font index"),
    Method("fonts.rebuild", Empty, FontsRebuilt, "thread", "rescan installed fonts (incremental)"),
    Method("fonts.covering", FontCoveringParams, FontsCoveringResult, "thread",
           "installed embeddable faces covering text"),
    Method("fonts.document", DocParams, DocFontsResult, "thread", "fonts a document uses and which are missing here"),
    Method("fonts.match", FontMatchParams, FontMatchResult, "thread", "installed fonts that look like an OCR line"),
    Method("render.fit", RenderFitParams, RenderFitResult, "thread", "inverse-render an OCR line (plan section 7)"),
    Method("raster.check", RasterCheckParams, RasterCheck, "thread",
           "whether the image an OCR line is in can be edited, without fitting it"),
    Method("raster.preview", RasterPreviewParams, RasterPreviewResult, "thread", "preview new text in an image line"),
    Method("raster.commit", RasterCommitParams, RasterCommitResult, "thread", "replace the text of an image line"),
    Method("raster.replace_all", ImageReplaceParams, ImageReplaceResult, "thread",
           "replace matches found in images (ocr.find), checked first, as one undo step"),
    Method("page.rebuild", RebuildParams, RebuildResult, "thread",
           "rebuild a scanned page as PDF text: its body lines taken off the picture and added as text (ADR 0012)"),
    Method("raster.clip_preview", ClipParams, RasterPreviewResult, "thread",
           "a part of a scanned page or image file copied or cut, and pasted elsewhere on it"),
    Method("raster.clip_commit", ClipCommitParams, RasterCommitResult, "thread", "apply raster.clip_preview"),
    Method("ocr.at", OcrAtParams, OcrAtResult, "thread", "recognise the text line under a point"),
    Method("ocr.find", OcrFindParams, OcrFindResult, "thread", "find text in images (recognised pages)"),
    Method("ocr.boxes", OcrPageParams, OcrBoxesResult, "thread", "where the text of an image page is, without reading it"),
    Method("ocr.page", OcrPageParams, OcrPageResult, "thread", "recognise a whole page (cached)"),
    Method("lexicon.info", Empty, LexiconInfo, "thread", "the user's word list that fixes OCR misreadings"),
    Method("lexicon.open", Empty, LexiconInfo, "thread",
           "open the word list in the system text editor (created with an explanation when missing)"),
    Method("lexicon.add", LexiconAddParams, LexiconAddResult, "thread", "add one word to the word list"),
    Method("ocr.correct", OcrCorrectParams, OcrCorrectResult, "thread",
           "correct how a line was read, without changing the picture (kept for search, copy and searchable PDFs)"),
    Method("corrections.info", Empty, CorrectionsInfo, "thread", "the record of corrections"),
    Method("corrections.set", CorrectionsSetParams, CorrectionsInfo, "thread", "turn the record on or off"),
    Method("corrections.clear", Empty, CorrectionsInfo, "thread", "delete the record and every corrected reading"),
    Method("glyphs.info", Empty, GlyphsInfo, "thread", "the glyph library (letters of the user's scanned pages)"),
    Method("glyphs.set", GlyphsSetParams, GlyphsInfo, "thread", "turn the glyph library on or off"),
    Method("glyphs.clear", Empty, GlyphsInfo, "thread", "delete every letter in the glyph library"),
    Method("glyphs.merge", GlyphsMergeParams, GlyphsInfo, "thread",
           "take in a glyph library made on another computer"),
    Method("glyphs.fonts", Empty, GlyphsFonts, "thread", "the library's styles and the personal fonts made of them"),
    Method("glyphs.make_font", GlyphsMakeFontParams, GlyphsFonts, "thread",
           "make a font file of a style's digits, letters and punctuation; font matching can then choose it"),
    Method("glyphs.delete_font", GlyphsDeleteFontParams, GlyphsFonts, "thread", "delete a personal font"),
    Method("glyphs.find", GlyphsFindParams, GlyphsFindResult, "thread",
           "the files in folders whose scanned pages can lend letters (progress; cancellable)"),
    Method("glyphs.scan", GlyphsScanParams, GlyphsScanResult, "thread",
           "read files' scanned pages into the glyph library, behind the user's own OCR (progress; cancellable)"),
    Method("corrections.export", CorrectionsExportParams, CorrectionsExportResult, "thread",
           "write the record to a zip (a private test set, or training)"),
]}

NOTIFICATIONS: dict[str, type[Model]] = {"core.ready": CoreReady, "rpc.progress": Progress}
