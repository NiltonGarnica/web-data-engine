from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database.models import Dataset, DatasetRecord
from app.database.text import clean_json
from app.schemas.datasets import DatasetManifest, DatasetRecordOut


def save_dataset(
    session: Session, manifest: DatasetManifest, records: list[DatasetRecordOut], path: str
) -> None:
    """Idempotente. Los registros guardan la division y la trazabilidad dentro de content."""
    values = {"name": manifest.name, "version": str(manifest.version), "format": "jsonl",
              "record_count": len(records), "file_path": path,
              "created_at": manifest.created_at}  # fmt: skip
    session.execute(
        insert(Dataset).values(id=manifest.id, **values)
        .on_conflict_do_update(index_elements=[Dataset.id], set_=values)
    )  # fmt: skip
    session.execute(delete(DatasetRecord).where(DatasetRecord.dataset_id == manifest.id))
    rows = [
        {
            "dataset_id": manifest.id,
            "source_document_id": r.silver_id,
            "content": clean_json({**r.content, "split": r.split, "record_id": r.id,
                                   "group": r.group}),
            "quality_score": r.quality_score,
        }
        for r in records
    ]  # fmt: skip
    for start in range(0, len(rows), 1000):
        session.execute(insert(DatasetRecord), rows[start : start + 1000])
