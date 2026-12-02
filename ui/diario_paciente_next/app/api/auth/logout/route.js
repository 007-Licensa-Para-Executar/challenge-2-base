import { encerrarSessao } from "../_backend.js";

export const runtime = "nodejs";

export async function POST(request) {
  const { cookie } = encerrarSessao(request);
  return Response.json(
    { ok: true, message: "Sessão encerrada com segurança." },
    { status: 200, headers: { "Set-Cookie": cookie, "Cache-Control": "no-store" } },
  );
}
