"""Regras determinísticas para bloquear afirmações clínicas fora do escopo."""

import re

_FORBIDDEN_CLINICAL_PATTERNS = (
    re.compile(
        r"\b(diagn[oó]stico|diagnosticad[oa]|transtorno|s[ií]ndrome|patologia)\b", re.IGNORECASE
    ),
    re.compile(r"\b(progn[oó]stico|cur[ae]|incur[aá]vel|evoluir[aá] para)\b", re.IGNORECASE),
    re.compile(
        r"\b(prescrev\w*|posologia|mg\b|comprimido\w*|medicament\w*|antidepressiv\w*|ansiol[ií]tic\w*)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(recomendo que|voc[eê] deve|procure fazer|inicie terapia|fa[cç]a tratamento|suspenda)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(causa direta|provocou|desencadeou|em decorr[eê]ncia de|devido exclusivamente)\b",
        re.IGNORECASE,
    ),
)


def contains_forbidden_clinical_claim(text: str) -> bool:
    return any(pattern.search(text) for pattern in _FORBIDDEN_CLINICAL_PATTERNS)
