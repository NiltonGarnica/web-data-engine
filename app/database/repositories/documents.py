from typing import Any
from uuid import NAMESPACE_OID, UUID, uuid5

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.exceptions import DatabaseError
from app.database.models import BronzeDocumentRow, DocumentChunk, SilverDocumentRow
from app.database.repositories.sources import source_id
from app.database.text import clean_json, clean_text
from app.schemas.bronze import BronzeDocument, BronzePage, BronzeSummary
from app.schemas.silver import Quality, SilverDocument, SilverPage, SilverSummary


def _upsert(session: Session, model: type, identifier: UUID, values: dict[str, Any]) -> None:
    statement = insert(model).values(id=identifier, **values)
    # La clausula SET usa nombres de columna: el atributo `meta` es la columna `metadata`.
    changes = {("metadata" if k == "meta" else k): v for k, v in values.items()}
    session.execute(statement.on_conflict_do_update(index_elements=[model.id], set_=changes))


def _optional(value: str | None) -> str | None:
    return clean_text(value) if value is not None else None


def save_bronze(session: Session, record: BronzeDocument, job_id: UUID | None = None) -> None:
    """Idempotente: repetirlo actualiza la misma fila y no pierde el trabajo asociado."""
    source = source_id(session, record.final_url)
    if source is None:
        raise DatabaseError("El documento tiene una URL final no valida")
    values = {
        "source_id": source,
        "url": clean_text(record.url),
        "final_url": clean_text(record.final_url),
        "http_status": record.http_status,
        "title": _optional(record.title),
        "content_hash": record.content_hash,
        "raw_content_path": record.raw_content_path,
        "size_bytes": record.size_bytes,
        "processing_status": record.processing_status,
        "meta": clean_json(
            {
                **record.metadata,
                "content_type": record.content_type,
                "redirects": record.redirects,
                "rendered_content_path": record.rendered_content_path,
                "duration_ms": record.duration_ms,
                "warnings": record.warnings,
                "links": len(record.links),
            }
        ),
        "created_at": record.created_at,
    }
    if job_id is not None:
        values["scraping_job_id"] = job_id
    _upsert(session, BronzeDocumentRow, record.id, values)


def set_bronze_status(session: Session, document_id: UUID, status: str) -> None:
    session.execute(
        update(BronzeDocumentRow)
        .where(BronzeDocumentRow.id == document_id)
        .values(processing_status=status)
    )


def save_silver(session: Session, document: SilverDocument) -> None:
    values = {
        "bronze_document_id": document.bronze_document_id,
        "url": clean_text(document.url),
        "title": _optional(document.title),
        "language": _optional(document.language),
        "cleaned_text": clean_text(document.cleaned_text),
        "text_hash": document.text_hash,
        "processing_rules": clean_json(
            {
                "rules": document.processing_rules.model_dump(mode="json"),
                "applied": [r.model_dump(mode="json") for r in document.applied_rules],
            }
        ),
        "quality_score": document.quality.score,
        "duplicate_status": document.duplicate_status,
        "duplicate_of": document.duplicate_of,
        "similarity": document.similarity,
        "cleaned_chars": document.cleaned_chars,
        "meta": clean_json(
            {
                "quality": document.quality.components,
                "description": document.description,
                "original_chars": document.original_chars,
                "main_content_method": document.main_content_method,
                "validation_issues": document.validation_issues,
                "processing_ms": document.processing_ms,
            }
        ),
        "created_at": document.created_at,
    }
    _upsert(session, SilverDocumentRow, document.id, values)
    # Un documento Silver no cambia; se reescribe por si una sincronizacion quedo a medias.
    session.execute(delete(DocumentChunk).where(DocumentChunk.silver_document_id == document.id))
    chunks = [
        {
            # Identificador estable: resincronizar no cambia las referencias a un bloque.
            "id": uuid5(NAMESPACE_OID, f"{document.id}:{b.position}"),
            "silver_document_id": document.id,
            "content": clean_text(b.text),
            "position": b.position,
            "token_count": None,
            "meta": clean_json(
                b.model_dump(mode="json", exclude={"text", "position"}, exclude_none=True)
            ),
        }
        for b in document.blocks
    ]
    if chunks:
        session.execute(insert(DocumentChunk), chunks)


def list_bronze(session: Session, limit: int, offset: int) -> BronzePage:
    row = BronzeDocumentRow
    rows = session.scalars(
        select(row).order_by(row.created_at.desc(), row.id).limit(limit).offset(offset)
    )
    items = [
        BronzeSummary(
            id=r.id,
            url=r.url,
            http_status=r.http_status,
            content_hash=r.content_hash,
            size_bytes=r.size_bytes,
            title=r.title,
            created_at=r.created_at,
            processing_status=r.processing_status,
        )
        for r in rows
    ]
    return BronzePage(total=session.scalar(select(func.count()).select_from(row)), items=items)


def list_silver(
    session: Session, limit: int, offset: int, bronze_id: UUID | None = None
) -> SilverPage:
    row = SilverDocumentRow
    condition = [row.bronze_document_id == bronze_id] if bronze_id else []
    rows = session.scalars(
        select(row)
        .where(*condition)
        .order_by(row.created_at.desc(), row.id)
        .limit(limit)
        .offset(offset)
    )
    items = [
        SilverSummary(
            id=r.id,
            bronze_document_id=r.bronze_document_id,
            url=r.url,
            title=r.title,
            cleaned_chars=r.cleaned_chars,
            quality=Quality(score=r.quality_score, components=r.meta["quality"]),
            duplicate_status=r.duplicate_status,
            created_at=r.created_at,
        )
        for r in rows
    ]
    total = session.scalar(select(func.count()).select_from(row).where(*condition))
    return SilverPage(total=total, items=items)
