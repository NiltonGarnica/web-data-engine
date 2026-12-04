"""Hipervinculos absolutos, normalizados y sin repetir."""

from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser

from app.core.exceptions import InvalidURLError
from app.core.security import normalize_url


def document_base(tree: LexborHTMLParser, page_url: str) -> str:
    node = tree.css_first("base[href]")
    try:
        return urljoin(page_url, (node.attributes.get("href") or "").strip()) if node else page_url
    except ValueError:
        return page_url


def extract_links(tree: LexborHTMLParser, base_url: str, page_url: str) -> list[dict]:
    host = urlsplit(page_url).hostname
    links: dict[str, dict] = {}
    for node in tree.css("a[href]"):
        href = (node.attributes.get("href") or "").strip()
        if not href or href.startswith("#"):
            continue
        try:
            url = normalize_url(urljoin(base_url, href))
        except (ValueError, InvalidURLError):
            continue  # mailto:, javascript:, enlaces malformados
        if url not in links:
            links[url] = {
                "url": url,
                "text": " ".join(node.text(separator=" ").split()),
                "rel": (node.attributes.get("rel") or "").lower().split(),
                "internal": urlsplit(url).hostname == host,
            }
    return list(links.values())
