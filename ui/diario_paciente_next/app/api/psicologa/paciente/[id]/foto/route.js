import { getPatientProfilePhoto } from "../../../../auth/_database.js";
import { hostedModeEnabled } from "../../../../../lib/hostedAccess.js";
import { requirePsicologaAuth } from "../../../_auth.js";

export const runtime = "nodejs";

export async function GET(request, context) {
  const { id } = await context.params;
  const authError = await requirePsicologaAuth(request, { patientId: id });
  if (authError) return authError;
  if (hostedModeEnabled()) {
    return new Response(null, { status: 404, headers: { "Cache-Control": "no-store" } });
  }

  try {
    const photo = getPatientProfilePhoto(id);
    if (!photo) {
      return new Response(null, { status: 404, headers: { "Cache-Control": "no-store" } });
    }

    return new Response(photo.data, {
      headers: {
        "Content-Type": photo.mimeType,
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch (error) {
    console.error("Falha ao carregar a foto do paciente:", error);
    return Response.json(
      { message: "Não foi possível carregar a foto do paciente." },
      { status: 500, headers: { "Cache-Control": "no-store" } },
    );
  }
}
