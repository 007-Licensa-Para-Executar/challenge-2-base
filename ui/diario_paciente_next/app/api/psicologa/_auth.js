import { createHash, timingSafeEqual } from "node:crypto";
import { getHostedAccess, hostedModeEnabled, hostedMutationOriginError } from "../../lib/hostedAccess.js";

const NO_STORE_HEADERS = { "Cache-Control": "no-store" };

function sha256Digest(value) {
  return createHash("sha256").update(String(value), "utf8").digest();
}

function extractProvidedToken(request) {
  const authHeader = request?.headers?.get?.("authorization") || "";
  const bearerMatch = authHeader.match(/^Bearer\s+(.+)$/i);
  if (bearerMatch?.[1]) return bearerMatch[1].trim();
  return (request?.headers?.get?.("x-psicologa-token") || "").trim();
}

export async function requirePsicologaAuth(request, { patientId } = {}) {
  if (hostedModeEnabled()) {
    const originError = hostedMutationOriginError(request);
    if (originError) return originError;
    const access = await getHostedAccess(request);
    if (access instanceof Response) return access;
    if (access.role !== "professional") {
      return Response.json({ message: "Acesso profissional requerido." }, { status: 403, headers: NO_STORE_HEADERS });
    }
    if (patientId && !access.patientIds.includes(String(patientId))) {
      return Response.json({ message: "Acesso a este paciente não autorizado." }, { status: 403, headers: NO_STORE_HEADERS });
    }
    return null;
  }

  if (process.env.REQUIRE_PSICOLOGA_AUTH !== "true") return null;
  const configuredToken = process.env.PSICOLOGA_ACCESS_TOKEN || "";
  if (!configuredToken) return Response.json({ message: "Acesso profissional indisponível: token não configurado no servidor." }, { status: 403, headers: NO_STORE_HEADERS });
  const providedToken = extractProvidedToken(request);
  if (!providedToken) return Response.json({ message: "Acesso profissional requerido." }, { status: 401, headers: NO_STORE_HEADERS });
  if (!timingSafeEqual(sha256Digest(providedToken), sha256Digest(configuredToken))) {
    return Response.json({ message: "Credencial profissional inválida." }, { status: 403, headers: NO_STORE_HEADERS });
  }
  return null;
}
