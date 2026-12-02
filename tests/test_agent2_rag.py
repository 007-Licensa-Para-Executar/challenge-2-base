"""Testes da refatoração do RAG (Tools do Agente 1 + RAG híbrido TCC + Agente 2)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from agents.copilot.tcc_rag import (
    TCC_ROOT,
    TCCBook,
    TCCRetriever,
    TCCStore,
    chunk_tcc_text,
    ingest_tcc_file,
    load_tcc_directory,
)
from agents.correlator import Agent2Draft, Agent2Orchestrator, Agent2Request
from agents.correlator.cli import main as correlator_cli_main
from agents.correlator.contracts import GroundedStatement
from agents.extractor.contracts import (
    Agent1Output,
    EvidenceSpan,
    IndicioRisco,
    MacroTema,
    Sentimento,
    SubTemaItem,
)
from agents.extractor.dashboard_cli import _agent2_query
from agents.extractor.tools import Agent1Store, Agent1StoredEntry, Agent1Toolbox
from evaluation.agent2_tcc import (
    evaluate_agent1_counting,
    evaluate_tcc_rag,
    load_tcc_questions,
)


def _make_entry(
    *,
    record_id: str,
    patient_id: str,
    recorded_at: datetime,
    text: str,
    macro_tema: MacroTema = MacroTema.VINCULOS,
    sentimento: Sentimento = Sentimento.TRISTEZA,
    polaridade: float = -0.5,
    subtema_nome: str = "Relação pessoal",
    risco: IndicioRisco = IndicioRisco.NAO_IDENTIFICADO,
) -> Agent1StoredEntry:
    quote = text[: min(len(text), 60)]
    agent1 = Agent1Output(
        patient_id=patient_id,
        created_at=recorded_at,
        macro_tema_validado=macro_tema,
        confianca_macro_tema=0.85,
        subtemas=[
            SubTemaItem(
                nome=subtema_nome,
                descricao=f"Menção contextual a {subtema_nome}.",
                evidencias=[EvidenceSpan(quote_text=quote, start_char=0, end_char=len(quote))],
            )
        ],
        sentimento_predominante=sentimento,
        score_polaridade=polaridade,
        indicio_textual_risco=risco,
    )
    return Agent1StoredEntry(
        record_id=record_id,
        patient_id=patient_id,
        recorded_at=recorded_at,
        treated_text=text,
        anonymized=True,
        agent1=agent1,
    )


class _CountingFakeEncoder:
    """Encoder denso determinístico que simula similaridade semântica para sinônimos TCC."""

    model_name = "fake-sbert"

    def __init__(self) -> None:
        self.encode_calls = 0

    def encode(self, texts: list[str], **_kwargs) -> np.ndarray:
        self.encode_calls += 1
        vectors = []
        for raw in texts:
            low = raw.casefold()
            # Dim 0: desânimo / ativação comportamental
            v0 = 1.0 if any(k in low for k in ("desanim", "ativacao comportamental", "anedonia", "energia")) else 0.05
            # Dim 1: ansiedade / exposição
            v1 = 1.0 if any(k in low for k in ("ansiedade", "exposicao", "preocup")) else 0.05
            # Dim 2: sono / insônia
            v2 = 1.0 if any(k in low for k in ("sono", "insonia", "dormir")) else 0.05
            # Dim 3: outros tópicos TCC
            v3 = 1.0 if any(k in low for k in ("tcc", "rpd", "socratico", "cognitiv", "limite", "familiar", "alianca", "recaida")) else 0.0
            # Dim 4: fora de escopo (medicamento, telefone, exame médico) -> ortogonal
            v4 = 1.0 if any(k in low for k in ("fluoxetina", "telefone", "resson")) else 0.0
            vec = np.array([v0, v1, v2, v3, v4], dtype=np.float32)
            vectors.append(vec / np.linalg.norm(vec))
        return np.vstack(vectors)


class _FakeAgent2LLM:
    def __init__(self, statements: list[GroundedStatement]) -> None:
        self.statements = statements
        self.calls = 0
        self.last_user_prompt = ""

    def generate(self, _system_prompt: str, user_prompt: str) -> Agent2Draft:
        self.calls += 1
        self.last_user_prompt = user_prompt
        return Agent2Draft(statements=self.statements)


def test_agent1_store_isolation_and_exact_count_in_window(tmp_path: Path):
    ref = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    store = Agent1Store(tmp_path / "agent1.sqlite3")

    entries = [
        _make_entry(
            record_id="lucas_01",
            patient_id="pac_lucas",
            recorded_at=ref - timedelta(days=3),
            text="Conversei com Joana hoje. Joana disse que precisava de um tempo.",
            subtema_nome="Joana",
        ),
        _make_entry(
            record_id="lucas_02",
            patient_id="pac_lucas",
            recorded_at=ref - timedelta(days=2),
            text="Vi uma joaninha no parque e pensei em Joana novamente.",
            subtema_nome="Joana",
        ),
        _make_entry(
            record_id="lucas_old",
            patient_id="pac_lucas",
            recorded_at=ref - timedelta(days=20),
            text="Joana ligou mês passado.",
            subtema_nome="Joana",
        ),
        _make_entry(
            record_id="other_01",
            patient_id="pac_ana",
            recorded_at=ref - timedelta(days=1),
            text="Joana veio me visitar.",
            subtema_nome="Joana",
        ),
    ]
    for item in entries:
        assert store.save(item) == "saved"
    assert store.save(entries[0]) == "skipped"

    toolbox = Agent1Toolbox(store)
    count = toolbox.count_mentions(
        "pac_lucas",
        "Joana",
        start_at=ref - timedelta(days=7),
        end_at=ref,
    )
    assert count.total_records_in_period == 2
    assert count.records_with_mention == 2
    # 2 em lucas_01 + 1 em lucas_02 ("joaninha" não conta; lucas_old e other_01 ficam fora)
    assert count.total_mentions == 3
    assert len(count.evidences) == 3

    summary = toolbox.aggregate_period("pac_lucas", start_at=ref - timedelta(days=7), end_at=ref)
    assert summary.total_records == 2
    assert summary.theme_counts == {"vinculos": 2}
    assert summary.top_subtemas[0].nome == "Joana"
    assert summary.top_subtemas[0].ocorrencias == 2


def test_agent1_count_mentions_supports_pseudonymized_tokens(tmp_path: Path):
    ref = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    store = Agent1Store(tmp_path / "agent1_priv.sqlite3")
    entry = _make_entry(
        record_id="priv_01",
        patient_id="pac_lucas",
        recorded_at=ref - timedelta(days=2),
        text="Encontrei [PERSON_9a8b] no trabalho e [PERSON_9a8b] me apoiou.",
        subtema_nome="Colega de trabalho",
    )
    store.save(entry)

    toolbox = Agent1Toolbox(
        store,
        query_protect_fn=lambda pid, q: "[PERSON_9a8b]" if pid == "pac_lucas" and "joana" in q.lower() else q,
    )
    count = toolbox.count_mentions("pac_lucas", "Joana Silva")
    assert count.treated_term == "[PERSON_9a8b]"
    assert count.total_mentions == 2
    assert count.records_with_mention == 1


def test_tcc_hybrid_rag_retrieves_synonyms_and_caches_embeddings(tmp_path: Path):
    tcc_store = TCCStore(tmp_path / "tcc.sqlite3")
    assert ingest_tcc_file(tcc_store, TCC_ROOT / "guia_tcc_inicial.md") == "saved"
    assert ingest_tcc_file(tcc_store, TCC_ROOT / "guia_tcc_inicial.md") == "skipped"

    encoder = _CountingFakeEncoder()
    retriever = TCCRetriever(tcc_store, use_dense=True, encoder=encoder, min_dense_score=0.2)

    # Pergunta usando "desanimado" sem citar "ativação comportamental"
    hits = retriever.search("paciente desanimado faz 3 semanas sem energia", top_k=3)
    assert hits
    assert hits[0].retrieval_method == "hybrid_rrf"
    assert any("Ativação Comportamental" in h.section or "Ativação Comportamental" in h.quote for h in hits)
    assert encoder.encode_calls == 2  # 1x chunks + 1x query

    # Segunda consulta reutiliza o cache em SQLite para os chunks (só codifica a nova query)
    hits_second = retriever.search("como lidar com desânimo persistente", top_k=2)
    assert hits_second
    assert encoder.encode_calls == 3


def test_tcc_chunking_excludes_bibliography_and_overlaps():
    book = TCCBook(
        book_id="beck_demo",
        title="Manual de Teste TCC",
        author="Autor Teste",
        full_text=(
            "# Capítulo 1\n\n"
            + ("Ativação comportamental estruturada ajuda pacientes com desânimo. " * 20)
            + "\n\nReferências Bibliográficas\n\nBeck, A. (1979). Cognitive Therapy."
        ),
    )
    chunks = chunk_tcc_text(book, chunk_chars=300, overlap_chars=60)
    assert len(chunks) >= 2
    assert all("Beck, A." not in c.quote for c in chunks)
    assert chunks[1].start_char < chunks[0].end_char


def test_agent2_routes_diary_count_and_tcc_hybrid_guidance(tmp_path: Path):
    ref = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
    agent1_store = Agent1Store(tmp_path / "agent1.sqlite3")
    agent1_store.save(
        _make_entry(
            record_id="lucas_w1",
            patient_id="pac_lucas",
            recorded_at=ref - timedelta(days=4),
            text="Falei com Joana por mensagem. Estou muito desanimado e sem vontade de sair.",
            macro_tema=MacroTema.AUTOPERCEPCAO,
            sentimento=Sentimento.TRISTEZA,
            polaridade=-0.7,
            subtema_nome="Joana e desânimo",
        )
    )
    agent1_store.save(
        _make_entry(
            record_id="lucas_w2",
            patient_id="pac_lucas",
            recorded_at=ref - timedelta(days=10),
            text="Faz semanas que me sinto sem energia para trabalhar.",
            macro_tema=MacroTema.FISICO,
            sentimento=Sentimento.TRISTEZA,
            polaridade=-0.6,
            subtema_nome="Falta de energia",
        )
    )

    tcc_store = TCCStore(tmp_path / "tcc.sqlite3")
    ingest_tcc_file(tcc_store, TCC_ROOT / "guia_tcc_inicial.md")
    tcc_retriever = TCCRetriever(tcc_store, use_dense=True, encoder=_CountingFakeEncoder())

    orchestrator = Agent2Orchestrator(Agent1Toolbox(agent1_store), tcc_retriever)

    # Caso 1: Contagem na semana passada via tools do Agente 1
    count_resp = orchestrator.answer(
        Agent2Request(
            patient_id="pac_lucas",
            question="Quantas vezes o paciente Lucas citou Joana na semana passada?",
            reference_time=ref,
            generation_mode="extractive",
        )
    )
    assert count_resp.status == "ok"
    assert count_resp.route == "diary_count"
    assert count_resp.mention_count is not None
    assert count_resp.mention_count.total_mentions == 1
    assert any("count_mentions" in c for c in count_resp.tool_calls)

    # Caso 2: Caso difícil com paciente -> híbrido (Agente 1 + RAG TCC)
    tcc_resp = orchestrator.answer(
        Agent2Request(
            patient_id="pac_lucas",
            question=(
                "Estou tendo dificuldade com o Lucas, ele está desanimado faz 3 semanas, "
                "me ajude a entender como posso abordar e conduzir esse paciente pela TCC."
            ),
            reference_time=ref,
            generation_mode="extractive",
        )
    )
    assert tcc_resp.status == "ok"
    assert tcc_resp.route == "hybrid"
    assert tcc_resp.period_summary is not None
    assert tcc_resp.period_summary.total_records == 2
    assert tcc_resp.tcc_sources
    assert "agent1.aggregate_period" in tcc_resp.tool_calls
    assert "tcc_rag.search" in tcc_resp.tool_calls

    # Caso 3: Pergunta TCC pura sem patient_id
    pure_tcc = orchestrator.answer(
        Agent2Request(
            question="Qual técnica de TCC usar quando o paciente está desanimado faz semanas?",
            generation_mode="extractive",
        )
    )
    assert pure_tcc.status == "ok"
    assert pure_tcc.route == "tcc_guidance"
    assert pure_tcc.tcc_sources


def test_agent2_llm_validates_citations_and_rejects_fabricated_ids(tmp_path: Path):
    ref = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
    agent1_store = Agent1Store(tmp_path / "agent1.sqlite3")
    agent1_store.save(
        _make_entry(
            record_id="lucas_1",
            patient_id="pac_lucas",
            recorded_at=ref - timedelta(days=2),
            text="Estou desanimado e evitando falar com amigos.",
            subtema_nome="Desânimo",
        )
    )
    tcc_store = TCCStore(tmp_path / "tcc.sqlite3")
    ingest_tcc_file(tcc_store, TCC_ROOT / "guia_tcc_inicial.md")
    tcc_retriever = TCCRetriever(tcc_store, use_dense=False)

    # Primeiro descobre um chunk_id real de TCC
    tcc_hits = tcc_retriever.search("ativação comportamental desânimo", top_k=1)
    assert tcc_hits
    valid_tcc_id = tcc_hits[0].chunk_id

    good_llm = _FakeAgent2LLM(
        [
            GroundedStatement(
                text="Sugere-se iniciar monitoramento de atividades e microatividades graduais.",
                evidence_ids=[valid_tcc_id],
            )
        ]
    )
    orchestrator = Agent2Orchestrator(Agent1Toolbox(agent1_store), tcc_retriever, llm=good_llm)
    ok_resp = orchestrator.answer(
        Agent2Request(
            patient_id="pac_lucas",
            question="Como conduzir esse paciente desanimado na TCC?",
            generation_mode="ollama",
        )
    )
    assert ok_resp.status == "ok"
    assert valid_tcc_id in ok_resp.answer
    assert len(ok_resp.tcc_sources) == 1

    bad_llm = _FakeAgent2LLM(
        [GroundedStatement(text="Afirmação sem base.", evidence_ids=["id_inventado_999"])]
    )
    bad_orchestrator = Agent2Orchestrator(Agent1Toolbox(agent1_store), tcc_retriever, llm=bad_llm)
    err_resp = bad_orchestrator.answer(
        Agent2Request(
            patient_id="pac_lucas",
            question="Como conduzir esse paciente desanimado na TCC?",
            generation_mode="ollama",
        )
    )
    assert err_resp.status == "error"
    assert err_resp.error_code == "invalid_citation"

    empty_llm = _FakeAgent2LLM([])
    empty_orchestrator = Agent2Orchestrator(Agent1Toolbox(agent1_store), tcc_retriever, llm=empty_llm)
    abst_resp = empty_orchestrator.answer(
        Agent2Request(
            patient_id="pac_lucas",
            question="Como conduzir esse paciente desanimado na TCC?",
            generation_mode="ollama",
        )
    )
    assert abst_resp.status == "insufficient_evidence"


def test_correlator_cli_and_dashboard_agent2_query(tmp_path: Path):
    tcc_db = tmp_path / "tcc_cli.sqlite3"
    agent1_db = tmp_path / "agent1_cli.sqlite3"
    tcc_dir = tmp_path / "tcc_docs"
    tcc_dir.mkdir()
    (tcc_dir / "guia_tcc_inicial.md").write_text(
        (TCC_ROOT / "guia_tcc_inicial.md").read_text(encoding="utf-8-sig"),
        encoding="utf-8",
    )

    assert correlator_cli_main(["ingest-tcc", "--tcc-db", str(tcc_db), "--path", str(tcc_dir), "--no-dense"]) == 0
    assert (
        correlator_cli_main(
            [
                "ask",
                "Como conduzir paciente com desânimo na TCC?",
                "--agent1-db",
                str(agent1_db),
                "--tcc-db",
                str(tcc_db),
                "--no-dense",
            ]
        )
        == 0
    )

    res = _agent2_query(
        {
            "patient_id": "pac_lucas",
            "question": "Quantas vezes citou Joana na semana passada?",
            "reference_time": "2026-12-01T12:00:00+00:00",
            "tcc_db": str(tcc_db),
            "use_dense": False,
            "entries": [
                {
                    "id": "e1",
                    "text": "Hoje conversei com Joana e fiquei mais calmo. Joana ajudou bastante.",
                    "created_at": "2026-11-28T10:00:00+00:00",
                    "macro_tema": "vinculos",
                }
            ],
        }
    )
    assert res["status"] == "ok"
    assert res["route"] == "diary_count"
    assert res["mention_count"]["total_mentions"] == 2


def test_tcc_overlap_keeps_word_boundaries_and_benchmark_evaluator_runs(tmp_path: Path):
    tcc_store = TCCStore(tmp_path / "tcc_eval.sqlite3")
    tcc_dir = tmp_path / "tcc_docs"
    tcc_dir.mkdir()
    (tcc_dir / "guia_tcc_inicial.md").write_text(
        (TCC_ROOT / "guia_tcc_inicial.md").read_text(encoding="utf-8-sig"),
        encoding="utf-8",
    )
    load_tcc_directory(tcc_store, tcc_dir)
    chunks = tcc_store.list_chunks()
    assert chunks
    from agents.copilot.tcc_rag import _split_tcc_sections

    full_text = (TCC_ROOT / "guia_tcc_inicial.md").read_text(encoding="utf-8-sig")
    sections = {name: body for name, body in _split_tcc_sections(full_text)}
    for chunk in chunks:
        body = sections[chunk.section]
        assert chunk.start_char == 0 or body[chunk.start_char - 1].isspace()

    retriever = TCCRetriever(tcc_store, use_dense=True, encoder=_CountingFakeEncoder())
    report = evaluate_tcc_rag(retriever, load_tcc_questions(), top_k=3)
    assert report["questions"] == 10
    assert report["positive_questions"] == 7
    assert report["negative_questions"] == 3
    assert report["correct_abstention_rate"] == 1.0

    count_eval = evaluate_agent1_counting(tmp_path)
    assert count_eval["exact_match"] is True
