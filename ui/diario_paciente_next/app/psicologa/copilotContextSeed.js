/**
 * Seeds e rótulos de evidência para o Copiloto RAG (diário vs estimativas vs literatura).
 * Não inventa fatos: a pergunta deixa explícito o que é trecho do paciente e o que é estimativa.
 */

export const EVIDENCE_KIND = Object.freeze({
  diary: "diary_quote",
  report: "clinical_report",
  literature: "literature",
  theme_estimate: "theme_estimate",
  emotion_estimate: "emotion_estimate",
  polarity_estimate: "polarity_estimate",
  insufficient: "insufficient_evidence",
});

export const PORTAL_EXTRACTIVE_SHORTCUTS = Object.freeze([
  {
    label: "Temas mais frequentes",
    prompt:
      "Quais temas estimados pelo sistema aparecem com mais frequência nos relatos deste período? Cite os trechos escritos pelo paciente que sustentam cada tema; não trate o macrotema como fato dito pelo paciente.",
  },
  {
    label: "Evolução emocional",
    prompt:
      "Liste trechos recuperados deste período que mencionem estados emocionais, em ordem aproximada de data se aparecer nas fontes. Não invente tendência temporal: o recuperador BM25 não calcula evolução por datas; se não houver base suficiente, diga evidência insuficiente. Separe o escrito pelo paciente das emoções/polaridades estimadas.",
  },
  {
    label: "Dificuldades no trabalho",
    prompt:
      "Quais relatos mencionam dificuldades no trabalho ou cobrança profissional? Responda só com trechos recuperados dos diários ou relatórios.",
  },
]);

/** Perguntas temáticas para literatura (sem diagnóstico; macrotema = estimativa). */
export const MACRO_LITERATURE_PROMPTS = Object.freeze({
  autopercepcao:
    "O que a literatura autorizada registra sobre autoestima, identidade pessoal e percepção de si, sem formular diagnóstico?",
  vinculos:
    "O que a literatura autorizada registra sobre relacionamentos interpessoais, vínculos familiares e apoio social, sem formular diagnóstico?",
  desempenho:
    "O que a literatura autorizada registra sobre estresse ocupacional, cobrança de metas, estudos e sobrecarga de desempenho, sem formular diagnóstico?",
  fisico:
    "O que a literatura autorizada registra sobre sono, rotina de saúde e bem-estar físico narrado em estudos, sem formular diagnóstico?",
  rupturas:
    "O que a literatura autorizada registra sobre luto, perdas e elaborações de ruptura, sem formular diagnóstico?",
  outros:
    "Refine o tema científico a consultar (ex.: privacidade, agentes conversacionais, bem-estar). Evite associar literatura a um quadro clínico só porque o macrotema estimado foi «Outros».",
});

const MACRO_LITERATURE_ALIASES = Object.freeze({
  autoestima: "autopercepcao",
  familia: "vinculos",
  relacionamentos: "vinculos",
  trabalho: "desempenho",
  estudos: "desempenho",
  financas: "desempenho",
  saude_sono: "fisico",
  luto: "rupturas",
  outros_indeterminado: "outros",
});

export function resolveMacroLiteratureKey(macroKey) {
  const key = String(macroKey || "").trim().toLowerCase();
  if (!key) return "outros";
  if (Object.hasOwn(MACRO_LITERATURE_PROMPTS, key)) return key;
  if (Object.hasOwn(MACRO_LITERATURE_ALIASES, key)) return MACRO_LITERATURE_ALIASES[key];
  return "outros";
}

/**
 * Seed Insight (macrotema) → Copiloto modo Literatura.
 * @param {string} macroKey
 * @param {{ label?: string }} [meta]
 */
export function buildMacroLiteratureAskSeed(macroKey, meta = {}) {
  const resolved = resolveMacroLiteratureKey(macroKey);
  const question = MACRO_LITERATURE_PROMPTS[resolved];
  const label = meta.label || macroKey || resolved;
  return {
    question,
    evidence: null,
    mode: "literature",
    autoSubmit: resolved !== "outros",
    disclaimer:
      `Macrotema estimado «${label}» orienta a busca científica; não é fato relatado pelo paciente nem diagnóstico.`,
  };
}

function polarityLabel(score) {
  const n = Number(score);
  if (!Number.isFinite(n)) return "indisponível";
  if (n <= -0.3) return `negativa (${n.toFixed(2)})`;
  if (n >= 0.2) return `positiva (${n.toFixed(2)})`;
  return `neutra (${n.toFixed(2)})`;
}

function periodLabel(days) {
  if (!days || days === "all") return "todo o histórico disponível";
  return `os últimos ${days} dias`;
}

/**
 * @param {object} occurrence — ocorrência do DrillDown (entry + primarySpan + nomes de subtema)
 * @param {{ days?: string|number, macroLabel?: string }} [meta]
 * @returns {{ question: string, evidence: null, disclaimer: string }}
 */
export function buildOccurrenceAskSeed(occurrence, meta = {}) {
  const entry = occurrence?.entry || {};
  const span = occurrence?.primarySpan || {};
  const quote = String(span.quote_text || "").trim();
  if (!quote) {
    return {
      question: "",
      evidence: null,
      disclaimer: "Sem trecho literal selecionado.",
    };
  }

  const macro =
    meta.macroLabel ||
    entry.theme_macro ||
    entry.agent1?.macro_tema_validado ||
    "indeterminado";
  const sub =
    occurrence.subtopicName ||
    occurrence.originalSubtopicName ||
    "subtema";
  const emotion = entry.primary_emotion || "indisponível";
  const polarity = polarityLabel(entry.polarity_score ?? entry.agent1?.score_polaridade);
  const period = periodLabel(meta.days);

  const question = [
    `Com base apenas nos relatos do paciente neste período (${period}), o que este trecho registra sobre o subtema "${sub}" (macrotema estimado: ${macro})?`,
    `Trecho escrito pelo paciente: "${quote}"`,
    `Contexto computacional (não é fala do paciente): emoção estimada=${emotion}; polaridade estimada=${polarity}.`,
    "Na resposta, cite somente trechos recuperados; diferencie o que foi escrito pelo paciente das estimativas do sistema; se a evidência for insuficiente, diga isso explicitamente.",
  ].join(" ");

  return {
    question,
    evidence: null,
    disclaimer:
      "Macrotema, emoção e polaridade são estimativas do sistema; o trecho entre aspas é o relato do paciente.",
  };
}

/** Classifica card de evidência do RAG diário/relatório (não literatura). */
export function classifyDiaryEvidenceKind(evidence) {
  const title = String(evidence?.source_title || "").toLocaleLowerCase("pt-BR");
  if (title.startsWith("relat")) return EVIDENCE_KIND.report;
  return EVIDENCE_KIND.diary;
}

export function evidenceKindLabel(kind) {
  switch (kind) {
    case EVIDENCE_KIND.diary:
      return "Relato do paciente";
    case EVIDENCE_KIND.report:
      return "Relatório clínico";
    case EVIDENCE_KIND.literature:
      return "Literatura científica";
    case EVIDENCE_KIND.theme_estimate:
      return "Macrotema estimado";
    case EVIDENCE_KIND.emotion_estimate:
      return "Emoção estimada";
    case EVIDENCE_KIND.polarity_estimate:
      return "Polaridade estimada";
    case EVIDENCE_KIND.insufficient:
      return "Evidência insuficiente";
    default:
      return "Fonte";
  }
}

/** Título de origem para indexação BM25 (estimativas só no título, não no texto do paciente). */
export function buildDiaryRagSourceTitle(entry) {
  const parts = ["Diário do paciente"];
  const theme = entry?.theme_macro || entry?.macro_tema;
  if (theme) parts.push(`tema estimado: ${theme}`);
  if (entry?.primary_emotion) parts.push(`emoção estimada: ${entry.primary_emotion}`);
  const pol = entry?.polarity_score;
  if (pol !== null && pol !== undefined && Number.isFinite(Number(pol))) {
    parts.push(`polaridade estimada: ${Number(pol).toFixed(2)}`);
  }
  return parts.join(" · ").slice(0, 200);
}
