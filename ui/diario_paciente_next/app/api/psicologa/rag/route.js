import {
  listarDiarios,
  listarRelatoriosPaciente,
  listarTextosRelatoriosPaciente,
  obterPacientePorId,
} from "../../auth/_backend.js";
import { integrationEnabled, integrationPatient, localDemo } from "../../../lib/integrationDemo.js";
import { runDashboardCli, runIntegration, runOrchestratorCli } from "../../../lib/dashboardBridge.js";
import { DEMO_PATIENT_ID, getDemoPatientEntries, isDemoPatientId } from "../../../lib/demoPatient.js";
import { buildDiaryRagSourceTitle } from "../../../psicologa/copilotContextSeed.js";
import { normalizeDiaryRagResult } from "../../../psicologa/ragResultNormalize.js";
import { requirePsicologaAuth } from "../_auth.js";

export const runtime = "nodejs";

const noStore = { "Cache-Control": "no-store" };
const MAX_QUESTION_LENGTH = 2000;
const NO_STORE_HEADERS = { "Cache-Control": "no-store" };

export async function GET(request) {
  const authError = await requirePsicologaAuth(request);
  if (authError) return authError;
  if ((process.env.DIARY_HOSTED_DEMO !== "1" &&
      (process.env.NODE_ENV === "production" || process.env.REQUIRE_PSICOLOGA_AUTH === "true")) || !localDemo(request)) {
    return Response.json({ message: "Acesso profissional requerido." }, { status: 403, headers: NO_STORE_HEADERS });
  }
  try {
    const result = integrationEnabled() ? await runIntegration("tools", {}) : { tools: [] };
    return Response.json(result, { headers: NO_STORE_HEADERS });
  } catch {
    return Response.json({ message: "Catálogo indisponível." }, { status: 503, headers: NO_STORE_HEADERS });
  }
}

function isProtectedDemoEnabled() {
  return (
    (process.env.NODE_ENV !== "production" || process.env.DIARY_HOSTED_DEMO === "1") &&
    process.env.REQUIRE_PSICOLOGA_AUTH !== "true" &&
    process.env.DIARY_INTEGRATION_DEMO === "1"
  );
}

function isValidSelectedEvidence(evidence) {
  return (
    typeof evidence === "object" &&
    evidence !== null &&
    !Array.isArray(evidence) &&
    typeof evidence.record_id === "string" &&
    evidence.record_id.length > 0 &&
    typeof evidence.entry_id === "string" &&
    evidence.entry_id.length > 0 &&
    typeof evidence.representation_id === "string" &&
    evidence.representation_id.length > 0 &&
    typeof evidence.quote === "string" &&
    evidence.quote.length > 0 &&
    Number.isInteger(evidence.start_char) &&
    Number.isInteger(evidence.end_char) &&
    evidence.start_char >= 0 &&
    evidence.end_char > evidence.start_char
  );
}

function splitReportText(text, maxLength = 19500) {
  const chunks = [];
  let start = 0;
  while (start < text.length) {
    let end = Math.min(start + maxLength, text.length);
    if (end < text.length) {
      const boundary = Math.max(text.lastIndexOf("\n", end), text.lastIndexOf(" ", end));
      if (boundary > start + maxLength / 2) end = boundary + 1;
    }
    const chunk = text.slice(start, end).trim();
    if (chunk) chunks.push(chunk);
    start = end;
  }
  return chunks;
}

function reportTimestamp(value) {
  if (typeof value === "number") return value;
  const parsed = Date.parse(String(value || ""));
  return Number.isFinite(parsed) ? parsed : 0;
}

export async function POST(request) {
  const authError = await requirePsicologaAuth(request);
  if (authError) return authError;

  let requestPatientId = "";
  let requestGenerationMode = "extractive";
  try {
    const body = await request.json().catch(() => null);
    if (!body || typeof body !== "object" || Array.isArray(body)) {
      return Response.json({ message: "Corpo JSON inválido." }, { status: 400, headers: noStore });
    }

    const patientId = typeof body.patientId === "string" ? body.patientId.trim() : "";
    requestPatientId = patientId;
    const caseAuthError = await requirePsicologaAuth(request, { patientId });
    if (caseAuthError) return caseAuthError;
    const question = typeof body.question === "string" ? body.question.trim() : "";
    const days = body.days || "all";
    const requestedGenerationMode = body.generationMode || "extractive";
    const generationMode = requestedGenerationMode === "ollama" ? "ollama" : "extractive";
    requestGenerationMode = generationMode;
    const selectedEvidence = body.selectedEvidence;

    if (!["extractive", "ollama"].includes(requestedGenerationMode)) {
      return Response.json({ message: "Modo de resposta inválido." }, { status: 400, headers: noStore });
    }
    if ((!patientId && generationMode !== "ollama") || !question) {
      return Response.json(
        { message: generationMode === "ollama"
          ? "Informe uma dúvida técnica de psicologia."
          : "Informe paciente e pergunta para consultar o Copiloto RAG." },
        { status: 400, headers: noStore },
      );
    }
    if ([...question].length > MAX_QUESTION_LENGTH) {
      return Response.json(
        { message: `A pergunta deve ter no máximo ${MAX_QUESTION_LENGTH} caracteres.` },
        { status: 400, headers: noStore },
      );
    }

    if (generationMode === "ollama") {
      if (selectedEvidence !== undefined) {
        return Response.json(
          { message: "O apoio técnico com IA não recebe trechos de pacientes." },
          { status: 400, headers: noStore },
        );
      }
      const result = await runDashboardCli(
        "psychology-support",
        { question },
        150000,
      );
      return Response.json(result, { headers: noStore });
    }

    if (patientId === DEMO_PATIENT_ID) {
      if (!isProtectedDemoEnabled()) {
        return Response.json(
          { message: "A consulta protegida está disponível somente na demonstração local sintética." },
          { status: 404, headers: noStore },
        );
      }
      if (!["extractive", "ollama"].includes(requestedGenerationMode)) {
        return Response.json({ message: "Modo de geração inválido." }, { status: 400, headers: noStore });
      }
      if (
        selectedEvidence !== undefined &&
        (generationMode !== "extractive" || !isValidSelectedEvidence(selectedEvidence))
      ) {
        return Response.json(
          { message: "A evidência selecionada não é válida para este modo." },
          { status: 400, headers: noStore },
        );
      }
      if (!(days === "all" || [7, 14, 30].includes(Number(days)))) {
        return Response.json({ message: "Período inválido." }, { status: 400, headers: noStore });
      }

      const endAt = new Date();
      const startAt =
        days === "all" ? null : new Date(endAt.getTime() - Number(days) * 86400000);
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
      return Response.json(result, { headers: noStore });
    }

    if (integrationEnabled()) {
      if (!localDemo(request) || !integrationPatient(patientId)) {
        return Response.json({ message: "Paciente fora da demonstração." }, { status: 403, headers: NO_STORE_HEADERS });
      }
      const result = await runIntegration("chat", {
        patient: patientId, question, days, generation_mode: generationMode,
        topic: body.topic, record_id: body.recordId, representation_id: body.representationId,
        entry_id: body.entryId,
        start_char: body.startChar, end_char: body.endChar,
        confirmed: body.confirmed === true,
      });
      return Response.json(result, { headers: NO_STORE_HEADERS });
    }

    if (selectedEvidence !== undefined) {
      return Response.json(
        { message: "A evidência selecionada não está disponível para este paciente." },
        { status: 400, headers: noStore },
      );
    }
    if (!isDemoPatientId(patientId) && !obterPacientePorId(patientId)) {
      return Response.json({ message: "Paciente não encontrado." }, { status: 404, headers: noStore });
    }

    const isSyntheticPatient = isDemoPatientId(patientId);
    const rawEntries = isSyntheticPatient
      ? getDemoPatientEntries(patientId)
      : listarDiarios(patientId);
    const reports = isSyntheticPatient ? [] : listarRelatoriosPaciente(patientId);
    const reportTexts = isSyntheticPatient ? [] : listarTextosRelatoriosPaciente(patientId);
    let cutoff = null;
    let filtered = rawEntries;
    if (days !== "all") {
      const daysNum = Number(days);
      if (Number.isFinite(daysNum) && daysNum > 0) {
        cutoff = Date.now() - daysNum * 86400000;
        filtered = rawEntries.filter((entry) => Number(entry.created_at) >= cutoff);
      }
    }

    const reportsInPeriod = (report) => cutoff === null || reportTimestamp(report.uploadedAt) >= cutoff;
    const reportTextsInPeriod = reportTexts.filter(reportsInPeriod);
    const indexedReportIds = new Set(reportTextsInPeriod.map((report) => report.id));
    const unindexedReportCount = reports.filter(
      (report) => reportsInPeriod(report) && !indexedReportIds.has(report.id),
    ).length;
    const reportEntries = reportTextsInPeriod
      .flatMap((report) =>
        splitReportText(String(report.text || "")).map((text, index) => ({
          id: `report-${report.id}-${index + 1}`,
          text,
          created_at: report.uploadedAt,
          input_type: "relatório pós-consulta",
          macro_tema: null,
          source_title: `Relatório pós-consulta: ${report.fileName}`.slice(0, 200),
        })),
      );
    const entries = [
      ...filtered.map((entry) => ({
        id: entry.id,
        text: entry.text,
        created_at: entry.created_at,
        input_type: entry.input_type || "text",
        macro_tema: entry.theme_macro || null,
        primary_emotion: entry.primary_emotion || null,
        polarity_score: entry.polarity_score ?? null,
        // Estimativas só no título de origem — o texto indexado permanece o relato do paciente.
        source_title: buildDiaryRagSourceTitle(entry),
      })),
      ...reportEntries,
    ];

    if (entries.length === 0) {
      const hasUnindexedReports = reports.some(reportsInPeriod);
      return Response.json(
        {
          status: "insufficient_evidence",
          patient_id: patientId,
          question,
          answer: hasUnindexedReports
            ? "Há relatórios anexados neste período, mas nenhum tem texto disponível para busca. Reenvie PDFs com texto selecionável para indexá-los."
            : "Não há registros no período selecionado para embasar uma resposta.",
          evidence: [],
          eligible_records: 0,
          generation_mode: generationMode,
          retriever: "bm25",
        },
        { headers: noStore },
      );
    }

    const result = await runDashboardCli(
      "rag-query",
      {
        patient_id: patientId,
        question,
        generation_mode: generationMode,
        top_k: 4,
        entries,
      },
      generationMode === "ollama" ? 150000 : 25000,
    );

    const warnings = unindexedReportCount > 0
      ? [unindexedReportCount === 1
        ? "Há 1 relatório anexado sem texto indexado. Reenvie o PDF com texto selecionável para consultar seu conteúdo."
        : `Há ${unindexedReportCount} relatórios anexados sem texto indexado. Reenvie os PDFs com texto selecionável para consultar seu conteúdo.`]
      : [];
    return Response.json({ ...normalizeDiaryRagResult(result), warnings }, { headers: noStore });
  } catch (error) {
    if (requestGenerationMode === "ollama") {
      return Response.json(
        { message: "O apoio técnico com IA está indisponível." },
        { status: 503, headers: noStore },
      );
    }
    if (requestPatientId === DEMO_PATIENT_ID) {
      console.error("Falha na consulta protegida:", error);
      return Response.json(
        { message: "Não foi possível consultar os registros protegidos." },
        { status: 503, headers: noStore },
      );
    }
    if (integrationEnabled()) {
      return Response.json({ message: "Consulta integrada indisponível." }, { status: 503, headers: NO_STORE_HEADERS });
    }
    console.error("Erro em POST /api/psicologa/rag:", error);
    return Response.json(
      { message: "Falha ao consultar o Copiloto RAG.", detail: error.message },
      { status: 500, headers: noStore },
    );
  }
}
