"""Recuento de tokens.

El tokenizador exacto depende del modelo y no siempre se puede usar sin conexion. Por defecto se usa
una aproximacion determinista; un tokenizador real se conecta implementando `TokenCounter`.
"""

import re
from typing import Protocol

# Palabras, numeros o signos sueltos: cada uno suele ser al menos un token.
_PIECE = re.compile(r"\w+|[^\w\s]")


class TokenCounter(Protocol):
    name: str
    exact: bool

    def count(self, text: str) -> int: ...


class ApproximateCounter:
    """Una pieza cada 4 caracteres de palabra, y cada signo cuenta uno. No es exacto.

    Crece con el texto (un prefijo nunca cuenta mas), propiedad que exige la segmentacion.
    """

    name = "aproximado-v1"
    exact = False

    def count(self, text: str) -> int:
        return sum(-(-len(p) // 4) for p in _PIECE.findall(text))
