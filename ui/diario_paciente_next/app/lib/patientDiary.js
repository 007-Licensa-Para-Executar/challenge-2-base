import { runIntegration } from "./dashboardBridge.js";

export const INTEGRATION_DIARY_LIMIT = 2400;

export function protectedDiaryEntry({ id, text, created_at, input_type }, patientId) {
  return { id, patient_id: patientId, text, created_at, input_type };
}

export async function listProtectedDiaries(alias, patientId) {
  const result = await runIntegration("diary-list", { patient: alias });
  if (!Array.isArray(result.entries)) throw new Error("Histórico indisponível.");
  return result.entries.map((entry) => protectedDiaryEntry(entry, patientId));
}

export function legacyDiaryEntry({
  id, patient_id, text, primary_emotion, character, color_hex, color_secondary_hex,
  sub_emotion_name, sub_emotion_symbol, confidence, is_risk_emotion, input_type,
  audio_name, audio_duration, audio_data, created_at,
}) {
  return {
    id: String(id), patient_id: String(patient_id), text: String(text),
    primary_emotion: String(primary_emotion), character: String(character),
    color_hex: String(color_hex), color_secondary_hex: String(color_secondary_hex || ""),
    sub_emotion_name: String(sub_emotion_name), sub_emotion_symbol: String(sub_emotion_symbol),
    confidence: Number(confidence ?? 1), is_risk_emotion: Boolean(is_risk_emotion),
    input_type: String(input_type || "text"), audio_name: String(audio_name || ""),
    audio_duration: String(audio_duration || ""), audio_data: String(audio_data || ""),
    created_at: Number(created_at),
  };
}
