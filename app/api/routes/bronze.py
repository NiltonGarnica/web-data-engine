import asyncio
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.dependencies import BronzeDep
from app.parsers.html_parser import parse_html
from app.schemas.bronze import BronzeDocument, BronzePage
from app.schemas.scraping import ParsedDocument
from app.scraping.scraper import decode_html

router = APIRouter(tags=["bronze"])


@router.get("/bronze")
async def list_bronze(
    store: BronzeDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BronzePage:
    return await asyncio.to_thread(store.list, limit, offset)


@router.get("/bronze/{document_id}")
async def get_bronze(document_id: UUID, store: BronzeDep) -> BronzeDocument:
    return await asyncio.to_thread(store.get, document_id)


@router.get("/bronze/{document_id}/content")
async def get_content(
    document_id: UUID, store: BronzeDep, variant: Literal["raw", "rendered"] = "raw"
) -> Response:
    record = await asyncio.to_thread(store.get, document_id)
    reader = store.read_raw if variant == "raw" else store.read_rendered
    data = await asyncio.to_thread(reader, record)
    if data is None:
        raise HTTPException(404, "El documento no tiene version renderizada")
    # HTML ajeno: se descarga, nunca se ejecuta en el origen de la API.
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{document_id}-{variant}.html"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/documents/{document_id}")
async def get_document(document_id: UUID, store: BronzeDep) -> ParsedDocument:
    """Reconstruye el documento estructurado a partir de Bronze, sin volver a la web."""

    def rebuild() -> ParsedDocument:
        record = store.get(document_id)
        rendered = store.read_rendered(record)
        if rendered is not None:
            html = rendered.decode("utf-8", "surrogatepass")
        else:
            content_type = record.response_headers.get("content-type", "")
            html = decode_html(store.read_raw(record), content_type)
        return parse_html(html, record.final_url)

    return await asyncio.to_thread(rebuild)
