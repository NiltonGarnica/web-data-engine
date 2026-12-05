"""Cliente de Claude opcional.

El motor funciona sin el: solo se crea si LLM_ENABLED=true. Todas las llamadas pasan por aqui para
controlar errores, negativas del modelo y consumo de tokens en un unico lugar.
"""

import logging
import threading
from dataclasses import dataclass, field
from typing import Literal, Protocol

import anthropic
from pydantic import BaseModel

from app.core.exceptions import LLMError, LLMRefusalError

logger = logging.getLogger(__name__)

Effort = Literal["low", "medium", "high", "xhigh", "max"]
# Si el modelo rechaza una peticion, la API la repite con el modelo de respaldo adecuado.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass
class Usage:
    """Tokens consumidos desde que arranco el proceso, por modelo."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    by_model: dict[str, dict[str, int]] = field(default_factory=dict)

    def add(self, model: str, input_tokens: int, output_tokens: int) -> None:
        self.calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        entry = self.by_model.setdefault(model, {"calls": 0, "input": 0, "output": 0})
        entry["calls"] += 1
        entry["input"] += input_tokens
        entry["output"] += output_tokens


class StructuredLLM(Protocol):
    """Lo que necesita el resto del motor. Las pruebas usan una implementacion falsa."""

    usage: Usage

    def ask[T: BaseModel](
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        model: str,
        effort: Effort,
        max_tokens: int = 16000,
    ) -> T: ...


class ClaudeClient:
    def __init__(self, timeout: float = 120.0, max_retries: int = 2):
        # Sin argumentos: credenciales de ANTHROPIC_API_KEY o de `ant auth login`.
        self._client = anthropic.Anthropic(timeout=timeout, max_retries=max_retries)
        self.usage = Usage()
        self._lock = threading.Lock()

    def ask[T: BaseModel](
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        model: str,
        effort: Effort,
        max_tokens: int = 16000,
    ) -> T:
        """Una peticion con salida validada contra `schema`."""
        try:
            response = self._client.beta.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=schema,
                output_config={"effort": effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as exc:
            raise LLMError("Credenciales de Claude no validas o ausentes") from exc
        except anthropic.PermissionDeniedError as exc:
            raise LLMError("La credencial no tiene permiso para este modelo") from exc
        except anthropic.NotFoundError as exc:
            raise LLMError(f"Modelo no disponible: {model}") from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("Limite de peticiones de Claude alcanzado; prueba mas tarde") from exc
        except anthropic.BadRequestError as exc:
            raise LLMError(f"Peticion rechazada por la API: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Error de la API de Claude ({exc.status_code})") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("No se pudo conectar con la API de Claude") from exc
        with self._lock:
            self.usage.add(
                response.model, response.usage.input_tokens, response.usage.output_tokens
            )
        if response.stop_reason == "refusal":
            category = response.stop_details.category if response.stop_details else None
            raise LLMRefusalError(f"El modelo declino responder ({category or 'sin categoria'})")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise LLMError("La respuesta se corto o no siguio el formato esperado")
        logger.info(
            "llamada a Claude",
            extra={
                "data": {
                    "model": response.model,
                    "input": response.usage.input_tokens,
                    "output": response.usage.output_tokens,
                }
            },  # fmt: skip
        )
        return response.parsed_output
