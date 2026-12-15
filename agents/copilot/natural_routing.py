"""Roteamento determinístico em português para o modo Trechos citados."""

from __future__ import annotations

import re
import unicodedata

TECHNICAL_GUIDANCE = (
    "Para responder a esta dúvida geral de psicologia, use Apoio técnico com IA."
)

_DEMO_PATIENT_NAMES = ("ana", "bruno")

_MULTIPLE_ACTIONS = (
    r"(?:\be\b|[;]|\b(?:depois|tambem)\b)\s*"
    r"(?:mostre|liste|conte|busque|procure|reprocesse|limpe|abra)\b"
)

_SUBJECT_REF = r"(?:(?:a |o )?(?:paciente|ela|ele|ana|bruno|\[[a-z0-9_]+\]|[a-z]{2,20}) )?"
_REPORT_VERB = (
    r"(?:falou|contou|escreveu|relatou|disse|mencionou|registrou|citou|descreveu)"
)

_DIARY_PATTERNS = (
    (
        r"(?:nos diarios,?\s+)?(?:o que (?:foi escrito|aparece|esta registrado)"
        r"|(?:busque|procure|encontre|mostre|liste)(?: (?:os|as|nos))?"
        r" (?:diarios|relatos|trechos|registros|evidencias))\s+(?:nos diarios\s+)?sobre\s+.+"
    ),
    rf"quando {_SUBJECT_REF}{_REPORT_VERB}(?: algo)? sobre .+",
    rf"o que {_SUBJECT_REF}{_REPORT_VERB}(?: algo)? sobre .+",
    r"o que foi (?:dito|falado|contado|relatado|escrito|mencionado|registrado) sobre .+",
    (
        r"(?:ha|existem|tem|quais(?: sao os)?) (?:diarios|relatos|trechos|registros|evidencias)"
        r"(?: (?:nos diarios|do paciente|deste paciente))? (?:sobre|relacionad[oa]s? a|com|de) .+"
    ),
    (
        r"(?:mostre|liste|traga|encontre|busque|procure) (?:as )?evidencias"
        r"(?: (?:sobre|relacionadas? a|do tema|de))? .+"
    ),
    (
        rf"(?:em quais|em que) (?:datas?|dias?|momentos?|relatos?|diarios?) "
        rf"{_SUBJECT_REF}(?:{_REPORT_VERB}|aparece|houve)(?: algo)?(?: sobre)? .+"
    ),
)

_SUMMARY_PATTERN = (
    r"(?:quais (?:sao )?(?:as )?principais queixas"
    r"|quais (?:sao )?(?:as )?(?:queixas|reclamacoes|dificuldades) (?:sao )?mais recorrentes"
    r"|o que (?:mais )?(?:incomoda|preocupa) (?:o paciente|a pessoa)"
    r"|quais (?:sao )?(?:os |as )?principais (?:problemas|dificuldades|preocupacoes)"
    r"|quais (?:sao )?(?:os )?(?:principais )?pontos de dor(?: recentes)?"
    r"|(?:resuma|resumir) (?:os )?(?:diarios|relatos|registros)"
    r"|(?:faca|faz|mostre|gere|de) (?:um )?resumo (?:dos diarios|dos relatos|das queixas|dos registros|do paciente|deste paciente)"
    r"|resumo (?:dos diarios|dos relatos|das queixas|dos registros))"
    r"(?: (?:de |da |do )?(?P<name>ana|bruno|\[[a-z0-9_]+\]))?"
    r"(?: (?:neste|no|deste|do) periodo)?"
)

_ROUTE_PATTERNS = {
    "resumo": _SUMMARY_PATTERN,
    "ajuda": (r"ajuda|(?:mostre|liste) (?:os )?comandos|(?:quais|que) comandos (?:posso|consigo) usar"
              r"|o que (?:voce )?(?:pode|consigo) fazer|como (?:voce )?pode ajudar"),
    "status": (
        r"(?:status|estado)(?: (?:do|dos|da) (?:ollama|servicos|api))?"
        r"|(?:como esta o status d[oa]|o) (?:ollama|api)(?: esta (?:disponivel|rodando))?"
    ),
    "modelos": (
        r"(?:quais|liste|mostre) (?:os )?modelos(?: locais)?"
        r"(?: (?:estao instalados|instalados|disponiveis|do ollama))?"
    ),
    "historico": (
        r"(?:abra|mostre|veja|exiba) (?:o |a )?(?:historico|linha do tempo)"
        r"(?: (?:do paciente|deste paciente|dos diarios))?"
    ),
    "limpar": r"(?:limpe|limpar) (?:a )?(?:conversa|resposta|tela)",
    "temas": (
        r"(?:conte|liste|mostre|veja|exiba) (?:os )?(?:temas|macrotemas)"
        r"(?: registrados| identificados| dos diarios| dos relatos)?"
        r"|(?:quais|quantos) (?:sao os )?(?:temas|macrotemas)"
        r"(?: (?:foram )?(?:identificados|registrados)"
        r"| (?:aparecem|existem|ha|estao)(?: nos diarios| nos relatos| nos registros)?)?"
        r"|(?:mostre|de) (?:a )?contagem (?:por tema|dos temas)"
        r"|quais (?:assuntos|temas) (?:aparecem|se repetem|surgem) (?:com mais frequencia|mais)"
        r"|o que (?:mais )?se repete (?:nos diarios|nos relatos|nos registros)"
    ),
    "reprocessar": (
        r"(?:reprocesse|reprocessar|analise de novo) (?:o )?diario(?: [a-z0-9_-]+)?"
    ),
    "literatura": (
        r"(?:busque|procure|encontre|mostre|liste) (?:na literatura|(?:os )?artigos"
        r"|(?:as )?publicacoes|(?:os )?estudos)(?: (?:sobre|de))?\s+.+"
    ),
}

_CONCEPT_START = (
    r"^(?:qual e a diferenca entre|quais sao as diferencas entre"
    r"|o que e |o que sao |o que significa |como funciona |defina |explique |quais sao os principios )"
)
_RECORD_ANCHOR = (
    r"\b(?:diarios?|relatos?|trechos?|registros?|evidencias?|temas?|macrotemas?|subtemas?"
    r"|historico|paciente|falou|contou|escreveu|relatou|disse|mencionou|registrou|citou|descreveu"
    r"|ana|bruno)\b|\[[a-z0-9_]+\]"
)

_DIARY_CLEANUP_PREFIXES = (
    (
        r"^(?:nos di[aá]rios,?\s+)?(?:o que (?:foi escrito|aparece|est[aá] registrado)"
        r"|(?:busque|procure|encontre|mostre|liste)(?: (?:os|as|nos))?"
        r" (?:di[aá]rios|relatos|trechos|registros|evid[eê]ncias))\s+(?:nos di[aá]rios\s+)?sobre\s+"
    ),
    (
        r"^(?:quando|o que) (?:\[[A-Za-z0-9_]+\]|(?:a |o )?(?:paciente|ela|ele|ana|bruno|[A-Za-zÀ-ÿ]{2,20}))?\s*"
        r"(?:falou|contou|escreveu|relatou|disse|mencionou|registrou|citou|descreveu)(?: algo)?\s+sobre\s+"
    ),
    r"^o que foi (?:dito|falado|contado|relatado|escrito|mencionado|registrado)\s+sobre\s+",
    (
        r"^(?:h[aá]|existem|tem|quais(?: s[aã]o os)?) (?:di[aá]rios|relatos|trechos|registros|evid[eê]ncias)"
        r"(?: (?:nos di[aá]rios|do paciente|deste paciente))?\s+(?:sobre|relacionad[oa]s? a|com|de)\s+"
    ),
    (
        r"^(?:mostre|liste|traga|encontre|busque|procure) (?:as )?evid[eê]ncias"
        r"(?: (?:sobre|relacionadas? a|do tema|de))?\s+"
    ),
    (
        r"^(?:em quais|em que) (?:datas?|dias?|momentos?|relatos?|di[aá]rios?)\s+"
        r"(?:\[[A-Za-z0-9_]+\]|(?:a |o )?(?:paciente|ela|ele|ana|bruno))?\s*"
        r"(?:falou|contou|escreveu|relatou|mencionou|registrou|aparece|houve)(?: algo)?(?:\s+sobre)?\s+"
    ),
)


def fold_query(text: str) -> str:
    """Normaliza acentos, caixa e pontuação final para correspondência determinística."""
    without_accents = "".join(
        ch for ch in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(ch)
    )
    normalized = " ".join(without_accents.split()).rstrip(".!?")
    return re.sub(r"^(?:por favor,? |me )", "", normalized, count=1)


def is_general_technical_question(text: str) -> bool:
    """Identifica dúvidas conceituais gerais que devem ir ao Apoio técnico com IA."""
    normalized = fold_query(text)
    if not re.match(_CONCEPT_START, normalized):
        return False
    return re.search(_RECORD_ANCHOR, normalized) is None


def mentioned_other_demo_patient(raw_text: str, active_alias: str) -> bool:
    """Bloqueia consulta quando a pergunta cita outro paciente fictício pelo nome."""
    normalized = fold_query(raw_text)
    active_name = active_alias.removeprefix("patient_")
    names = "|".join(_DEMO_PATIENT_NAMES)
    found = set(re.findall(
        rf"\b(?:paciente |(?:diarios|relatos|historico|resumo) d[aeo] )({names})\b",
        normalized,
    ))
    found.update(re.findall(
        rf"\b(?:quando|o que|em quais (?:datas?|dias?|momentos?|relatos?|diarios?)|em que (?:datas?|dias?|momentos?|relatos?|diarios?)) "
        rf"(?:a |o )?({names})\b",
        normalized,
    ))
    found.update(re.findall(rf"\b({names})\s+{_REPORT_VERB}\b", normalized))
    summary = re.fullmatch(_SUMMARY_PATTERN, normalized)
    if summary and summary["name"] in _DEMO_PATIENT_NAMES:
        found.add(summary["name"])
    return bool(found - {active_name})


def resolve_natural_tool(user_text: str) -> str | None:
    """Resolve intenções frequentes sem depender de modelo; retorna None se ambíguo."""
    normalized = fold_query(user_text)
    if not normalized:
        return "esclarecer"
    if re.search(_MULTIPLE_ACTIONS, normalized):
        return "esclarecer"
    if is_general_technical_question(user_text):
        return "esclarecer"
    for tool, pattern in _ROUTE_PATTERNS.items():
        if tool in {"temas", "historico"}:
            pattern = f"(?:{pattern})(?: (?:neste|no|deste|do) periodo)?"
        if re.fullmatch(pattern, normalized):
            return tool
    if any(re.fullmatch(pattern, normalized) for pattern in _DIARY_PATTERNS):
        return "diarios"
    return None


def clean_search_question(text: str, tool: str) -> str:
    """Remove fórmulas introdutórias de busca preservando o assunto e acentos."""
    if tool == "diarios":
        for prefix in _DIARY_CLEANUP_PREFIXES:
            cleaned = re.sub(prefix, "", text, count=1, flags=re.IGNORECASE)
            if cleaned != text:
                return cleaned.strip()
        return text.strip()
    if tool == "literatura":
        return re.sub(
            r"^(?:busque|procure|encontre|mostre|liste) "
            r"(?:na literatura|(?:os )?artigos|(?:as )?publica[cç][oõ]es|(?:os )?estudos)"
            r"\s+(?:(?:sobre|de)\s+)?",
            "", text, count=1, flags=re.IGNORECASE,
        ).strip()
    return text.strip()
