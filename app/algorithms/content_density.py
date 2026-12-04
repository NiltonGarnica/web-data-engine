"""Densidad de contenido: texto propio frente a texto dentro de enlaces."""

from dataclasses import dataclass

from selectolax.lexbor import LexborNode

KEEP_RATIO = 0.85


@dataclass(frozen=True)
class Density:
    chars: int
    link_chars: int

    @property
    def non_link_chars(self) -> int:
        return self.chars - self.link_chars

    @property
    def score(self) -> float:
        """1 = sin enlaces; 0 = solo enlaces o vacio."""
        return self.non_link_chars / self.chars if self.chars else 0.0


def measure(node: LexborNode) -> Density:
    """Recorrido iterativo. Tiempo O(n), espacio O(n) en el peor caso."""
    total = linked = 0
    stack = [(node, False)]
    while stack:
        current, in_link = stack.pop()
        if current.tag == "-text":
            size = len("".join((current.text(deep=False) or "").split()))
            total += size
            linked += size if in_link else 0
            continue
        in_link = in_link or current.tag == "a"
        stack.extend((child, in_link) for child in current.iter(include_text=True))
    return Density(total, linked)


def descend(body: LexborNode) -> LexborNode:
    """Baja mientras un hijo conserve el 85 % del texto total sin enlaces y el h1.

    Se compara siempre con el total inicial: la perdida no se acumula entre niveles.
    """
    total = measure(body).non_link_chars
    if total == 0:
        return body
    has_title = body.css_first("h1") is not None
    current = body
    while True:
        children = [c for c in current.iter() if c.tag in {"div", "section", "article", "main"}]
        sized = [(measure(c).non_link_chars, c) for c in children]
        size, best = max(sized, key=lambda item: item[0], default=(0, None))
        if best is None or size < KEEP_RATIO * total:
            return current
        if has_title and best.css_first("h1") is None:
            return current
        current = best
