"""Segmenta el contenido en bloques con su ruta de encabezados."""

from selectolax.lexbor import LexborNode

from app.parsers.html_parser import BLOCK_TAGS
from app.parsers.table_parser import parse_table
from app.preprocessing.normalizer import convert_rows, normalize_heading_levels, normalize_text
from app.schemas.silver import Block, CleaningRules

HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
KINDS = {"li": "list_item", "dt": "list_item", "dd": "list_item", "blockquote": "quote"}


def _is_layout(table: LexborNode) -> bool:
    """Tablas usadas para maquetar: se recorren como contenido normal."""
    return (
        any(n.mem_id != table.mem_id for n in table.css("table"))
        or table.css_first("h1, h2, h3, pre") is not None
    )


def segment(root: LexborNode, rules: CleaningRules) -> list[Block]:
    form = rules.unicode_form
    raw: list[dict] = []
    buffer: list[str] = []
    kinds = ["paragraph"]

    def add(kind: str, text: str, **extra) -> None:
        if text:
            raw.append({"kind": kind, "text": text, **extra})

    def flush() -> None:
        text = normalize_text("".join(buffer), form)
        buffer.clear()
        add(kinds[-1], text)

    # Pila explicita; un texto "exit" cierra el elemento de bloque abierto.
    stack: list[LexborNode | str] = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, str):
            flush()
            kinds.pop()
            continue
        tag = node.tag
        if tag == "-text":
            buffer.append(node.text(deep=False) or "")
            continue
        if tag in HEADINGS:
            flush()
            level = int(tag[1])
            add("heading", normalize_text(node.text(), form), original_level=level)
            continue
        if tag == "pre":
            flush()
            add("code", normalize_text(node.text(), "NFC", keep_lines=True))
            continue
        if tag == "table" and not _is_layout(node):
            flush()
            table = parse_table(node)
            headers = [normalize_text(h, form) for h in table["headers"]]
            rows = [[normalize_text(c, form) for c in r] for r in table["rows"]]
            lines = [normalize_text(table["caption"] or "", form), " | ".join(headers)]
            lines += [" | ".join(r) for r in rows]
            typed, types = convert_rows(rows) if rules.convert_table_types else (rows, None)
            text = "\n".join(line for line in lines if line.strip(" |"))
            add(
                "table",
                text,
                table_headers=headers,
                table_rows=typed,
                table_column_types=types,
            )
            continue
        if tag in BLOCK_TAGS:
            flush()
            kinds.append(KINDS.get(tag, kinds[-1]))
            stack.append("exit")
        stack.extend(reversed(list(node.iter(include_text=True))))
    flush()

    levels = iter(
        normalize_heading_levels([b["original_level"] for b in raw if b["kind"] == "heading"])
    )
    path: list[str] = []
    blocks = []
    for position, item in enumerate(raw):
        if item["kind"] == "heading":
            item["level"] = next(levels)
            path = path[: item["level"] - 1]
            blocks.append(Block(position=position, heading_path=list(path), **item))
            path.append(item["text"])
        else:
            blocks.append(Block(position=position, heading_path=list(path), **item))
    return blocks
