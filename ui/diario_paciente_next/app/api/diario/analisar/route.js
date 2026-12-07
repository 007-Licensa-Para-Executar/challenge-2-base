import { integrationEnabled, localDemo, patientAlias } from "../../../lib/integrationDemo.js";
import { obterPacienteLogado } from "../../auth/_backend.js";
import { analisarRelatoComRedeNeural } from "../../../lib/emotionService.js";

export const runtime = "nodejs";

export async function POST(request) {
  const paciente = await obterPacienteLogado(request);
  if (!paciente) {
    return Response.json(
      { message: "Acesso não autorizado. Faça login para continuar." },
      { status: 401 },
    );
  }

  const protectedDemo = integrationEnabled();
  const headers = { "Cache-Control": "no-store" };
  if (protectedDemo && (!localDemo(request) || !patientAlias(paciente.email))) {
    return Response.json({ message: "Conta fora da demonstração local." }, { status: 403, headers });
  }

  const body = await request.json().catch(() => null);
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return Response.json(
      { message: "Corpo JSON inválido." },
      { status: 400 },
    );
  }
  if (body.text !== undefined && body.text !== null && typeof body.text !== "string") {
    return Response.json(
      { message: "O campo text deve ser uma string." },
      { status: 400 },
    );
  }

  const text = typeof body.text === "string" ? body.text : "";
  if (text.trim().length > 20_000) {
    return Response.json(
      { message: "O texto excede o limite de 20000 caracteres." },
      { status: 400 },
    );
  }

  if (protectedDemo) return Response.json({ primary_emotion: "neutro" }, { headers });

  try {
    const resultado = await analisarRelatoComRedeNeural(text);
    return Response.json(resultado);
  } catch {
    return Response.json(
      { message: "Erro ao processar análise emocional." },
      { status: 500 },
    );
  }
}
