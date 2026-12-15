/**
 * Combina resultados do RAG de diário e da literatura sem misturar origens.
 * Não inventa metadados bibliográficos: só repassa o que a API já devolveu.
 */

import { classifyDiaryEvidenceKind, evidenceKindLabel } from "./copilotContextSeed.js";

export const COPILOT_SOURCE_KIND = Object.freeze({
  diary: "diary",
  literature: "literature",
});

export function normalizeDiaryEvidence(items = []) {
  return (Array.isArray(items) ? items : []).map((ev) => ({
    source_kind: COPILOT_SOURCE_KIND.diary,
    source_id: String(ev.chunk_id || ev.entry_id || ev.record_id || ""),
    source_title: String(ev.source_title || "Diário do paciente"),
    quote: String(ev.quote || ""),
    location: ev.representation_id
      ? `Diário ${ev.record_id} · trecho ${ev.start_char}–${ev.end_char}`
      : null,
    recorded_at: ev.recorded_at ?? null,
    score: ev.score,
    evidence_kind: classifyDiaryEvidenceKind(ev),
    raw: ev,
  }));
}

export function normalizeLiteratureSources(items = []) {
  return (Array.isArray(items) ? items : []).map((source) => {
    const authors = Array.isArray(source.authors) ? source.authors.filter(Boolean) : [];
    const meta = [
      authors.length ? authors.join(", ") : null,
      source.year != null ? String(source.year) : null,
      source.doi ? `DOI ${source.doi}` : null,
      !source.doi && source.source_url ? source.source_url : null,
      source.license ? `licença ${source.license}` : null,
    ].filter(Boolean);
    return {
      source_kind: COPILOT_SOURCE_KIND.literature,
      source_id: String(source.chunk_id || source.document_id || ""),
      source_title: String(source.title || "Documento científico"),
      quote: String(source.quote_text || source.quote || ""),
      location:
        Number.isInteger(source.start_char) && Number.isInteger(source.end_char)
          ? `caracteres ${source.start_char}–${source.end_char}`
          : null,
      bibliographic: meta.join(" · "),
      doi: source.doi ?? null,
      source_url: source.source_url ?? null,
      evidence_sufficient: true,
      raw: source,
    };
  });
}

function diaryHasEvidence(diary) {
  return Array.isArray(diary?.evidence) && diary.evidence.length > 0 && diary.status !== "insufficient_evidence";
}

function literatureHasEvidence(lit) {
  return lit?.status === "evidence" && Array.isArray(lit.sources) && lit.sources.length > 0;
}

/**
 * @param {object|null} diaryResult — POST /api/psicologa/rag
 * @param {object|null} literatureResult — POST /api/psicologa/literatura
 */
export function mergeCombinedCopilotResult(diaryResult, literatureResult) {
  const diaryOk = diaryHasEvidence(diaryResult);
  const litOk = literatureHasEvidence(literatureResult);
  const diaryEvidence = normalizeDiaryEvidence(diaryResult?.evidence);
  const literatureEvidence = normalizeLiteratureSources(literatureResult?.sources);

  let status = "insufficient_evidence";
  if (diaryOk || litOk) status = "ok";

  const warnings = [];
  if (!diaryOk) {
    warnings.push(
      `${evidenceKindLabel("insufficient_evidence")} nos relatos: não há trechos recuperados do paciente para esta pergunta.`,
    );
  }
  if (!litOk) {
    const litStatus = literatureResult?.status || "insufficient_evidence";
    if (litStatus === "configuration_error" || litStatus === "error") {
      warnings.push(
        `Literatura indisponível${literatureResult?.error_code ? ` (${literatureResult.error_code})` : ""}.`,
      );
    } else {
      warnings.push(
        `${evidenceKindLabel("insufficient_evidence")} na literatura: não há trechos científicos recuperados para esta pergunta.`,
      );
    }
  }

  const parts = [];
  if (diaryOk) parts.push(`${diaryEvidence.length} trecho(s) de relatos`);
  if (litOk) parts.push(`${literatureEvidence.length} trecho(s) científicos`);
  const answer = parts.length
    ? `Fontes separadas: ${parts.join("; ")}. Não misture literatura com acontecimentos do diário.`
    : "Não foram encontrados trechos suficientes nos relatos nem na literatura.";

  return {
    status,
    generation_mode: "combined",
    support_type: "combined_rag",
    answer,
    warnings,
    eligible_records: diaryResult?.eligible_records,
    diary: {
      status: diaryOk ? "ok" : diaryResult?.status || "insufficient_evidence",
      evidence: diaryEvidence,
      sufficient: diaryOk,
    },
    literature: {
      status: litOk ? "evidence" : literatureResult?.status || "insufficient_evidence",
      evidence: literatureEvidence,
      sufficient: litOk,
      limitations: Array.isArray(literatureResult?.limitations) ? literatureResult.limitations : [],
    },
    // Compatível com renderização antiga se algum caller olhar evidence/sources soltos.
    evidence: diaryOk ? diaryResult.evidence : [],
    sources: litOk ? literatureResult.sources : [],
  };
}

export function literatureRequestBody(prompt, topK = 5) {
  return { query: String(prompt || "").trim(), top_k: topK };
}
