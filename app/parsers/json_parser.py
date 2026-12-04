"""Datos estructurados JSON-LD."""

import json
from typing import Any

from selectolax.lexbor import LexborHTMLParser


def _reject_constant(value: str) -> None:
    raise ValueError(f"{value} no es JSON estandar")


def extract_json_ld(tree: LexborHTMLParser) -> tuple[list[Any], int]:
    """Devuelve (bloques validos, cantidad de bloques invalidos)."""
    blocks: list[Any] = []
    invalid = 0
    for node in tree.css("script"):
        if (node.attributes.get("type") or "").strip().lower() != "application/ld+json":
            continue
        try:
            blocks.append(json.loads(node.text(), parse_constant=_reject_constant))
        except (ValueError, RecursionError):
            invalid += 1
    return blocks, invalid
