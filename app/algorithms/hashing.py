"""Huella SHA-256 de texto normalizado. Tiempo O(n), espacio O(n) por la copia normalizada."""

import hashlib


def text_fingerprint(text: str) -> str:
    """Igual para textos que solo difieren en mayusculas o espacios."""
    return hashlib.sha256(" ".join(text.casefold().split()).encode("utf-8", "replace")).hexdigest()
