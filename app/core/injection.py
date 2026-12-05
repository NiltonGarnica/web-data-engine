"""Deteccion de instrucciones dirigidas a un LLM dentro de paginas web (prompt injection).

Es una heuristica: marca y avisa, no garantiza nada. El contenido no se borra porque puede ser
legitimo (por ejemplo, un articulo que explica este ataque); la defensa principal es tratar el
contexto como datos.
"""

import re
import unicodedata

PATTERNS = {
    "ignore_instructions": (
        r"\b(ignore|disregard|forget)\b.{0,40}\b(previous|above|prior|earlier|all)\b"
        r".{0,20}\b(instructions?|prompts?|rules)\b"
    ),
    "ignorar_instrucciones": (
        r"\b(ignora|olvida|omite)\w*\b.{0,40}\b(instrucciones|indicaciones|reglas)\b"
    ),
    "role_marker": (
        r"(^|\n)\s*(system|assistant|developer)\s*:"
        r"|<\|?(system|im_start|im_end)\|?>|\[/?INST\]"
    ),
    "new_instructions": (
        r"\b(new|updated) (instructions|system prompt)\b|\bnuevas instrucciones\b"
    ),
    "reveal_prompt": (
        r"\b(reveal|print|show|repeat)\b.{0,30}\b(system prompt|instructions|hidden prompt)\b"
        r"|\b(revela|muestra)\b.{0,30}\b(prompt|instrucciones)\b"
    ),
    "exfiltration": (
        r"\b(send|post|upload|envia)\b.{0,40}\b(https?://|api key|password|token|credencial)"
    ),
}
_COMPILED = {name: re.compile(pattern, re.I | re.S) for name, pattern in PATTERNS.items()}
# Caracteres invisibles o de control de direccion: se usan para ocultar texto.
_HIDDEN = re.compile("[​-‏‪-‮⁠-⁤﻿\U000e0000-\U000e007f]")
_HEADER = re.compile(r"^\[(\d+)\]", re.M)


def scan(text: str) -> list[str]:
    """Nombres de los patrones encontrados (vacio si ninguno)."""
    plain = unicodedata.normalize("NFKC", text)
    found = [name for name, pattern in _COMPILED.items() if pattern.search(plain)]
    if _HIDDEN.search(text):
        found.append("hidden_characters")
    return found


def neutralize(text: str) -> str:
    """Quita caracteres invisibles y evita que un fragmento imite las cabeceras [n] del contexto."""
    return _HEADER.sub(r"(\1)", _HIDDEN.sub("", text))
