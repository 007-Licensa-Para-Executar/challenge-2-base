import { isNegativePolarity, isPositivePolarity } from "./clinicalIndicators.js";

const ALLOWED_STATUSES = new Set(["ready", "pending", "blocked"]);
const ALLOWED_VALENCE_FILTERS = new Set(["all", "negative", "positive"]);

function assertValid(condition, message) {
  if (!condition) throw new Error(message);
}

function assertEvidence(evidence) {
  assertValid(
    evidence &&
      typeof evidence.quote_text === "string" &&
      evidence.quote_text.length > 0 &&
      Number.isInteger(evidence.start_char) &&
      Number.isInteger(evidence.end_char) &&
      evidence.start_char >= 0 &&
      evidence.end_char > evidence.start_char,
    "A análise protegida contém evidência inválida.",
  );
}

function normalizeReadyRecord(record, patientId) {
  const { analysis, classification } = record;
  assertValid(
    typeof record.record_id === "string" &&
      typeof record.source_entry_id === "string" &&
      typeof record.representation_id === "string" &&
      typeof record.recorded_at === "string" &&
      Number.isFinite(Date.parse(record.recorded_at)),
    "A análise protegida contém vínculo de diário ou data inválidos.",
  );
  assertValid(
    classification?.status === "ok" &&
      typeof classification.primary_theme === "string" &&
      typeof classification.candidate_score === "number" &&
    Number.isFinite(classification.candidate_score) &&
    classification.candidate_score >= 0 &&
    classification.candidate_score <= 1,
    "A análise protegida contém classificação inválida.",
  );
  assertValid(
    analysis &&
      typeof analysis.entry_id === "string" &&
      analysis.entry_id === record.entry_id &&
      analysis.source_entry_id === record.source_entry_id &&
      analysis.patient_id === patientId &&
      analysis.representation_id === record.representation_id &&
      analysis.macro_tema_validado === classification.primary_theme &&
      typeof analysis.sentimento_predominante === "string" &&
      typeof analysis.score_polaridade === "number" &&
      Number.isFinite(analysis.score_polaridade) &&
      analysis.score_polaridade >= -1 &&
      analysis.score_polaridade <= 1 &&
      Array.isArray(analysis.subtemas),
    "A análise protegida contém proveniência ou campos inválidos.",
  );

  for (const subtopic of analysis.subtemas) {
    assertValid(
      typeof subtopic.nome === "string" &&
        Array.isArray(subtopic.evidencias) &&
        subtopic.evidencias.length > 0,
      "A análise protegida contém subtema inválido.",
    );
    for (const evidence of subtopic.evidencias) assertEvidence(evidence);
  }

  const recordedAt = Date.parse(record.recorded_at);
  const evidenceQuotes = analysis.subtemas
    .flatMap((subtopic) => subtopic.evidencias)
    .map((evidence) => evidence.quote_text);

  return {
    id: record.record_id,
    record_id: record.record_id,
    entry_id: record.entry_id,
    representation_id: record.representation_id,
    source_entry_id: record.source_entry_id,
    created_at: recordedAt,
    theme_macro: classification.primary_theme,
    theme_confidence: classification.candidate_score,
    polarity_score: analysis.score_polaridade,
    is_risk_emotion: analysis.indicio_textual_risco === "presente",
    input_type: analysis.modalidade === "audio" ? "audio" : "text",
    text: evidenceQuotes.join(" … "),
    protected: true,
    analysis_source: "StoredAnalysis 1.0.0 · protegido",
    character: analysis.sentimento_predominante,
    sub_emotion_name: analysis.sentimento_predominante,
    agent1: analysis,
  };
}

function matchesValence(entry, filter) {
  if (filter === "all") return true;
  if (filter === "negative") return isNegativePolarity(entry.polarity_score);
  return isPositivePolarity(entry.polarity_score);
}

function buildWheel(entries, patientId, days) {
  const macroMap = new Map();

  for (const entry of entries) {
    let macro = macroMap.get(entry.theme_macro);
    if (!macro) {
      macro = {
        macro_tema: entry.theme_macro,
        mencoes: 0,
        peso_total: 0,
        polaridade_total: 0,
        subtemaMap: new Map(),
      };
      macroMap.set(entry.theme_macro, macro);
    }

    macro.mencoes += 1;
    macro.peso_total += entry.agent1.subtemas.length;
    macro.polaridade_total += entry.polarity_score;

    for (const agentSubtopic of entry.agent1.subtemas) {
      let subtopic = macro.subtemaMap.get(agentSubtopic.nome);
      if (!subtopic) {
        subtopic = {
          nome: agentSubtopic.nome,
          original_nome: agentSubtopic.nome,
          clinical_note: "",
          edited_by_psychologist: false,
          mencoes: 0,
          peso_total: 0,
          polaridade_total: 0,
        };
        macro.subtemaMap.set(agentSubtopic.nome, subtopic);
      }
      subtopic.mencoes += 1;
      subtopic.peso_total += 1;
      subtopic.polaridade_total += entry.polarity_score;
    }
  }

  const macrotemas = [...macroMap.values()].map((macro) => ({
    macro_tema: macro.macro_tema,
    mencoes: macro.mencoes,
    peso_total: macro.peso_total,
    polaridade_media: macro.polaridade_total / macro.mencoes,
    subtemas: [...macro.subtemaMap.values()].map((subtopic) => ({
      nome: subtopic.nome,
      original_nome: subtopic.original_nome,
      clinical_note: subtopic.clinical_note,
      edited_by_psychologist: subtopic.edited_by_psychologist,
      mencoes: subtopic.mencoes,
      peso_total: subtopic.peso_total,
      polaridade_media: subtopic.polaridade_total / subtopic.mencoes,
    })),
  }));

  return {
    patient_id: patientId,
    periodo: days === "all" ? "Todo o histórico" : `${days} dias`,
    total_subtemas_ativos: macrotemas.reduce(
      (total, macro) => total + macro.subtemas.length,
      0,
    ),
    macrotemas,
  };
}

export function protectedAnalysisToDashboard(
  payload,
  { patientId, days = "all", valence = "all" },
) {
  assertValid(
    payload?.status === "ok" &&
      typeof payload.patient_id === "string" &&
      Array.isArray(payload.records) &&
      payload.records.every(
        (record) => record && ALLOWED_STATUSES.has(record.status),
      ) &&
      Number.isInteger(payload.pending) &&
      payload.pending >= 0,
    "Resposta da análise protegida inválida.",
  );
  assertValid(
    ["all", "7", "14", "30"].includes(String(days)) &&
      ALLOWED_VALENCE_FILTERS.has(valence),
    "Filtro da roda protegida inválido.",
  );

  const pendingCount = payload.records.filter((record) => record.status !== "ready").length;
  assertValid(
    payload.pending === pendingCount,
    "A contagem de análises pendentes não corresponde aos registros.",
  );

  const entries = [];
  for (const record of payload.records) {
    assertValid(
      record && ALLOWED_STATUSES.has(record.status),
      "A resposta da análise protegida contém status desconhecido.",
    );
    if (record.status !== "ready") continue;
    const entry = normalizeReadyRecord(record, payload.patient_id);
    if (matchesValence(entry, valence)) entries.push(entry);
  }
  entries.sort((a, b) => b.created_at - a.created_at);

  return {
    patient: { id: patientId, isDemo: true },
    entries,
    reports: [],
    pending: payload.pending,
    totalEntriesAllPeriods: payload.records.length,
    wheel: buildWheel(entries, patientId, String(days)),
    filters: { days: String(days), valence },
    longitudinal: null,
  };
}
