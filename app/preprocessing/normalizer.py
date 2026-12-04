"""Normalizacion determinista de texto, URLs, valores y tipos."""

import re
import unicodedata
from datetime import date, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.schemas.silver import CellValue, ColumnType

# Invisibles sin significado. ZWJ y ZWNJ se conservan: forman emojis y palabras en varias lenguas.
_INVISIBLE = re.compile("[­​⁠﻿]")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TRACKING_PREFIXES = ("utm_",)
_TRACKING = {"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid", "yclid"}
_MISSING = {"", "-", "–", "—", "n/a", "na", "null", "nan"}
_INTEGER = re.compile(r"[+-]?(0|[1-9]\d{0,14})")
_DECIMAL = re.compile(r"[+-]?(0|[1-9]\d{0,14})\.\d{1,10}")
_US = re.compile(r"[+-]?[1-9]\d{0,2}(,\d{3})+\.\d+")
_EU = re.compile(r"[+-]?[1-9]\d{0,2}(\.\d{3})+,\d+")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def normalize_text(text: str, form: str = "NFC", keep_lines: bool = False) -> str:
    text = unicodedata.normalize(form, text)
    text = _CONTROL.sub("", _INVISIBLE.sub("", text))
    if keep_lines:
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        return "\n".join(line.rstrip() for line in lines).strip("\n")
    return " ".join(text.split())


def strip_tracking(url: str) -> str:
    parts = urlsplit(url)
    if not parts.query:
        return url
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    kept = [
        (k, v)
        for k, v in pairs
        if k.lower() not in _TRACKING and not k.lower().startswith(_TRACKING_PREFIXES)
    ]
    # Sin cambios se devuelve intacta: recodificar podria alterar su significado.
    return url if len(kept) == len(pairs) else urlunsplit(parts._replace(query=urlencode(kept)))


def is_missing(value: str) -> bool:
    return value.strip().casefold() in _MISSING


def convert_value(value: str) -> tuple[CellValue, ColumnType]:
    """Convierte solo lo inequivoco. "1,234" o "007" siguen siendo texto."""
    value = value.strip()
    if _INTEGER.fullmatch(value):
        return int(value), "number"
    if _DECIMAL.fullmatch(value):
        return float(value), "number"
    if _US.fullmatch(value):
        return float(value.replace(",", "")), "number"
    if _EU.fullmatch(value):
        return float(value.replace(".", "").replace(",", ".")), "number"
    if _ISO_DATE.fullmatch(value):
        try:
            return date.fromisoformat(value).isoformat(), "date"
        except ValueError:
            pass
    return value, "text"


def convert_rows(rows: list[list[str]]) -> tuple[list[list[CellValue]], list[ColumnType]]:
    """Convierte columnas completas: una celda de texto deja toda la columna como texto."""
    result: list[list[CellValue]] = [[None] * len(r) for r in rows]
    types: list[ColumnType] = []
    for column in range(max((len(r) for r in rows), default=0)):
        cells = {i: r[column] for i, r in enumerate(rows) if column < len(r)}
        present = {i: v for i, v in cells.items() if not is_missing(v)}
        converted = {i: convert_value(v) for i, v in present.items()}
        kinds = {kind for _, kind in converted.values()}
        uniform = len(kinds) == 1
        types.append(kinds.pop() if uniform else "text" if present else "empty")
        for index, original in present.items():
            result[index][column] = converted[index][0] if uniform else original
    return result, types


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def normalize_heading_levels(levels: list[int]) -> list[int]:
    """Jerarquia sin saltos: [2, 4, 3] -> [1, 2, 2]."""
    stack: list[int] = []
    result = []
    for level in levels:
        while stack and stack[-1] >= level:
            stack.pop()
        stack.append(level)
        result.append(len(stack))
    return result
