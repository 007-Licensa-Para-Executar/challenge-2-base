import { historyScope, listCopilotAnswers } from "../_history.js";

export const runtime = "nodejs";

export async function GET(request) {
  const headers = { "Cache-Control": "no-store" };
  const params = new URL(request.url).searchParams;
  const mode = params.get("mode");
  const before = Number(params.get("before") ?? Number.MAX_SAFE_INTEGER);
  if (!["extractive", "ollama"].includes(mode) || !Number.isSafeInteger(before) || before < 1) {
    return Response.json({ message: "Consulta ao histórico inválida." }, { status: 400, headers });
  }
  const scope = await historyScope(request, mode, params.get("patientId") ?? "");
  if (!scope) {
    return Response.json({ message: "Acesso ao histórico indisponível." }, { status: 403, headers });
  }
  try {
    return Response.json(listCopilotAnswers(scope, before), { headers });
  } catch {
    return Response.json({ message: "Falha ao carregar o histórico." }, { status: 503, headers });
  }
}
