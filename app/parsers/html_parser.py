"""Interpreta el HTML y produce un documento estructurado."""

from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.parsers.json_parser import extract_json_ld
from app.parsers.metadata_parser import extract_metadata, extract_title
from app.parsers.table_parser import parse_table
from app.schemas.scraping import ParsedDocument
from app.scraping.link_extractor import document_base, extract_links

NON_VISIBLE = ["script", "style", "noscript", "template", "svg", "head"]


BLOCK_TAGS = set(
    "address article aside blockquote body br caption dd details dialog div dl dt fieldset "
    "figcaption figure footer form h1 h2 h3 h4 h5 h6 header hr li main nav ol option p pre "
    "section summary table tbody td tfoot th thead tr ul".split()
)


def visible_text(root: LexborNode) -> str:
    """Salta de linea solo en elementos de bloque, para no partir frases con <b> o <a>.

    Recorrido iterativo: un HTML hostil muy anidado no agota la pila de Python.
    """
    out: list[str] = []
    stack: list[LexborNode | str] = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, str):
            out.append(node)
        elif node.tag == "-text":
            out.append(node.text(deep=False) or "")
        else:
            block = node.tag in BLOCK_TAGS
            if block:
                out.append("\0")
                stack.append("\0")
            stack.extend(reversed(list(node.iter(include_text=True))))
    lines = "".join(out).split("\0")
    return "\n".join(clean for line in lines if (clean := " ".join(line.split())))


def _text(node: LexborNode) -> str:
    return " ".join(node.text(separator=" ").split())


def _own_text(item: LexborNode) -> str:
    """Texto de un <li> sin repetir el de sus listas anidadas."""
    parts = [
        child.text(separator=" ", deep=True)
        for child in item.iter(include_text=True)
        if child.tag not in {"ul", "ol"}
    ]
    return " ".join(" ".join(parts).split())


def _images(tree: LexborHTMLParser, base: str) -> list[dict]:
    images = []
    for node in tree.css("img"):
        src = (node.attributes.get("src") or node.attributes.get("data-src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        try:
            images.append({"url": urljoin(base, src), "alt": node.attributes.get("alt")})
        except ValueError:
            continue
    return images


def parse_html(html: str, url: str) -> ParsedDocument:
    tree = LexborHTMLParser(html)
    base = document_base(tree, url)
    json_ld, invalid_json_ld = extract_json_ld(tree)
    title = extract_title(tree)
    metadata = extract_metadata(tree, base)

    # A partir de aqui se trabaja solo con contenido visible.
    tree.strip_tags(NON_VISIBLE)
    body = tree.body
    return ParsedDocument(
        title=title,
        language=metadata["language"],
        canonical_url=metadata["canonical_url"],
        metadata=metadata["meta"],
        text=visible_text(body) if body else "",
        headings=[
            {"level": int(n.tag[1]), "text": text}
            for n in tree.css("h1, h2, h3, h4, h5, h6")
            if (text := _text(n))
        ],
        links=extract_links(tree, base, url),
        tables=[parse_table(n) for n in tree.css("table")],
        lists=[
            {
                "ordered": n.tag == "ol",
                "items": [_own_text(li) for li in n.iter() if li.tag == "li"],
            }
            for n in tree.css("ul, ol")
        ],
        images=_images(tree, base),
        json_ld=json_ld,
        invalid_json_ld=invalid_json_ld,
    )
