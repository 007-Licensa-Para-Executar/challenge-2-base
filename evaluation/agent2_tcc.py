"""Avaliação automatizada do RAG TCC (IR + abstenção) e das tools do Agente 1."""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from agents.copilot.tcc_rag import TCC_ROOT, TCCRetriever, TCCStore, load_tcc_directory
from agents.correlator import Agent2Orchestrator, Agent2Request
from agents.extractor.contracts import (
    Agent1Output,
    EvidenceSpan,
    IndicioRisco,
    MacroTema,
    Sentimento,
    SubTemaItem,
)
from agents.extractor.tools import Agent1Store, Agent1StoredEntry, Agent1Toolbox

DEFAULT_TCC_BENCHMARK = TCC_ROOT / "benchmark" / "questions.jsonl"


def load_tcc_questions(path: str | Path = DEFAULT_TCC_BENCHMARK) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def evaluate_tcc_rag(
    retriever: TCCRetriever,
    questions: list[dict[str, Any]],
    *,
    top_k: int = 3,
) -> dict[str, Any]:
    """Mede Precision@1, Recall@k, MRR e taxa de abstenção correta na base TCC."""
    if not questions:
        raise ValueError("Benchmark TCC precisa de ao menos uma pergunta")

    p1_hits, recalls, mrrs, abstentions = [], [], [], []
    details: list[dict[str, Any]] = []

    for item in questions:
        hits = retriever.search(item["question"], top_k=top_k)
        expected_kw = [kw.casefold() for kw in item["expected_section_keywords"]]
        negative = bool(item["expected_abstention"])
        matched_ranks = [
            rank
            for rank, hit in enumerate(hits, start=1)
            if any(kw in hit.section.casefold() for kw in expected_kw)
        ]

        if negative:
            abstained = len(hits) == 0
            abstentions.append(abstained)
            p1, recall, mrr = None, None, None
        else:
            p1 = 1.0 if (matched_ranks and matched_ranks[0] == 1) else 0.0
            recall = 1.0 if matched_ranks else 0.0
            mrr = 1.0 / matched_ranks[0] if matched_ranks else 0.0
            p1_hits.append(p1)
            recalls.append(recall)
            mrrs.append(mrr)

        details.append(
            {
                "query_id": item["query_id"],
                "expected_abstention": negative,
                "returned_sections": [h.section for h in hits],
                "top_score": hits[0].score if hits else 0.0,
                "precision_at_1": p1,
                "recall_at_k": recall,
                "mrr": mrr,
                "abstained": len(hits) == 0,
            }
        )

    return {
        "backend": "hybrid_rrf" if retriever.use_dense else "bm25",
        "min_dense_score": retriever.min_dense_score,
        "top_k": top_k,
        "questions": len(questions),
        "positive_questions": len(p1_hits),
        "negative_questions": len(abstentions),
        "precision_at_1": round(sum(p1_hits) / len(p1_hits), 4) if p1_hits else None,
        "recall_at_k": round(sum(recalls) / len(recalls), 4) if recalls else None,
        "mrr": round(sum(mrrs) / len(mrrs), 4) if mrrs else None,
        "correct_abstention_rate": (
            round(sum(abstentions) / len(abstentions), 4) if abstentions else None
        ),
        "details": details,
    }


def evaluate_agent1_counting(tmp_dir: Path) -> dict[str, Any]:
    """Valida contagem determinística, janelas temporais e isolamento entre pacientes."""
    ref = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    store = Agent1Store(tmp_dir / "eval_agent1.sqlite3")
    fixtures = [
        ("r1", "pac_lucas", ref - timedelta(days=2), "Joana ligou hoje. Conversar com Joana ajudou."),
        ("r2", "pac_lucas", ref - timedelta(days=5), "Vi uma joaninha, mas não falei com Joana."),
        ("r3", "pac_lucas", ref - timedelta(days=18), "Joana viajou mês passado."),
        ("r4", "pac_ana", ref - timedelta(days=1), "Joana veio aqui."),
    ]
    for rec_id, pid, dt, text in fixtures:
        store.save(
            Agent1StoredEntry(
                record_id=rec_id,
                patient_id=pid,
                recorded_at=dt,
                treated_text=text,
                anonymized=True,
                agent1=Agent1Output(
                    patient_id=pid,
                    created_at=dt,
                    macro_tema_validado=MacroTema.VINCULOS,
                    confianca_macro_tema=0.9,
                    subtemas=[
                        SubTemaItem(
                            nome="Joana",
                            descricao="Menção a vínculo pessoal.",
                            evidencias=[EvidenceSpan(quote_text=text[:30], start_char=0, end_char=30)],
                        )
                    ],
                    sentimento_predominante=Sentimento.CALMA,
                    score_polaridade=0.2,
                    indicio_textual_risco=IndicioRisco.NAO_IDENTIFICADO,
                ),
            )
        )

    orchestrator = Agent2Orchestrator(Agent1Toolbox(store))
    resp = orchestrator.answer(
        Agent2Request(
            patient_id="pac_lucas",
            question="Quantas vezes o paciente Lucas citou Joana na semana passada?",
            reference_time=ref,
            generation_mode="extractive",
        )
    )
    observed = resp.mention_count.total_mentions if resp.mention_count else None
    return {
        "expected_mentions": 3,
        "observed_mentions": observed,
        "exact_match": observed == 3 and resp.route == "diary_count",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tcc-dir", type=Path, default=TCC_ROOT)
    parser.add_argument("--questions", type=Path, default=DEFAULT_TCC_BENCHMARK)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--no-dense", action="store_true")
    args = parser.parse_args(argv)

    questions = load_tcc_questions(args.questions)
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        tcc_store = TCCStore(tmp / "tcc_eval.sqlite3")
        load_tcc_directory(tcc_store, args.tcc_dir)
        retriever = TCCRetriever(tcc_store, use_dense=not args.no_dense)
        tcc_report = evaluate_tcc_rag(retriever, questions, top_k=args.top_k)
        count_report = evaluate_agent1_counting(tmp)

    print(
        json.dumps(
            {"tcc_rag": tcc_report, "agent1_counting": count_report},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
