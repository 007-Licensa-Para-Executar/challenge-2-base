/**
 * Localiza ocorrência ImpactBench a partir de um relato da timeline.
 * Se o relato não entra no anel 2 (legado / sem subtema), monta ocorrência mínima
 * para abrir o DrillDown sem reprocessar.
 */

function buildFallbackOccurrence(entry) {
  const text = String(entry?.text || "");
  const span = {
    quote_text: text.slice(0, 140),
    start_char: 0,
    end_char: Math.min(text.length, 140),
  };
  const subName =
    entry?.agent1?.subtemas?.[0]?.nome ||
    entry?.sub_emotion_name ||
    "Registro";
  return {
    occurrenceId: `${entry.id}::timeline-focus`,
    entry,
    subtopicName: subName,
    originalSubtopicName: subName,
    description: "",
    evidencias: [span],
    primarySpan: span,
  };
}

export function findOccurrenceForEntry(geometry, entry) {
  const id = String(entry?.id || "");
  if (!id) {
    return { themeId: null, subtopicKey: null, occurrence: null };
  }
  for (const sub of geometry?.ring2 || []) {
    const occ = (sub.occurrences || []).find((o) => String(o.entry?.id) === id);
    if (occ) {
      return {
        themeId: sub.parentId || entry.theme_macro || null,
        subtopicKey: sub.key,
        occurrence: occ,
      };
    }
  }
  const themeId =
    entry?.theme_macro || entry?.agent1?.macro_tema_validado || null;
  return {
    themeId,
    subtopicKey: null,
    occurrence: buildFallbackOccurrence(entry),
  };
}
