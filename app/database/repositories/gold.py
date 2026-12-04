from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database.models import GoldResult, GoldResultSource
from app.database.text import clean_json, clean_text
from app.schemas.gold import GoldResult as GoldRecord


def save_gold(session: Session, record: GoldRecord) -> None:
    """Idempotente."""
    values = {
        "silver_document_id": record.references[0].silver_id if record.references else None,
        "query": clean_text(record.query),
        "selected_content": clean_text(record.context),
        "relevance_score": record.relevance_score,
        "original_tokens": record.tokens.raw_html,
        "optimized_tokens": record.tokens.selected,
        "meta": clean_json(
            {
                "method": record.method,
                "budget_tokens": record.budget_tokens,
                "tokens": record.tokens.model_dump(),
                "token_counter": record.token_counter,
                "exact_tokens": record.exact_tokens,
                "whole_documents": record.whole_documents,
                "considered": [str(i) for i in record.silver_ids],
            }
        ),
        "created_at": record.created_at,
    }
    changes = {("metadata" if k == "meta" else k): v for k, v in values.items()}
    session.execute(
        insert(GoldResult)
        .values(id=record.id, **values)
        .on_conflict_do_update(index_elements=[GoldResult.id], set_=changes)
    )
    session.execute(delete(GoldResultSource).where(GoldResultSource.gold_result_id == record.id))
    if record.references:
        session.execute(
            insert(GoldResultSource),
            [
                {
                    "gold_result_id": record.id,
                    "reference_number": r.number,
                    "silver_document_id": r.silver_id,
                    "block_positions": r.block_positions,
                    "tokens": r.tokens,
                    "relevance": r.relevance,
                }
                for r in record.references
            ],
        )
