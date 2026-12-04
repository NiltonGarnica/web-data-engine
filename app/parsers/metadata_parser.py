"""Titulo, idioma, URL canonica y etiquetas meta."""

from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser


def extract_title(tree: LexborHTMLParser) -> str | None:
    # "head > title" evita confundirlo con <title> de un SVG.
    node = tree.css_first("head > title")
    return (" ".join(node.text().split()) or None) if node else None


def extract_metadata(tree: LexborHTMLParser, base_url: str) -> dict:
    meta: dict[str, list[str]] = {}
    for node in tree.css("meta"):
        attrs = node.attributes
        key = (attrs.get("name") or attrs.get("property") or attrs.get("itemprop") or "").strip()
        content = attrs.get("content")
        if key and content is not None:
            meta.setdefault(key.lower(), []).append(content.strip())
    html = tree.css_first("html")
    canonical = tree.css_first('link[rel="canonical"]')
    href = canonical.attributes.get("href") if canonical else None
    try:
        canonical_url = urljoin(base_url, href.strip()) if href else None
    except ValueError:
        canonical_url = None
    return {
        "language": html.attributes.get("lang") if html else None,
        "canonical_url": canonical_url,
        "meta": meta,
    }
