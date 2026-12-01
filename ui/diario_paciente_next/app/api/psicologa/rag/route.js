import { listarDiarios, obterPacientePorId } from "../../auth/_backend.js";
import { runDashboardCli } from "../../../lib/dashboardBridge.js";
import { getDemoPatientEntries, isDemoPatientId } from "../../../lib/demoPatient.js";
import { requirePsicologaAuth } from "../_auth.js";

export const runtime = "nodejs";

const MAX_QUESTION_LENGTH = 2000;

export async function POST(request) {
  const authError = requirePsicologaAuth(request);
  if (authError) return authError;

  try {
    const body = await request.json().catch(() => null);
    if (!body || typeof body !== "object" || Array.isArray(body)) {
      return Response.json(
        { message: "Corpo JSON inválido." },
        { status: 400, headers: { "Cache-Control": "no-store" } },
      );
    }

    const patientId = typeof body.patientId === "string" ? body.patientId.trim() : "";
    const question = typeof body.question === "string" ? body.question.trim() : "";
    const days = body.days || "all";
    const generationMode = body.generationMode === "ollama" ? "ollama" : "extractive";

    if (!patientId || !question) {
      return Response.json(
        { message: "Informe paciente e pergunta para consultar o Copiloto RAG." },
        { status: 400, headers: { "Cache-Control": "no-store" } },
      );
    }
    if (question.length > MAX_QUESTION_LENGTH) {
      return Response.json(
        { message: `A pergunta deve ter no máximo ${MAX_QUESTION_LENGTH} caracteres.` },
        { status: 400, headers: { "Cache-Control": "no-store" } },
      );
    }

    if (!isDemoPatientId(patientId) && !obterPacientePorId(patientId)) {
      return Response.json(
        { message: "Paciente não encontrado." },
        { status: 404, headers: { "Cache-Control": "no-store" } },
      );
    }

    const rawEntries = isDemoPatientId(patientId)
      ? getDemoPatientEntries(patientId)
      : listarDiarios(patientId);

    let filtered = rawEntries;
    if (days !== "all") {
      const daysNum = Number(days);
      if (Number.isFinite(daysNum) && daysNum > 0) {
        const cutoff = Date.now() - daysNum * 86400000;
        filtered = rawEntries.filter((r) => Number(r.created_at) >= cutoff);
      }
    }

    if (filtered.length === 0) {
      return Response.json(
        {
          status: "insufficient_evidence",
          patient_id: patientId,
          question,
          answer: "Não há registros no período selecionado para embasar uma resposta.",
          evidence: [],
          eligible_records: 0,
          generation_mode: generationMode,
          retriever: "bm25",
        },
        { headers: { "Cache-Control": "no-store" } },
      );
    }

    const result = await runDashboardCli(
      "rag-query",
      {
        patient_id: patientId,
        question,
        generation_mode: generationMode,
        top_k: 4,
        entries: filtered.map((r) => ({
          id: r.id,
          text: r.text,
          created_at: r.created_at,
          input_type: r.input_type || "text",
          macro_tema: r.theme_macro || null,
        })),
      },
      generationMode === "ollama" ? 150000 : 25000,
    );

    return Response.json(result, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    console.error("Erro em POST /api/psicologa/rag:", error);
    return Response.json(
      { message: "Falha ao consultar o Copiloto RAG.", detail: error.message },
      { status: 500, headers: { "Cache-Control": "no-store" } },
    );
  }
}
