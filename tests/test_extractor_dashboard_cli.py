"""Testes unitários e de integração da CLI de dashboard (Rede Neural + Agente 1 + RAG)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

import agents.extractor.dashboard_cli as cli


def test_abstained_theme_stays_indeterminate_in_dashboard():
    dist = SimpleNamespace(
        primary_theme="outros_indeterminado",
        confidence=0.31,
        candidate_theme="trabalho",
        probabilities={"outros_indeterminado": 0.08, "trabalho": 0.31},
        ranking=[{"tema": "trabalho", "percentual": 31.0}],
    )

    assert cli._resolve_macro_theme(dist) == ("outros_indeterminado", 0.31)


@pytest.mark.parametrize("theme,text,expected", [
    ("desempenho", "Estou com medo da prova na faculdade.", "Ansiedade com provas e notas"),
    ("vinculos", "Tive uma briga com meu pai.", "Conflito e tensão familiar"),
    ("fisico", "Passei a madrugada com insônia.", "Insônia e privação de sono"),
    ("desempenho", "Estou com sobrecarga de prazo e cobrança do chefe.", "Sobrecarga e prazos"),
    ("fisico", "Tive insônia forte na madrugada.", "Insônia e privação de sono"),
])
def test_six_theme_labels_keep_existing_structural_rules(theme, text, expected):
    result = cli._detect_subtopics_structural(theme, cli._split_clauses_with_spans(text))
    assert result[0].nome == expected
    assert result[0].evidencias[0].quote_text == text

    # Negação não deve disparar subtema positivo ("consegui" em "não consegui dormir")
    clauses_mixed = [
        ("Meu chefe me cobrou metas impossíveis.", 0, 39),
        ("À noite não consegui dormir de insônia.", 40, 79),
    ]
    subs_mixed = cli._detect_subtopics_structural("desempenho", clauses_mixed)
    assert [s.nome for s in subs_mixed] == ["Sobrecarga e prazos"]

    # Palavra acentuada ("cobrança") casa com regra sem acento
    clauses_accent = [("Senti uma cobrança enorme no trabalho.", 0, 38)]
    subs_accent = cli._detect_subtopics_structural("desempenho", clauses_accent)
    assert subs_accent[0].nome == "Sobrecarga e prazos"


def test_analyze_batch_extracts_neural_themes_and_agent1_subtopics():
    payload = {
        "patient_id": "paciente-teste-1",
        "periodo": "Últimos 14 dias",
        "use_ollama": False,
        "entries": [
            {
                "id": "entry-1",
                "text": "Estou muito feliz com minha família e recebi apoio em casa.",
                "created_at": 1795036547805,
                "input_type": "text",
                "primary_emotion": "alegria",
                "is_risk_emotion": False,
            },
            {
                "id": "entry-2",
                "text": "Hoje vou ter prova na faculdade, que dia péssimo de cansaço.",
                "created_at": 1795036567074,
                "input_type": "text",
                "primary_emotion": "medo",
                "is_risk_emotion": True,
            },
            {
                "id": "entry-3",
                "text": "Não aguento mais sobrecarga de prazo no trabalho, estou exausto.",
                "created_at": 1795036601013,
                "input_type": "audio",
                "primary_emotion": "raiva",
                "is_risk_emotion": True,
            },
        ],
    }

    res = cli._analyze_batch(payload)
    analyzed = res["analyzed_entries"]
    assert len(analyzed) == 3

    for item in analyzed:
        assert item["macro_tema"]
        assert 0.0 <= item["macro_confidence"] <= 1.0
        assert -1.0 <= item["polarity_score"] <= 1.0
        subtemas = item["agent1"]["subtemas"]
        assert 1 <= len(subtemas) <= 3
        for sub in subtemas:
            assert sub["evidencias"]
            ev = sub["evidencias"][0]
            assert ev["start_char"] < ev["end_char"]

    wheel = res["wheel"]
    assert wheel["patient_id"] == "paciente-teste-1"
    assert wheel["total_subtemas_ativos"] >= 1
    assert wheel["total_subtemas_ativos"] <= 24
    populated = [m for m in wheel["macrotemas"] if m["subtemas"]]
    assert populated, "Ao menos um macro-tema deve conter subtemas extraídos"


def test_build_wheel_and_rag_query_extractive():
    batch = cli._analyze_batch(
        {
            "patient_id": "pac-2",
            "use_ollama": False,
            "entries": [
                {
                    "id": "a1",
                    "text": "Insônia forte a madrugada toda e aperto no peito antes da reunião.",
                    "created_at": "2026-11-15T10:00:00+00:00",
                    "primary_emotion": "ansiedade",
                    "is_risk_emotion": True,
                },
                {
                    "id": "a2",
                    "text": "Dia tranquilo caminhando no parque com minha família.",
                    "created_at": "2026-11-20T14:00:00+00:00",
                    "primary_emotion": "alegria",
                    "is_risk_emotion": False,
                },
            ],
        }
    )
    outputs = [x["agent1"] for x in batch["analyzed_entries"]]
    wheel_res = cli._build_wheel(
        {
            "patient_id": "pac-2",
            "current_outputs": outputs,
            "previous_outputs": [outputs[0]],
            "periodo": "Semana atual",
            "previous_label": "Semana anterior",
        }
    )
    assert wheel_res["wheel"]["total_subtemas_ativos"] >= 1
    assert "subtemas_emergentes" in wheel_res["longitudinal"]
    assert "subtemas_persistentes" in wheel_res["longitudinal"]

    rag_res = cli._rag_query(
        {
            "patient_id": "pac-2",
            "question": "Quando houve insônia e aperto no peito?",
            "generation_mode": "extractive",
            "entries": [
                {
                    "id": "a1",
                    "text": "Insônia forte a madrugada toda e aperto no peito antes da reunião.",
                    "created_at": "2026-11-15T10:00:00+00:00",
                    "macro_tema": batch["analyzed_entries"][0]["macro_tema"],
                    "input_type": "text",
                },
                {
                    "id": "a2",
                    "text": "Dia tranquilo caminhando no parque com minha família.",
                    "created_at": "2026-11-20T14:00:00+00:00",
                    "macro_tema": batch["analyzed_entries"][1]["macro_tema"],
                    "input_type": "text",
                },
            ],
        }
    )
    assert rag_res["status"] == "ok"
    assert rag_res["evidence"]
    assert "insônia" in rag_res["evidence"][0]["quote"].lower()


def test_cli_subprocess_json_roundtrip():
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, "-m", "agents.extractor.dashboard_cli", "analyze-batch"],
        input=json.dumps(
            {
                "patient_id": "p-sub",
                "entries": [
                    {
                        "id": "e-sub-1",
                        "text": "Estou ansioso com a prova e sem conseguir dormir.",
                        "created_at": 1795036567074,
                        "primary_emotion": "medo",
                        "is_risk_emotion": True,
                    }
                ],
            }
        ),
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout is not None
    data = json.loads(proc.stdout)
    assert data["wheel"]["total_subtemas_ativos"] >= 1
    assert data["analyzed_entries"][0]["agent1"]["subtemas"]

    proc2 = subprocess.run(
        [sys.executable, "-m", "agents.extractor.dashboard_cli", "build-wheel"],
        input=json.dumps(
            {
                "patient_id": "p-sub",
                "current_outputs": [data["analyzed_entries"][0]["agent1"]],
                "previous_outputs": [],
            }
        ),
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        capture_output=True,
        check=False,
    )
    assert proc2.returncode == 0, proc2.stderr
    assert proc2.stdout is not None
    built = json.loads(proc2.stdout)
    assert built["wheel"]["total_subtemas_ativos"] >= 1


def test_analyze_batch_handles_long_multi_paragraph_diary():
    long_text = (
        "No trabalho esta semana a cobrança por metas e prazos do projeto não parou um segundo. "
        "Passei horas extras revisando planilhas e respondendo ao chefe sem conseguir respirar direito. "
        "A pressão por entregas trimestrais e os boletos acumulados no fim do mês estão pesando muito. "
    ) * 5 + (
        "Em casa tive uma discussão difícil com minha mãe e meu irmão durante o jantar de domingo. "
        "Depois fui dormir tarde com insônia, dor de cabeça forte e aperto no peito até a madrugada. "
    ) * 4
    assert len(long_text) > 2000

    res = cli._analyze_batch(
        {
            "patient_id": "pac-long",
            "use_ollama": False,
            "entries": [
                {
                    "id": "long-1",
                    "text": long_text,
                    "created_at": "2026-12-01T10:00:00+00:00",
                    "primary_emotion": "ansiedade",
                    "is_risk_emotion": False,
                }
            ],
        }
    )
    item = res["analyzed_entries"][0]
    assert item["macro_tema"] in {"desempenho", "vinculos", "fisico"}
    assert item["coverage_ratio"] > 0.9
    assert len(item["segments"]) >= 15
    assert abs(sum(item["topic_weights"].values()) - 100.0) <= 0.1
    for seg in item["segments"]:
        assert long_text[seg["start_char"] : seg["end_char"]] == seg["text"]


def test_analyze_batch_handles_15k_plus_char_diary():
    paragraph_a = (
        "No trabalho esta semana a cobrança por metas, entregas e prazos do projeto não parou. "
        "Passei horas extras revisando planilhas financeiras e respondendo ao chefe com cansaço. "
    )
    paragraph_b = (
        "Em casa tive conflito familiar com minha mãe e depois passei a madrugada com insônia, "
        "dor de cabeça e aperto no peito sem conseguir descansar direito. "
    )
    long_text = (paragraph_a * 48) + "\n\n" + (paragraph_b * 48)
    assert len(long_text) >= 15000

    res = cli._analyze_batch(
        {
            "patient_id": "pac-15k",
            "use_ollama": False,
            "entries": [
                {
                    "id": "long-15k",
                    "text": long_text,
                    "created_at": "2026-12-01T12:00:00+00:00",
                    "primary_emotion": "medo",
                    "is_risk_emotion": True,
                }
            ],
        }
    )
    item = res["analyzed_entries"][0]
    assert item["macro_tema"] in {"desempenho", "vinculos", "fisico", "outros"}
    assert item["coverage_ratio"] > 0.9
    assert 1 <= len(item["agent1"]["subtemas"]) <= 3
    for seg in item["segments"]:
        assert long_text[seg["start_char"] : seg["end_char"]] == seg["text"]


def test_rag_query_clamps_top_k_to_valid_range():
    entries = [
        {
            "id": f"rag-e-{idx}",
            "text": (
                f"Relato {idx}: tive insônia e aperto no peito antes da reunião de trabalho "
                f"sobre prazos e metas do projeto."
            ),
            "created_at": f"2026-11-{10 + idx:02d}T10:00:00+00:00",
            "macro_tema": "fisico",
            "input_type": "text",
        }
        for idx in range(1, 8)
    ]

    rag_high = cli._rag_query(
        {
            "patient_id": "pac-clamp",
            "question": "Quando houve insônia e aperto no peito no trabalho?",
            "generation_mode": "extractive",
            "top_k": 12,
            "entries": entries,
        }
    )
    assert rag_high["status"] == "ok"
    assert 1 <= len(rag_high["evidence"]) <= 5

    rag_low = cli._rag_query(
        {
            "patient_id": "pac-clamp",
            "question": "Quando houve insônia?",
            "generation_mode": "extractive",
            "top_k": 0,
            "entries": entries,
        }
    )
    assert rag_low["status"] == "ok"
    assert len(rag_low["evidence"]) == 1


def test_cli_subprocess_emotion_command():
    proc = subprocess.run(
        [sys.executable, "-m", "agents.extractor.dashboard_cli", "emotion"],
        input=json.dumps(
            {"text": "Estou muito feliz hoje, senti paz, alegria e gratidão com minha família."}
        ),
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["primary_emotion"] == "alegria"
    assert data["character"]
    assert data["color_hex"].startswith("#")
    assert isinstance(data["confidence"], (int, float))
    assert isinstance(data["probabilities"], dict)
    assert data["is_risk_emotion"] is False


def test_cli_serve_ndjson_roundtrip_and_error_recovery():
    proc = subprocess.Popen(
        [sys.executable, "-m", "agents.extractor.dashboard_cli", "serve"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    assert proc.stdin is not None
    assert proc.stdout is not None

    def send_raw(line: str) -> dict:
        proc.stdin.write(line + "\n")
        proc.stdin.flush()
        raw_resp = proc.stdout.readline()
        assert raw_resp, (
            f"Worker encerrou inesperadamente. stderr={proc.stderr.read() if proc.stderr else ''}"
        )
        return json.loads(raw_resp)

    try:
        ping_resp = send_raw(json.dumps({"id": "req-1", "command": "ping", "payload": {}}))
        assert ping_resp["id"] == "req-1"
        assert ping_resp["ok"] is True

        warmup_resp = send_raw(json.dumps({"id": "req-2", "command": "warmup", "payload": {}}))
        assert warmup_resp["id"] == "req-2"
        assert warmup_resp["ok"] is True
        assert warmup_resp["result"]["warm"] is True

        emo_resp = send_raw(
            json.dumps(
                {
                    "id": "req-3",
                    "command": "emotion",
                    "payload": {
                        "text": "Estou em pânico e com muito medo dos resultados do exame."
                    },
                }
            )
        )
        assert emo_resp["id"] == "req-3"
        assert emo_resp["ok"] is True
        assert emo_resp["result"]["primary_emotion"] == "medo"
        assert emo_resp["result"]["is_risk_emotion"] is True

        bad_cmd_resp = send_raw(
            json.dumps({"id": "req-4", "command": "unknown_cmd", "payload": {}})
        )
        assert bad_cmd_resp["id"] == "req-4"
        assert bad_cmd_resp["ok"] is False
        assert bad_cmd_resp["error"]

        bad_json_resp = send_raw("{not-valid-json")
        assert bad_json_resp["ok"] is False
        assert bad_json_resp["error"]

        batch_resp = send_raw(
            json.dumps(
                {
                    "id": "req-5",
                    "command": "analyze-batch",
                    "payload": {
                        "patient_id": "pac-serve",
                        "use_ollama": False,
                        "entries": [
                            {
                                "id": "srv-1",
                                "text": "Tive sobrecarga de prazo no trabalho e insônia na madrugada.",
                                "created_at": 1795036567074,
                                "primary_emotion": "medo",
                                "is_risk_emotion": True,
                            }
                        ],
                    },
                }
            )
        )
        assert batch_resp["id"] == "req-5"
        assert batch_resp["ok"] is True
        agent1_out = batch_resp["result"]["analyzed_entries"][0]["agent1"]
        assert agent1_out["subtemas"]

        wheel_resp = send_raw(
            json.dumps(
                {
                    "id": "req-6",
                    "command": "build-wheel",
                    "payload": {
                        "patient_id": "pac-serve",
                        "current_outputs": [agent1_out],
                        "previous_outputs": [],
                    },
                }
            )
        )
        assert wheel_resp["id"] == "req-6"
        assert wheel_resp["ok"] is True
        assert wheel_resp["result"]["wheel"]["total_subtemas_ativos"] >= 1

        rag_resp = send_raw(
            json.dumps(
                {
                    "id": "req-7",
                    "command": "rag-query",
                    "payload": {
                        "patient_id": "pac-serve",
                        "question": "Houve insônia ou sobrecarga de prazo?",
                        "generation_mode": "extractive",
                        "top_k": 10,
                        "entries": [
                            {
                                "id": "srv-1",
                                "text": "Tive sobrecarga de prazo no trabalho e insônia na madrugada.",
                                "created_at": 1795036567074,
                                "macro_tema": "desempenho",
                                "input_type": "text",
                            }
                        ],
                    },
                }
            )
        )
        assert rag_resp["id"] == "req-7"
        assert rag_resp["ok"] is True
        assert rag_resp["result"]["status"] == "ok"
        assert 1 <= len(rag_resp["result"]["evidence"]) <= 5

        proc.stdin.close()
        exit_code = proc.wait(timeout=15)
        assert exit_code == 0, proc.stderr.read() if proc.stderr else ""
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
