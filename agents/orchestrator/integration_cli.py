"""Local JSON boundary for the Clara protected synthetic demonstration."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

from agents.copilot.model import OllamaGenerator
from agents.copilot.retriever import RetrievalError, Retriever
from agents.copilot.service import CopilotService
from agents.extractor.config import Settings
from agents.extractor.service import Agent1Service
from privacy.client import PrivacyClient, PrivacyError
from privacy.contracts import DEFAULT_URL, DEMO_DIR

from .integration import (
    ClaraDemoStore,
    answer_clara_question,
    list_clara_entries,
    process_clara_entries,
)
from .service import AgentOrchestrator

DEMO_MODEL_DIRECTORY = Path(__file__).resolve().parents[2] / "dist" / "rag-demo"


def _emit(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False))


def _parse_optional_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("Período inválido")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("Período inválido") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Período precisa incluir fuso horário")
    return parsed


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("list", "process", "answer"))
    parser.add_argument("--privacy-dir", type=Path, default=DEMO_DIR)
    parser.add_argument("--privacy-url", default=DEFAULT_URL)
    parser.add_argument("--db", type=Path)
    parser.add_argument(
        "--model-path",
        type=Path,
        default=DEMO_MODEL_DIRECTORY / "best_theme_mlp.pt",
    )
    parser.add_argument(
        "--vectorizer-path",
        type=Path,
        default=DEMO_MODEL_DIRECTORY / "theme_embedder.joblib",
    )
    args = parser.parse_args(argv)

    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict) or payload.get("patient_key") != "patient_clara":
            raise ValueError("Paciente sintética não habilitada")
        directory = args.privacy_dir
        privacy = PrivacyClient(directory / "analysis.token", args.privacy_url)
        store = ClaraDemoStore(args.db or directory / "analytics.sqlite3")
        if args.command == "list":
            entries = payload.get("entries")
            if not isinstance(entries, list) or not all(
                isinstance(entry, dict) for entry in entries
            ):
                raise ValueError("Lista de diários inválida")
            _emit(
                list_clara_entries(
                    entries,
                    patient_key="patient_clara",
                    privacy_directory=directory,
                    store=store,
                )
            )
            return 0

        settings = Settings.from_env()
        agent1_client = httpx.Client(
            trust_env=False,
            follow_redirects=False,
            timeout=settings.timeout_seconds,
        )
        agent1 = Agent1Service(settings=settings, client=agent1_client)
        generator = None
        if payload.get("generation_mode") == "ollama":
            generator = OllamaGenerator(
                model=settings.model,
                host=settings.host,
                timeout=settings.timeout_seconds,
            )
        copilot = CopilotService(store, Retriever(backend="bm25"), generator)
        orchestrator = AgentOrchestrator(agent1, store, copilot)

        if args.command == "process":
            entries = payload.get("entries")
            if not isinstance(entries, list) or not all(
                isinstance(entry, dict) for entry in entries
            ):
                raise ValueError("Lista de diários inválida")
            result = process_clara_entries(
                entries,
                patient_key="patient_clara",
                privacy=privacy,
                privacy_directory=directory,
                store=store,
                orchestrator=orchestrator,
                extract=payload.get("extract") is True,
                model_path=args.model_path,
                vectorizer_path=args.vectorizer_path,
            )
            _emit(result)
            return 0

        if payload.get("patient_id") != "demo-clara-mendes":
            raise ValueError("Paciente sintética não habilitada")
        question = payload.get("question")
        if not isinstance(question, str) or not question.strip() or len(question) > 2000:
            raise ValueError("Pergunta inválida")
        generation_mode = payload.get("generation_mode", "extractive")
        if generation_mode not in {"extractive", "ollama"}:
            raise ValueError("Modo de geração inválido")
        result = answer_clara_question(
            question,
            patient_key="patient_clara",
            privacy=privacy,
            privacy_directory=directory,
            orchestrator=orchestrator,
            start_at=_parse_optional_datetime(payload.get("start_at")),
            end_at=_parse_optional_datetime(payload.get("end_at")),
            generation_mode=generation_mode,
            selected_evidence=payload.get("selected_evidence"),
        )
        _emit(result)
        return 0
    except PrivacyError as error:
        print(f"Fluxo protegido indisponível ({error}).", file=sys.stderr)
        return 2
    except (
        httpx.HTTPError,
        OSError,
        sqlite3.Error,
        ValueError,
        TypeError,
        ValidationError,
        RetrievalError,
    ):
        print(
            "Falha no fluxo protegido; nenhum resultado foi inventado.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
