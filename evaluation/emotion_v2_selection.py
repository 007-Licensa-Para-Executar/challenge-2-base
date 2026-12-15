"""Critérios de seleção Emotion-v2 (somente validação; teste/holdout fora)."""

from __future__ import annotations

from typing import Any

# Pesos congelados antes de qualquer avaliação no teste/holdout.
SELECTION_WEIGHTS: dict[str, float] = {
    "multilabel_f1_macro": 0.30,
    "primary_f1_macro": 0.25,
    "recall_medo_primary": 0.15,
    "recall_nojo_primary": 0.15,
    "neutro_primary_accuracy": 0.10,
    "primary_f1_macro_long": 0.05,
}

# Restrições duras na validação (candidato inválido se violar).
HARD_CONSTRAINTS: dict[str, Any] = {
    "min_multilabel_f1_macro": 0.45,
    "min_neutro_primary_accuracy": 0.50,
    "abstention_rate_range": (0.005, 0.20),
    "max_mean_confidence_on_primary_errors": 0.90,
}

PRIMARY_POLICIES: tuple[str, ...] = (
    "max_prob_active",  # entre rótulos >= limiar, maior P; senão abstenção
    "max_prob",  # argmax(P) sempre (sem abstenção)
    "relative_threshold",  # P/threshold (baseline TF-IDF); abstenção se nenhum >= limiar
)

HEAD_KINDS: tuple[str, ...] = ("linear", "mlp")


def selection_score(metrics: dict[str, float]) -> float:
    """Score escalar de seleção; métricas ausentes contam como 0."""
    total = 0.0
    for key, weight in SELECTION_WEIGHTS.items():
        total += weight * float(metrics.get(key, 0.0))
    return round(total, 6)


def passes_hard_constraints(metrics: dict[str, float]) -> tuple[bool, list[str]]:
    failures: list[str] = []
    if metrics.get("multilabel_f1_macro", 0.0) < HARD_CONSTRAINTS["min_multilabel_f1_macro"]:
        failures.append("multilabel_f1_macro_below_floor")
    if metrics.get("neutro_primary_accuracy", 0.0) < HARD_CONSTRAINTS["min_neutro_primary_accuracy"]:
        failures.append("neutro_primary_accuracy_below_floor")
    lo, hi = HARD_CONSTRAINTS["abstention_rate_range"]
    abst = metrics.get("abstention_rate", 0.0)
    if abst < lo or abst > hi:
        # max_prob (sem abstenção) usa abstention_rate=0 → ainda permitido se política ≠ abstentiva
        if metrics.get("primary_policy") != "max_prob" and (abst < lo or abst > hi):
            failures.append("abstention_rate_out_of_range")
    if metrics.get("mean_confidence_on_primary_errors", 0.0) > HARD_CONSTRAINTS[
        "max_mean_confidence_on_primary_errors"
    ]:
        failures.append("overconfidence_on_errors")
    return (len(failures) == 0), failures
