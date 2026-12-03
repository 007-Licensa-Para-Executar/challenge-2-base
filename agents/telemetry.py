"""Opt-in, content-free operational timing events."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

_STAGES = {"privacy", "classifier", "retrieval", "generation"}
_OUTCOMES = {"ok", "error", "empty", "timeout"}


def timed(stage: str):
    """Measure one allowlisted stage and emit only stage, latency and outcome."""
    if stage not in _STAGES:
        raise ValueError("Unknown telemetry stage")
    started = time.perf_counter()

    def finish(outcome: str = "ok") -> None:
        if outcome not in _OUTCOMES:
            outcome = "error"
        if os.environ.get("COPILOT_TELEMETRY") != "1":
            return
        event = {"stage": stage, "latency_ms": round((time.perf_counter() - started) * 1000, 3),
                 "outcome": outcome}
        line = json.dumps(event, separators=(",", ":"))
        destination = os.environ.get("COPILOT_TELEMETRY_PATH")
        try:
            if destination:
                with Path(destination).open("a", encoding="utf-8") as log:
                    log.write(line + "\n")
            else:
                print(line, file=sys.stderr)
        except OSError:
            print("Could not write Copilot telemetry.", file=sys.stderr)

    return finish


def summarize(path: Path) -> dict:
    """Aggregate the local JSONL without copying any raw event content."""
    from collections import Counter
    from math import ceil, isfinite

    counts = {stage: Counter() for stage in _STAGES}
    durations = {stage: [] for stage in _STAGES}
    with path.open(encoding="utf-8") as log:
        for line in log:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            stage, outcome, latency = (event.get(key) for key in ("stage", "outcome", "latency_ms"))
            if (
                not isinstance(stage, str) or stage not in _STAGES
                or not isinstance(outcome, str) or outcome not in _OUTCOMES
                or type(latency) not in (float, int) or not isfinite(latency) or latency < 0
            ):
                continue
            counts[stage][outcome] += 1
            durations[stage].append(latency)
    summary = {}
    for stage in sorted(_STAGES):
        samples = sorted(durations[stage])
        n = len(samples)
        summary[stage] = {
            "samples": n,
            "outcomes": dict(counts[stage]),
            "p50_ms": samples[ceil(n * 0.50) - 1] if n else None,
            "p95_ms": samples[ceil(n * 0.95) - 1] if n else None,
        }
    return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Summarize local Copilot telemetry.")
    parser.add_argument("path", type=Path)
    print(json.dumps(summarize(parser.parse_args().path), indent=2))
