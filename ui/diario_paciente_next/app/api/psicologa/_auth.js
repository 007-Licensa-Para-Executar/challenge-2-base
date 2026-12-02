import { createHash, timingSafeEqual } from "node:crypto";

const NO_STORE_HEADERS = { "Cache-Control": "no-store" };

function sha256Digest(value) {
  return createHash("sha256").update(String(value), "utf8").digest();
}

function extractProvidedToken(request) {
  const authHeader = request?.headers?.get?.("authorization") || "";
  const bearerMatch = authHeader.match(/^Bearer\s+(.+)$/i);
  if (bearerMatch?.[1]) {
    return bearerMatch[1].trim();
  }

  const customHeader = request?.headers?.get?.("x-psicologa-token") || "";
  return customHeader.trim();
}

export function requirePsicologaAuth(request) {
  if (process.env.REQUIRE_PSICOLOGA_AUTH !== "true") {
    return null;
  }

  const configuredToken = process.env.PSICOLOGA_ACCESS_TOKEN || "";
  if (!configuredToken) {
    return Response.json(
      { message: "Acesso profissional indisponível: token não configurado no servidor." },
      { status: 403, headers: NO_STORE_HEADERS },
    );
  }

  const providedToken = extractProvidedToken(request);
  if (!providedToken) {
    return Response.json(
      { message: "Acesso profissional requerido." },
      { status: 401, headers: NO_STORE_HEADERS },
    );
  }

  const expectedDigest = sha256Digest(configuredToken);
  const providedDigest = sha256Digest(providedToken);
  if (!timingSafeEqual(providedDigest, expectedDigest)) {
    return Response.json(
      { message: "Credencial profissional inválida." },
      { status: 403, headers: NO_STORE_HEADERS },
    );
  }

  return null;
}
