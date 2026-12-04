"""Extrae URLs reales y muestra un resumen en JSON: python -m scripts.extraer URL [URL ...]"""

import asyncio
import json
import sys

from app.config import get_settings
from app.scraping.scraper import Scraper


async def main(urls: list[str]) -> None:
    scraper = Scraper(get_settings())
    try:
        for r in await scraper.scrape_many(urls):
            d = r.document
            summary = r.model_dump(
                mode="json", exclude={"document", "source_html", "rendered_html", "content_hash"}
            )
            if d:
                summary["extraido"] = {
                    "titulo": d.title,
                    "caracteres_texto": len(d.text),
                    "encabezados": len(d.headings),
                    "enlaces": len(d.links),
                    "tablas": len(d.tables),
                    "listas": len(d.lists),
                    "imagenes": len(d.images),
                    "json_ld": len(d.json_ld),
                }
            print(json.dumps(summary, ensure_ascii=False))
    finally:
        await scraper.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
