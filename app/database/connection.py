"""Conexion sincrona: psycopg asincrono no admite el event loop que exige Playwright (D5)."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import DatabaseError

logger = logging.getLogger(__name__)
PROJECT = Path(__file__).resolve().parents[2]


def create_database_engine(url: str) -> Engine:
    try:
        if make_url(url).get_backend_name() != "postgresql":
            raise DatabaseError("DATABASE_URL debe usar postgresql+psycopg")
        return create_engine(
            url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            pool_timeout=5,
            # Los parametros no se incluyen en los errores: pueden contener datos extraidos.
            hide_parameters=True,
            connect_args={"connect_timeout": 5, "options": "-c statement_timeout=30000"},
        )
    except (ArgumentError, SQLAlchemyError) as exc:
        raise DatabaseError("DATABASE_URL no es valida") from exc


class Database:
    def __init__(self, url: str):
        self.engine = create_database_engine(url)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Una transaccion: confirma al salir o revierte si algo falla."""
        try:
            with self._sessions.begin() as session:
                yield session
        except SQLAlchemyError as exc:
            # str(exc) puede incluir el host; solo se informa del tipo.
            cause = type(getattr(exc, "orig", None) or exc).__name__
            logger.error("fallo de base de datos", extra={"data": {"cause": cause}})
            raise DatabaseError(f"Fallo de base de datos ({cause})") from exc

    def revision(self) -> tuple[str | None, str | None]:
        """(revision aplicada, revision del codigo)."""
        config = Config(str(PROJECT / "alembic.ini"))
        config.set_main_option("script_location", str(PROJECT / "migrations"))
        expected = ScriptDirectory.from_config(config).get_current_head()
        try:
            with self.engine.connect() as connection:
                current = MigrationContext.configure(connection).get_current_revision()
        except SQLAlchemyError as exc:
            raise DatabaseError("No se pudo conectar con PostgreSQL") from exc
        return current, expected

    def close(self) -> None:
        self.engine.dispose()
