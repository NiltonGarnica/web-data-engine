from pydantic import BaseModel


class CountItem(BaseModel):
    name: str
    count: int


class Analytics(BaseModel):
    """Metricas de la coleccion. `extraction` solo existe con base de datos."""

    documents: int
    processed: int
    pending: int
    processing_failed: int
    silver_documents: int
    duplicates: int
    domains: list[CountItem]
    quality: dict[str, float | None]
    mean_extraction_ms: float | None
    mean_processing_ms: float | None
    http_status: list[CountItem]
    extraction: dict | None
    gold_results: int
