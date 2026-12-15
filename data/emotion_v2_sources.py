"""Registro de procedência e licença para Emotion-v2 (sem download implícito).

Consulta: 2026-12-14. Não trata licença da tradução como idêntica à do corpus EN
sem evidência explícita no repositório/card da fonte.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class EmotionDataSource:
    source_id: str
    display_name: str
    url: str
    license_spdx: str | None
    license_evidence_url: str | None
    translation_method: str
    download_allowed: bool
    block_reason: str | None
    notes: tuple[str, ...] = ()


# Fontes auditadas em 2026-12-14 (somente metadados públicos; sem ingestão automática).
SOURCES: dict[str, EmotionDataSource] = {
    "goemotions_en": EmotionDataSource(
        source_id="goemotions_en",
        display_name="GoEmotions (original, inglês)",
        url="https://github.com/google-research/google-research/tree/master/goemotions",
        license_spdx="Apache-2.0",
        license_evidence_url="https://github.com/google-research/google-research/blob/master/LICENSE",
        translation_method="n/a (inglês)",
        download_allowed=True,
        block_reason=None,
        notes=(
            "Demszky et al., ACL 2020; HF google-research-datasets/go_emotions declara apache-2.0.",
            "Domínio Reddit; vieses documentados pelos autores.",
        ),
    ),
    "equilibrium_ptbr": EmotionDataSource(
        source_id="equilibrium_ptbr",
        display_name="emotional-dataset-pt-br (Equilibrium)",
        url="https://github.com/Equilibrium-Residencia-IA/emotional-dataset-pt-br",
        license_spdx="Apache-2.0",
        license_evidence_url=(
            "https://raw.githubusercontent.com/Equilibrium-Residencia-IA/"
            "emotional-dataset-pt-br/main/LICENSE"
        ),
        translation_method="Tradução via LLM (descrição do repositório)",
        download_allowed=True,
        block_reason=None,
        notes=(
            "API GitHub license.key=apache-2.0; LICENSE Apache-2.0 presente no repo.",
            "É a fonte já referenciada por data/fetch_goemotions.py.",
            "Qualidade da tradução LLM não é validação clínica; rótulos herdados do EN.",
        ),
    ),
    "antoniomenezes_ptbr": EmotionDataSource(
        source_id="antoniomenezes_ptbr",
        display_name="antoniomenezes/go_emotions_ptbr (Hugging Face)",
        url="https://huggingface.co/datasets/antoniomenezes/go_emotions_ptbr",
        license_spdx="Apache-2.0",
        license_evidence_url=(
            "https://huggingface.co/datasets/antoniomenezes/go_emotions_ptbr/raw/main/README.md"
        ),
        translation_method="Google Translator (card HF)",
        download_allowed=True,
        block_reason=None,
        notes=(
            "Card HF declara license: apache-2.0; viewer de configs com erro de schema.",
            "Preferência do projeto: equilibrium_ptbr (LICENSE no repo + script existente).",
            "Usuários Reddit no raw: risco de reidentificação (mesmo aviso do GoEmotions).",
        ),
    ),
    "unlicensed_unknown": EmotionDataSource(
        source_id="unlicensed_unknown",
        display_name="Fonte sem licença confirmada",
        url="",
        license_spdx=None,
        license_evidence_url=None,
        translation_method="desconhecido",
        download_allowed=False,
        block_reason="Licença ou procedência não confirmada; ingestão bloqueada.",
        notes=("Usado apenas em testes negativos do gate.",),
    ),
}

DEFAULT_AUTHORIZED_SOURCE = "equilibrium_ptbr"


def get_source(source_id: str) -> EmotionDataSource:
    if source_id not in SOURCES:
        raise KeyError(f"Fonte desconhecida: {source_id!r}. Conhecidas: {sorted(SOURCES)}")
    return SOURCES[source_id]


def assert_download_allowed(source_id: str) -> EmotionDataSource:
    source = get_source(source_id)
    if not source.download_allowed or not source.license_spdx:
        raise PermissionError(
            source.block_reason
            or f"Download bloqueado para {source_id}: licença não confirmada."
        )
    return source


def provenance_report(consulted_at: str = "2026-12-14") -> dict[str, Any]:
    return {
        "consulted_at": consulted_at,
        "default_authorized_source": DEFAULT_AUTHORIZED_SOURCE,
        "sources": {sid: asdict(src) for sid, src in SOURCES.items()},
        "decision": {
            "chosen_source": DEFAULT_AUTHORIZED_SOURCE,
            "rationale": (
                "LICENSE Apache-2.0 explícito no repositório Equilibrium; "
                "já integrado a fetch_goemotions.py; antoniomenezes também declara "
                "Apache-2.0 mas com viewer quebrado — mantido como alternativa."
            ),
            "redistribution_notes": (
                "Redistribuir derivados exige retenção de avisos Apache-2.0 e NOTICE "
                "quando existir; não versionar dumps grandes no git se .gitignore cobrir."
            ),
        },
    }
