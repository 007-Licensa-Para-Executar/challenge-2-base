import { integrationEnabled, integrationPatient, localDemo } from "../../../../lib/integrationDemo.js";
import {
  listarAnotacoesSubtemas,
  listarDiarios,
  listarRelatoriosPaciente,
  obterArquivoRelatorioPaciente,
  obterPacientePorId,
  removerRelatorioPaciente,
  salvarAnaliseEntrada,
  salvarAnotacaoSubtema,
  salvarRelatorioPaciente,
} from "../../../auth/_backend.js";
import { runDashboardCli, runIntegration } from "../../../../lib/dashboardBridge.js";
import {
  countPatientCareIndicators,
  isNegativePolarity,
  isPositivePolarity,
} from "../../../../lib/domain/clinicalIndicators.js";
import {
  getDemoPatientEntries,
  getDemoPatientSummary,
  isDemoPatientId,
} from "../../../../lib/demoPatient.js";
import { requirePsicologaAuth } from "../../_auth.js";

const NO_STORE_HEADERS = { "Cache-Control": "no-store" };
/** Aceita prefixo atual (`theme_mlp:…`) e legado (`theme_mlp_primary_v1…`). */
function hasCurrentThemeAnalysis(source) {
  const value = String(source || "");
  return value.startsWith("theme_mlp:") || value.startsWith("theme_mlp_primary_v1");
}
const MAX_REPORT_UPLOAD_BYTES = 50 * 1024 * 1024;

export const runtime = "nodejs";

function parseJsonSafe(raw, fallback = null) {
  if (!raw || typeof raw !== "string") return fallback;
  try {
    return JSON.parse(raw);
  } catch {
    return fallback;
  }
}

function periodDaysToMs(daysParam) {
  if (!daysParam || daysParam === "all") return null;
  const days = Number(daysParam);
  if (!Number.isFinite(days) || days <= 0) return null;
  return days * 86400000;
}

function filterByValence(entries, valence) {
  if (!valence || valence === "all") return entries;
  return entries.filter((entry) => {
    const score = Number(entry.polarity_score ?? entry.agent1?.score_polaridade ?? 0);
    if (valence === "negative") return isNegativePolarity(score);
    if (valence === "positive") return isPositivePolarity(score);
    return true;
  });
}

function enrichEntry(row) {
  const agent1 = parseJsonSafe(row.agent1_json, null);
  const themeScores = parseJsonSafe(row.theme_scores_json, null);
  const emotionProvenance =
    row.emotion_provenance && typeof row.emotion_provenance === "object"
      ? row.emotion_provenance
      : parseJsonSafe(row.emotion_provenance_json, null);
  return {
    id: String(row.id),
    patient_id: String(row.patient_id),
    text: String(row.text),
    primary_emotion: String(row.primary_emotion),
    character: String(row.character),
    color_hex: String(row.color_hex),
    color_secondary_hex: row.color_secondary_hex ? String(row.color_secondary_hex) : "",
    sub_emotion_name: String(row.sub_emotion_name),
    sub_emotion_symbol: String(row.sub_emotion_symbol),
    confidence: Number(row.confidence || 1.0),
    is_risk_emotion: Boolean(row.is_risk_emotion),
    input_type: String(row.input_type || "text"),
    audio_name: row.audio_name ? String(row.audio_name) : null,
    audio_duration: row.audio_duration ? String(row.audio_duration) : null,
    audio_data: row.audio_data ? String(row.audio_data) : null,
    created_at: Number(row.created_at),
    theme_macro: row.theme_macro || agent1?.macro_tema_validado || null,
    theme_confidence: Number(row.theme_confidence ?? agent1?.confianca_macro_tema ?? 0),
    theme_scores: themeScores,
    polarity_score: row.polarity_score ?? agent1?.score_polaridade ?? 0,
    analysis_source: row.analysis_source || null,
    emotion_provenance: emotionProvenance,
    agent1,
  };
}

function applyAnnotationsToWheel(wheel, annotations) {
  if (!wheel || !Array.isArray(wheel.macrotemas) || !annotations?.length) return wheel;
  const map = new Map(
    annotations.map((a) => [`${a.macro_tema}::${a.original_name}`, a]),
  );
  return {
    ...wheel,
    macrotemas: wheel.macrotemas.map((macro) => ({
      ...macro,
      subtemas: (macro.subtemas || []).map((sub) => {
        const ann = map.get(`${macro.macro_tema}::${sub.nome}`);
        if (!ann) return sub;
        return {
          ...sub,
          original_nome: sub.nome,
          nome: ann.display_name || sub.nome,
          clinical_note: ann.clinical_note || "",
          edited_by_psychologist: ann.display_name !== sub.nome || Boolean(ann.clinical_note),
        };
      }),
    })),
  };
}

async function buildPatientDashboardPayload(
  patientId,
  { days = "all", valence = "all", forceReprocess = false, useOllama = false, modelName = null } = {},
) {
  const isDemo = isDemoPatientId(patientId);
  const patient = isDemo ? getDemoPatientSummary(patientId) : obterPacientePorId(patientId);
  if (!patient) return null;

  let rawEntries = isDemo ? getDemoPatientEntries(patientId) : listarDiarios(patientId);
  const reports = isDemo ? [] : listarRelatoriosPaciente(patientId);
  const annotations = isDemo ? [] : listarAnotacoesSubtemas(patientId);

  if (!isDemo && rawEntries.length > 0) {
    const needsAnalysis = forceReprocess
      ? rawEntries
      : rawEntries.filter((row) =>
          !row.agent1_json ||
          !row.theme_macro ||
          !hasCurrentThemeAnalysis(row.analysis_source),
        );

    if (needsAnalysis.length > 0) {
      const cliResult = await runDashboardCli(
        "analyze-batch",
        {
          patient_id: patientId,
          use_ollama: Boolean(useOllama),
          model_name: modelName || null,
          max_subtemas: 24,
          periodo: days === "all" ? "Todo o histórico" : `Últimos ${days} dias`,
          entries: needsAnalysis.map((r) => ({
            id: r.id,
            text: r.text,
            created_at: r.created_at,
            input_type: r.input_type || "text",
            primary_emotion: r.primary_emotion,
            is_risk_emotion: Boolean(r.is_risk_emotion),
          })),
        },
        useOllama ? 180000 : 45000,
      );

      for (const item of cliResult.analyzed_entries || []) {
        salvarAnaliseEntrada(item.entry_id, {
          themeMacro: item.macro_tema,
          themeConfidence: item.macro_confidence,
          themeScoresJson: JSON.stringify(item.theme_percentages || {}),
          polarityScore: item.polarity_score,
          agent1Json: JSON.stringify(item.agent1),
          analysisSource: item.analysis_source,
        });
      }
      rawEntries = listarDiarios(patientId);
    }
  }

  const enrichedAll = rawEntries.map(enrichEntry);
  const windowMs = periodDaysToMs(days);
  const now = Date.now();

  let currentEntries = enrichedAll;
  let previousEntries = [];
  if (windowMs !== null) {
    const currentStart = now - windowMs;
    const prevStart = currentStart - windowMs;
    currentEntries = enrichedAll.filter((e) => e.created_at >= currentStart && e.created_at <= now);
    previousEntries = enrichedAll.filter((e) => e.created_at >= prevStart && e.created_at < currentStart);
  }

  const filteredCurrent = filterByValence(currentEntries, valence);
  const filteredPrev = filterByValence(previousEntries, valence);

  const currentOutputs = filteredCurrent.map((e) => e.agent1).filter(Boolean);
  const prevOutputs = filteredPrev.map((e) => e.agent1).filter(Boolean);

  const periodoLabel = days === "all" ? "Todo o histórico" : `Últimos ${days} dias`;
  const previousLabel = days === "all" ? "Sem período anterior" : `${days} dias anteriores`;

  let wheel = {
    patient_id: patientId,
    periodo: periodoLabel,
    total_subtemas_ativos: 0,
    macrotemas: [],
    sunburst_series: { ids: [], labels: [], parents: [], values: [], colors: [], hover_texts: [] },
  };
  let longitudinal = null;

  if (currentOutputs.length > 0 || prevOutputs.length > 0) {
    const wheelData = await runDashboardCli(
      "build-wheel",
      {
        patient_id: patientId,
        current_outputs: currentOutputs,
        previous_outputs: prevOutputs,
        periodo: periodoLabel,
        previous_label: previousLabel,
        max_subtemas: 24,
      },
      20000,
    );
    wheel = applyAnnotationsToWheel(wheelData.wheel, annotations);
    longitudinal = wheelData.longitudinal || null;
  }

  const positive = filteredCurrent.filter((e) => isPositivePolarity(e.polarity_score)).length;
  const negative = filteredCurrent.filter((e) => isNegativePolarity(e.polarity_score)).length;
  const neutral = Math.max(0, filteredCurrent.length - positive - negative);
  const care = countPatientCareIndicators(filteredCurrent);
  // LEGADO (detalhe): confirmação textual via entryHasTextualRisk. Semântica ≠ lista riskCount.
  const riskCount = care.textualRiskCount;
  const avgPolarity = filteredCurrent.length > 0
    ? Number(
        (
          filteredCurrent.reduce((acc, e) => acc + Number(e.polarity_score || 0), 0) /
          filteredCurrent.length
        ).toFixed(3),
      )
    : 0;

  return {
    patient,
    filters: { days, valence },
    entries: filteredCurrent,
    totalEntriesAllPeriods: enrichedAll.length,
    reports,
    annotations,
    wheel,
    longitudinal,
    summary: {
      entryCount: filteredCurrent.length,
      positive,
      neutral,
      negative,
      riskCount,
      emotionCareCount: care.emotionCareCount,
      textualRiskCount: care.textualRiskCount,
      negativePolarityCount: care.negativePolarityCount,
      avgPolarity,
    },
  };
}

function demoDashboard(result, patient, days, valence) {
  if (result.status === "error") {
    return Response.json({ message: result.answer }, { status: 503, headers: NO_STORE_HEADERS });
  }
  return Response.json({
    ...result, patient, filters: { days, valence },
    wheel: applyAnnotationsToWheel(result.wheel, result.annotations),
    summary: { entryCount: result.entries.length },
  }, { headers: { "Cache-Control": "no-store" } });
}

async function extractPdfText(fileBytes, fileName) {
  if (!fileBytes || !/\.pdf$/i.test(fileName)) return { extractedText: "", indexingWarning: "" };
  let extraction = null;
  let indexingWarning = "";
  try {
    extraction = await runDashboardCli(
      "extract-report",
      { content_base64: fileBytes.toString("base64") },
      90000,
    );
  } catch {
    indexingWarning = "PDF anexado, mas o texto não pôde ser indexado agora. Tente enviar novamente.";
  }
  const extractionErrors = {
    invalid_pdf: "PDF anexado, mas não foi possível extrair o texto. Confira se o arquivo abre corretamente.",
    unsupported_pdf: "PDF anexado, mas protegido por senha ou com mais de 300 páginas, não foi indexado.",
    no_text: "PDF anexado, mas sem texto selecionável; PDFs digitalizados precisam de OCR para entrar na busca.",
    report_too_large: "PDF anexado, mas o texto excede o limite de indexação de 500 mil caracteres.",
    file_too_large: "PDF anexado, mas excede o limite de 50 MB para indexação.",
  };
  if (extraction?.error) {
    indexingWarning = extractionErrors[extraction.error] || "Não foi possível extrair o texto deste PDF.";
  }
  const extractedText = typeof extraction?.text === "string" ? extraction.text.trim().slice(0, 500000) : "";
  if (!extractedText && !indexingWarning) indexingWarning = extractionErrors.no_text;
  return { extractedText, indexingWarning };
}

export async function GET(request, context) {
  const { id: patientId } = await context.params;
  const authError = await requirePsicologaAuth(request, { patientId });
  if (authError) return authError;

  try {
    const { id } = await context.params;
    const { searchParams } = new URL(request.url);
    const reportId = searchParams.get("reportId");
    if (reportId) {
      const report = obterArquivoRelatorioPaciente(id, reportId);
      if (!report) {
        return Response.json({ message: "Relatório não encontrado." }, { status: 404, headers: NO_STORE_HEADERS });
      }
      const safeFileName = String(report.fileName)
        .replaceAll('"', "_")
        .replaceAll(String.fromCharCode(10), "_")
        .replaceAll(String.fromCharCode(13), "_");
      const encodedFileName = encodeURIComponent(safeFileName).replaceAll(String.fromCharCode(39), "%27");
      const extension = safeFileName.toLowerCase().split(".").pop();
      const contentType = extension === "pdf"
        ? "application/pdf"
        : extension === "txt"
          ? "text/plain; charset=utf-8"
          : "application/octet-stream";
      const contentDisposition = `${extension === "pdf" || extension === "txt" ? "inline" : "attachment"}; filename*=UTF-8''${encodedFileName}`;
      if (report.fileData) {
        return new Response(report.fileData, {
          headers: {
            ...NO_STORE_HEADERS,
            "Content-Type": contentType,
            "Content-Disposition": contentDisposition,
            "X-Content-Type-Options": "nosniff",
          },
        });
      }
      return Response.json(
        { message: "O arquivo original não está disponível. Reenvie o relatório para visualizá-lo no formato original." },
        { status: 410, headers: NO_STORE_HEADERS },
      );
    }
    const days = searchParams.get("days") || "all";
    const valence = searchParams.get("valence") || "all";

    if (integrationEnabled()) {
      const patient = integrationPatient(id);
      if (!localDemo(request) || !patient) {
        return Response.json({ message: "Paciente fora da demonstração." }, { status: 403, headers: NO_STORE_HEADERS });
      }
      const result = await runIntegration("dashboard", { patient: id, days, valence });
      return demoDashboard(result, patient, days, valence);
    }
    const payload = await buildPatientDashboardPayload(id, { days, valence });
    if (!payload) {
      return Response.json({ message: "Paciente não encontrado." }, { status: 404 });
    }
    return Response.json(payload, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    if (integrationEnabled()) {
      return Response.json({ message: "Análise integrada indisponível." }, { status: 503, headers: NO_STORE_HEADERS });
    }
    console.error("Erro em GET /api/psicologa/paciente/[id]:", error);
    return Response.json(
      { message: "Não foi possível carregar a análise clínica do paciente.", detail: error.message },
      { status: 500, headers: { "Cache-Control": "no-store" } },
    );
  }
}

export async function POST(request, context) {
  const { id: patientId } = await context.params;
  const authError = await requirePsicologaAuth(request, { patientId });
  if (authError) return authError;

  try {
    const { id } = await context.params;
    const isMultipart = (request.headers.get("content-type") || "")
      .toLowerCase()
      .startsWith("multipart/form-data");
    const contentLength = Number(request.headers.get("content-length") || 0);
    if (isMultipart && contentLength > MAX_REPORT_UPLOAD_BYTES + 256 * 1024) {
      return Response.json(
        { message: "O arquivo deve ter no máximo 50 MB." },
        { status: 413, headers: NO_STORE_HEADERS },
      );
    }
    const form = isMultipart ? await request.formData().catch(() => null) : null;
    const formFile = form?.get("file") || null;
    const body = isMultipart
      ? form
        ? {
            action: form.get("action"),
            file: formFile,
            fileName: form.get("fileName") || formFile?.name,
            fileSize: typeof formFile?.size === "number" ? formFile.size : undefined,
            mimeType: formFile?.type || form.get("mimeType") || "",
            notes: form.get("notes") || "",
          }
        : null
      : await request.json().catch(() => null);
    if (!body || typeof body !== "object" || Array.isArray(body)) {
      return Response.json(
        { message: "Corpo JSON inválido." },
        { status: 400, headers: { "Cache-Control": "no-store" } },
      );
    }
    const action = body.action;
    const uploadedFile =
      body.file && typeof body.file.arrayBuffer === "function" && typeof body.file.name === "string"
        ? body.file
        : null;

    if (integrationEnabled()) {
      const patient = integrationPatient(id);
      if (!localDemo(request) || !patient) {
        return Response.json({ message: "Paciente fora da demonstração." }, { status: 403, headers: NO_STORE_HEADERS });
      }
      if (!["annotate_subtopic", "add_report", "remove_report"].includes(action)) {
        return Response.json({ message: "Ação indisponível na demonstração." }, { status: 400, headers: NO_STORE_HEADERS });
      }
      const integrationBody = { ...body };
      delete integrationBody.file;
      let indexingWarning = "";
      if (action === "add_report") {
        if (isMultipart && !uploadedFile) {
          return Response.json({ message: "Selecione um arquivo para enviar." }, { status: 400, headers: NO_STORE_HEADERS });
        }
        if (typeof body.fileName !== "string" || !body.fileName.trim()) {
          return Response.json({ message: "Nome do relatório é obrigatório." }, { status: 400, headers: NO_STORE_HEADERS });
        }
        const fileSize = uploadedFile?.size ?? body.fileSize ?? 0;
        if (typeof fileSize !== "number" || !Number.isFinite(fileSize) || fileSize < 0) {
          return Response.json({ message: "fileSize deve ser um número não negativo." }, { status: 400, headers: NO_STORE_HEADERS });
        }
        if (fileSize > MAX_REPORT_UPLOAD_BYTES) {
          return Response.json({ message: "O arquivo deve ter no máximo 50 MB." }, { status: 413, headers: NO_STORE_HEADERS });
        }
        const fileName = (uploadedFile?.name || body.fileName).trim();
        const fileData = uploadedFile ? Buffer.from(await uploadedFile.arrayBuffer()) : null;
        const { extractedText, indexingWarning: warning } = await extractPdfText(fileData, fileName);
        integrationBody.fileName = fileName.slice(0, 180);
        integrationBody.fileSize = Math.trunc(fileSize);
        integrationBody.mimeType = uploadedFile?.type || body.mimeType || "";
        integrationBody.extractedText = extractedText;
        indexingWarning = warning;
      }
      const { days = "all", valence = "all" } = integrationBody;
      const result = await runIntegration("presentation", { ...integrationBody, patient: id, days, valence });
      if (indexingWarning) result.warning = indexingWarning;
      return demoDashboard(result, patient, days, valence);
    }

    if (action === "reprocess") {
      const payload = await buildPatientDashboardPayload(id, {
        days: body.days || "all",
        valence: body.valence || "all",
        forceReprocess: true,
        useOllama: Boolean(body.useOllama),
        modelName: body.modelName || null,
      });
      if (!payload) {
        return Response.json({ message: "Paciente não encontrado." }, { status: 404 });
      }
      return Response.json(payload, { headers: { "Cache-Control": "no-store" } });
    }

    if (isDemoPatientId(id)) {
      return Response.json(
        { message: "Ações de gravação no banco não alteram o caso sintético de demonstração." },
        { status: 400 },
      );
    }

    if (!obterPacientePorId(id)) {
      return Response.json(
        { message: "Paciente não encontrado." },
        { status: 404, headers: { "Cache-Control": "no-store" } },
      );
    }

    if (action === "annotate_subtopic") {
      const { macroTema, originalName, displayName, clinicalNote } = body;
      if (
        typeof macroTema !== "string" ||
        typeof originalName !== "string" ||
        typeof displayName !== "string" ||
        (clinicalNote !== undefined && clinicalNote !== null && typeof clinicalNote !== "string")
      ) {
        return Response.json(
          { message: "Os campos macroTema, originalName, displayName e clinicalNote devem ser textos válidos." },
          { status: 400, headers: { "Cache-Control": "no-store" } },
        );
      }
      if (!macroTema.trim() || !originalName.trim() || !displayName.trim()) {
        return Response.json(
          { message: "Informe macroTema, originalName e displayName." },
          { status: 400, headers: { "Cache-Control": "no-store" } },
        );
      }
      salvarAnotacaoSubtema({
        patientId: id,
        macroTema: macroTema.trim(),
        originalName: originalName.trim(),
        displayName: displayName.trim().slice(0, 80),
        clinicalNote: (clinicalNote || "").trim().slice(0, 600),
      });
      const payload = await buildPatientDashboardPayload(id, {
        days: body.days || "all",
        valence: body.valence || "all",
      });
      return Response.json(payload, { headers: { "Cache-Control": "no-store" } });
    }

    if (action === "add_report") {
      if (isMultipart && !uploadedFile) {
        return Response.json(
          { message: "Selecione um arquivo para enviar." },
          { status: 400, headers: NO_STORE_HEADERS },
        );
      }
      if (typeof body.fileName !== "string" || !body.fileName.trim()) {
        return Response.json(
          { message: "Nome do relatório é obrigatório." },
          { status: 400, headers: { "Cache-Control": "no-store" } },
        );
      }
      if (
        (body.mimeType !== undefined && body.mimeType !== null && typeof body.mimeType !== "string") ||
        (body.notes !== undefined && body.notes !== null && typeof body.notes !== "string")
      ) {
        return Response.json(
          { message: "Os campos mimeType e notes devem ser textos válidos." },
          { status: 400, headers: { "Cache-Control": "no-store" } },
        );
      }
      let fileSize = 0;
      const submittedFileSize = uploadedFile ? uploadedFile.size : body.fileSize;
      if (submittedFileSize !== undefined && submittedFileSize !== null) {
        if (typeof submittedFileSize !== "number" || !Number.isFinite(submittedFileSize) || submittedFileSize < 0) {
          return Response.json(
            { message: "fileSize deve ser um número não negativo." },
            { status: 400, headers: { "Cache-Control": "no-store" } },
          );
        }
        fileSize = Math.trunc(submittedFileSize);
      }
      if (uploadedFile && fileSize > MAX_REPORT_UPLOAD_BYTES) {
        return Response.json(
          { message: "O arquivo deve ter no máximo 50 MB." },
          { status: 413, headers: NO_STORE_HEADERS },
        );
      }

      const fileName = (uploadedFile?.name || body.fileName).trim();
      const mimeType = uploadedFile?.type || body.mimeType || "";
      const fileData = uploadedFile ? Buffer.from(await uploadedFile.arrayBuffer()) : null;
      const { extractedText, indexingWarning } = await extractPdfText(fileData, fileName);
      const report = salvarRelatorioPaciente({
        patientId: id,
        fileName: fileName.slice(0, 180),
        fileSize,
        mimeType,
        notes: (body.notes || "").slice(0, 1000),
        extractedText,
        fileData,
      });
      return Response.json(
        { report, ...(indexingWarning ? { warning: indexingWarning } : {}) },
        { status: 201, headers: { "Cache-Control": "no-store" } },
      );
    }

    if (action === "remove_report") {
      if (!body.reportId) {
        return Response.json({ message: "reportId é obrigatório." }, { status: 400 });
      }
      removerRelatorioPaciente(id, String(body.reportId));
      return Response.json({ ok: true }, { headers: { "Cache-Control": "no-store" } });
    }

    return Response.json({ message: "Ação não suportada." }, { status: 400 });
  } catch (error) {
    if (integrationEnabled()) {
      return Response.json({ message: "Operação integrada indisponível." }, { status: 503, headers: NO_STORE_HEADERS });
    }
    console.error("Erro em POST /api/psicologa/paciente/[id]:", error);
    return Response.json(
      { message: "Não foi possível processar a solicitação.", detail: error.message },
      { status: 500, headers: { "Cache-Control": "no-store" } },
    );
  }
}
