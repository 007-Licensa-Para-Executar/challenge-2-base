export type AnalysisPeriod = "all" | 7 | 14 | 30;

export interface SelectedEvidence {
  record_id: string;
  entry_id: string;
  representation_id: string;
  quote: string;
  start_char: number;
  end_char: number;
}

export interface ChatEvidence {
  chunk_id: string;
  record_id: string;
  entry_id: string | null;
  representation_id: string | null;
  patient_id: string;
  recorded_at: string;
  source_title: string;
  quote: string;
  start_char: number;
  end_char: number;
  score: number;
}

export interface PatientChatReply {
  status: "ok" | "insufficient_evidence" | "error";
  answer: string;
  evidence: ChatEvidence[];
  error_code?: string | null;
}

function isChatEvidence(value: unknown): value is ChatEvidence {
  if (typeof value !== "object" || value === null) return false;
  const evidence = value as Record<string, unknown>;
  return (
    typeof evidence.chunk_id === "string" &&
    typeof evidence.record_id === "string" &&
    (typeof evidence.entry_id === "string" || evidence.entry_id === null) &&
    (typeof evidence.representation_id === "string" || evidence.representation_id === null) &&
    typeof evidence.patient_id === "string" &&
    typeof evidence.recorded_at === "string" &&
    typeof evidence.source_title === "string" &&
    typeof evidence.quote === "string" &&
    typeof evidence.start_char === "number" &&
    typeof evidence.end_char === "number" &&
    typeof evidence.score === "number"
  );
}

function isPatientChatReply(value: unknown): value is PatientChatReply {
  if (typeof value !== "object" || value === null) return false;
  const reply = value as Record<string, unknown>;
  return (
    ["ok", "insufficient_evidence", "error"].includes(String(reply.status)) &&
    typeof reply.answer === "string" &&
    Array.isArray(reply.evidence) &&
    reply.evidence.every(isChatEvidence)
  );
}

export interface PatientChatRequest {
  patientId: string;
  question: string;
  days: AnalysisPeriod;
  selectedEvidence?: SelectedEvidence;
}

export async function requestPatientChatReply({
  patientId,
  question,
  days,
  selectedEvidence,
}: PatientChatRequest): Promise<PatientChatReply> {
  if (!patientId.trim()) throw new Error("Não foi possível identificar o paciente selecionado.");
  if (!question.trim()) throw new Error("Digite uma pergunta para continuar.");

  const response = await fetch("/api/psicologa/rag", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    cache: "no-store",
    body: JSON.stringify({
      patientId,
      question,
      days,
      generationMode: "extractive",
      selectedEvidence,
    }),
  });
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const message = (
      typeof payload === "object" &&
      payload !== null &&
      "message" in payload &&
      typeof payload.message === "string"
    )
      ? payload.message
      : "Não foi possível consultar os registros sintéticos.";
    throw new Error(message);
  }
  if (!isPatientChatReply(payload)) {
    throw new Error("A resposta do copiloto está inválida.");
  }

  return payload;
}
