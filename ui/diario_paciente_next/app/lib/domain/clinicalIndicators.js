// Regras puras de domínio para polaridade estimada e indício textual de risco.

export const NEGATIVE_POLARITY_MAX = -0.3;
export const POSITIVE_POLARITY_MIN = 0.2;
export const DIARY_POLARITY_SCOPE =
  "A polaridade estimada refere-se ao diário completo, não ao trecho citado.";
export const EXPERIMENTAL_DISCLAIMER =
  "Estimativa experimental. Não é diagnóstico nem avaliação clínica.";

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

export function entryHasTextualRisk(entry) {
  return Boolean(
    entry?.is_risk_emotion || entry?.agent1?.indicio_textual_risco === "presente",
  );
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
