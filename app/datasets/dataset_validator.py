"""Validacion de ejemplos y deteccion de duplicados exactos."""

import hashlib
import json

from pydantic import ValidationError

from app.schemas.datasets import ConversationExample, InstructionExample


def fingerprint(content: dict) -> str:
    """SHA-256 del contenido sin mayusculas ni espacios de mas; excluye la fuente."""
    clean = {k: v for k, v in content.items() if k not in {"source", "quality_score"}}

    def normal(value):
        if isinstance(value, str):
            return " ".join(value.casefold().split())
        if isinstance(value, list):
            return [normal(v) for v in value]
        if isinstance(value, dict):
            return {k: normal(v) for k, v in value.items()}
        return value

    text = json.dumps(normal(clean), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def parse_example(kind: str, raw: dict) -> tuple[dict | None, str | None]:
    """(ejemplo normalizado, motivo de rechazo)."""
    model = InstructionExample if kind == "instruction" else ConversationExample
    try:
        return model.model_validate(raw).model_dump(exclude_none=True), None
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "ejemplo"
        return None, f"{where}: {first['msg']}"


def example_text(kind: str, content: dict) -> str:
    """Texto que se compara para detectar casi duplicados."""
    if kind == "instruction":
        return "\n".join([content["instruction"], content.get("input", ""), content["output"]])
    return "\n".join(m["content"] for m in content["messages"])
