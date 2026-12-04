from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

# Las fechas se guardan como texto ISO; el tipo real esta en table_column_types.
CellValue = int | float | str | None
ColumnType = Literal["number", "date", "text", "empty"]


class CleaningRules(BaseModel):
    """Reglas configurables; las aplicadas se guardan junto al documento."""

    model_config = {"extra": "forbid"}

    remove_navigation: bool = True
    remove_ads: bool = True
    remove_permalinks: bool = True
    remove_hidden: bool = Field(False, description="Puede ser contenido de pestanas: opcional")
    extract_main_content: bool = True
    remove_repeated_blocks: bool = True
    strip_tracking_params: bool = True
    convert_table_types: bool = True
    unicode_form: Literal["NFC", "NFKC"] = "NFC"
    extra_remove_selectors: list[str] = Field([], max_length=50)
    protect_ratio: float = Field(
        0.3, ge=0, le=1, description="No eliminar un elemento con mas de esta parte del texto"
    )
    near_duplicate_threshold: float = Field(0.85, gt=0, le=1)

    @field_validator("extra_remove_selectors")
    @classmethod
    def _selectors(cls, value: list[str]) -> list[str]:
        from selectolax.lexbor import LexborHTMLParser

        probe = LexborHTMLParser("<p>x</p>")
        for selector in value:
            if not selector.strip() or len(selector) > 200:
                raise ValueError("Selector vacio o demasiado largo")
            try:
                probe.css(selector)
            except Exception as exc:  # selectolax no documenta un tipo unico
                raise ValueError(f"Selector CSS no valido: {selector}") from exc
        return value


class AppliedRule(BaseModel):
    rule: str
    removed: int = 0
    protected: int = 0
    removed_chars: int = 0
    samples: list[str] = []


class Block(BaseModel):
    position: int
    kind: Literal["heading", "paragraph", "list_item", "code", "quote", "table"]
    text: str = Field(min_length=1)
    level: int | None = Field(None, ge=1, le=6)
    original_level: int | None = Field(None, ge=1, le=6)
    heading_path: list[str] = []
    table_headers: list[str] | None = None
    table_rows: list[list[CellValue]] | None = None
    table_column_types: list[ColumnType] | None = None


class CleanLink(BaseModel):
    url: str
    text: str
    internal: bool


class Quality(BaseModel):
    score: float = Field(ge=0, le=1)
    components: dict[str, float]


class SilverDocument(BaseModel):
    schema_version: int = 1
    id: UUID
    bronze_document_id: UUID
    bronze_content_hash: str
    url: str
    title: str | None
    language: str | None
    description: str | None
    published_at: datetime | None
    cleaned_text: str
    text_hash: str
    blocks: list[Block]
    links: list[CleanLink]
    processing_rules: CleaningRules
    applied_rules: list[AppliedRule]
    main_content_method: str
    original_chars: int
    cleaned_chars: int
    quality: Quality
    duplicate_status: Literal["unique", "exact_duplicate", "near_duplicate", "not_compared"]
    duplicate_of: UUID | None = None
    similarity: float | None = None
    validation_issues: list[str] = []
    processing_ms: float
    created_at: datetime
    storage_warnings: list[str] = []


class SilverSummary(BaseModel):
    id: UUID
    bronze_document_id: UUID
    url: str
    title: str | None
    cleaned_chars: int
    quality: Quality
    duplicate_status: str
    created_at: datetime


class SilverPage(BaseModel):
    total: int
    items: list[SilverSummary]


class ProcessRequest(BaseModel):
    rules: CleaningRules = CleaningRules()


class ProcessBatchRequest(ProcessRequest):
    document_ids: list[UUID] = Field(min_length=1, max_length=200)


class ProcessBatchItem(BaseModel):
    bronze_document_id: UUID
    silver: SilverSummary | None = None
    error: str | None = None
