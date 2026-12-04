from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class Heading(BaseModel):
    level: int
    text: str


class Link(BaseModel):
    url: str
    text: str
    rel: list[str]
    internal: bool


class Table(BaseModel):
    caption: str | None
    headers: list[str]
    rows: list[list[str]]


class HtmlList(BaseModel):
    ordered: bool
    items: list[str]


class Image(BaseModel):
    url: str
    alt: str | None


class ParsedDocument(BaseModel):
    title: str | None
    language: str | None
    canonical_url: str | None
    metadata: dict[str, list[str]]
    text: str
    headings: list[Heading]
    links: list[Link]
    tables: list[Table]
    lists: list[HtmlList]
    images: list[Image]
    json_ld: list[Any]
    invalid_json_ld: int = 0


class ErrorInfo(BaseModel):
    code: str
    message: str


class ScrapeResult(BaseModel):
    url: str
    status: Literal["success", "http_error", "failed"]
    final_url: str | None = None
    http_status: int | None = None
    redirects: list[str] = []
    content_type: str | None = None
    raw_body: bytes | None = Field(None, exclude=True, repr=False)
    response_headers: dict[str, str] = Field({}, exclude=True)
    source_html: str | None = Field(None, description="HTML tal como lo envio el servidor")
    rendered_html: str | None = Field(None, description="DOM serializado por Lightpanda")
    content_hash: str | None = Field(None, description="SHA-256 de los bytes recibidos")
    size_bytes: int | None = None
    document: ParsedDocument | None = None
    subrequests: int = 0
    blocked_subrequests: int = 0
    warnings: list[str] = []
    attempts: int = 0
    bronze_id: UUID | None = Field(None, description="Registro guardado en Bronze")
    job_id: UUID | None = Field(None, description="Trabajo registrado en PostgreSQL")
    started_at: datetime
    duration_ms: float
    error: ErrorInfo | None = None


class ScrapeRequest(BaseModel):
    url: str = Field(max_length=2048)
    include_html: bool = False
    store: bool = Field(True, description="Guardar en la capa Bronze")


class BatchRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=50)
    include_html: bool = False
    store: bool = Field(True, description="Guardar en la capa Bronze")


class CrawlRequest(BaseModel):
    url: str = Field(max_length=2048)
    max_depth: int = Field(1, ge=0, le=3)
    max_pages: int = Field(10, ge=1, le=50)
    include_html: bool = False
    store: bool = Field(True, description="Guardar en la capa Bronze")


class CrawlResult(BaseModel):
    start_url: str
    pages: list[ScrapeResult]
    discovered: int
    stopped_by: Literal["exhausted", "max_pages"]
