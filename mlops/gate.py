"""Critério de promoção do modelo de sentimento."""

from __future__ import annotations


def should_promote(
    candidate_f1: float,
    baseline_f1: float,
    min_f1_macro: float,
    champion_f1: float | None = None,
) -> bool:
    """Promove quando o F1 macro da validação cobre o limiar, o baseline e o champion atual."""
    beats_baseline_and_threshold = candidate_f1 >= baseline_f1 and candidate_f1 >= min_f1_macro
    if champion_f1 is not None:
        return beats_baseline_and_threshold and candidate_f1 >= champion_f1
    return beats_baseline_and_threshold
