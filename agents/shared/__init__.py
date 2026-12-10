"""Utilitários compartilhados de configuração e cliente local do Ollama."""

from .llm_config import (
    DEFAULT_LOCALHOST_OLLAMA_HOST,
    DEFAULT_OLLAMA_HOST,
    DEFAULT_OLLAMA_PORT,
    is_loopback_http_url,
    resolve_copilot_ollama_host,
    resolve_env_model,
    resolve_safe_model_name,
)
from .ollama_client import build_local_http_client, build_ollama_client

__all__ = [
    "DEFAULT_LOCALHOST_OLLAMA_HOST",
    "DEFAULT_OLLAMA_HOST",
    "DEFAULT_OLLAMA_PORT",
    "build_local_http_client",
    "build_ollama_client",
    "is_loopback_http_url",
    "resolve_copilot_ollama_host",
    "resolve_env_model",
    "resolve_safe_model_name",
]
