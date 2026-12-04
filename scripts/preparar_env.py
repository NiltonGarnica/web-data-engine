"""Crea .env con una contrasena aleatoria: python scripts/preparar_env.py

No la muestra ni sobrescribe un .env existente. Solo usa la biblioteca estandar.
"""

import secrets
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


def prepare(project: Path) -> bool:
    target = project / ".env"
    template = (project / ".env.example").read_text(encoding="utf-8")
    password = secrets.token_urlsafe(24)  # sin caracteres que haya que codificar en una URL
    lines = [line for line in template.splitlines() if "DATABASE_URL" not in line]
    lines += [
        f"POSTGRES_PASSWORD={password}",
        "DATABASE_URL=postgresql+psycopg://web_data_engine:"
        f"{password}@localhost:5433/web_data_engine",
    ]
    try:
        # "x" falla si existe: perder la contrasena dejaria inaccesible la base creada.
        with target.open("x", encoding="utf-8", newline="\n") as file:
            file.write("\n".join(lines) + "\n")
    except FileExistsError:
        return False
    return True


if __name__ == "__main__":
    if prepare(PROJECT):
        print(".env creado con una contrasena aleatoria")
    else:
        print(".env ya existe: no se ha modificado")
        sys.exit(1)
