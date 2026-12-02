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
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602
    INTERNAL = -32603
    # application errors (-32000 .. -32099)
    STALE = -32001  # tile scrolled out of view; dropped without rendering
    CANCELLED = -32002
    NOT_FOUND = -32003  # file or document id does not exist
    UNSUPPORTED = -32004  # file type the core cannot open
    NEEDS_PASSWORD = -32005  # encrypted document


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


class PageSize(Model):
    w: float = Field(description="page width in PDF points (rotation applied)")
    h: float


DocumentKind = Literal["pdf", "image"]


class DocumentInfo(Model):
    doc_id: str
    name: str
    kind: DocumentKind
    page_count: int
    pages: list[PageSize]
    is_signed: bool
    file_bytes: int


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
    fmt: Literal["png", "jpeg"] = "png"


class TileResult(Model):
    file: str
    cached: bool
    w: int | None = None
    h: int | None = None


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
    Method("rpc.cancel", CancelParams, Cancelled, "inline", "cancel a pending request"),
    Method("ui.log", LogParams, Ok, "inline", "write a UI message to the core log"),
    Method("session.open", OpenParams, DocumentInfo, "thread", "open a PDF or image"),
    Method("session.close", DocParams, Ok, "inline", "forget an open document"),
    Method("view.set_visible", VisibleParams, Ok, "inline", "pages currently on screen"),
    Method("page.render_tile", TileParams, TileResult, "tile", "render one tile into the cache"),
    Method("bench.write_report", BenchReportParams, Ok, "thread", "write a benchmark report"),
]}

NOTIFICATIONS: dict[str, type[Model]] = {"core.ready": CoreReady, "rpc.progress": Progress}
