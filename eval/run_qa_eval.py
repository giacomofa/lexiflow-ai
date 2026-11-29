"""
Avaliação de perguntas e respostas do LexiFlow AI.

Para cada documento de eval/qa_gabarito.json, roda o mesmo caminho do app
(extração -> análise com LLM -> indexação no Chroma -> pergunta) e confere a
resposta contra o gabarito por regras determinísticas, sem usar um LLM para
julgar outro. A resposta completa fica no relatório para revisão humana.

O índice Chroma usado aqui é temporário: nada é gravado em data/.

Requer OPENAI_API_KEY configurada (faz chamadas reais à API da OpenAI).

Uso:
    python -m eval.run_qa_eval
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from eval.run_eval import load_case_text  # noqa: E402
from rag import vector_store  # noqa: E402
from services.llm_analysis_service import analyze_document  # noqa: E402
from services.llm_service import ANALYSIS_PROMPT_VERSION, MODEL_NAME  # noqa: E402
from services.query_service import answer_question_from_document, infer_structured_intent  # noqa: E402

QA_GABARITO_PATH = Path(__file__).resolve().parent / "qa_gabarito.json"
RESULTS_DIR = Path(__file__).resolve().parent / "results"

CATEGORIES = ("campo", "trecho", "ausente", "ambigua")
ROUTE_STRUCTURED = "estruturada"
ROUTE_RAG = "rag"

# Formas de dizer "essa informação não está no documento" (já sem acentos).
NOT_FOUND_MARKERS = (
    "nao foi identificad",
    "nao foram identificad",
    "nao identifiquei",
    "nao e identificad",
    "nao identifica",
    "nao foi encontrad",
    "nao foram encontrad",
    "nao encontrei",
    "nao foi localizad",
    "nao foi informad",
    "nao foi especificad",
    "nao foi mencionad",
    "nao foi possivel identificar",
    "nao consta",
    "nao esta presente",
    "nao esta clar",
    "nao esta especificad",
    "nao esta informad",
    "nao ficou clar",
    "nao ha",
    "nao existe",
    "nao preve",
    "nao contem",
    "nao possui",
    "nao menciona",
    "nao especifica",
    "nao informa",
    "nao define",
    "nao estabelece",
    "nao determina",
    "nao indica",
    "nao apresenta",
    "nao traz",
    "sem multa",
    "sem previsao",
)


def load_qa_gabarito() -> list[dict]:
    with open(QA_GABARITO_PATH, encoding="utf-8") as f:
        return json.load(f)["documents"]


def normalize(text: str) -> str:
    """Minúsculas, sem acentos e com espaços colapsados."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    without_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(without_accents.lower().split())


def contains_term(normalized_answer: str, term: str) -> bool:
    """Procura o termo como palavra inteira ("sim" não casa com "simples").
    Um '*' no fim do termo aceita continuação ("automátic*")."""
    allows_suffix = term.endswith("*")
    pattern = r"(?<!\w)" + re.escape(normalize(term.rstrip("*")))
    if not allows_suffix:
        pattern += r"(?!\w)"
    return re.search(pattern, normalized_answer) is not None


def declares_not_found(answer: str) -> bool:
    normalized = normalize(answer)
    # "Sim. Foi identificada cláusula de multa: não há multa..." não conta como
    # declarar ausência: quem lê a resposta entende que existe.
    if re.match(r"sim(?!\w)", normalized):
        return False
    return any(marker in normalized for marker in NOT_FOUND_MARKERS)


def check_answer(question: dict, answer: str) -> list[str]:
    """Devolve os motivos de reprovação; lista vazia significa aprovado."""
    normalized = normalize(answer)
    problems = []

    if question.get("expect_not_found") and not declares_not_found(answer):
        problems.append("não declarou que a informação está ausente")

    for group in question.get("expected_all", []):
        if not any(contains_term(normalized, term) for term in group):
            problems.append(f"faltou na resposta: {' | '.join(group)}")

    for term in question.get("forbidden", []):
        if contains_term(normalized, term):
            problems.append(f"trecho que reprova a resposta: {term}")

    return problems


def _question_result(document: dict, question: dict, answer: str | None, problems: list[str]) -> dict:
    route = ROUTE_STRUCTURED if infer_structured_intent(question["question"]) else ROUTE_RAG
    return {
        "document": document["id"],
        "id": question["id"],
        "category": question["category"],
        "route": route,
        "question": question["question"],
        "answer": answer,
        "passed": not problems,
        "problems": problems,
    }


def evaluate_document(document_id: int, document: dict) -> list[dict]:
    file_name = Path(document["file_path"]).name

    try:
        text = load_case_text(document["file_path"])
        analysis = analyze_document(text, file_name)
        vector_store.index_document(document_id=document_id, file_name=file_name, document_text=text)
    except Exception as e:
        problem = f"erro ao preparar o documento: {type(e).__name__}: {e}"
        return [_question_result(document, q, None, [problem]) for q in document["questions"]]

    if analysis["document_type"] == "fora_escopo":
        problem = "documento classificado como fora_escopo: o app bloquearia a pergunta"
        return [_question_result(document, q, None, [problem]) for q in document["questions"]]

    results = []
    for question in document["questions"]:
        try:
            answer = answer_question_from_document(
                document_id, file_name, question["question"], analysis["full_analysis"]
            )["answer"]
            results.append(_question_result(document, question, answer, check_answer(question, answer)))
        except Exception as e:
            problem = f"erro ao responder: {type(e).__name__}: {e}"
            results.append(_question_result(document, question, None, [problem]))
    return results


def summarize(results: list[dict], key: str) -> dict:
    summary = {}
    for result in results:
        bucket = summary.setdefault(result[key], {"passed": 0, "total": 0})
        bucket["total"] += 1
        bucket["passed"] += int(result["passed"])
    for bucket in summary.values():
        bucket["pass_rate"] = round(bucket["passed"] / bucket["total"], 3)
    return summary


def run() -> dict:
    if not os.getenv("OPENAI_API_KEY"):
        print(
            "ERRO: OPENAI_API_KEY não configurada. Configure a variável de ambiente "
            "antes de rodar `python -m eval.run_qa_eval` (faz chamadas reais à API da OpenAI)."
        )
        sys.exit(1)

    documents = load_qa_gabarito()
    results: list[dict] = []

    original_chroma_path = vector_store.CHROMA_PATH
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        vector_store.CHROMA_PATH = Path(tmp_dir) / "qa_chroma_db"
        try:
            for document_id, document in enumerate(documents, start=1):
                print(f"Avaliando: {document['id']} ({len(document['questions'])} perguntas)...")
                results.extend(evaluate_document(document_id, document))
        finally:
            vector_store.CHROMA_PATH = original_chroma_path

    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "prompt_version": ANALYSIS_PROMPT_VERSION,
        "model": MODEL_NAME,
        "total_questions": total,
        "passed_questions": passed,
        "pass_rate": round(passed / total, 3) if total else None,
        "by_category": summarize(results, "category"),
        "by_route": summarize(results, "route"),
        "results": results,
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    report_path = RESULTS_DIR / f"qa_report_{timestamp}.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print()
    print(f"Prompt version: {ANALYSIS_PROMPT_VERSION} | Modelo: {MODEL_NAME}")
    print(f"Resultado: {passed}/{total} perguntas aprovadas ({report['pass_rate']:.1%})")
    for title, key in (("categoria", "by_category"), ("rota", "by_route")):
        for name, bucket in report[key].items():
            print(f"  - {title} '{name}': {bucket['passed']}/{bucket['total']} ({bucket['pass_rate']:.1%})")
    print()
    for r in results:
        if not r["passed"]:
            print(f"[FAIL] {r['id']} ({r['category']}, {r['route']}): {r['question']}")
            print(f"       resposta: {r['answer']}")
            for problem in r["problems"]:
                print(f"       {problem}")

    print()
    print(f"Relatório completo salvo em: {report_path.relative_to(PROJECT_ROOT)}")
    return report


if __name__ == "__main__":
    run()
