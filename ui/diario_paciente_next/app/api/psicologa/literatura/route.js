import { runIntegration } from "../../../lib/dashboardBridge.js";
import { integrationEnabled, localDemo } from "../../../lib/integrationDemo.js";

export const runtime = "nodejs";

const headers = { "Cache-Control": "no-store" };

export async function POST(request) {
  if (
    process.env.NODE_ENV === "production" ||
    process.env.REQUIRE_PSICOLOGA_AUTH === "true" ||
    !localDemo(request)
  ) {
    return Response.json({ message: "Acesso profissional requerido." }, { status: 403, headers });
  }
  if (!integrationEnabled()) {
    return Response.json({ message: "Ative a demonstração integrada para consultar a literatura." }, {
      status: 503, headers,
    });
  }

  const body = await request.json().catch(() => null);
  const question = typeof body?.question === "string" ? body.question.trim() : "";
  if (!question || question.length > 2000 || Object.keys(body).length !== 1) {
    return Response.json({ message: "Informe somente uma pergunta temática de até 2.000 caracteres." }, {
      status: 400, headers,
    });
  }

  try {
    const result = await runIntegration("literature", { question });
    return Response.json(result, { headers });
  } catch {
    return Response.json({ message: "A consulta à literatura está temporariamente indisponível." }, {
      status: 503, headers,
    });
  }
}
