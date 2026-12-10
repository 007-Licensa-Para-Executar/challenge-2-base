"""Leitura e validação compartilhada de configurações locais do Ollama.

Cada agente preserva seu próprio modelo padrão, variáveis de ambiente e política de fallback.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"
DEFAULT_LOCALHOST_OLLAMA_HOST = "http://localhost:11434"
DEFAULT_OLLAMA_PORT = 11434


def is_loopback_http_url(host: str) -> bool:
    """Valida que o endereço é HTTP puro em loopback local sem credenciais ou caminho."""
    try:
        url = urlsplit(host)
        return (
            url.scheme == "http"
            and url.hostname in {"127.0.0.1", "localhost", "::1"}
            and url.username is None
            and url.password is None
            and url.path in {"", "/"}
            and not url.query
            and not url.fragment
            and (url.port is None or 1 <= url.port <= 65535)
        )
    except (ValueError, TypeError):
        return False


def resolve_copilot_ollama_host(
    env_var: str = "COPILOT_OLLAMA_PORT",
    default_port: int = DEFAULT_OLLAMA_PORT,
) -> str:
    """Resolve o host loopback do Ollama a partir da porta configurada para o Copiloto."""
    port = int(os.environ.get(env_var, str(default_port)))
    if not 1 <= port <= 65535:
        raise ValueError(f"{env_var} inválida")
    return f"http://127.0.0.1:{port}"


def resolve_env_model(env_var: str, default: str) -> str:
    """Lê o modelo configurado na variável de ambiente sem impor um padrão global."""
    return os.getenv(env_var, default)


def resolve_safe_model_name(env_var: str, default: str) -> str | None:
    """Lê e valida um nome seguro de modelo local (ex.: apoio técnico geral)."""
    raw = os.getenv(env_var, default).strip()
    if not raw or len(raw) > 80 or raw.startswith("."):
        return None
    if any(char in raw for char in "/\\") or ".." in raw:
        return None
    if not all(char.isalnum() or char in "._:-" for char in raw):
        return None
    return raw
