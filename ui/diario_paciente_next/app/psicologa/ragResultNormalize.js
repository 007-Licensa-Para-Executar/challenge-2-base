/**
 * Normaliza resposta do RAG de diário.
 * - evidence: fontes reais do retriever
 * - sources: sempre array (literatura usa este campo; diário deixa vazio)
 * - entry_id: preenchido a partir de record_id quando o CLI omite
 * Nunca inventa quote a partir do texto da resposta.
 */
export function normalizeDiaryRagResult(result) {
  if (!result || typeof result !== "object") return result;
  const evidence = Array.isArray(result.evidence)
    ? result.evidence.map((ev) => {
        if (!ev || typeof ev !== "object") return ev;
        const recordId = typeof ev.record_id === "string" ? ev.record_id : "";
        const entryId =
          typeof ev.entry_id === "string" && ev.entry_id.length > 0
            ? ev.entry_id
            : recordId && !recordId.startsWith("report-")
              ? recordId
              : ev.entry_id ?? null;
        return { ...ev, entry_id: entryId };
      })
    : [];
  return {
    ...result,
    evidence,
    sources: Array.isArray(result.sources) ? result.sources : [],
  };
}
