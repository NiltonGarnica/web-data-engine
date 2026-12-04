import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.exceptions import DatabaseError
from app.database.connection import Database
from app.database.text import clean_json
from app.main import app


def test_la_contrasena_no_aparece():
    settings = Settings(_env_file=None, database_url="postgresql+psycopg://u:secreta@h/b")
    assert "secreta" not in repr(settings) + str(settings.model_dump())
    # Crear el objeto no abre conexiones: estas URLs se rechazan antes.
    for url in ("sqlite:///secreta.db", "no es url secreta"):
        with pytest.raises(DatabaseError) as error:
            Database(url)
        assert "secreta" not in str(error.value)


def test_error_de_conexion_sin_datos_sensibles():
    database = Database("postgresql+psycopg://u:secreta@127.0.0.1:1/b")
    with pytest.raises(DatabaseError) as error, database.session() as session:
        session.connection()
    assert "secreta" not in str(error.value) and "127.0.0.1" not in str(error.value)


def test_url_vacia_desactiva_la_base():
    assert Settings(_env_file=None, database_url="").database_url is None


def test_sin_base_de_datos():
    with TestClient(app) as client:
        assert client.get("/health/database").json() == {"status": "not_configured"}
        response = client.get("/jobs/00000000-0000-0000-0000-000000000000")
        assert response.status_code == 503


def test_limpieza_de_texto():
    assert clean_json({"a\x00": ["\ud800", 1, None]}) == {"a�": ["?", 1, None]}
