"""Duplicados exactos y aproximados, dentro de un documento y entre documentos."""

from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from app.algorithms.hashing import text_fingerprint
from app.algorithms.jaccard import Shingles, jaccard, shingles, upper_bound
from app.algorithms.minhash import MinHashLSH, signature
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


# Por debajo, LSH empezaria a omitir parejas: con 0,7 propone el 99,98 %.
MIN_LSH_THRESHOLD = 0.7


@dataclass(frozen=True)
class Entry:
    id: UUID
    bronze_id: UUID
    root_id: UUID
    root_bronze_id: UUID
    shingles: Shingles


@dataclass(frozen=True)
class Match:
    status: str
    duplicate_of: UUID | None = None
    similarity: float | None = None


class DuplicateIndex:
    """Indice en memoria: huella para lo exacto, MinHash LSH para candidatos y Jaccard exacto
    para confirmar. LSH puede omitir una pareja, pero nunca inventarla."""

    def __init__(self) -> None:
        self._entries: list[Entry] = []
        self._by_id: dict[UUID, Entry] = {}
        self._by_hash: dict[str, list[Entry]] = defaultdict(list)
        self._lsh = MinHashLSH()

    def find(self, bronze_id: UUID, text: str, threshold: float) -> Match:
        own = shingles(text)
        if not len(own):
            return Match("not_compared")

        def related(entry: Entry) -> bool:
            # Reprocesar un documento no lo convierte en duplicado de si mismo ni de sus copias.
            return bronze_id in (entry.bronze_id, entry.root_bronze_id)

        for entry in self._by_hash.get(text_fingerprint(text), ()):
            if not related(entry):
                return Match("exact_duplicate", entry.root_id, 1.0)
        best: tuple[float, Entry] | None = None
        for entry in self._candidates(own, threshold):
            if related(entry) or upper_bound(own, entry.shingles) < threshold:
                continue
            score = jaccard(own, entry.shingles)
            if score >= threshold and (best is None or score > best[0]):
                best = (score, entry)
        if best:
            return Match("near_duplicate", best[1].root_id, round(best[0], 4))
        return Match("unique")

    def _candidates(self, own: Shingles, threshold: float) -> list[Entry]:
        if threshold < MIN_LSH_THRESHOLD:
            return self._entries
        return [self._entries[i] for i in self._lsh.candidates(signature(own))]

    def add(self, id: UUID, bronze_id: UUID, text: str, duplicate_of: UUID | None) -> None:
        root = self._by_id.get(duplicate_of) if duplicate_of else None
        entry = Entry(
            id=id,
            bronze_id=bronze_id,
            root_id=root.root_id if root else id,
            root_bronze_id=root.root_bronze_id if root else bronze_id,
            shingles=shingles(text),
        )
        self._by_id[id] = entry
        if not len(entry.shingles):
            return  # sin palabras no se compara
        self._lsh.add(len(self._entries), signature(entry.shingles))
        self._entries.append(entry)
        self._by_hash[text_fingerprint(text)].append(entry)
