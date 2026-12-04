"""Analitica con errores de extraccion registrados en PostgreSQL."""

import pytest

from app.database.catalog import Catalog
from app.medallion.bronze import BronzeStore
from app.medallion.gold import GoldStore
from app.medallion.silver import SilverStore
from app.services.analytics import collect
from app.services.search import SearchService

from .test_database import database, database_url, failed  # noqa: F401

pytestmark = pytest.mark.database


def test_errores_de_extraccion(database, tmp_path):  # noqa: F811
    catalog = Catalog(database)
    for url in ("https://a.example/1", "https://a.example/2", "nada"):
        catalog.record_scrape(failed(url), None)
    silver = SilverStore(tmp_path)
    data = collect(BronzeStore(tmp_path), SearchService(silver), GoldStore(tmp_path), catalog)
    assert data.extraction == {"jobs": {"failed": 3}, "errors": [{"name": "timeout", "count": 3}]}
