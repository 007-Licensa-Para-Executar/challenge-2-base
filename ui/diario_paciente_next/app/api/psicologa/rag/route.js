import { NextResponse } from "next/server";
import { runOrchestratorCli } from "../../../lib/dashboardBridge.js";
import { DEMO_PATIENT_ID } from "../../../lib/demoPatient.js";

export const runtime = "nodejs";
const noStore = { "Cache-Control": "no-store" };

export async function POST(request) {
  if (process.env.NODE_ENV === "production" || process.env.REQUIRE_PSICOLOGA_AUTH === "true") {
    return NextResponse.json(
      { message: "Acesso profissional requerido." },
      { status: 403, headers: noStore },
    );
  }
  if (process.env.DIARY_INTEGRATION_DEMO !== "1") {
    return NextResponse.json(
      { message: "A consulta protegida está desabilitada fora da demonstração local." },
      { status: 404, headers: noStore },
    );
  }

  try {
    const body = await request.json().catch(() => ({}));
    const patientId = String(body.patientId || "").trim();
    const question = String(body.question || "").trim();
    const days = body.days || "all";
    const generationMode = body.generationMode || "extractive";
    const selectedEvidence = body.selectedEvidence;

    if (patientId !== DEMO_PATIENT_ID || !question || question.length > 2000) {
      return NextResponse.json(
        { message: "Informe a paciente sintética e uma pergunta válida." },
        { status: 400, headers: noStore },
      );
    }
    if (!["extractive", "ollama"].includes(generationMode)) {
      return NextResponse.json(
        { message: "Modo de geração inválido." },
        { status: 400, headers: noStore },
      );
    }
    if (selectedEvidence !== undefined && (
      generationMode !== "extractive" ||
      typeof selectedEvidence !== "object" ||
      selectedEvidence === null ||
      Array.isArray(selectedEvidence)
    )) {
      return NextResponse.json(
        { message: "A evidência selecionada não é válida para este modo." },
        { status: 400, headers: noStore },
      );
    }
    if (!(days === "all" || [7, 14, 30].includes(Number(days)))) {
      return NextResponse.json(
        { message: "Período inválido." },
        { status: 400, headers: noStore },
      );
    }

    const numericDays = days === "all" ? "all" : Number(days);
    const endAt = new Date();
    const startAt = numericDays === "all"
      ? null
      : new Date(endAt.getTime() - numericDays * 86400000);
    const result = await runOrchestratorCli(
      "answer",
      {
        patient_key: "patient_clara",
        patient_id: patientId,
        question,
        start_at: startAt?.toISOString() ?? null,
        end_at: endAt.toISOString(),
        generation_mode: generationMode,
        selected_evidence: selectedEvidence,
      },
      generationMode === "ollama" ? 150000 : 45000,
    );

    return NextResponse.json(result, { headers: noStore });
  } catch (error) {
    console.error("Erro em POST /api/psicologa/rag:", error);
    return NextResponse.json(
      { message: "Falha ao consultar a base sintética protegida." },
      { status: 503, headers: noStore },
    );
  }
}
