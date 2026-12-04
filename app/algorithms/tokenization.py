"""Terminos de busqueda para espanol e ingles. No confundir con los tokens de un LLM."""

import re
import unicodedata

# Conserva compuestos como "b-tree", ademas de sus partes.
_TERM = re.compile(r"\w+(?:-\w+)+|\w+")

STOPWORDS = frozenset(
    # espanol
    "a al algo ante con como cual cuales cuando de del desde donde e el ella ellos en entre era "
    "es esa ese eso esta este esto estos estas fue ha hay la las le les lo los mas me mi muy no "
    "nos o para pero por porque que quien se ser si sin sobre son su sus tambien te un una uno "
    "unos unas y ya "
    # ingles
    "an and are as at be been by can do does for from has have how i if in into is it its of on "
    "or that the their them then there these they this to was we were what when where which "
    "who why will with you your".split()
)


def _stem(term: str) -> str:
    """Quita plural y vocal final: indice/indices e index/indexes coinciden entre si."""
    if len(term) > 3 and term.endswith("s"):
        term = term[:-1]
    if len(term) > 3 and term.endswith("e"):
        term = term[:-1]
    return term


def terms(text: str) -> list[str]:
    """Minusculas, sin acentos, sin palabras vacias y con raiz ligera. Tiempo O(n)."""
    plain = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    result = []
    for match in _TERM.findall(plain):
        parts = match.split("-")
        candidates = [*parts, match] if len(parts) > 1 else parts
        result += [_stem(t) for t in candidates if t not in STOPWORDS]
    return result
