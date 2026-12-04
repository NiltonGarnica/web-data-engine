from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.optimization.context_optimizer import Method
from app.schemas.context import Reference, TokenStages


class GoldResult(BaseModel):
    """Contexto listo para un LLM, con todo lo necesario para reconstruirlo y auditarlo."""

    schema_version: int = 1
    id: UUID
    query: str
    method: Method
    budget_tokens: int
    chunk_tokens: int
    context: str
    references: list[Reference]
    tokens: TokenStages
    token_counter: str
    exact_tokens: bool
    whole_documents: bool
    relevance_score: float = Field(description="Relevancia media de los fragmentos elegidos")
    silver_ids: list[UUID] = Field(description="Documentos considerados, no solo los elegidos")
    created_at: datetime


class GoldSummary(BaseModel):
    id: UUID
    query: str
    method: Method
    references: int
    selected_tokens: int
    reduction_vs_html: float
    created_at: datetime


class GoldPage(BaseModel):
    total: int
    items: list[GoldSummary]


class DomainStats(BaseModel):
    domain: str
    documents: int
    mean_quality: float
    duplicates: int
    cleaned_chars: int


class GoldReport(BaseModel):
    """Estadisticas de la coleccion, calculadas con el motor Polars."""

    id: UUID
    created_at: datetime
    documents: int
    unique_documents: int
    duplicates: int
    chunks: int
    domains: list[DomainStats]
    quality: dict
    block_kinds: dict[str, int]
    validation_issues: dict[str, int]
    files: dict[str, str] = Field(description="Tablas Parquet generadas, relativas a data/gold")
    processing_ms: float
