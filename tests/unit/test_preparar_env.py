from app.config import Settings
from app.database.connection import PROJECT
from scripts.preparar_env import prepare


def test_crea_env_valido_y_no_lo_sobrescribe(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    (tmp_path / ".env.example").write_bytes((PROJECT / ".env.example").read_bytes())
    assert prepare(tmp_path)
    content = (tmp_path / ".env").read_text(encoding="utf-8")
    values = dict(line.split("=", 1) for line in content.splitlines() if "=" in line)
    url = Settings(_env_file=tmp_path / ".env").database_url.get_secret_value()
    assert f":{values['POSTGRES_PASSWORD']}@localhost:5433/" in url
    assert not prepare(tmp_path)
    assert (tmp_path / ".env").read_text(encoding="utf-8") == content
