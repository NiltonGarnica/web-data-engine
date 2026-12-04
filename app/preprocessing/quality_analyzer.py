"""Puntuacion heuristica de calidad entre 0 y 1. Los pesos no estan aprendidos de datos."""

from app.schemas.silver import Block, Quality

WEIGHTS = {
    "length": 0.30,
    "prose": 0.25,
    "structure": 0.15,
    "encoding": 0.10,
    "title": 0.10,
    "language": 0.05,
    "http_ok": 0.05,
}


def analyze(
    blocks: list[Block], title: str | None, language: str | None, http_status: int
) -> Quality:
    text = "\n".join(b.text for b in blocks)
    body = [b for b in blocks if b.kind != "heading"]
    body_chars = sum(len(b.text) for b in body)
    # Prosa: texto en bloques con al menos 8 palabras, frente a fragmentos sueltos.
    prose_chars = sum(len(b.text) for b in body if len(b.text.split()) >= 8)
    components = {
        "length": min(len(text.split()) / 200, 1.0),
        "prose": prose_chars / body_chars if body_chars else 0.0,
        "structure": float(any(b.kind == "heading" for b in blocks) and bool(body)),
        "encoding": max(0.0, 1 - 100 * text.count("�") / len(text)) if text else 0.0,
        "title": float(bool(title)),
        "language": float(bool(language)),
        "http_ok": float(http_status < 400),
    }
    score = sum(WEIGHTS[name] * value for name, value in components.items())
    return Quality(
        score=round(score, 4), components={k: round(v, 4) for k, v in components.items()}
    )
