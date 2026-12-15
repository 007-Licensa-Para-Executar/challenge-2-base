// Regras puras de domínio para polaridade estimada e indício textual de risco.

export const NEGATIVE_POLARITY_MAX = -0.3;
export const POSITIVE_POLARITY_MIN = 0.2;
export const DIARY_POLARITY_SCOPE =
  "A polaridade estimada refere-se ao diário completo, não ao trecho citado.";
export const EXPERIMENTAL_DISCLAIMER =
  "Estimativa experimental. Não é diagnóstico nem avaliação clínica.";

/** Espelha agents/extractor/dashboard_cli.py::_PT_RISK (detecção textual, não emoção). */
export const TEXTUAL_RISK_MARKERS = Object.freeze([
  "explodir",
  "matar",
  "morrer",
  "suicidio",
  "suicídio",
  "me machucar",
  "automutil",
  "nao aguento",
  "não aguento",
  "desaparecer",
  "acabar com tudo",
  "sem saida",
  "sem saída",
]);

export function polarityToHealthRatio(polarity) {
  const num = Number(polarity ?? 0);
  return Math.max(0, Math.min(1, (num + 1) / 2));
}

export function isNegativePolarity(score) {
  return Number(score ?? 0) <= NEGATIVE_POLARITY_MAX;
}

export function isPositivePolarity(score) {
  return Number(score ?? 0) >= POSITIVE_POLARITY_MIN;
}

export function polarityBand(score) {
  if (isNegativePolarity(score)) return "negative";
  if (isPositivePolarity(score)) return "positive";
  return "neutral";
}

export function textHasRiskEvidence(text) {
  const lower = String(text || "").toLowerCase();
  if (!lower) return false;
  return TEXTUAL_RISK_MARKERS.some((kw) => lower.includes(kw));
}

/**
 * Normaliza o contrato Agente 1.
 * Retorna: "presente" | "nao_identificado" | "indeterminado" | null (ausente/legado inválido).
 * null e indeterminado NÃO equivalem a risco confirmado.
 */
export function normalizeIndicioTextualRisco(value) {
  if (value == null) return null;
  const raw = String(value).trim().toLowerCase();
  if (!raw) return null;
  if (raw === "presente" || raw === "nao_identificado" || raw === "indeterminado") {
    return raw;
  }
  return null;
}

/**
 * Risco textual confirmado para UI: estado explícito "presente" E evidência no texto.
 * Compatibilidade de leitura: legado podia gravar "presente" a partir de is_risk_emotion
 * (contingência tristeza/medo/raiva) sem frase de risco — sem reescrever o SQLite.
 */
export function entryHasTextualRisk(entry) {
  const indicio = normalizeIndicioTextualRisco(entry?.agent1?.indicio_textual_risco);
  if (indicio !== "presente") return false;
  return textHasRiskEvidence(entry?.text);
}

export function entryHasRiskUncertainty(entry) {
  return normalizeIndicioTextualRisco(entry?.agent1?.indicio_textual_risco) === "indeterminado";
}

export function lexicalDivergenceNote(agentScore, validation) {
  if (!validation || !Number.isFinite(Number(validation.nlp_score))) return "";
  const lexicalScore = Number(validation.nlp_score);
  if (polarityBand(agentScore) === polarityBand(lexicalScore)) return "";
  const lexicalLabel = validation.nlp_polaridade || polarityBand(lexicalScore);
  return (
    `O Agente 1 estimou ${Number(agentScore).toFixed(2)}. ` +
    `A validação lexical marcou ${lexicalScore.toFixed(2)} (${lexicalLabel}). ` +
    "Nenhuma das duas leituras substitui a outra."
  );
}

export function countValences(entries) {
  let positive = 0;
  let negative = 0;
  let neutral = 0;
  let review = 0;
  for (const e of entries) {
    if (!e) continue;
    const pol = Number(e.polarity_score ?? 0);
    if (entryHasTextualRisk(e)) review += 1;
    if (isNegativePolarity(pol)) negative += 1;
    else if (isPositivePolarity(pol)) positive += 1;
    else neutral += 1;
  }
  return { positive, neutral, negative, review };
}

/** Categoria emocional sinalizada (`is_risk_emotion`); não é indício textual clínico. */
export function entryIsEmotionCare(entry) {
  return Boolean(entry?.is_risk_emotion);
}

/**
 * Contagens aditivas para o portal profissional.
 * - emotionCareCount: taxonomia emocional (`is_risk_emotion`)
 * - textualRiskCount: mesmo critério de `entryHasTextualRisk` (painel)
 * - negativePolarityCount: faixa `<= NEGATIVE_POLARITY_MAX` (−0,3)
 *
 * Não reutiliza limiares SQL legados de valenceBreakdown (±0,15).
 */
export function countPatientCareIndicators(entries) {
  let emotionCareCount = 0;
  let textualRiskCount = 0;
  let negativePolarityCount = 0;
  for (const e of entries || []) {
    if (!e) continue;
    if (entryIsEmotionCare(e)) emotionCareCount += 1;
    if (entryHasTextualRisk(e)) textualRiskCount += 1;
    if (isNegativePolarity(e.polarity_score)) negativePolarityCount += 1;
  }
  return { emotionCareCount, textualRiskCount, negativePolarityCount };
}

/** Normaliza linha SQLite (ou objeto enriquecido) para os helpers de domínio. */
export function entryFromDiaryRow(row) {
  let agent1 = row?.agent1 ?? null;
  if (!agent1 && row?.agent1_json != null) {
    if (typeof row.agent1_json === "string") {
      try {
        agent1 = JSON.parse(row.agent1_json);
      } catch {
        agent1 = null;
      }
    } else if (typeof row.agent1_json === "object") {
      agent1 = row.agent1_json;
    }
  }
  return {
    text: row?.text ?? "",
    polarity_score: row?.polarity_score,
    is_risk_emotion: row?.is_risk_emotion,
    agent1,
  };
}
