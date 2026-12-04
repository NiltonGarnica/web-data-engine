"""Estrategias para dividir documentos en fragmentos.

Todas garantizan que ningun fragmento supera el limite, que se conserva el orden y que no se
pierde texto. El tamano se mide con `count`, que las fases de tokens sustituiran por el
tokenizador del modelo; por defecto cuenta palabras.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from app.schemas.silver import Block

Strategy = Literal["fixed", "paragraph", "heading"]
Counter = Callable[[str], int]


def count_words(text: str) -> int:
    return len(text.split())


@dataclass(frozen=True)
class Chunk:
    text: str
    size: int
    # Bloques Silver de los que procede: trazabilidad hasta el original.
    positions: tuple[int, ...]
    heading_path: tuple[str, ...]


def _split_long(text: str, limit: int, count: Counter) -> list[str]:
    """Divide por palabras; una palabra que no cabe se corta por caracteres. O(n log n)."""
    pieces: list[str] = []
    rest = text
    while rest:
        if count(rest) <= limit:
            pieces.append(rest)
            break
        # Mayor prefijo que cabe. `count` debe crecer con el texto.
        low, high = 1, len(rest)
        while low < high:
            middle = (low + high + 1) // 2
            if count(rest[:middle]) <= limit:
                low = middle
            else:
                high = middle - 1
        cut = low
        if cut < len(rest) and not rest[cut].isspace() and not rest[cut - 1].isspace():
            space = max(rest.rfind(" ", 0, cut), rest.rfind("\n", 0, cut))
            cut = space + 1 if space > 0 else cut
        pieces.append(rest[:cut])
        rest = rest[cut:]
    return [p.strip() for p in pieces if p.strip()]


def chunk(
    blocks: Sequence[Block],
    strategy: Strategy,
    limit: int,
    count: Counter = count_words,
    overlap: int = 0,
) -> list[Chunk]:
    """fixed: llena hasta el limite. paragraph: un bloque. heading: una seccion.

    `overlap` (solo fixed) repite al inicio los ultimos bloques que quepan en ese tamano.
    """
    if limit < 1:
        raise ValueError("El limite debe ser positivo")
    if not 0 <= overlap < limit:
        raise ValueError("El solapamiento debe ser menor que el limite")
    if overlap and strategy != "fixed":
        raise ValueError("El solapamiento solo se admite con la estrategia fixed")
    pieces = [
        (block, text)
        for block in blocks
        for text in (
            [block.text] if count(block.text) <= limit else _split_long(block.text, limit, count)
        )
    ]
    groups: list[list[tuple[Block, str]]] = []
    current: list[tuple[Block, str]] = []

    def joined(items: list[tuple[Block, str]]) -> str:
        return "\n\n".join(text for _, text in items)

    def section(block: Block) -> tuple[str, ...]:
        return (
            (*block.heading_path, block.text)
            if block.kind == "heading"
            else tuple(block.heading_path)
        )

    for piece in pieces:
        boundary = bool(current) and (
            strategy == "paragraph"
            or (strategy == "heading" and section(piece[0]) != section(current[0][0]))
        )
        if current and (boundary or count(joined([*current, piece])) > limit):
            groups.append(current)
            tail: list[tuple[Block, str]] = []
            if overlap:
                for item in reversed(current):
                    candidate = [item, *tail]
                    if (
                        len(candidate) == len(current)
                        or count(joined(candidate)) > overlap
                        or count(joined([*candidate, piece])) > limit
                    ):
                        break
                    tail = candidate
            current = tail
        current.append(piece)
    if current:
        groups.append(current)
    return [
        Chunk(
            text=joined(group),
            size=count(joined(group)),
            positions=tuple(dict.fromkeys(b.position for b, _ in group)),
            heading_path=section(group[0][0]),
        )
        for group in groups
    ]
