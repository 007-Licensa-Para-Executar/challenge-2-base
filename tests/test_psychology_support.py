"""O apoio técnico geral só publica uma resposta final concluída."""

from __future__ import annotations

import json

import httpx
import pytest

import agents.extractor.dashboard_cli as cli

FINAL = "A avaliação psicológica integra entrevistas, observações e testes."
THINKING = "Okay, the user is asking. Let me think."
UNUSABLE = "O modelo não retornou uma resposta utilizável."


class _Client:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def support(monkeypatch):
    holder = {"model": "gemma3:4b"}

    def install(response=None, error=None, model="gemma3:4b"):
        client = _Client(response, error)
        holder["client"] = client
        holder["model"] = model

        def detect(host, preferred, allow_fallback=True):
            holder["preferred"] = preferred
            holder["allow_fallback"] = allow_fallback
            return holder["model"]

        monkeypatch.setattr(cli.ollama, "Client", lambda **kwargs: client)
        monkeypatch.setattr(cli, "_detect_ollama_model", detect)
        return client

    holder["install"] = install
    return holder


def _public(result):
    encoded = json.dumps(result, ensure_ascii=False)
    assert "thinking" not in result
    assert THINKING not in encoded
    return encoded


def test_gemma_is_called_with_the_measured_limits(support, monkeypatch):
    monkeypatch.delenv("PSYCHOLOGY_SUPPORT_MODEL", raising=False)
    client = support["install"]({"done_reason": "stop", "message": {"content": FINAL, "thinking": THINKING}})
    result = cli._psychology_support({
        "question": "O que é avaliação psicológica?",
        "model": "qwen3:4b",
        "patientId": "patient_ana",
    })
    call = client.calls[0]
    assert result["status"] == "ok"
    assert result["model"] == "gemma3:4b"
    assert result["answer"] == FINAL
    assert support["preferred"] == "gemma3:4b"
    assert support["allow_fallback"] is False
    assert call["model"] == "gemma3:4b"
    assert call["options"] == {"temperature": 0.2, "num_ctx": 4096, "num_predict": 280}
    assert "think" not in call
    assert call["messages"][1]["content"].endswith(cli._SUPPORT_LENGTH)
    assert "patient_ana" not in json.dumps(call)
    _public(result)


def test_environment_can_name_another_installed_model(support, monkeypatch):
    monkeypatch.setenv("PSYCHOLOGY_SUPPORT_MODEL", "llama3.2:latest")
    client = support["install"](
        {"done_reason": "stop", "message": {"content": FINAL}},
        model="llama3.2:latest",
    )
    result = cli._psychology_support({"question": "O que é escuta ativa?"})
    assert client.calls[0]["model"] == "llama3.2:latest"
    assert result["model"] == "llama3.2:latest"


def test_missing_or_unsafe_model_name_is_rejected(support, monkeypatch):
    support["install"]({"done_reason": "stop", "message": {"content": FINAL}})
    monkeypatch.setenv("PSYCHOLOGY_SUPPORT_MODEL", "../gemma3:4b")
    rejected = cli._psychology_support({"question": "O que é escuta ativa?"})
    assert rejected["error_code"] == "model_unavailable"
    assert support["client"].calls == []

    monkeypatch.setenv("PSYCHOLOGY_SUPPORT_MODEL", "gemma3:4b")
    support["model"] = None
    missing = cli._psychology_support({"question": "O que é escuta ativa?"})
    assert missing["status"] == "error"
    assert missing["error_code"] == "model_unavailable"


def test_separate_thinking_field_stays_out_of_the_payload(support):
    support["install"]({"done_reason": "stop", "message": {"content": f"  {FINAL}  ", "thinking": THINKING}})
    result = cli._psychology_support({"question": "O que é escuta ativa?"})
    assert result["answer"] == FINAL
    _public(result)


@pytest.mark.parametrize("response", [
    {"done_reason": "stop", "message": {"content": "  ", "thinking": THINKING}},
    {"done_reason": "stop", "message": {"content": "", "thinking": THINKING}},
    {"done_reason": "length", "message": {"content": THINKING, "thinking": THINKING}},
    {"done_reason": "stop", "message": {"content": f"{FINAL} <think>{THINKING}</think>", "thinking": ""}},
    {"done_reason": None, "message": {"content": FINAL, "thinking": ""}},
    {"message": {"content": FINAL}},
])
def test_unfinished_or_marked_output_is_invalid(support, response):
    support["install"](response)
    result = cli._psychology_support({"question": "O que é escuta ativa?"})
    assert result["status"] == "invalid_response"
    assert result["error_code"] == "invalid_response"
    assert result["answer"] == UNUSABLE
    _public(result)


def test_timeout_and_unavailable_keep_their_contracts(support):
    support["install"](error=httpx.TimeoutException("demorou"))
    timeout = cli._psychology_support({"question": "O que é escuta ativa?"})
    assert timeout["status"] == "error"
    assert timeout["error_code"] == "generation_timeout"
    assert "thinking" not in timeout

    support["install"](error=httpx.ConnectError("parado"))
    unavailable = cli._psychology_support({"question": "O que é escuta ativa?"})
    assert unavailable["status"] == "error"
    assert unavailable["error_code"] == "service_unavailable"


def test_extractive_diary_search_still_returns_the_quote():
    result = cli._rag_query({
        "patient_id": "pac-ficticio",
        "question": "Quando houve insônia?",
        "generation_mode": "extractive",
        "entries": [{
            "id": "a1",
            "text": "Insônia forte a madrugada toda e aperto no peito antes da reunião.",
            "created_at": "2026-11-15T10:00:00+00:00",
            "macro_tema": "saude_sono",
            "input_type": "text",
        }],
    })
    assert result["status"] == "ok"
    assert result["generation_mode"] == "extractive"
    assert "insônia" in result["evidence"][0]["quote"].lower()


def test_ollama_diary_query_does_not_send_entries(support):
    client = support["install"]({"done_reason": "stop", "message": {"content": FINAL, "thinking": THINKING}})
    secret = "Relato fictício que não pode ir ao modelo."
    result = cli._rag_query({
        "patient_id": "patient_ana",
        "question": "Quando houve trabalho?",
        "generation_mode": "ollama",
        "entries": [{"id": "a1", "text": secret, "created_at": "2026-11-15T10:00:00+00:00"}],
    })
    assert result["answer"] == FINAL
    sent = json.dumps(client.calls[0]["messages"], ensure_ascii=False)
    assert secret not in sent
    assert "patient_ana" not in sent
    _public(result)


def test_dispatch_psychology_support_returns_full_success_contract(support, monkeypatch):
    monkeypatch.delenv("PSYCHOLOGY_SUPPORT_MODEL", raising=False)
    support["install"]({"done_reason": "stop", "message": {"content": FINAL, "thinking": THINKING}})
    question = "Qual é a diferença entre avaliação e testagem psicológica?"

    result = cli._dispatch("psychology-support", {"question": question})

    assert result == {
        "status": "ok",
        "answer": FINAL,
        "question": question,
        "generation_mode": "ollama",
        "support_type": "technical_psychology",
        "model": "gemma3:4b",
        "evidence": [],
    }
    _public(result)


@pytest.mark.parametrize("question", ["", "   ", "a" * 2001])
def test_empty_or_overlong_question_is_rejected(support, question):
    client = support["install"]({"done_reason": "stop", "message": {"content": FINAL}})

    result = cli._psychology_support({"question": question})

    assert result == {
        "status": "error",
        "error_code": "invalid_question",
        "answer": "Informe uma dúvida técnica de psicologia com até 2.000 caracteres.",
        "generation_mode": "ollama",
        "support_type": "technical_psychology",
    }
    assert client.calls == []
    _public(result)


def test_response_error_404_and_other_http_errors_keep_contracts(support):
    support["install"](error=cli.ollama.ResponseError("not found", status_code=404))
    missing = cli._psychology_support({"question": "O que é escuta ativa?"})
    assert missing == {
        "status": "error",
        "error_code": "model_unavailable",
        "answer": "Não foi possível gerar a resposta técnica.",
        "generation_mode": "ollama",
        "support_type": "technical_psychology",
        "model": "gemma3:4b",
    }
    _public(missing)

    support["install"](error=cli.ollama.ResponseError("server error", status_code=500))
    server_err = cli._psychology_support({"question": "O que é escuta ativa?"})
    assert server_err["status"] == "error"
    assert server_err["error_code"] == "generation_service_error"
    assert server_err["model"] == "gemma3:4b"
    _public(server_err)

    support["install"](error=httpx.ReadError("broken pipe"))
    http_err = cli._psychology_support({"question": "O que é escuta ativa?"})
    assert http_err["status"] == "error"
    assert http_err["error_code"] == "generation_service_error"
    assert http_err["model"] == "gemma3:4b"
    _public(http_err)


def test_dispatch_active_commands_ping_warmup_and_extract_report(monkeypatch):
    assert cli._dispatch("ping", {}) == {"pong": True}

    calls = []
    monkeypatch.setattr(cli, "_get_emotion_predictor", lambda: calls.append("emotion"))
    monkeypatch.setattr(cli, "_get_theme_predictor", lambda: calls.append("theme"))
    monkeypatch.setattr(
        cli,
        "_theme_status",
        lambda **kwargs: {"selected": "v1", "ready": True, **kwargs},
    )
    cli._THEME_ARTIFACT_META = None
    warmup = cli._dispatch("warmup", {})
    assert warmup["warm"] is True
    assert warmup["theme"]["selected"] == "v1"
    assert calls == ["emotion", "theme"]

    sentinel = {"text": "relatorio", "pages": 1}
    monkeypatch.setattr(cli, "_extract_report", lambda payload: {**sentinel, "echo": payload.get("id")})
    assert cli._dispatch("extract-report", {"id": "r1"}) == {"text": "relatorio", "pages": 1, "echo": "r1"}

