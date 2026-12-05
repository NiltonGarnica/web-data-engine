"""Construccion de datasets versionados, trazables y divididos sin contaminacion."""

import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import uuid4

from app.algorithms.chunking import chunk
from app.datasets.dataset_validator import example_text, fingerprint, parse_example
from app.datasets.splitter import assign, merge_near_duplicates
from app.optimization.token_counter import TokenCounter
from app.schemas.datasets import (
    DatasetManifest,
    DatasetRecordOut,
    DocumentDatasetRequest,
    ExampleDatasetRequest,
    Rejection,
)
from app.schemas.silver import SilverDocument


def _select(documents: Sequence[SilverDocument], request: DocumentDatasetRequest):
    f = request.filters
    chosen, rejected = [], []
    for d in documents:
        domain = urlsplit(d.url).hostname or ""
        reason = None
        if f.silver_ids and d.id not in f.silver_ids:
            continue
        if f.domains and domain not in f.domains:
            continue
        if f.languages and (d.language or "") not in f.languages:
            reason = f"idioma {d.language or 'desconocido'}"
        elif d.quality.score < f.min_quality:
            reason = f"calidad {d.quality.score:.2f} < {f.min_quality}"
        elif not f.include_duplicates and d.duplicate_status.endswith("duplicate"):
            reason = "duplicado de otro documento"
        if reason:
            rejected.append(Rejection(source=d.url, reason=reason))
        else:
            chosen.append(d)
    return chosen, rejected


def _units(document: SilverDocument, request: DocumentDatasetRequest, counter: TokenCounter):
    if request.unit == "document":
        return [(document.cleaned_text, list(range(len(document.blocks))), [])]
    return [
        (c.text, list(c.positions), list(c.heading_path))
        for c in chunk(document.blocks, "heading", request.chunk_tokens, counter.count)
    ]


def build_document_records(
    request: DocumentDatasetRequest, documents: Sequence[SilverDocument], counter: TokenCounter
) -> tuple[list[DatasetRecordOut], list[Rejection], int, int]:
    """(registros, rechazos, duplicados exactos eliminados, grupos unidos por casi duplicado)."""
    chosen, rejected = _select(documents, request)
    candidates, seen, duplicates = [], set(), 0
    for document in sorted(chosen, key=lambda d: (d.url, str(d.id))):
        domain = urlsplit(document.url).hostname or ""
        for text, positions, path in _units(document, request, counter):
            if len(text.split()) < request.filters.min_words:
                continue
            content = {"text": text, "source": document.url,
                       "quality_score": document.quality.score}  # fmt: skip
            key = fingerprint(content)
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            group = document.url if request.group_by == "source" else domain
            candidates.append((key, group, content, document, positions, path))
    groups, merged = merge_near_duplicates([c[2]["text"] for c in candidates],
                                           [c[1] for c in candidates])  # fmt: skip
    records = [
        DatasetRecordOut(
            id=key,
            split=assign(group, request.splits, request.seed),
            group=group,
            content={
                **content,
                "title": document.title,
                "heading_path": path,
                "block_positions": positions,
            },  # fmt: skip
            quality_score=document.quality.score,
            silver_id=document.id,
            bronze_id=document.bronze_document_id,
        )
        for (key, _, content, document, positions, path), group in zip(
            candidates, groups, strict=True
        )
    ]
    return records, rejected, duplicates, merged


def build_example_records(
    request: ExampleDatasetRequest,
) -> tuple[list[DatasetRecordOut], list[Rejection], int, int]:
    parsed, rejected, seen, duplicates = [], [], set(), 0
    for index, raw in enumerate(request.examples):
        content, reason = parse_example(request.kind, raw)
        if content is None:
            rejected.append(Rejection(index=index, reason=reason))
            continue
        key = fingerprint(content)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        parsed.append((key, content))
    # Sin fuente declarada, cada ejemplo es su propio grupo.
    initial = [c.get("source") or key for key, c in parsed]
    groups, merged = merge_near_duplicates(
        [example_text(request.kind, c) for _, c in parsed], initial
    )
    records = [
        DatasetRecordOut(
            id=key, split=assign(group, request.splits, request.seed), group=group, content=content
        )  # fmt: skip
        for (key, content), group in zip(parsed, groups, strict=True)
    ]
    return records, rejected, duplicates, merged


def manifest(
    request: DocumentDatasetRequest | ExampleDatasetRequest,
    version: int,
    records: list[DatasetRecordOut],
    rejected: list[Rejection],
    duplicates: int,
    merged: int,
    counter: TokenCounter,
) -> DatasetManifest:
    text = lambda r: json.dumps(r.content, ensure_ascii=False, sort_keys=True)  # noqa: E731
    digest = hashlib.sha256("\n".join(sorted(r.id for r in records)).encode()).hexdigest()
    counts = Counter(r.split for r in records)
    ratios = request.splits.model_dump()
    groups = len({r.group for r in records})
    # La division se hace por grupos: con pocos, una division pedida puede quedar vacia.
    warnings = [
        f"La division {split} esta vacia: solo hay {groups} grupos; "
        "anade fuentes o cambia la semilla"
        for split in ("train", "validation", "test")
        if ratios[split] > 0 and not counts.get(split)
    ]
    return DatasetManifest(
        id=uuid4(),
        name=request.name,
        version=version,
        kind=request.kind,
        description=request.description,
        created_at=datetime.now(UTC),
        rights=request.rights,
        request=request.model_dump(mode="json", exclude={"examples"}),
        counts={s: counts.get(s, 0) for s in ("train", "validation", "test")},
        groups={
            s: len({r.group for r in records if r.split == s})
            for s in ("train", "validation", "test")
        },  # fmt: skip
        rejected=rejected[:1000],
        duplicates_removed=duplicates,
        near_duplicates_grouped=merged,
        sources=sorted({r.content.get("source") for r in records if r.content.get("source")}),
        content_hash=digest,
        warnings=warnings,
        tokens_counter=counter.name,
        total_tokens=sum(counter.count(text(r)) for r in records),
    )
