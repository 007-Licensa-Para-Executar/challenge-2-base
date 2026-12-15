/** Pluralização PT-BR para contagens exibidas no painel. */
export function formatMentionCount(count) {
  const n = Number(count);
  const safe = Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  return `${safe} ${safe === 1 ? "menção" : "menções"}`;
}

export function formatReportCount(count) {
  const n = Number(count);
  const safe = Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  return `${safe} ${safe === 1 ? "relato" : "relatos"}`;
}
