from urllib.parse import urlsplit
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.exceptions import InvalidURLError
from app.core.security import normalize_url
from app.database.models import Source


def source_id(session: Session, url: str) -> UUID | None:
    """Obtiene o crea el origen. Seguro si dos procesos lo intentan a la vez."""
    try:
        parts = urlsplit(normalize_url(url))
    except InvalidURLError:
        return None
    base = f"{parts.scheme}://{parts.netloc}"
    session.execute(
        insert(Source)
        .values(id=uuid4(), domain=parts.hostname, base_url=base)
        .on_conflict_do_nothing(index_elements=[Source.base_url])
    )
    return session.scalar(select(Source.id).where(Source.base_url == base))
