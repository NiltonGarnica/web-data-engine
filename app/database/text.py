"""PostgreSQL no admite el caracter NUL ni sustitutos UTF-16 sueltos en texto o JSONB."""

from typing import Any


def clean_text(value: str) -> str:
    return value.replace("\x00", "�").encode("utf-8", "replace").decode("utf-8")


def clean_json(value: Any) -> Any:
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, dict):
        return {clean_text(str(k)): clean_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean_json(v) for v in value]
    return value
