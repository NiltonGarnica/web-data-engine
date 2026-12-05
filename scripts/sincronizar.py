"""Reconstruye el indice de PostgreSQL desde los archivos: python -m scripts.sincronizar"""

from app.config import get_settings
from app.database.catalog import Catalog
from app.database.connection import Database
from app.datasets.exporter import DatasetStore
from app.medallion.bronze import BronzeStore
from app.medallion.gold import GoldStore
from app.medallion.silver import SilverStore


def main() -> int:
    settings = get_settings()
    if settings.database_url is None:
        print("Define DATABASE_URL en .env (ver README)")
        return 1
    database = Database(settings.database_url.get_secret_value())
    root = settings.data_directory
    try:
        report = Catalog(database).sync(
            BronzeStore(root),
            SilverStore(root),
            root / "benchmarks" / "results",
            GoldStore(root),
            DatasetStore(root),
        )
    finally:
        database.close()
    print(
        f"bronze={report.bronze} silver={report.silver} "
        f"benchmarks={report.benchmarks} gold={report.gold} datasets={report.datasets}"
    )
    for error in report.errors:
        print("ERROR", error)
    return int(bool(report.errors))


if __name__ == "__main__":
    raise SystemExit(main())
