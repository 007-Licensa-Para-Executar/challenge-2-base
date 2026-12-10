"""Apoio técnico geral em psicologia via Ollama local (sem acesso a dados de pacientes)."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

import httpx
import ollama

from agents.extractor.config import Settings

_SUPPORT_MODEL_DEFAULT = "gemma3:4b"
_SUPPORT_LENGTH = "Responda em no máximo 120 palavras e encerre a resposta."
_SUPPORT_SYSTEM_PROMPT = (
    "Você é um assistente de apoio técnico geral para psicólogas e psicólogos. "
    "Responda em português brasileiro sobre conceitos, teorias, métodos de pesquisa, "
    "avaliação psicológica, ética e práticas psicológicas em termos gerais. "
    "Você não recebe prontuários, diários, relatórios ou anexos do sistema; use somente "
    "a dúvida enviada e nunca afirme que consultou esses materiais. Não interprete "
    "casos individuais, não formule "
    "diagnósticos e não prescreva condutas para uma pessoa específica. Se a pergunta pedir "
    "isso, explique brevemente esse limite e ofereça uma explicação geral do conceito. "
    "Se a pergunta não for sobre psicologia, informe que este modo atende dúvidas técnicas "
    "de psicologia. Diferencie evidência estabelecida de hipótese e não invente citações "
    "ou referências bibliográficas; sinalize quando não puder confirmar uma referência. "
    "Para regras éticas ou profissionais que possam mudar, recomende conferir a norma "
    "vigente nos canais oficiais do conselho profissional."
)


def _psychology_support_error(
    code: str, answer: str, model: str | None = None,
) -> dict[str, Any]:
    result = {
        "status": "invalid_response" if code == "invalid_response" else "error",
        "error_code": code,
        "answer": answer,
        "generation_mode": "ollama",
        "support_type": "technical_psychology",
    }
    if model:
        result["model"] = model
    return result


def _usable_technical_answer(response: Any) -> str | None:
    """Aceita só uma geração concluída. Não recorta monólogo nem lê thinking."""
    try:
        message = response["message"]
        content = message["content"]
        done_reason = response["done_reason"]
    except (KeyError, TypeError, IndexError):
        return None
    if done_reason != "stop" or not isinstance(content, str):
        return None
    answer = content.strip()
    if not answer or "<think>" in answer.casefold() or "</think>" in answer.casefold():
        return None
    return answer


def _support_model_name() -> str | None:
    raw = os.getenv("PSYCHOLOGY_SUPPORT_MODEL", _SUPPORT_MODEL_DEFAULT).strip()
    if not raw or len(raw) > 80 or raw.startswith("."):
        return None
    if any(char in raw for char in "/\\") or ".." in raw:
        return None
    if not all(char.isalnum() or char in "._:-" for char in raw):
        return None
    return raw


def _psychology_support(
    payload: dict[str, Any],
    *,
    detect_model: Callable[..., str | None],
    client_factory: Callable[..., Any] = ollama.Client,
) -> dict[str, Any]:
    question = str(payload.get("question") or "").strip()
    if not question or len(question) > 2000:
        return _psychology_support_error(
            "invalid_question",
            "Informe uma dúvida técnica de psicologia com até 2.000 caracteres.",
        )

    settings = Settings.from_env()
    requested = _support_model_name()
    model = (
        detect_model(settings.host, requested, allow_fallback=False)
        if requested else None
    )
    if not model:
        return _psychology_support_error(
            "model_unavailable",
            "O modelo de apoio técnico está indisponível no Ollama local.",
        )

    try:
        response = client_factory(
            host=settings.host,
            timeout=120,
            trust_env=False,
            follow_redirects=False,
        ).chat(
            model=model,
            messages=[
                {"role": "system", "content": _SUPPORT_SYSTEM_PROMPT},
                {"role": "user", "content": f"{question} {_SUPPORT_LENGTH}"},
            ],
            options={"temperature": 0.2, "num_ctx": 4096, "num_predict": 280},
            stream=False,
        )
    except httpx.TimeoutException:
        return _psychology_support_error(
            "generation_timeout", "O Ollama não respondeu no tempo disponível.", model,
        )
    except (httpx.ConnectError, ConnectionError, OSError):
        return _psychology_support_error(
            "service_unavailable", "O Ollama local está indisponível.", model,
        )
    except ollama.ResponseError as error:
        code = "model_unavailable" if error.status_code == 404 else "generation_service_error"
        return _psychology_support_error(code, "Não foi possível gerar a resposta técnica.", model)
    except httpx.HTTPError:
        return _psychology_support_error(
            "generation_service_error", "Não foi possível gerar a resposta técnica.", model,
        )

    answer = _usable_technical_answer(response)
    if answer is None:
        return _psychology_support_error(
            "invalid_response", "O modelo não retornou uma resposta utilizável.", model,
        )
    return {
        "status": "ok",
        "answer": answer.strip(),
        "question": question,
        "generation_mode": "ollama",
        "support_type": "technical_psychology",
        "model": model,
        "evidence": [],
    }
