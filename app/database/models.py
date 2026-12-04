"""Modelo relacional. PostgreSQL es el indice consultable; los originales siguen en archivos."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    # Nombres estables: las migraciones pueden referirse a ellos.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        str: Text,
    }


class WithId:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)


class WithCreation:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Source(WithId, WithCreation, Base):
    __tablename__ = "sources"

    domain: Mapped[str] = mapped_column(index=True)
    base_url: Mapped[str] = mapped_column(unique=True)


class ScrapingJob(WithId, Base):
    __tablename__ = "scraping_jobs"
    __table_args__ = (
        CheckConstraint("status IN ('success', 'http_error', 'failed')", name="status"),
        CheckConstraint("completed_at >= started_at", name="dates"),
        CheckConstraint("attempts >= 0", name="attempts"),
        Index(None, "status", "started_at"),
    )

    # Nulo si la URL ni siquiera era valida.
    source_id: Mapped[UUID | None] = mapped_column(ForeignKey("sources.id"), index=True)
    url: Mapped[str]
    status: Mapped[str] = mapped_column(String(20))
    http_status: Mapped[int | None]
    attempts: Mapped[int]
    started_at: Mapped[datetime]
    completed_at: Mapped[datetime]
    error_code: Mapped[str | None] = mapped_column(String(50))
    error_message: Mapped[str | None]

    source: Mapped[Source | None] = relationship()
    documents: Mapped[list["BronzeDocumentRow"]] = relationship(back_populates="job")


class BronzeDocumentRow(WithId, Base):
    __tablename__ = "bronze_documents"
    __table_args__ = (
        CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="content_hash"),
        CheckConstraint("size_bytes >= 0", name="size_bytes"),
        CheckConstraint(
            "processing_status IN ('pending', 'processed', 'failed')", name="processing_status"
        ),
        # Una URL puede superar el tamano maximo de una entrada B-Tree; hash no tiene ese limite.
        Index(None, "final_url", postgresql_using="hash"),
        Index(
            "ix_bronze_documents_metadata",
            "metadata",
            postgresql_using="gin",
            postgresql_ops={"metadata": "jsonb_path_ops"},
        ),
        Index(None, "created_at", "id"),
    )

    # Nulo en documentos sincronizados desde archivos, anteriores al registro de trabajos.
    scraping_job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("scraping_jobs.id", ondelete="SET NULL"), index=True
    )
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    url: Mapped[str]
    final_url: Mapped[str]
    http_status: Mapped[int]
    title: Mapped[str | None]
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    raw_content_path: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    processing_status: Mapped[str] = mapped_column(String(20))
    meta: Mapped[dict[str, Any]] = mapped_column("metadata")
    created_at: Mapped[datetime]

    job: Mapped[ScrapingJob | None] = relationship(back_populates="documents")
    source: Mapped[Source] = relationship()


class SilverDocumentRow(WithId, Base):
    __tablename__ = "silver_documents"
    __table_args__ = (
        CheckConstraint("quality_score BETWEEN 0 AND 1", name="quality_score"),
        CheckConstraint("similarity BETWEEN 0 AND 1", name="similarity"),
        CheckConstraint(
            "duplicate_status IN ('unique', 'exact_duplicate', 'near_duplicate', 'not_compared')",
            name="duplicate_status",
        ),
        CheckConstraint(
            "(duplicate_status IN ('exact_duplicate', 'near_duplicate'))"
            " = (duplicate_of IS NOT NULL)",
            name="duplicate_of",
        ),
        CheckConstraint("duplicate_of <> id", name="not_self_duplicate"),
        Index(None, "created_at", "id"),
    )

    bronze_document_id: Mapped[UUID] = mapped_column(
        ForeignKey("bronze_documents.id", ondelete="CASCADE"), index=True
    )
    url: Mapped[str]
    title: Mapped[str | None]
    language: Mapped[str | None] = mapped_column(index=True)
    cleaned_text: Mapped[str]
    text_hash: Mapped[str] = mapped_column(String(64), index=True)
    processing_rules: Mapped[dict[str, Any]]
    quality_score: Mapped[float] = mapped_column(Float, index=True)
    duplicate_status: Mapped[str] = mapped_column(String(20), index=True)
    duplicate_of: Mapped[UUID | None] = mapped_column(ForeignKey("silver_documents.id"), index=True)
    similarity: Mapped[float | None]
    cleaned_chars: Mapped[int]
    meta: Mapped[dict[str, Any]] = mapped_column("metadata")
    created_at: Mapped[datetime]

    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document", order_by="DocumentChunk.position", passive_deletes=True
    )


class DocumentChunk(WithId, Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("silver_document_id", "position"),
        CheckConstraint("position >= 0", name="position"),
        CheckConstraint("token_count >= 0", name="token_count"),
        Index(
            "ix_document_chunks_metadata",
            "metadata",
            postgresql_using="gin",
            postgresql_ops={"metadata": "jsonb_path_ops"},
        ),
    )

    silver_document_id: Mapped[UUID] = mapped_column(
        ForeignKey("silver_documents.id", ondelete="CASCADE")
    )
    content: Mapped[str]
    position: Mapped[int]
    # Se calcula en la fase de tokens; nulo significa "no contado", no cero.
    token_count: Mapped[int | None]
    meta: Mapped[dict[str, Any]] = mapped_column("metadata")

    document: Mapped[SilverDocumentRow] = relationship(back_populates="chunks")


class GoldResult(WithId, WithCreation, Base):
    __tablename__ = "gold_results"
    __table_args__ = (
        CheckConstraint("original_tokens >= 0 AND optimized_tokens >= 0", name="tokens"),
    )

    # Documento principal (el del primer fragmento). Todos van en gold_result_sources.
    silver_document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("silver_documents.id", ondelete="CASCADE"), index=True
    )
    query: Mapped[str]
    selected_content: Mapped[str]
    relevance_score: Mapped[float]
    original_tokens: Mapped[int]
    optimized_tokens: Mapped[int]
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", server_default=text("'{}'::jsonb"))

    sources: Mapped[list["GoldResultSource"]] = relationship(passive_deletes=True)


class GoldResultSource(Base):
    """Fragmentos de cada documento Silver que forman un resultado Gold."""

    __tablename__ = "gold_result_sources"
    __table_args__ = (CheckConstraint("reference_number > 0", name="reference_number"),)

    gold_result_id: Mapped[UUID] = mapped_column(
        ForeignKey("gold_results.id", ondelete="CASCADE"), primary_key=True
    )
    reference_number: Mapped[int] = mapped_column(primary_key=True)
    silver_document_id: Mapped[UUID] = mapped_column(
        ForeignKey("silver_documents.id", ondelete="CASCADE"), index=True
    )
    block_positions: Mapped[list[int]] = mapped_column(ARRAY(Integer))
    tokens: Mapped[int]
    relevance: Mapped[float]


class BenchmarkRun(WithId, Base):
    __tablename__ = "benchmark_runs"
    __table_args__ = (
        UniqueConstraint("report_id", "engine", "operation", "dataset_size"),
        CheckConstraint("dataset_size > 0", name="dataset_size"),
        CheckConstraint("execution_time_ms >= 0", name="execution_time_ms"),
        Index(None, "operation", "dataset_size", "engine"),
    )

    report_id: Mapped[UUID]
    engine: Mapped[str] = mapped_column(String(50))
    operation: Mapped[str] = mapped_column(String(50))
    dataset_size: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(20))
    # Nulos si no se midio: un fallo no es un tiempo cero.
    execution_time_ms: Mapped[float | None]
    peak_memory_bytes: Mapped[int | None] = mapped_column(BigInteger)
    throughput: Mapped[float | None]
    meta: Mapped[dict[str, Any]] = mapped_column("metadata")
    created_at: Mapped[datetime] = mapped_column(index=True)


class Dataset(WithId, WithCreation, Base):
    __tablename__ = "datasets"
    __table_args__ = (
        UniqueConstraint("name", "version", "format"),
        CheckConstraint("record_count >= 0", name="record_count"),
        CheckConstraint("format IN ('csv', 'json', 'jsonl', 'parquet')", name="format"),
    )

    name: Mapped[str]
    version: Mapped[str] = mapped_column(String(50))
    format: Mapped[str] = mapped_column(String(20))
    record_count: Mapped[int] = mapped_column(Integer)
    file_path: Mapped[str]

    records: Mapped[list["DatasetRecord"]] = relationship(
        back_populates="dataset", passive_deletes=True
    )


class DatasetRecord(WithId, Base):
    __tablename__ = "dataset_records"
    __table_args__ = (CheckConstraint("quality_score BETWEEN 0 AND 1", name="quality_score"),)

    dataset_id: Mapped[UUID] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), index=True
    )
    # RESTRICT: no se puede borrar un documento del que depende un dataset publicado.
    source_document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("silver_documents.id", ondelete="RESTRICT"), index=True
    )
    content: Mapped[dict[str, Any]]
    quality_score: Mapped[float | None]

    dataset: Mapped[Dataset] = relationship(back_populates="records")
