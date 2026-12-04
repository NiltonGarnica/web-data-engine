"""Tablas HTML a filas, expandiendo colspan y rowspan con limites."""

from selectolax.lexbor import LexborNode

MAX_SPAN = 100
MAX_CELLS = 100_000


def _span(cell: LexborNode, name: str) -> int:
    value = (cell.attributes.get(name) or "1").strip()
    if not (value.isascii() and value.isdigit()) or len(value) > 6:
        return 1
    return min(max(int(value), 1), MAX_SPAN)


def _own_rows(table: LexborNode) -> list[LexborNode]:
    """Filas propias, sin incluir las de tablas anidadas."""
    rows: list[LexborNode] = []
    for child in table.iter():
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in {"thead", "tbody", "tfoot"}:
            rows += [row for row in child.iter() if row.tag == "tr"]
    return rows


def parse_table(table: LexborNode) -> dict:
    caption = next((c for c in table.iter() if c.tag == "caption"), None)
    headers: list[str] = []
    rows: list[list[str]] = []
    # columna -> (filas restantes, texto) de los rowspan abiertos
    pending: dict[int, tuple[int, str]] = {}
    total = 0
    for index, row in enumerate(_own_rows(table)):
        cells = [c for c in row.iter() if c.tag in {"td", "th"}]
        values: list[str] = []
        following: dict[int, tuple[int, str]] = {}

        def fill(values=values, pending=pending, following=following) -> None:
            while len(values) in pending:
                column = len(values)
                remaining, text = pending.pop(column)
                values.append(text)
                if remaining > 1:
                    following[column] = (remaining - 1, text)

        for cell in cells:
            fill()
            text = " ".join(cell.text(separator=" ").split())
            extra_rows = _span(cell, "rowspan") - 1
            for _ in range(_span(cell, "colspan")):
                if extra_rows:
                    following[len(values)] = (extra_rows, text)
                values.append(text)
        fill()
        pending = following
        total += len(values)
        if total > MAX_CELLS:
            break
        if index == 0 and cells and all(c.tag == "th" for c in cells):
            headers = values
        elif values:
            rows.append(values)
    return {
        "caption": " ".join(caption.text(separator=" ").split()) if caption else None,
        "headers": headers,
        "rows": rows,
    }
