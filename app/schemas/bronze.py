from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.scraping import Link


class BronzeDocument(BaseModel):
    """Registro de una extraccion. El contenido vive aparte, identificado por su SHA-256."""

    schema_version: int = 1
    id: UUID
    url: str
    final_url: str
    redirects: list[str]
    http_status: int
    content_type: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    raw_content_path: str
    size_bytes: int
    rendered_hash: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    rendered_content_path: str | None = None
    rendered_size_bytes: int | None = None
    response_headers: dict[str, str]
    title: str | None
    metadata: dict[str, Any]
    links: list[Link]
    warnings: list[str]
    attempts: int
    scraped_at: datetime
    duration_ms: float
    created_at: datetime
    processing_status: str = "pending"


class BronzeSummary(BaseModel):
    id: UUID
    url: str
    http_status: int
    content_hash: str
    size_bytes: int
    title: str | None
    created_at: datetime
    processing_status: str


class BronzePage(BaseModel):
    total: int
    items: list[BronzeSummary]
