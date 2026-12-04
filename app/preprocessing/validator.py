"""Comprobaciones de coherencia que el esquema Pydantic no expresa."""

from app.schemas.silver import SilverDocument


def validate(document: SilverDocument) -> list[str]:
    issues = []
    if not document.cleaned_text:
        issues.append("empty_text")
    if not document.title:
        issues.append("missing_title")
    if not document.language:
        issues.append("missing_language")
    if "�" in document.cleaned_text:
        issues.append("replacement_characters")
    if document.original_chars and document.cleaned_chars < 0.1 * document.original_chars:
        issues.append("aggressive_cleaning")
    if [b.position for b in document.blocks] != list(range(len(document.blocks))):
        issues.append("inconsistent_positions")
    if any(
        len(set(map(len, b.table_rows))) > 1 for b in document.blocks if b.table_rows is not None
    ):
        issues.append("irregular_table")
    return issues
