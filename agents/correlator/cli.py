"""CLI do Agente 2: ingestão da base TCC e consulta unificada (Agente 1 + TCC)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agents.copilot.tcc_rag import (
    DEFAULT_TCC_DB,
    TCC_ROOT,
    TCCRetriever,
    TCCStore,
    ingest_tcc_file,
    load_tcc_directory,
)
from agents.extractor.tools import Agent1Store, Agent1Toolbox

from .contracts import Agent2Request
from .service import Agent2Orchestrator, OllamaAgent2LLM

DEFAULT_AGENT1_DB = Path("data/agent1_diaries.sqlite3")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    ingest_tcc = sub.add_parser("ingest-tcc", help="Ingerir apostilas/livros de TCC (.md/.txt/.pdf)")
    ingest_tcc.add_argument("--tcc-db", type=Path, default=DEFAULT_TCC_DB)
    ingest_tcc.add_argument("--path", type=Path, default=TCC_ROOT)
    ingest_tcc.add_argument("--no-dense", action="store_true", help="Não calcular embeddings agora")

    ask = sub.add_parser("ask", help="Consultar Agente 2 (tools do Agente 1 + RAG TCC)")
    ask.add_argument("question")
    ask.add_argument("--patient-id")
    ask.add_argument("--agent1-db", type=Path, default=DEFAULT_AGENT1_DB)
    ask.add_argument("--tcc-db", type=Path, default=DEFAULT_TCC_DB)
    ask.add_argument("--generation", choices=["extractive", "ollama"], default="extractive")
    ask.add_argument("--model", default="qwen3:4b")
    ask.add_argument("--ollama-host", default="http://localhost:11434")
    ask.add_argument("--top-k", type=int, choices=range(1, 6), default=4)
    ask.add_argument("--no-dense", action="store_true", help="Usar somente BM25 na base TCC")

    args = parser.parse_args(argv)
    if args.command == "ingest-tcc":
        store = TCCStore(args.tcc_db)
        target = args.path
        if target.is_dir():
            saved = load_tcc_directory(store, target)
            indexed = 0 if args.no_dense else TCCRetriever(store, use_dense=True).warm_index()
            print(
                json.dumps(
                    {
                        "status": "ok",
                        "saved_books": saved,
                        "total_chunks": len(store.list_chunks()),
                        "indexed_embeddings": indexed,
                        "db": str(args.tcc_db),
                    },
                    ensure_ascii=False,
                )
            )
        else:
            status = ingest_tcc_file(store, target)
            indexed = 0 if args.no_dense else TCCRetriever(store, use_dense=True).warm_index()
            print(
                json.dumps(
                    {
                        "status": status,
                        "file": str(target),
                        "total_chunks": len(store.list_chunks()),
                        "indexed_embeddings": indexed,
                        "db": str(args.tcc_db),
                    },
                    ensure_ascii=False,
                )
            )
        return 0

    toolbox = Agent1Toolbox(Agent1Store(args.agent1_db))
    tcc_store = TCCStore(args.tcc_db)
    tcc_retriever = TCCRetriever(tcc_store, use_dense=not args.no_dense)
    llm = OllamaAgent2LLM(model=args.model, host=args.ollama_host) if args.generation == "ollama" else None
    orchestrator = Agent2Orchestrator(toolbox, tcc_retriever, llm=llm)
    response = orchestrator.answer(
        Agent2Request(
            patient_id=args.patient_id,
            question=args.question,
            generation_mode=args.generation,
            top_k=args.top_k,
        )
    )
    print(response.model_dump_json(indent=2))
    return 1 if response.status == "error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
