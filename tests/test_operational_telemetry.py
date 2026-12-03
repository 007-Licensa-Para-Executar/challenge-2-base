import json

from agents.telemetry import summarize, timed


def test_telemetry_is_opt_in_and_contains_only_allowlisted_fields(monkeypatch, capsys):
    monkeypatch.delenv("COPILOT_TELEMETRY", raising=False)
    timed("privacy")("ok")
    assert capsys.readouterr().err == ""

    monkeypatch.setenv("COPILOT_TELEMETRY", "1")
    finish = timed("generation")
    finish("ok")
    line = capsys.readouterr().err.strip()
    event = json.loads(line)
    assert set(event) == {"stage", "latency_ms", "outcome"}
    assert event["stage"] == "generation"
    assert event["outcome"] == "ok"
    assert isinstance(event["latency_ms"], (float, int))
    assert "prompt" not in line and "patient" not in line and "text" not in line


def test_telemetry_normalizes_unknown_outcomes(monkeypatch, capsys):
    monkeypatch.setenv("COPILOT_TELEMETRY", "1")
    timed("retrieval")("secret-error-message")
    event = json.loads(capsys.readouterr().err)
    assert event["outcome"] == "error"
    assert "secret-error-message" not in json.dumps(event)


def test_file_summary_reports_only_valid_aggregates(monkeypatch, tmp_path):
    path = tmp_path / "operational.jsonl"
    monkeypatch.setenv("COPILOT_TELEMETRY", "1")
    monkeypatch.setenv("COPILOT_TELEMETRY_PATH", str(path))
    timed("generation")("timeout")
    with path.open("a", encoding="utf-8") as log:
        log.write('{"stage":"generation","latency_ms":100,"outcome":"ok"}\n')
        log.write('{"stage":"generation","latency_ms":-1,"outcome":"ok"}\n')
        log.write("invalid line\n")
    report = summarize(path)
    assert report["generation"]["samples"] == 2
    assert report["generation"]["p95_ms"] == 100
    assert report["generation"]["outcomes"] == {"timeout": 1, "ok": 1}
    assert report["privacy"]["p95_ms"] is None
