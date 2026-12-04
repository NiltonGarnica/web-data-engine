"""Decodificacion de HTML."""

import re

_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([\w.:-]+)""", re.I)


def decode_html(body: bytes, content_type: str) -> str:
    """BOM, luego cabecera, luego meta charset y por ultimo UTF-8."""
    if body.startswith(b"\xef\xbb\xbf"):
        return body.decode("utf-8-sig", errors="replace")
    candidates = []
    if header := re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", content_type, re.I):
        candidates.append(header.group(1))
    if meta := _CHARSET.search(body[:4096]):
        candidates.append(meta.group(1).decode("ascii", errors="replace"))
    for name in candidates:
        try:
            return body.decode(name, errors="replace")
        except (LookupError, ValueError):
            continue
    return body.decode("utf-8", errors="replace")
