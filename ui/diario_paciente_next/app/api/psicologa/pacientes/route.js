import { getHostedAccess, hostedModeEnabled } from "../../../lib/hostedAccess.js";
import { integrationEnabled, integrationPatients, localDemo } from "../../../lib/integrationDemo.js";
import { listarPacientesDoPortal } from "../../auth/_database.js";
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
      patients: integrationPatients().filter((patient) => access.patientIds.includes(patient.id)),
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
