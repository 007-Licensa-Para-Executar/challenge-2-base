"""Avaliação separada da sustentação de respostas geradas em relação à recuperação."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from agents.copilot.contracts import CopilotAnswer, DraftAnswer, Evidence, Query
from agents.copilot.model import GenerationError

GeneratorFn = Callable[[Query, list[Evidence]], DraftAnswer | CopilotAnswer]


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator > 0 else None


def evaluate_answer_support(
    cases: Sequence[dict[str, Any]],
    retrieved_by_query: dict[str, list[Evidence]],
    generator: GeneratorFn | None = None,
) -> dict[str, Any]:
    """Avalia sustentação e abstenção da geração separadamente da recuperação."""
    if not cases:
        raise ValueError("Avaliação de geração requer ao menos um caso")

    n_total = len(cases)
    n_with_source = sum(1 for c in cases if not bool(c.get("expected_abstention")))
    n_without_source = sum(1 for c in cases if bool(c.get("expected_abstention")))

    if generator is None:
        return {
            "evaluated": False,
            "denominators": {
                "total_questions": n_total,
                "with_source": n_with_source,
                "without_source": n_without_source,
                "answered_ok": 0,
            },
            "metrics": {
                "grounded_response_rate": None,
                "without_source_abstention_rate": None,
                "error_rate": None,
            },
            "counts": {
                "grounded_ok": 0,
                "ungrounded_ok": 0,
                "abstained_without_source": 0,
                "errors": 0,
            },
        }

    answered_ok = 0
    grounded_ok = 0
    ungrounded_ok = 0
    abstained_without_source = 0
    errors = 0
    details: list[dict[str, Any]] = []

    for item in cases:
        qid = str(item["query_id"])
        is_negative = bool(item.get("expected_abstention"))
        query = Query.model_validate(
            {k: item.get(k) for k in ("patient_id", "question", "start_at", "end_at")}
        )
        evidence = retrieved_by_query.get(qid, [])
        valid_ids = {ev.chunk_id for ev in evidence}

        try:
            out = generator(query, evidence)
        except GenerationError as exc:
                    if exc.code == "insufficient_evidence":
                        if is_negative:
                            abstained_without_source += 1
                        details.append({"query_id": qid, "outcome": "abstained", "grounded": True})
                    else:
                        errors += 1
                        details.append({"query_id": qid, "outcome": "error", "grounded": False})
                    continue

        if isinstance(out, CopilotAnswer):
            if out.status == "error":
                errors += 1
                details.append({"query_id": qid, "outcome": "error", "grounded": False})
                continue
            if out.status == "insufficient_evidence":
                if is_negative:
                    abstained_without_source += 1
                details.append({"query_id": qid, "outcome": "abstained", "grounded": True})
                continue
            cited = {ev.chunk_id for ev in out.evidence}
            is_grounded = bool(evidence) and bool(cited) and cited.issubset(valid_ids)
        elif isinstance(out, DraftAnswer):
            if not out.statements:
                if is_negative:
                    abstained_without_source += 1
                details.append({"query_id": qid, "outcome": "abstained", "grounded": True})
                continue
            cited = {cid for st in out.statements for cid in st.evidence_ids}
            is_grounded = bool(evidence) and bool(cited) and cited.issubset(valid_ids)
        else:
            errors += 1
            details.append({"query_id": qid, "outcome": "error", "grounded": False})
            continue

        answered_ok += 1
        if is_grounded:
            grounded_ok += 1
        else:
            ungrounded_ok += 1
        details.append({"query_id": qid, "outcome": "answered_ok", "grounded": is_grounded})

    return {
        "evaluated": True,
        "denominators": {
            "total_questions": n_total,
            "with_source": n_with_source,
            "without_source": n_without_source,
            "answered_ok": answered_ok,
        },
        "metrics": {
            "grounded_response_rate": _rate(grounded_ok, answered_ok),
            "without_source_abstention_rate": _rate(abstained_without_source, n_without_source),
            "error_rate": _rate(errors, n_total),
        },
        "counts": {
            "grounded_ok": grounded_ok,
            "ungrounded_ok": ungrounded_ok,
            "abstained_without_source": abstained_without_source,
            "errors": errors,
        },
        "details": details,
    }