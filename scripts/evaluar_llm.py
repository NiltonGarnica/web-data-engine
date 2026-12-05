"""Evalua el modulo LLM con las consultas etiquetadas de benchmarks/consultas.json.

python -m scripts.evaluar_llm                 # solo cuenta las llamadas, no gasta nada
python -m scripts.evaluar_llm --confirmar     # llama a Claude (cuesta dinero)

Mide dos cosas:
1. Reescritura: hit@k de BM25 con y sin consultas reescritas, por grupo (literal,
   parafrasis, espanol). Una llamada por consulta.
2. Respuestas: para cada metodo de contexto, Claude responde con citas y otro modelo juez
   puntua la respuesta. Dos llamadas por consulta y metodo.

Usa la misma carpeta de datos que scripts.evaluar_busqueda (--extraer alli la primera vez).
"""

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

from app.config import get_settings
from app.database.connection import PROJECT
from app.llm.client import ClaudeClient
from app.llm.tasks import answer_question, judge_answer, rewrite_query
from app.medallion.bronze import BronzeStore
from app.medallion.silver import SilverStore
from app.schemas.context import ContextRequest
from app.services.context import ContextService
from app.services.search import SearchService, current_versions
from scripts.evaluar_busqueda import matches

METHODS = ("first", "relevance", "mmr", "knapsack", "aco")


def first_hit(ranked, query) -> int | None:
    for position, r in enumerate(ranked, start=1):
        if matches(r.passage, query["pagina"], query["seccion"]):
            return position
    return None


def evaluate_rewrites(llm, model, selector, queries) -> dict:
    groups: dict[str, dict[str, list]] = defaultdict(lambda: {"plain": [], "rewritten": []})
    examples = []
    for query in queries:
        plain, _ = selector.search(query["consulta"], "bm25", 10)
        extra = rewrite_query(llm, model, query["consulta"])
        rewritten, _ = selector.search(query["consulta"], "bm25", 10, extra)
        before, after = first_hit(plain, query), first_hit(rewritten, query)
        groups[query["grupo"]]["plain"].append(before)
        groups[query["grupo"]]["rewritten"].append(after)
        examples.append({"consulta": query["consulta"], "reescritas": extra,
                         "antes": before, "despues": after})  # fmt: skip
        print(query["grupo"], query["consulta"], before, "->", after, flush=True)

    def hits(ranks, k):
        return round(sum(r is not None and r <= k for r in ranks) / len(ranks), 3)

    summary = {
        group: {
            f"{name}_hit@{k}": hits(values[name], k)
            for name in ("plain", "rewritten")
            for k in (1, 3, 10)
        }  # fmt: skip
        for group, values in groups.items()
    }
    return {"summary": summary, "queries": examples}


def evaluate_answers(llm, model, judge_model, service, queries, budget) -> dict:
    results = {}
    for method in METHODS:
        scores, supported, answered, insufficient = [], [], [], []
        for query in queries:
            request = ContextRequest(query=query["consulta"], budget_tokens=budget, method=method)
            context = service.build(request)
            if not context.references:
                scores.append(1)
                supported.append(True)
                answered.append(False)
                insufficient.append(True)
                continue
            answer = answer_question(
                llm, model, query["consulta"], context.context, len(context.references)
            )
            verdict = judge_answer(
                llm, judge_model, query["consulta"], context.context, answer.answer
            )
            scores.append(verdict.score)
            supported.append(verdict.supported)
            answered.append(verdict.answers_question)
            insufficient.append(answer.insufficient_context)
        results[method] = {
            "mean_score": round(statistics.fmean(scores), 2),
            "supported": round(statistics.fmean(supported), 3),
            "answers_question": round(statistics.fmean(answered), 3),
            "insufficient_context": round(statistics.fmean(insufficient), 3),
        }
        print(method, results[method], flush=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--data", type=Path, default=PROJECT / "data" / "evaluacion")
    parser.add_argument("--budget", type=int, default=400)
    parser.add_argument("--solo", choices=("reescritura", "respuestas"))
    parser.add_argument("--limite", type=int, help="usar solo las N primeras consultas")
    parser.add_argument("--confirmar", action="store_true", help="hacer las llamadas de pago")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    queries = json.loads((PROJECT / "benchmarks/consultas.json").read_text(encoding="utf-8"))
    queries = queries["consultas"][: args.limite]
    settings = get_settings()
    rewrite_calls = 0 if args.solo == "respuestas" else len(queries)
    answer_calls = 0 if args.solo == "reescritura" else 2 * len(queries) * len(METHODS)
    print(f"Consultas: {len(queries)}. Llamadas previstas: {rewrite_calls} de reescritura "
          f"({settings.llm_model}) y {answer_calls} de respuesta y juicio "
          f"({settings.llm_model} / {settings.llm_judge_model}).")  # fmt: skip
    if not args.confirmar:
        print("No se ha llamado a Claude. Repite con --confirmar para ejecutar (cuesta dinero).")
        return

    silver = SilverStore(args.data)
    documents = current_versions(silver.all())
    if not documents:
        raise SystemExit("No hay documentos: ejecuta antes scripts.evaluar_busqueda --extraer")
    search = SearchService(silver)
    service = ContextService(search, BronzeStore(args.data))
    llm = ClaudeClient(timeout=settings.llm_timeout_seconds)
    report: dict = {"model": settings.llm_model, "judge_model": settings.llm_judge_model,
                    "budget": args.budget, "queries": len(queries)}  # fmt: skip
    try:
        if args.solo != "respuestas":
            from app.optimization.relevance_selector import RelevanceSelector

            selector = RelevanceSelector(documents, "heading", 200)
            report["rewrite"] = evaluate_rewrites(llm, settings.llm_model, selector, queries)
        if args.solo != "reescritura":
            report["answers"] = evaluate_answers(
                llm, settings.llm_model, settings.llm_judge_model, service, queries,
                args.budget,
            )  # fmt: skip
    finally:
        report["usage"] = {"calls": llm.usage.calls, "input_tokens": llm.usage.input_tokens,
                           "output_tokens": llm.usage.output_tokens,
                           "by_model": llm.usage.by_model}  # fmt: skip
        text = json.dumps(report, ensure_ascii=False, indent=1)
        if args.output:
            args.output.write_text(text + "\n", encoding="utf-8", newline="\n")
        print(json.dumps(report["usage"], indent=1))


if __name__ == "__main__":
    main()
