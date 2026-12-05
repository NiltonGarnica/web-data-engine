from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

DatasetKind = Literal["document", "instruction", "conversation"]
ExportFormat = Literal["csv", "json", "jsonl", "parquet"]
Split = Literal["train", "validation", "test"]
NAME_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"


class Rights(BaseModel):
    """Quien construye el dataset declara bajo que condiciones puede usar las fuentes."""

    license: str = Field(min_length=2, max_length=200, description="p. ej. CC-BY-4.0, PostgreSQL")
    confirmed: bool = Field(description="Confirmo que puedo usar estas fuentes para este fin")
    notes: str = Field("", max_length=2000)

    @field_validator("confirmed")
    @classmethod
    def _must_confirm(cls, value: bool) -> bool:
        if not value:
            raise ValueError("Hay que confirmar los derechos de uso de las fuentes")
        return value


class SplitRatios(BaseModel):
    train: float = Field(0.8, ge=0, le=1)
    validation: float = Field(0.1, ge=0, le=1)
    test: float = Field(0.1, ge=0, le=1)

    @model_validator(mode="after")
    def _sum(self):
        if abs(self.train + self.validation + self.test - 1) > 1e-9:
            raise ValueError("Las proporciones deben sumar 1")
        return self


class DocumentFilters(BaseModel):
    silver_ids: list[UUID] | None = Field(None, max_length=10_000)
    domains: list[str] | None = None
    languages: list[str] | None = None
    min_quality: float = Field(0.0, ge=0, le=1)
    min_words: int = Field(20, ge=0)
    include_duplicates: bool = False


class DocumentDatasetRequest(BaseModel):
    kind: Literal["document"] = "document"
    name: str = Field(pattern=NAME_PATTERN)
    description: str = Field("", max_length=2000)
    unit: Literal["document", "chunk"] = "chunk"
    chunk_tokens: int = Field(300, ge=20, le=8000)
    filters: DocumentFilters = DocumentFilters()
    rights: Rights
    splits: SplitRatios = SplitRatios()
    group_by: Literal["source", "domain"] = Field(
        "source", description="Un mismo grupo nunca se reparte entre divisiones"
    )
    seed: int = 13


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=100_000)


class InstructionExample(BaseModel):
    model_config = {"extra": "forbid"}

    instruction: str = Field(min_length=1, max_length=20_000)
    input: str = Field("", max_length=100_000)
    output: str = Field(min_length=1, max_length=100_000)
    source: str | None = Field(None, max_length=2048)


class ConversationExample(BaseModel):
    model_config = {"extra": "forbid"}

    messages: list[Message] = Field(min_length=2, max_length=200)
    source: str | None = Field(None, max_length=2048)

    @model_validator(mode="after")
    def _shape(self):
        roles = [m.role for m in self.messages if m.role != "system"]
        if not roles or roles[-1] != "assistant" or "user" not in roles:
            raise ValueError("Debe haber un mensaje del usuario y terminar en el asistente")
        if any(a == b for a, b in zip(roles, roles[1:], strict=False)):
            raise ValueError("Usuario y asistente deben alternarse")
        if any(m.role == "system" for m in self.messages[1:]):
            raise ValueError("El mensaje de sistema solo puede ir primero")
        return self


class ExampleDatasetRequest(BaseModel):
    """Ejemplos escritos o verificados por personas. El motor no los genera."""

    kind: Literal["instruction", "conversation"]
    name: str = Field(pattern=NAME_PATTERN)
    description: str = Field("", max_length=2000)
    examples: list[dict] = Field(min_length=1, max_length=100_000)
    verified: bool = Field(description="Confirmo que las respuestas han sido revisadas")
    rights: Rights
    splits: SplitRatios = SplitRatios()
    seed: int = 13

    @field_validator("verified")
    @classmethod
    def _must_verify(cls, value: bool) -> bool:
        if not value:
            raise ValueError("Solo se aceptan ejemplos revisados")
        return value


DatasetRequest = Annotated[
    DocumentDatasetRequest | ExampleDatasetRequest, Field(discriminator="kind")
]


class DatasetRecordOut(BaseModel):
    id: str = Field(description="SHA-256 del contenido normalizado")
    split: Split
    group: str
    content: dict
    quality_score: float | None = None
    silver_id: UUID | None = None
    bronze_id: UUID | None = None


class Rejection(BaseModel):
    index: int | None = None
    source: str | None = None
    reason: str


class DatasetManifest(BaseModel):
    id: UUID
    name: str
    version: int
    kind: DatasetKind
    description: str
    created_at: datetime
    rights: Rights
    request: dict = Field(description="Peticion completa: permite reconstruir el dataset")
    counts: dict[str, int]
    groups: dict[str, int]
    rejected: list[Rejection]
    duplicates_removed: int
    near_duplicates_grouped: int
    sources: list[str] = Field(description="URL de origen, sin repetir")
    content_hash: str = Field(description="SHA-256 del conjunto de registros")
    tokens_counter: str
    total_tokens: int
    storage_warnings: list[str] = []
    warnings: list[str] = []


class DatasetSummary(BaseModel):
    id: UUID
    name: str
    version: int
    kind: DatasetKind
    created_at: datetime
    counts: dict[str, int]
    license: str
