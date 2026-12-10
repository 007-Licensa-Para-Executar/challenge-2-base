import { readFile } from "node:fs/promises";
import path from "node:path";
import { randomUUID } from "node:crypto";
import { getHostedAccess, hostedModeEnabled } from "../../../lib/hostedAccess.js";
import { integrationEnabled, integrationPatient, integrationPatients, localDemo } from "../../../lib/integrationDemo.js";
import {
  createHostedPatient,
  linkHostedPatientPortalAccess,
  listarPacientesDoPortal,
  revokeHostedPatientPortalAccess,
} from "../../auth/_database.js";
import { DEMO_PATIENT_ID, getDemoPatientSummaries } from "../../../lib/demoPatient.js";
import { requirePsicologaAuth } from "../_auth.js";

export const runtime = "nodejs";

export async function GET(request) {
  const authError = await requirePsicologaAuth(request);
  if (authError) return authError;

  if (hostedModeEnabled()) {
    const access = await getHostedAccess(request);
    if (access instanceof Response) return access;
    return Response.json({
      patients: access.patientIds.map(integrationPatient).filter(Boolean),
    }, { headers: { "Cache-Control": "no-store" } });
  }

  if (integrationEnabled()) {
    return localDemo(request)
      ? Response.json({
          patients: [
            ...integrationPatients(),
            ...getDemoPatientSummaries()
              .filter((patient) => patient.id === DEMO_PATIENT_ID)
              .map((patient) => ({
                ...patient,
                address: "",
                age: null,
                treatmentDurationMonths: null,
                psychiatricTreatment: false,
              })),
          ],
        }, { headers: { "Cache-Control": "no-store" } })
      : Response.json({ message: "Demonstração local." }, { status: 403 });
  }
  try {
    const patients = listarPacientesDoPortal().map((p) => ({
      ...p,
      isDemo: false,
    }));
    if (
      process.env.DIARY_INTEGRATION_DEMO === "1" &&
      new URL(request.url).searchParams.get("includeDemo") === "true"
    ) {
      patients.push(
        ...getDemoPatientSummaries().map((patient) => ({
          ...patient,
          address: "",
          age: null,
          treatmentDurationMonths: null,
          psychiatricTreatment: false,
        })),
      );
    }
    return Response.json(
      { patients },
      { headers: { "Cache-Control": "no-store" } },
    );
  } catch (error) {
    console.error("Falha ao listar pacientes do portal:", error);
    return Response.json(
      { message: "Não foi possível carregar os cadastros do portal." },
      { status: 500, headers: { "Cache-Control": "no-store" } },
    );
  }
}

export async function POST(request) {
  if (!hostedModeEnabled()) {
    return Response.json({ message: "Gestão persistente indisponível." }, { status: 403, headers: { "Cache-Control": "no-store" } });
  }
  const authError = await requirePsicologaAuth(request);
  if (authError) return authError;
  const access = await getHostedAccess(request);
  if (access instanceof Response) return access;

  let payload;
  try {
    payload = await request.json();
  } catch {
    return Response.json({ message: "Solicitação inválida." }, { status: 400, headers: { "Cache-Control": "no-store" } });
  }
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return Response.json({ message: "Solicitação inválida." }, { status: 400, headers: { "Cache-Control": "no-store" } });
  }

  try {
    if (payload.action === "create") {
      const name = typeof payload.name === "string" ? payload.name.trim() : "";
      if (payload.synthetic !== true || !name || name.length > 200) {
        return Response.json({ message: "Informe um nome sintético válido." }, { status: 422, headers: { "Cache-Control": "no-store" } });
      }
      const patientId = await registerSyntheticIdentity(name);
      const patient = createHostedPatient({ id: patientId, name }, access.email);
      return Response.json({ patient }, { status: 201, headers: { "Cache-Control": "no-store" } });
    }

    if (payload.action === "link" || payload.action === "revoke") {
      if (typeof payload.patientId !== "string" || !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(payload.patientId)) {
        return Response.json({ message: "Identificador de paciente inválido." }, { status: 422, headers: { "Cache-Control": "no-store" } });
      }
      if (payload.action === "link") {
        const email = typeof payload.email === "string" ? payload.email.trim().toLowerCase() : "";
        if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
          return Response.json({ message: "Informe um e-mail válido para o acesso do paciente." }, { status: 422, headers: { "Cache-Control": "no-store" } });
        }
        const configuredUsers = JSON.parse(process.env.DIARY_HOSTED_ACCESS_USERS || "{}");
        if (Object.hasOwn(configuredUsers, email)) {
          return Response.json({ message: "E-mail reservado para uma identidade existente." }, { status: 409, headers: { "Cache-Control": "no-store" } });
        }
        const patient = linkHostedPatientPortalAccess(payload.patientId, email, access.email);
        if (!patient) return Response.json({ message: "Paciente não encontrado." }, { status: 404, headers: { "Cache-Control": "no-store" } });
        return Response.json({ patient, cloudflareAccessInviteSent: false }, { headers: { "Cache-Control": "no-store" } });
      }
      const removed = revokeHostedPatientPortalAccess(payload.patientId, access.email);
      return Response.json({ ok: true, portalAccessRevoked: removed }, { headers: { "Cache-Control": "no-store" } });
    }
  } catch (error) {
    if (error?.message?.includes("UNIQUE constraint failed: hosted_patients.email")) {
      return Response.json({ message: "E-mail já registrado." }, { status: 409, headers: { "Cache-Control": "no-store" } });
    }
    console.error("Falha na gestão de pacientes hospedados.");
    return Response.json({ message: "Não foi possível atualizar os pacientes." }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }

  return Response.json({ message: "Ação inválida." }, { status: 400, headers: { "Cache-Control": "no-store" } });
}

async function registerSyntheticIdentity(name) {
  const configuredTokenFile = process.env.DIARY_PRIVACY_TOKEN_FILE?.trim();
  const repositoryRoot = process.env.REPO_ROOT?.trim() || process.cwd();
  const analysisTokenFile = configuredTokenFile
    ? path.resolve(configuredTokenFile)
    : path.join(repositoryRoot, "data", "privacy", "analysis.token");
  const registrationToken = (await readFile(path.join(path.dirname(analysisTokenFile), "registration.token"), "utf8")).trim();
  if (!registrationToken) throw new Error("Privacy registration credential is unavailable");
  const response = await fetch("http://127.0.0.1:8001/v1/identity/patients", {
    method: "POST",
    headers: { Authorization: `Bearer ${registrationToken}`, "Content-Type": "application/json" },
    body: JSON.stringify({ patient_key: randomUUID(), display_name: name, synthetic: true }),
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) throw new Error("Privacy identity registration failed");
  const result = await response.json();
  if (typeof result.patient_id !== "string" || !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(result.patient_id)) {
    throw new Error("Privacy identity service returned an invalid identifier");
  }
  return result.patient_id;
}
