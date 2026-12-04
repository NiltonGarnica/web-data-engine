"""Convierte documentos Silver en tablas para los motores."""

from collections.abc import Sequence
from urllib.parse import urlsplit

from app.schemas.engines import Record, Schema
from app.schemas.silver import SilverDocument

DOCUMENT_SCHEMA: Schema = {
    "silver_id": "string",
    "bronze_id": "string",
    "domain": "string",
    "url": "string",
    "title": "string",
    "language": "string",
    "original_chars": "integer",
    "cleaned_chars": "integer",
    "blocks": "integer",
    "quality": "float",
    "duplicate_status": "string",
    "created_on": "date",
}
BLOCK_SCHEMA: Schema = {
    "silver_id": "string",
    "position": "integer",
    "kind": "string",
    "section": "string",
    "text": "string",
    "chars": "integer",
    "words": "integer",
}


def document_records(documents: Sequence[SilverDocument]) -> list[Record]:
    return [
        {
            "silver_id": str(d.id),
            "bronze_id": str(d.bronze_document_id),
            "domain": urlsplit(d.url).hostname,
            "url": d.url,
            "title": d.title,
            "language": d.language,
            "original_chars": d.original_chars,
            "cleaned_chars": d.cleaned_chars,
            "blocks": len(d.blocks),
            "quality": d.quality.score,
            "duplicate_status": d.duplicate_status,
            "created_on": d.created_at.date().isoformat(),
        }
        for d in documents
    ]


def block_records(documents: Sequence[SilverDocument]) -> list[Record]:
    return [
        {
            "silver_id": str(d.id),
            "position": b.position,
            "kind": b.kind,
            "section": " > ".join(b.heading_path) or None,
            "text": b.text,
            "chars": len(b.text),
            "words": len(b.text.split()),
        }
        for d in documents
        for b in d.blocks
    ]
