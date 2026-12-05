"""Capa Silver: convierte un documento Bronze en informacion limpia y estructurada."""

import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from app.algorithms.hashing import text_fingerprint
from app.medallion.storage import JsonCollection
from app.preprocessing.chunker import segment
from app.preprocessing.cleaner import clean
from app.preprocessing.deduplicator import DuplicateIndex, remove_repeated_blocks
from app.preprocessing.normalizer import normalize_text, parse_datetime, strip_tracking
from app.preprocessing.quality_analyzer import analyze
from app.preprocessing.validator import validate
from app.schemas.bronze import BronzeDocument
from app.schemas.scraping import Link
from app.schemas.silver import (
    CleaningRules,
    CleanLink,
    SilverDocument,
    SilverPage,
    SilverSummary,
)


def _clean_links(links: list[Link], rules: CleaningRules) -> list[CleanLink]:
    result: dict[str, CleanLink] = {}
    for link in links:
        url = strip_tracking(link.url) if rules.strip_tracking_params else link.url
        if url not in result:
            text = normalize_text(link.text, rules.unicode_form)
            result[url] = CleanLink(url=url, text=text, internal=link.internal)
    return list(result.values())


def _optional(value: str | None, form: str) -> str | None:
    """Valores vacios se tratan como faltantes."""
    return (normalize_text(value, form) or None) if value else None


def build_silver(record: BronzeDocument, html: str, rules: CleaningRules) -> SilverDocument:
    """Funcion pura salvo id y fechas; el duplicado se asigna despues, al guardar."""
    start = time.perf_counter()
    root, applied, method, original_chars = clean(html, rules)
    blocks = segment(root, rules) if root is not None else []
    if rules.remove_repeated_blocks:
        blocks, repeated = remove_repeated_blocks(blocks)
        applied.append(repeated)
    text = "\n\n".join(b.text for b in blocks)
    meta = record.metadata.get("meta", {})

    def first(*names: str) -> str | None:
        return next((meta[n][0] for n in names if meta.get(n)), None)

    title = _optional(record.title, rules.unicode_form)
    language = _optional(record.metadata.get("language"), rules.unicode_form)
    document = SilverDocument(
        id=uuid4(),
        bronze_document_id=record.id,
        bronze_content_hash=record.content_hash,
        url=strip_tracking(record.final_url) if rules.strip_tracking_params else record.final_url,
        title=title,
        language=language,
        description=_optional(first("description", "og:description"), rules.unicode_form),
        published_at=parse_datetime(first("article:published_time", "datepublished")),
        cleaned_text=text,
        text_hash=text_fingerprint(text),
        blocks=blocks,
        links=_clean_links(record.links, rules),
        processing_rules=rules,
        applied_rules=applied,
        main_content_method=method,
        original_chars=original_chars,
        cleaned_chars=len(text),
        quality=analyze(blocks, title, language, record.http_status),
        duplicate_status="not_compared",
        processing_ms=round((time.perf_counter() - start) * 1000, 2),
        created_at=datetime.now(UTC),
    )
    document.validation_issues = validate(document)
    return document


class SilverStore:
    """No es seguro entre procesos: el indice de duplicados vive en memoria."""

    def __init__(self, data_directory: Path):
        self._records = JsonCollection(
            Path(data_directory) / "silver" / "documents", SilverDocument
        )
        self._index: DuplicateIndex | None = None
        self._cache: dict[UUID, SilverDocument] = {}

    def _loaded_index(self) -> DuplicateIndex:
        if self._index is None:
            index = DuplicateIndex()
            for item in sorted(self._records.all(), key=lambda d: d.created_at):
                index.add(item.id, item.bronze_document_id, item.cleaned_text, item.duplicate_of)
            self._index = index
        return self._index

    def save(self, document: SilverDocument) -> SilverDocument:
        """Busca duplicados y guarda. Debe llamarse de uno en uno (ver ProcessingPipeline)."""
        index = self._loaded_index()
        match = index.find(
            document.bronze_document_id,
            document.cleaned_text,
            document.processing_rules.near_duplicate_threshold,
        )
        document = SilverDocument.model_validate(
            {
                **document.model_dump(),
                "duplicate_status": match.status,
                "duplicate_of": match.duplicate_of,
                "similarity": match.similarity,
            }
        )
        self._records.put(document.id, document)
        self._cache[document.id] = document
        index.add(
            document.id, document.bronze_document_id, document.cleaned_text, document.duplicate_of
        )
        return document

    def get(self, document_id: UUID) -> SilverDocument:
        """Los documentos Silver son inmutables: se guardan en memoria tras la primera lectura."""
        cached = self._cache.get(document_id)
        if cached is None:
            cached = self._records.get(document_id)
            if len(self._cache) > 20_000:
                self._cache.clear()
            self._cache[document_id] = cached
        return cached

    def all(self) -> tuple[SilverDocument, ...]:
        return tuple(sorted((self.get(i) for i in self.ids()), key=lambda d: d.created_at))

    def ids(self) -> tuple[UUID, ...]:
        return tuple(self._records.ids())

    def list(self, limit: int = 50, offset: int = 0, bronze_id: UUID | None = None) -> SilverPage:
        records = [r for r in self.all() if bronze_id in (None, r.bronze_document_id)]
        records.sort(key=lambda r: r.created_at, reverse=True)
        return SilverPage(
            total=len(records), items=[summarize(r) for r in records[offset : offset + limit]]
        )


def summarize(document: SilverDocument) -> SilverSummary:
    return SilverSummary.model_validate(
        document.model_dump(include=set(SilverSummary.model_fields))
    )
