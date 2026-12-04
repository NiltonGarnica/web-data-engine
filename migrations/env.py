"""Alembic toma DATABASE_URL de la configuracion: nunca se escribe en alembic.ini."""

from alembic import context

from app.config import get_settings
from app.database.connection import create_database_engine
from app.database.models import Base


def run() -> None:
    # Las pruebas pasan su propia URL en los atributos, sin tocar variables de entorno.
    url = context.config.attributes.get("url")
    if url is None:
        secret = get_settings().database_url
        if secret is None:
            raise SystemExit("Define DATABASE_URL en .env (ver README)")
        url = secret.get_secret_value()
    if context.is_offline_mode():
        context.configure(
            url=url, target_metadata=Base.metadata, literal_binds=True, compare_type=True
        )
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_database_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run()
