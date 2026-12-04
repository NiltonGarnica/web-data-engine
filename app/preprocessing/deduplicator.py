"""Duplicados exactos y aproximados, dentro de un documento y entre documentos."""

from dataclasses import dataclass
from uuid import UUID

from app.algorithms.hashing import text_fingerprint
from app.algorithms.jaccard import jaccard, shingles, upper_bound
from app.schemas.silver import AppliedRule, Block

MIN_REPEATED_CHARS = 40


def remove_repeated_blocks(blocks: list[Block]) -> tuple[list[Block], AppliedRule]:
    """Solo parrafos y elementos de lista largos: lo corto se repite de forma legitima."""
    seen: set[str] = set()
    kept: list[Block] = []
    record = AppliedRule(rule="repeated_blocks")
    for block in blocks:
        if block.kind in {"paragraph", "list_item"} and len(block.text) >= MIN_REPEATED_CHARS:
            key = text_fingerprint(block.text)
            if key in seen:
                record.removed += 1
                record.removed_chars += len(block.text)
                if len(record.samples) < 5:
                    record.samples.append(block.text[:120])
                continue
            seen.add(key)
        kept.append(block)
    kept = [b.model_copy(update={"position": i}) for i, b in enumerate(kept)]
    return kept, record


@dataclass(frozen=True)
class Entry:
    id: UUID
    bronze_id: UUID
    root_id: UUID
    root_bronze_id: UUID
    text_hash: str
    shingles: frozenset[int]


@dataclass(frozen=True)
class Match:
    status: str
    duplicate_of: UUID | None = None
    similarity: float | None = None


class DuplicateIndex:
    """Indice en memoria. Comparacion O(documentos); la Fase 7 lo reduce con MinHash."""

    def __init__(self) -> None:
        self._entries: list[Entry] = []

    def find(self, bronze_id: UUID, text: str, threshold: float) -> Match:
        own = shingles(text)
        if not own:
            return Match("not_compared")
        text_hash = text_fingerprint(text)
        best: tuple[float, Entry] | None = None
        for entry in self._entries:
            # Reprocesar un documento no lo convierte en duplicado de si mismo ni de sus copias.
            if bronze_id in (entry.bronze_id, entry.root_bronze_id):
                continue
            if entry.text_hash == text_hash:
                return Match("exact_duplicate", entry.root_id, 1.0)
            if upper_bound(own, entry.shingles) < threshold:
                continue
            score = jaccard(own, entry.shingles)
            if score >= threshold and (best is None or score > best[0]):
                best = (score, entry)
        if best:
            return Match("near_duplicate", best[1].root_id, round(best[0], 4))
        return Match("unique")

    def add(self, id: UUID, bronze_id: UUID, text: str, duplicate_of: UUID | None) -> None:
        root = next((e for e in self._entries if e.id == duplicate_of), None)
        self._entries.append(
            Entry(
                id=id,
                bronze_id=bronze_id,
                root_id=root.root_id if root else id,
                root_bronze_id=root.root_bronze_id if root else bronze_id,
                text_hash=text_fingerprint(text),
                shingles=shingles(text),
            )
        )
