"""Auditoria do mapeamento GoEmotions 28→7 (Emotion-v2), sem treinar."""

from __future__ import annotations

from typing import Any

from data.fetch_goemotions import CLINICAL_PRIORITY, EKMAN_LABELS, EKMAN_MAP, EMOTIONS_28


def audit_ekman_mapping() -> dict[str, Any]:
    """Relatório estático do mapeamento; não altera taxonomia."""
    mapped = {e for labels in EKMAN_MAP.values() for e in labels}
    unmapped = sorted(set(EMOTIONS_28) - mapped)
    extras = sorted(mapped - set(EMOTIONS_28))

    per_class = {
        ekman: {
            "n_fine_labels": len(fine),
            "fine_labels": list(fine),
        }
        for ekman, fine in EKMAN_MAP.items()
    }

    return {
        "ekman_labels": list(EKMAN_LABELS),
        "clinical_priority_primary": list(CLINICAL_PRIORITY),
        "fine_label_count": len(EMOTIONS_28),
        "unmapped_fine_labels": unmapped,
        "unknown_mapped_labels": extras,
        "per_ekman_class": per_class,
        "imbalance_notes": [
            "alegria agrega 12 rótulos finos; nojo apenas 'disgust' → risco de sub-representação.",
            "curiosity/confusion → surpresa; caring/desire → alegria (não são Ekman clássico).",
            "disapproval → raiva no treino, mas na UI de nojinho aparece em sub-emoções.",
        ],
        "multilabel_policy": {
            "preserve_multihot": True,
            "drop_neutral_when_mixed": True,
            "note": (
                "fetch_goemotions.preprocess_goemotions remove 'neutral' se houver "
                "outras emoções no mesmo exemplo (drop_neutral_mixed=True)."
            ),
        },
        "ambiguity_hotspots": [
            "surpresa vs alegria (curiosity/excitement)",
            "medo vs tristeza (nervousness/disappointment)",
            "raiva vs nojo (disapproval/disgust)",
        ],
        "taxonomy_unchanged": True,
    }
