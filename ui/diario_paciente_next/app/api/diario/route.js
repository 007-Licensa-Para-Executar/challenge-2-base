import { randomUUID } from "node:crypto";
import { runDashboardCli, runIntegration } from "../../lib/dashboardBridge.js";
import { integrationEnabled, localDemo, patientAlias } from "../../lib/integrationDemo.js";
import {
  listarDiarios,
  obterPacienteLogado,
  salvarDiario,
  salvarAnaliseEntrada,
} from "../auth/_backend.js";
import { analisarRelatoComRedeNeural } from "../../lib/emotionService.js";
import {
  INTEGRATION_DIARY_LIMIT,
  legacyDiaryEntry,
  listProtectedDiaries,
  protectedDiaryEntry,
} from "../../lib/patientDiary.js";
import { checkHostedOrigin } from "../../lib/hostedAccess.js";
import { scheduleProtectedAnalysis } from "../../lib/analysisRecovery.js";

export const runtime = "nodejs";

const NO_STORE_HEADERS = { "Cache-Control": "no-store" };
const MAX_TEXT_LENGTH = 20_000;
const MAX_AUDIO_DATA_LENGTH = 36_000_000;
const DEFAULT_PIPELINE_TIMEOUT_MS = 45_000;

function readPipelineTimeoutMs() {
  const parsed = Number(process.env.DIARIO_PIPELINE_TIMEOUT_MS);
  return Number.isFinite(parsed) && parsed > 0 ? Math.floor(parsed) : DEFAULT_PIPELINE_TIMEOUT_MS;
}

export async function GET(request) {
  const paciente = await obterPacienteLogado(request);
  if (!paciente) {
    return Response.json(
      { message: "Acesso não autorizado. Faça login para continuar." },
      { status: 401 },
    );
  }

  const patient = { id: paciente.id, name: paciente.name, email: paciente.email };
  if (integrationEnabled()) {
    const hosted = process.env.DIARY_HOSTED_DEMO === "1";
    const alias = hosted ? paciente.id : patientAlias(paciente.email);
    if (!localDemo(request) || !alias) {
      return Response.json({ message: "Conta fora da demonstração local." }, { status: 403, headers: NO_STORE_HEADERS });
    }
    try {
      const relatos = await listProtectedDiaries(alias, patient.id);
      return Response.json({ paciente: patient, relatos }, { headers: NO_STORE_HEADERS });
    } catch {
      return Response.json({ message: "Histórico indisponível." }, { status: 503, headers: NO_STORE_HEADERS });
    }
  }
  return Response.json({
    paciente: patient,
    relatos: listarDiarios(patient.id).map(legacyDiaryEntry),
  }, { headers: NO_STORE_HEADERS });
}

export async function POST(request) {
  const paciente = await obterPacienteLogado(request);
  if (!paciente) {
    return Response.json(
      { message: "Acesso não autorizado. Faça login para continuar." },
      { status: 401 },
    );
  }

  const protectedDemo = integrationEnabled();
  const hosted = process.env.DIARY_HOSTED_DEMO === "1";
  const alias = protectedDemo ? (hosted ? paciente.id : patientAlias(paciente.email)) : null;
  if (protectedDemo && (!localDemo(request) || !alias)) {
    return Response.json({ message: "Conta fora da demonstração local." }, { status: 403, headers: NO_STORE_HEADERS });
  }
  const originError = checkHostedOrigin(request);
  if (originError) return originError;

  const body = await request.json().catch(() => null);
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return Response.json(
      { message: "Corpo JSON inválido." },
      { status: 400 },
    );
  }

  const rawText = body.text;
  if (typeof rawText !== "string") {
    return Response.json(
      { message: "Escreva algo antes de salvar o diário." },
      { status: 400 },
    );
  }
  const cleanText = rawText.trim();
  if (!cleanText) {
    return Response.json(
      { message: "Escreva algo antes de salvar o diário." },
      { status: 400 },
    );
  }
  if (cleanText.length > MAX_TEXT_LENGTH) {
    return Response.json(
      { message: `O relato deve ter no máximo ${MAX_TEXT_LENGTH} caracteres.` },
      { status: 400 },
    );
  }

  const inputType = body.inputType === undefined ? "text" : body.inputType;
  if (inputType !== "text" && inputType !== "audio") {
    return Response.json(
      { message: "inputType inválido. Use 'text' ou 'audio'." },
      { status: 400 },
    );
  }

  if (protectedDemo) {
    const idempotencyKey = body.idempotencyKey;
    if (idempotencyKey !== undefined && (
      typeof idempotencyKey !== "string"
      || !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(idempotencyKey)
    )) {
      return Response.json({ message: "Chave de envio inválida." }, { status: 400, headers: NO_STORE_HEADERS });
    }
    if ([...cleanText].length > INTEGRATION_DIARY_LIMIT) {
      return Response.json({ message: "Limite de 2.400 caracteres." }, { status: 400, headers: NO_STORE_HEADERS });
    }
    const id = idempotencyKey || randomUUID();
    const date = new Date();
    try {
      const analysis = await runIntegration("ingest", {
        patient: alias,
        record_id: id,
        recorded_at: date.toISOString(),
        text: cleanText,
        audio: inputType === "audio",
        ...(process.env.DIARY_HOSTED_DEMO === "1" && { defer_analysis: true }),
      });
      if (analysis.status === "conflict") {
        return Response.json(
          { message: "Esta tentativa de salvamento conflita com um relato já existente." },
          { status: 409, headers: NO_STORE_HEADERS },
        );
      }
      if (analysis.record_id !== id || typeof analysis.treated_text !== "string") {
        throw new Error("Resposta inválida ao salvar diário protegido.");
      }
      const entry = protectedDiaryEntry({
        id,
        text: analysis.treated_text,
        input_type: inputType,
        created_at: Date.parse(analysis.recorded_at) || date.getTime(),
      }, paciente.id);
      if (process.env.DIARY_HOSTED_DEMO === "1" && analysis.analysis_status === "pending") {
        void scheduleProtectedAnalysis(alias);
      }
      return Response.json({
        ok: true,
        entry,
        analysis_status: analysis.analysis_status || "pending",
        analysis_error: analysis.analysis_error || "analysis_pending",
      }, { headers: NO_STORE_HEADERS });
    } catch {
      return Response.json({ message: "Falha ao proteger ou guardar o diário." }, { status: 503, headers: NO_STORE_HEADERS });
    }
  }

  const audioData = body.audioData === undefined ? null : body.audioData;
  if (audioData !== null && (typeof audioData !== "string" || audioData.length > MAX_AUDIO_DATA_LENGTH)) {
    return Response.json(
      { message: "audioData inválido ou excede o limite permitido." },
      { status: 400 },
    );
  }

  const audioName = body.audioName === undefined ? null : body.audioName;
  if (audioName !== null && typeof audioName !== "string") {
    return Response.json(
      { message: "audioName inválido." },
      { status: 400 },
    );
  }

  const audioDuration = body.audioDuration === undefined ? null : body.audioDuration;
  if (audioDuration !== null && typeof audioDuration !== "string") {
    return Response.json(
      { message: "audioDuration inválido." },
      { status: 400 },
    );
  }

  try {
    const deadlineMs = Date.now() + readPipelineTimeoutMs();

    // Sempre classifica no servidor para ignorar qualquer emoção enviada pelo navegador.
    const finalEmotion = await analisarRelatoComRedeNeural(cleanText, { deadlineMs });

    const { id, created_at } = salvarDiario({
      patientId: paciente.id,
      text: cleanText,
      emotion: finalEmotion,
      inputType,
      audioName,
      audioDuration,
      audioData,
    });

    let analysisWarning = null;
    try {
      const remainingMs = Math.max(2_000, deadlineMs - Date.now());
      const result = await runDashboardCli(
        "analyze-batch",
        {
          patient_id: paciente.id,
          use_ollama: false,
          max_subtemas: 24,
          entries: [{
            id,
            text: cleanText,
            created_at,
            input_type: inputType,
            primary_emotion: finalEmotion.primary_emotion,
            is_risk_emotion: Boolean(finalEmotion.is_risk_emotion),
          }],
        },
        remainingMs,
      );
      const item = result.analyzed_entries?.find((entry) => entry.entry_id === id);
      if (!item) throw new Error("A CLI não retornou a análise do relato.");

      salvarAnaliseEntrada(id, {
        themeMacro: item.macro_tema,
        themeConfidence: item.macro_confidence,
        themeScoresJson: JSON.stringify(item.theme_percentages || {}),
        polarityScore: item.polarity_score,
        agent1Json: JSON.stringify(item.agent1),
        analysisSource: item.analysis_source,
      });
    } catch {
      console.error("Não foi possível persistir a análise temática do diário legado.");
      analysisWarning = "Tema e sentimento não puderam ser analisados agora.";
    }

    const classificationWarning = [finalEmotion.classification_warning, analysisWarning]
      .filter(Boolean)
      .join(" ") || null;

    return Response.json({
      ok: true,
      entry: {
        id,
        patient_id: paciente.id,
        text: cleanText,
        ...finalEmotion,
        classification_warning: classificationWarning,
        input_type: inputType,
        audio_name: audioName,
        audio_duration: audioDuration,
        audio_data: audioData,
        created_at,
      },
    }, { headers: NO_STORE_HEADERS });
  } catch {
    return Response.json(
      { message: "Falha ao gravar relato no diário." },
      { status: 500 },
    );
  }
}
