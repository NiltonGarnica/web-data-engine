from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

SearchMethod = Literal["tfidf", "bm25", "hybrid", "embeddings"]


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    method: SearchMethod = "hybrid"
    top_k: int = Field(5, ge=1, le=50)
    chunk_strategy: Literal["fixed", "paragraph", "heading"] = "heading"
    chunk_words: int = Field(200, ge=20, le=2000)
    url: str | None = Field(
        None, max_length=2048, description="Extrae, limpia y busca solo en esta pagina"
    )
    silver_ids: list[UUID] | None = Field(None, min_length=1, max_length=500)
    include_duplicates: bool = False
    rewrite: bool = Field(
        False, description="Claude propone consultas alternativas (otras palabras, otro idioma)"
    )

    @field_validator("query")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("La consulta esta vacia")
        return value.strip()


class SearchHit(BaseModel):
    position: int
    score: float
    text: str
    words: int
    heading_path: list[str]
    # Trazabilidad hasta el original.
    silver_id: UUID
    bronze_id: UUID
    url: str
    title: str | None
    block_positions: list[int]
    ranks: dict[str, int] = Field(description="Puesto obtenido en cada metodo fusionado")


class SearchResponse(BaseModel):
    query: str
    method: SearchMethod
    documents: int
    chunks: int
    matched: int
    hits: list[SearchHit]
    index_ms: float
    search_ms: float
    warnings: list[str] = []
    rewritten_queries: list[str] = []
