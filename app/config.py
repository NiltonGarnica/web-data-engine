"""Configuracion leida de variables de entorno o de un archivo .env."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    lightpanda_cdp_url: str = "ws://localhost:9222"
    max_concurrent_pages: int = Field(5, ge=1, le=16)  # 16 = limite por defecto de Lightpanda
    max_document_bytes: int = Field(10_000_000, ge=1)
    page_timeout_seconds: float = Field(30, gt=0)
    browser_connect_timeout_seconds: float = Field(5, gt=0)
    max_redirects: int = Field(5, ge=0)
    max_retries: int = Field(2, ge=0, le=5)
    retry_base_delay_seconds: float = Field(0.5, ge=0)
    min_host_interval_seconds: float = Field(1.0, ge=0)
    # Lightpanda cierra la conexion con mensajes CDP > 1 MB; base64 agranda el cuerpo 4/3.
    cdp_max_body_bytes: int = Field(740_000, ge=1)
    max_subrequests: int = Field(100, ge=0)
    max_subrequest_bytes: int = Field(20_000_000, ge=0)
    respect_robots_txt: bool = True
    user_agent: str = "WebDataEngine/0.1"
    allowed_ports: set[int] = {80, 443}
    # Excepciones SSRF exactas "host:puerto". Vacio por defecto; lo usan las pruebas.
    allowed_private_hosts: set[str] = set()
    data_directory: Path = Path("./data")
    # Sin base de datos, el motor trabaja solo con archivos.
    database_url: SecretStr | None = None
    rate_limit_enabled: bool = True
    rate_limit_per_minute: float = Field(600, gt=0)
    rate_limit_burst: int = Field(120, ge=1)
    rate_limit_expensive_per_minute: float = Field(20, gt=0)
    rate_limit_expensive_burst: int = Field(10, ge=1)
    max_request_bytes: int = Field(20_000_000, ge=1_000)
    # Claude es opcional: sin LLM_ENABLED=true el motor no hace ninguna llamada.
    llm_enabled: bool = False
    llm_model: str = "claude-opus-5-5"
    llm_judge_model: str = "claude-opus-5-5"
    llm_timeout_seconds: float = Field(120, gt=0)
    log_level: str = "INFO"

    @field_validator("database_url", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return value or None


@lru_cache
def get_settings() -> Settings:
    return Settings()
