const SERVICE_ERRORS = {
  service_unavailable: "O apoio técnico está indisponível neste momento. Você pode continuar usando Trechos citados.",
  model_unavailable: "O recurso de apoio técnico não está disponível.",
  generation_timeout: "O serviço de apoio técnico não respondeu no tempo disponível.",
  generation_service_error: "Não foi possível gerar a resposta técnica.",
  invalid_response: "O recurso de apoio técnico não retornou uma resposta utilizável.",
  invalid_question: "Informe uma dúvida técnica de psicologia com até 2.000 caracteres.",
  retrieval_unavailable: "Não foi possível recuperar trechos dos diários ou relatórios.",
};

export const PATIENT_RECORDS_MESSAGE = "Para consultar os relatos do paciente ou executar um comando do copiloto, use o modo Diário.";
export const TECHNICAL_MODE_LABEL = "Apoio técnico com IA";

const GENERIC_NAME_PARTS = new Set(["exemplo", "demo", "caso", "ficticio", "sintetico"]);

function fold(value) {
  return value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

function escapeRegExp(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function asksSelectedPatientRecords(question, patientName) {
  const prompt = String(question || "").trim();
  const rawName = String(patientName || "").replace(/\([^)]*\)/g, " ").replace(/—.*$/u, " ").trim();
  if (!prompt || !rawName) return false;
  if (/^\/(?:diarios|resumo|temas)\b/i.test(prompt)) return true;
  const text = fold(prompt);
  const parts = fold(rawName).split(/\s+/).filter((part) => part.length >= 3 && !GENERIC_NAME_PARTS.has(part));
  const mentioned = parts.some((part) => new RegExp(`\\b${escapeRegExp(part)}\\b`, "u").test(text));
  const asksRecords = /\b(?:falou|relatou|escreveu|registrou|relatos|diario|diarios|historico|queixas|pontos de dor)\b/u.test(text);
  return mentioned && asksRecords;
}

export function technicalRequestBody({ prompt, generationMode, patient, days, confirmed, evidence }) {
  if (generationMode === "ollama") return { question: prompt, generationMode };
  if (generationMode === "literature") return null;
  return {
    patientId: patient.id,
    question: prompt,
    days,
    generationMode: "extractive",
    confirmed,
    ...evidence,
  };
}

export function visibleCopilotAnswer(result) {
  if (!result) return "";
  if (result.generation_mode === "combined") return result.answer || "";
  if (result.generation_mode === "literature") {
    if (result.status === "evidence" && result.sources?.length) {
      const count = result.sources.length;
      return `${count} ${count === 1 ? "trecho científico" : "trechos científicos"}.`;
    }
    return result.answer_extractive || result.answer || "Não foram encontrados trechos suficientes na literatura.";
  }
  if (result.generation_mode === "extractive" && result.evidence?.length) {
    const count = result.evidence.length;
    return `${count} ${count === 1 ? "trecho encontrado" : "trechos encontrados"}.`;
  }
  return SERVICE_ERRORS[result.error_code] || result.answer || "";
}

export function responseStatusLabel(status) {
  if (status === "ok" || status === "evidence") return "Concluído";
  if (status === "insufficient_evidence") return "Evidência insuficiente";
  if (status === "invalid_response") return "Resposta indisponível";
  if (status === "records_not_consulted") return "Sem consulta de relatos";
  if (status === "configuration_error") return "Literatura não configurada";
  return status || "";
}
