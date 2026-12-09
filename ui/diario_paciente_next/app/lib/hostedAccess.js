import { createPublicKey, verify } from "node:crypto";
import { getHostedPatientByEmail, listHostedPatientIdsForClinician } from "../api/auth/_database.js";

const JWKS_TTL_MS = 5 * 60 * 1000;
let jwksCache = { expiresAt: 0, keys: null };

function hosted() {
  return process.env.DIARY_HOSTED_DEMO === "1";
}

function hostedError(message, status = 403) {
  return Response.json({ message }, { status, headers: { "Cache-Control": "no-store" } });
}

function teamIssuer() {
  const raw = process.env.CF_ACCESS_TEAM_DOMAIN?.trim();
  if (!raw) return null;
  const normalized = /^https?:\/\//i.test(raw) ? raw : `https://${raw}`;
  let parsed;
  try { parsed = new URL(normalized); } catch { return null; }
  if (parsed.protocol !== "https:" || parsed.username || parsed.password || parsed.pathname !== "/" || parsed.search || parsed.hash || !/^[a-z0-9-]+\.cloudflareaccess\.com$/i.test(parsed.hostname)) return null;
  return `https://${parsed.hostname.toLowerCase()}`;
}

async function loadKeys(issuer) {
  if (jwksCache.keys && jwksCache.expiresAt > Date.now()) return jwksCache.keys;
  const response = await fetch(`${issuer}/cdn-cgi/access/certs`, { cache: "no-store", redirect: "error", signal: AbortSignal.timeout(5000) });
  if (!response.ok) throw new Error("Unable to load Access signing keys");
  const body = await response.json();
  if (!Array.isArray(body.keys)) throw new Error("Invalid Access signing keys");
  jwksCache = { keys: body.keys, expiresAt: Date.now() + JWKS_TTL_MS };
  return body.keys;
}

function decodeSegment(value) {
  return JSON.parse(Buffer.from(value, "base64url").toString("utf8"));
}

export async function verifyCloudflareAccessJwt(token) {
  const issuer = teamIssuer();
  const audience = process.env.CF_ACCESS_AUD?.trim();
  if (!issuer || !audience) throw new Error("Cloudflare Access is not configured");
  const parts = String(token).split(".");
  if (parts.length !== 3) throw new Error("Malformed Access token");
  const [encodedHeader, encodedPayload, encodedSignature] = parts;
  const header = decodeSegment(encodedHeader);
  const payload = decodeSegment(encodedPayload);
  if (header.alg !== "RS256" || typeof header.kid !== "string") throw new Error("Unsupported Access token");
  if (payload.iss !== issuer || !Array.isArray(payload.aud) || !payload.aud.includes(audience)) {
    throw new Error("Invalid Access token issuer or audience");
  }
  const now = Math.floor(Date.now() / 1000);
  if (!Number.isFinite(payload.exp) || payload.exp <= now || (payload.nbf != null && payload.nbf > now)) {
    throw new Error("Expired or inactive Access token");
  }
  let key = (await loadKeys(issuer)).find((candidate) => candidate.kid === header.kid && candidate.kty === "RSA");
  if (!key) {
    jwksCache = { expiresAt: 0, keys: null };
    key = (await loadKeys(issuer)).find((candidate) => candidate.kid === header.kid && candidate.kty === "RSA");
  }
  if (!key || !verify("RSA-SHA256", Buffer.from(`${encodedHeader}.${encodedPayload}`), createPublicKey({ key, format: "jwk" }), Buffer.from(encodedSignature, "base64url"))) {
    throw new Error("Invalid Access token signature");
  }
  if (typeof payload.email !== "string" || !payload.email.trim()) throw new Error("Access identity has no email");
  return { email: payload.email.trim().toLowerCase(), claims: payload };
}

export async function getHostedAccess(request) {
  if (!hosted()) return null;
  const token = request?.headers?.get?.("cf-access-jwt-assertion") || "";
  if (!token) return hostedError("Acesso Cloudflare Access requerido.", 401);
  try {
    const identity = await verifyCloudflareAccessJwt(token);
    const raw = process.env.DIARY_HOSTED_ACCESS_USERS;
    const users = JSON.parse(raw || "{}");
    const access = Object.hasOwn(users, identity.email) ? users[identity.email] : null;
    const registeredPatient = getHostedPatientByEmail(identity.email);
    if (access?.role === "professional" && Array.isArray(access.patientIds) && !registeredPatient) {
      const assigned = listHostedPatientIdsForClinician(identity.email);
      return { ...identity, role: "professional", patientIds: [...new Set([
        ...access.patientIds.filter((id) => typeof id === "string"), ...assigned,
      ])] };
    }
    if (access?.role === "patient" && Array.isArray(access.patientIds) && !registeredPatient) {
      return { ...identity, role: "patient", patientIds: access.patientIds.filter((id) => typeof id === "string") };
    }
    if (registeredPatient && !access) {
      return { ...identity, role: "patient", patientIds: [registeredPatient.id] };
    }
    if (!access || !["professional", "patient"].includes(access.role) || !Array.isArray(access.patientIds)) {
      return hostedError("Identidade sem acesso configurado.");
    }
    return hostedError("Identidade profissional e paciente conflitante.");
  } catch {
    return hostedError("Identidade Cloudflare Access inválida ou não configurada.");
  }
}

export function checkHostedOrigin(request) {
  if (!hosted()) return null;
  const origin = request?.headers?.get?.("origin");
  const host = request?.headers?.get?.("host");
  if (!origin || !host) return hostedError("Origem da solicitação inválida.", 403);
  try {
    const parsed = new URL(origin);
    if (parsed.host !== host || !["https:", "http:"].includes(parsed.protocol)) return hostedError("Origem da solicitação inválida.", 403);
    return null;
  } catch {
    return hostedError("Origem da solicitação inválida.", 403);
  }
}

export function hostedMutationOriginError(request) {
  if (!hosted()) return null;
  const method = String(request?.method || "GET").toUpperCase();
  return ["GET", "HEAD", "OPTIONS"].includes(method) ? null : checkHostedOrigin(request);
}

export function hostedModeEnabled() {
  return hosted();
}
