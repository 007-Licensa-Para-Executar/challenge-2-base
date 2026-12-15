import { getAuthDatabase } from "../../auth/_database.js";
import { getHostedAccess, hostedModeEnabled } from "../../../lib/hostedAccess.js";
import { integrationEnabled, integrationPatient, localDemo } from "../../../lib/integrationDemo.js";
import { DEMO_PATIENT_ID } from "../../../lib/demoPatient.js";

export async function historyScope(request, mode, patientId) {
  if (mode === "extractive" && !patientId) return null;
  if (hostedModeEnabled()) {
    const access = await getHostedAccess(request);
    if (access instanceof Response || access?.role !== "professional") return null;
    if (mode === "extractive" && !access.patientIds.includes(patientId)) return null;
    return [access.email, mode === "extractive" ? patientId : "", mode];
  }
  if (process.env.NODE_ENV === "production" || process.env.REQUIRE_PSICOLOGA_AUTH === "true"
      || !integrationEnabled() || !localDemo(request)) return null;
  if (mode === "extractive" && !integrationPatient(patientId) && patientId !== DEMO_PATIENT_ID) return null;
  return ["local-demo", mode === "extractive" ? patientId : "", mode];
}

export async function archiveCopilotAnswer(request, { mode, patientId, days, result }) {
  if (request.signal.aborted || result.status !== "ok" || result.action || typeof result.answer !== "string") return;
  try {
    const scope = await historyScope(request, mode, patientId);
    if (!scope || request.signal.aborted) return;
    const { status, answer, evidence, sources, warnings, eligible_records, analyzed_records, support_type } = result;
    const snapshot = JSON.stringify({
      status, answer, evidence, sources, warnings, eligible_records, analyzed_records,
      support_type, generation_mode: mode,
    });
    if (Buffer.byteLength(snapshot) > 128 * 1024) return;
    getAuthDatabase().prepare(`
      INSERT INTO copilot_answers (owner, patient_id, mode, created_at, days, result_json)
      VALUES (?, ?, ?, ?, ?, ?)
    `).run(...scope, Date.now(), String(days), snapshot);
  } catch {
    console.error("Falha ao salvar resposta no histórico do copiloto.");
  }
}

export function listCopilotAnswers(scope, before) {
  const rows = getAuthDatabase().prepare(`
    SELECT id, created_at, days, result_json FROM copilot_answers
    WHERE owner = ? AND patient_id = ? AND mode = ? AND id < ?
    ORDER BY id DESC LIMIT 21
  `).all(...scope, before);
  const items = rows.slice(0, 20).map(({ id, created_at, days, result_json }) => ({
    id, createdAt: created_at, days, result: JSON.parse(result_json),
  }));
  return { items, nextBefore: rows.length > 20 ? items.at(-1).id : null };
}
