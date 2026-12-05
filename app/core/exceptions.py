"""Errores controlados. `code` es estable y `transient` indica si conviene reintentar."""


class EngineError(Exception):
    code = "engine_error"
    transient = False


class InvalidURLError(EngineError):
    code = "invalid_url"


class UnsafeDestinationError(EngineError):
    code = "unsafe_destination"


class DNSError(EngineError):
    code = "dns_error"
    transient = True


class FetchError(EngineError):
    code = "fetch_error"
    transient = True


class ScrapeTimeoutError(EngineError):
    code = "timeout"
    transient = True


class BrowserUnavailableError(EngineError):
    code = "browser_unavailable"
    transient = True


class RenderError(EngineError):
    code = "render_error"


class DocumentTooLargeError(EngineError):
    code = "document_too_large"


class UnsupportedContentError(EngineError):
    code = "unsupported_content"


class TooManyRedirectsError(EngineError):
    code = "too_many_redirects"


class RobotsDisallowedError(EngineError):
    code = "robots_disallowed"


class StorageError(EngineError):
    code = "storage_error"


class DocumentNotFoundError(EngineError):
    code = "document_not_found"


class CorruptDocumentError(EngineError):
    code = "corrupt_document"


class ProcessingError(EngineError):
    code = "processing_error"


class EngineOperationError(EngineError):
    code = "engine_operation_error"


class BenchmarkError(EngineError):
    code = "benchmark_error"


class DatabaseError(EngineError):
    code = "database_error"


class NotConfiguredError(EngineError):
    code = "not_configured"


class ScrapeFailedError(EngineError):
    code = "scrape_failed"


class BusyError(EngineError):
    code = "busy"


class LLMError(EngineError):
    code = "llm_error"


class LLMRefusalError(EngineError):
    code = "llm_refusal"
