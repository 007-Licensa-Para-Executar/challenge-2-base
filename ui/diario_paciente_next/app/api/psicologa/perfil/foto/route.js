import { getPsychologistProfilePhoto } from "../../../auth/_database.js";
import { requirePsicologaAuth } from "../../_auth.js";

export const runtime = "nodejs";

export async function GET(request) {
  const authError = await requirePsicologaAuth(request);
  if (authError) return authError;

  try {
    const photo = getPsychologistProfilePhoto();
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
    console.error("Falha ao carregar foto da psicóloga:", error);
    return Response.json(
      { message: "Não foi possível carregar a foto da psicóloga." },
      { status: 500, headers: { "Cache-Control": "no-store" } },
    );
  }
}
