import { runIntegration } from "../../../lib/dashboardBridge.js";
import { integrationEnabled, localDemo } from "../../../lib/integrationDemo.js";
import { literatureHttpResult, literatureRequest, runLiteratureSearch } from "../../../lib/literatureBridge.js";
import { requirePsicologaAuth } from "../_auth.js";

export const runtime = "nodejs";

const headers = { "Cache-Control": "no-store" };

export async function POST(request) {
  if (
    (process.env.DIARY_HOSTED_DEMO !== "1" &&
      (process.env.NODE_ENV === "production" || process.env.REQUIRE_PSICOLOGA_AUTH === "true")) ||
    !localDemo(request)
  ) {
    return Response.json({ message: "Acesso profissional requerido." }, { status: 403, headers });
  }
  const authError = await requirePsicologaAuth(request);
  if (authError) return authError;

  const payload = await request.json().catch(() => null);
  if (integrationEnabled()) {
    const question = typeof payload?.question === "string" ? payload.question.trim() : "";
    if (!question || [...question].length > 2000 || Object.keys(payload).length !== 1) {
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

  if (payload && Object.hasOwn(payload, "question")) {
    return Response.json({ message: "Ative a demonstração integrada para consultar a literatura." }, {
      status: 503, headers,
    });
  }
  const blocked = literatureRequest(payload);
  if (blocked) return Response.json(blocked.body, { status: blocked.status, headers });

  try {
    const result = await runLiteratureSearch({
      query: payload.query,
      top_k: payload.top_k ?? 5,
    });
    const httpResult = literatureHttpResult(result);
    return Response.json(httpResult.body, { status: httpResult.status, headers });
  } catch {
    console.error("Falha na consulta científica.");
    return Response.json({ message: "Falha ao consultar a literatura." }, { status: 500, headers });
  }
}
