"""Comparação pareada entre revisão base e candidata nas mesmas fixtures."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def compute_delta(base_value: float | None, candidate_value: float | None) -> float | None:
    """Retorna candidato - base quando ambos os valores existem e são numéricos."""
    if base_value is None or candidate_value is None:
        return None
    if isinstance(base_value, bool) or isinstance(candidate_value, bool):
        return None
    return round(float(candidate_value) - float(base_value), 4)


def validate_same_fixture(
    base_report: Mapping[str, Any],
    candidate_report: Mapping[str, Any],
    *,
    id_field: str = "query_id",
) -> list[str]:
    """Garante que base e candidato avaliam os mesmos casos e o mesmo hash de fixture."""
    base_hash = base_report.get("dataset_sha256")
    cand_hash = candidate_report.get("dataset_sha256")
    if base_hash and cand_hash and base_hash != cand_hash:
        raise ValueError("Base e candidato usam fixtures com dataset_sha256 diferentes")

    base_details = base_report.get("details")
    cand_details = candidate_report.get("details")
    if not isinstance(base_details, Sequence) or not isinstance(cand_details, Sequence):
            raise TypeError("Relatórios precisam conter 'details' em sequência para pareamento")

    base_ids = [str(row[id_field]) for row in base_details]
    cand_ids = [str(row[id_field]) for row in cand_details]
    if len(base_ids) != len(set(base_ids)) or len(cand_ids) != len(set(cand_ids)):
        raise ValueError(f"Identificadores duplicados em '{id_field}' nos relatórios")
    if sorted(base_ids) != sorted(cand_ids):
        raise ValueError("Base e candidato não possuem o mesmo conjunto de casos")
    return sorted(base_ids)


def compare_metric_maps(
    base_metrics: Mapping[str, float | int | None],
    candidate_metrics: Mapping[str, float | int | None],
    *,
    base_denominators: Mapping[str, int | None] | None = None,
    candidate_denominators: Mapping[str, int | None] | None = None,
) -> dict[str, dict[str, Any]]:
    """Compara métricas pareadas exibindo base, candidato, delta e denominadores."""
    keys = sorted(set(base_metrics) | set(candidate_metrics))
    comparison: dict[str, dict[str, Any]] = {}
    for key in keys:
        b_val = base_metrics.get(key)
        c_val = candidate_metrics.get(key)
        comparison[key] = {
            "base": b_val,
            "candidate": c_val,
            "delta": compute_delta(b_val, c_val),
            "denominators": {
                "base": base_denominators.get(key) if base_denominators else None,
                "candidate": candidate_denominators.get(key) if candidate_denominators else None,
            },
        }
    return comparison


def build_paired_comparison(
    base_report: Mapping[str, Any],
    candidate_report: Mapping[str, Any],
    *,
    section_name: str = "retrieval",
    metric_keys: Sequence[str],
    denominators_by_metric: Mapping[str, str] | None = None,
    id_field: str = "query_id",
) -> dict[str, Any]:
    """Monta relatório comparativo pareado com validação de fixture e deltas."""
    paired_ids = validate_same_fixture(base_report, candidate_report, id_field=id_field)
    base_denoms_raw = dict(base_report.get("denominators") or {})
    cand_denoms_raw = dict(candidate_report.get("denominators") or {})

    b_metrics: dict[str, float | int | None] = {}
    c_metrics: dict[str, float | int | None] = {}
    b_denoms: dict[str, int | None] = {}
    c_denoms: dict[str, int | None] = {}

    for key in metric_keys:
        b_metrics[key] = base_report.get(key)
        c_metrics[key] = candidate_report.get(key)
        denom_key = denominators_by_metric.get(key) if denominators_by_metric else None
        b_denoms[key] = base_denoms_raw.get(denom_key) if denom_key else None
        c_denoms[key] = cand_denoms_raw.get(denom_key) if denom_key else None

    return {
        "section": section_name,
        "paired_cases": len(paired_ids),
        "base_denominators": base_denoms_raw,
        "candidate_denominators": cand_denoms_raw,
        "metrics": compare_metric_maps(
            b_metrics,
            c_metrics,
            base_denominators=b_denoms,
            candidate_denominators=c_denoms,
        ),
    }