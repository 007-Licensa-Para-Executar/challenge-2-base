"""Testes de caracterização da configuração e criação segura de clientes Ollama."""

from __future__ import annotations

import json

import httpx
import pytest

import agents.copilot.integration_cli as copilot_cli
import agents.copilot.model as copilot_model
import agents.correlator.service as correlator_service
import agents.extractor.model as extractor_model
import app.router as app_router
from agents.extractor import dashboard_cli, technical_support
from agents.extractor.config import Settings


def test_default_models_remain_agent_specific(monkeypatch):
    for var in (
        "EXTRACTOR_MODEL",
        "PSYCHOLOGY_SUPPORT_MODEL",
        "OLLAMA_MODEL",
        "SHELL_ROUTER_MODEL",
    ):
        monkeypatch.delenv(var, raising=False)

    assert Settings.from_env().model == "qwen3:4b"
    assert technical_support._support_model_name() == "gemma3:4b"
    assert copilot_model.OllamaGenerator().model == "qwen3:4b"
    assert correlator_service.OllamaAgent2LLM().model == "qwen3:4b"


def test_environment_overrides_and_host_validation(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:11435")
    monkeypatch.setenv("EXTRACTOR_MODEL", "qwen3:8b")
    monkeypatch.setenv("PSYCHOLOGY_SUPPORT_MODEL", "gemma3:12b")
    monkeypatch.setenv("COPILOT_OLLAMA_PORT", "11439")

    settings = Settings.from_env()
    assert settings.host == "http://127.0.0.1:11435"
    assert settings.model == "qwen3:8b"
    assert technical_support._support_model_name() == "gemma3:12b"
    assert copilot_cli._ollama_host() == "http://127.0.0.1:11439"

    monkeypatch.setenv("OLLAMA_HOST", "https://example.com")
    with pytest.raises(ValueError, match="loopback"):
        Settings.from_env()

    monkeypatch.setenv("COPILOT_OLLAMA_PORT", "65536")
    with pytest.raises(ValueError, match="COPILOT_OLLAMA_PORT"):
        copilot_cli._ollama_host()


def test_detect_ollama_model_fallback_policy(monkeypatch):
    class _Resp:
        status_code = 200

        def json(self):
            return {"models": [{"name": "llama3.2:latest"}]}

    class _HttpClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def get(self, url):
            return _Resp()

    monkeypatch.setattr(dashboard_cli.httpx, "Client", _HttpClient)

    assert (
        dashboard_cli._detect_ollama_model("http://127.0.0.1:11434", "gemma3:4b", allow_fallback=False)
        is None
    )
    assert (
        dashboard_cli._detect_ollama_model("http://127.0.0.1:11434", "gemma3:4b", allow_fallback=True)
        == "llama3.2:latest"
    )


def test_all_ollama_clients_enforce_safe_security_and_timeouts(monkeypatch):
    calls = []

    def recorder(name):
        def factory(**kwargs):
            calls.append((name, kwargs))
            return type(
                "_Fake",
                (),
                {"chat": lambda self, **kw: {"done_reason": "stop", "message": {"content": "ok"}}},
            )()

        return factory

    monkeypatch.delenv("PSYCHOLOGY_SUPPORT_MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_HOST", raising=False)

    monkeypatch.setattr(extractor_model, "Client", recorder("extractor"))
    extractor_model.OllamaExtractor(Settings(timeout_seconds=45))

    monkeypatch.setattr(copilot_model.ollama, "Client", recorder("copilot"))
    copilot_model.OllamaGenerator(host="http://127.0.0.1:11434", timeout=75)

    monkeypatch.setattr(correlator_service.ollama, "Client", recorder("correlator"))
    correlator_service.OllamaAgent2LLM(host="http://127.0.0.1:11434", timeout=90.0)

    monkeypatch.setattr(dashboard_cli.ollama, "Client", recorder("technical_support"))
    monkeypatch.setattr(
        dashboard_cli, "_detect_ollama_model", lambda host, pref, allow_fallback=True: "gemma3:4b"
    )
    result = dashboard_cli._psychology_support(
        {"question": "O que é escuta ativa?", "patientId": "patient_ana"}
    )

    assert result["status"] == "ok"
    assert "patient_ana" not in json.dumps(result)

    captured = dict(calls)
    for key, expected_timeout in (
        ("extractor", 45),
        ("copilot", 75),
        ("correlator", 90.0),
        ("technical_support", 120),
    ):
        assert captured[key]["trust_env"] is False
        assert captured[key]["follow_redirects"] is False
        assert captured[key]["timeout"] == expected_timeout


def test_app_router_builds_safe_client_when_not_injected(monkeypatch):
    captured = {}

    class _Resp:
        message = type("_Msg", (), {"content": '{"ferramenta": "ajuda", "argumentos": {}}'})()

    class _FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def chat(self, **kwargs):
            return _Resp()

    monkeypatch.setattr(app_router, "Client", _FakeClient)
    proposal = app_router.route(
        "mostre ajuda",
        Settings(model="qwen3:0.6b", timeout_seconds=15),
        models=[{"name": "qwen3:0.6b"}],
    )
    assert proposal.ferramenta == "ajuda"
    assert captured == {
        "host": "http://127.0.0.1:11434",
        "timeout": 15,
        "trust_env": False,
        "follow_redirects": False,
    }


def test_copilot_router_handles_unavailable_client_safely(monkeypatch):
    captured = {}

    def fake_client(**kwargs):
        captured.update(kwargs)

        class _Boom:
            def chat(self, **kw):
                raise httpx.ConnectError("offline")

        return _Boom()

    monkeypatch.setattr(copilot_cli, "Client", fake_client)
    monkeypatch.delenv("COPILOT_OLLAMA_PORT", raising=False)
    assert copilot_cli._route("mensagem completamente ambigua") == "esclarecer"
    assert captured["host"] == "http://127.0.0.1:11434"
    assert captured["timeout"] == 15
    assert captured["trust_env"] is False
    assert captured["follow_redirects"] is False


def test_shared_helpers_preserve_security_and_agent_independence(monkeypatch):
    from agents.shared import (
        build_local_http_client,
        build_ollama_client,
        is_loopback_http_url,
        resolve_env_model,
        resolve_safe_model_name,
    )

    assert is_loopback_http_url("http://127.0.0.1:11434") is True
    assert is_loopback_http_url("http://localhost:11434") is True
    assert is_loopback_http_url("http://[::1]:11434") is True
    assert is_loopback_http_url("https://127.0.0.1:11434") is False
    assert is_loopback_http_url("http://user:pass@127.0.0.1:11434") is False
    assert is_loopback_http_url("http://127.0.0.1:11434/api") is False

    monkeypatch.delenv("CUSTOM_AGENT_MODEL", raising=False)
    assert resolve_env_model("CUSTOM_AGENT_MODEL", "qwen3:0.6b") == "qwen3:0.6b"
    assert resolve_safe_model_name("CUSTOM_AGENT_MODEL", "gemma3:4b") == "gemma3:4b"
    monkeypatch.setenv("CUSTOM_AGENT_MODEL", "../bad")
    assert resolve_safe_model_name("CUSTOM_AGENT_MODEL", "gemma3:4b") is None

    seen = {}
    build_ollama_client(
        host="http://127.0.0.1:11434",
        timeout=30,
        client_cls=lambda **kw: seen.setdefault("ollama", kw),
    )
    build_local_http_client(
        timeout=5.0,
        client_cls=lambda **kw: seen.setdefault("http", kw),
    )
    assert seen["ollama"] == {
        "host": "http://127.0.0.1:11434",
        "timeout": 30,
        "trust_env": False,
        "follow_redirects": False,
    }
    assert seen["http"] == {
        "timeout": 5.0,
        "trust_env": False,
        "follow_redirects": False,
    }
