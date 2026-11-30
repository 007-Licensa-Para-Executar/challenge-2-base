import { randomUUID } from "node:crypto";
import { runDashboardCli, runIntegration } from "../../lib/dashboardBridge.js";
import { integrationEnabled, localDemo, patientAlias } from "../../lib/integrationDemo.js";
import { NextResponse } from "next/server";
import {
  listarDiarios,
  obterPacienteLogado,
  salvarDiario,
  salvarAnaliseEntrada,
} from "../auth/_backend";
import { analisarRelatoComRedeNeural } from "../../lib/emotionService";
import {
  INTEGRATION_DIARY_LIMIT,
  legacyDiaryEntry,
  listProtectedDiaries,
  protectedDiaryEntry,
} from "../../lib/patientDiary.js";

export async function GET(request) {
  const paciente = obterPacienteLogado(request);
  if (!paciente) {
    return NextResponse.json(
      { message: "Acesso não autorizado. Faça login para continuar." },
      { status: 401 }
    );
  }

  const patient = { id: paciente.id, name: paciente.name, email: paciente.email };
  if (integrationEnabled()) {
    const alias = patientAlias(paciente.email);
    if (!localDemo(request) || !alias) {
      return NextResponse.json({ message: "Conta fora da demonstração local." }, { status: 403 });
    }
    try {
      const relatos = await listProtectedDiaries(alias, patient.id);
      return NextResponse.json({ paciente: patient, relatos }, { headers: { "Cache-Control": "no-store" } });
    } catch {
      return NextResponse.json({ message: "Histórico indisponível." }, { status: 503 });
    }
  }
  return NextResponse.json({
    paciente: patient,
    relatos: listarDiarios(patient.id).map(legacyDiaryEntry),
  });
}

export async function POST(request) {
  const paciente = obterPacienteLogado(request);
  if (!paciente) {
    return NextResponse.json(
      { message: "Acesso não autorizado. Faça login para continuar." },
      { status: 401 }
    );
  }

  try {
    const {
      text,
      inputType = "text",
      audioName = null,
      audioDuration = null,
      audioData = null,
    } = await request.json();
    const cleanText = typeof text === "string" ? text.trim() : "";

    if (!cleanText) {
      return NextResponse.json(
        { message: "Escreva algo antes de salvar o diário." },
        { status: 400 }
      );
    }

    if (integrationEnabled()) {
      const alias = patientAlias(paciente.email);
      if (!localDemo(request) || !alias) {
        return NextResponse.json({ message: "Conta fora da demonstração local." }, { status: 403 });
      }
      if ([...cleanText].length > INTEGRATION_DIARY_LIMIT) {
        return NextResponse.json({ message: "Limite de 2.400 caracteres." }, { status: 400 });
      }
      const id = randomUUID();
      const date = new Date();
      const analysis = await runIntegration("ingest", {
        patient: alias, record_id: id, recorded_at: date.toISOString(), text: cleanText,
        audio: inputType === "audio",
      });
      if (!analysis.record_id) {
        return NextResponse.json({ message: "Falha ao proteger ou guardar o diário." }, { status: 503 });
      }
      const entry = protectedDiaryEntry({
        id: analysis.record_id,
        text: analysis.treated_text,
        input_type: inputType === "audio" ? "audio" : "text",
        created_at: date.getTime(),
      }, paciente.id);
      return NextResponse.json({ ok: true, entry });
    }

    // Sempre classifica no servidor para ignorar qualquer emoção enviada pelo navegador.
    const finalEmotion = await analisarRelatoComRedeNeural(cleanText);

    const { id, created_at } = salvarDiario({
      patientId: paciente.id,
      text: cleanText,
      emotion: finalEmotion,
      inputType,
      audioName,
      audioDuration,
      audioData,
    });

    try {
      const result = await runDashboardCli("analyze-batch", {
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
      });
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
    }

    return NextResponse.json({
      ok: true,
      entry: {
        id,
        patient_id: paciente.id,
        text: cleanText,
        ...finalEmotion,
        input_type: inputType,
        audio_name: audioName,
        audio_duration: audioDuration,
        audio_data: audioData,
        created_at,
      },
    });
  } catch (error) {
    return NextResponse.json(
      { message: "Falha ao gravar relato no diário." },
      { status: 500 }
    );
  }
}
