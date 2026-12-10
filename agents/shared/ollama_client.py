"""Construção segura de clientes locais para o Ollama (sem proxy externo nem redirects)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import ollama


def build_ollama_client(
    *,
    host: str,
    timeout: float,
    client_cls: Callable[..., Any] | None = None,
) -> Any:
    """Instancia um cliente Ollama com `trust_env=False` e `follow_redirects=False`."""
    factory = client_cls if client_cls is not None else ollama.Client
    return factory(
        host=host,
        timeout=timeout,
        trust_env=False,
        follow_redirects=False,
    )


def build_local_http_client(
    *,
    timeout: float,
    client_cls: Callable[..., Any] | None = None,
) -> Any:
    """Instancia um cliente HTTP local para consultas de metadados do Ollama."""
    factory = client_cls if client_cls is not None else httpx.Client
    return factory(
        trust_env=False,
        follow_redirects=False,
        timeout=timeout,
    )
