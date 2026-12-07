import { NextResponse } from "next/server";
import { runOrchestratorCli } from "../../../lib/dashboardBridge.js";
import { DEMO_PATIENT_ID, getDemoPatientEntries } from "../../../lib/demoPatient.js";
import { requirePsicologaAuth } from "../_auth.js";

export const runtime = "nodejs";

const noStore = { "Cache-Control": "no-store" };

function isDemoEnabled() {
  return (
    (process.env.NODE_ENV !== "production" || process.env.DIARY_HOSTED_DEMO === "1") &&
    process.env.REQUIRE_PSICOLOGA_AUTH !== "true" &&
    process.env.DIARY_INTEGRATION_DEMO === "1"
  );
}

function parseDays(value) {
  if (value === "all" || value === undefined || value === null || value === "") {
    return "all";
  }
  const days = Number(value);
  return Number.isInteger(days) && [7, 14, 30].includes(days) ? days : null;
}

function entriesInPeriod(days, includeText = false) {
  const entries = getDemoPatientEntries();
  const cutoff = days === "all" ? null : Date.now() - days * 86400000;
  return entries
    .filter((entry) => cutoff === null || Number(entry.created_at) >= cutoff)
    .map((entry) => ({
      id: entry.id,
      recorded_at: new Date(Number(entry.created_at)).toISOString(),
      ...(includeText ? { text: entry.text } : {}),
    }));
}

function rejectUnavailable() {
  return NextResponse.json(
    { message: "A integração protegida está disponível somente na demonstração local sintética." },
    { status: 404, headers: noStore },
  );
}

export async function GET(request) {
  if (!isDemoEnabled()) return rejectUnavailable();

  const url = new URL(request.url);
  const patientId = url.searchParams.get("patientId");
  const authError = await requirePsicologaAuth(request, { patientId });
  if (authError) return authError;
  const days = parseDays(url.searchParams.get("days"));
  if (patientId !== DEMO_PATIENT_ID || days === null) {
    return NextResponse.json({ message: "Paciente ou período inválido." }, { status: 400, headers: noStore });
  }

  try {
    const result = await runOrchestratorCli(
      "list",
      {
        patient_key: "patient_clara",
        entries: entriesInPeriod(days),
      },
      45000,
    );
    return NextResponse.json(result, { headers: noStore });
  } catch (error) {
    console.error("Falha ao carregar análises protegidas:", error);
    return NextResponse.json(
      { message: "Não foi possível carregar as análises protegidas." },
      { status: 503, headers: noStore },
    );
  }
}

export async function POST(request) {
  if (!isDemoEnabled()) return rejectUnavailable();

  let body;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json(
      { message: "Corpo JSON inválido." },
      { status: 400, headers: noStore },
    );
  }

  try {
    const days = parseDays(body?.days);
    const authError = await requirePsicologaAuth(request, { patientId: body?.patientId });
    if (authError) return authError;
    if (
      body?.patientId !== DEMO_PATIENT_ID ||
      days === null ||
      body?.extract !== true ||
      typeof body?.sourceEntryId !== "string"
    ) {
      return NextResponse.json({ message: "Solicitação de análise inválida." }, { status: 400, headers: noStore });
    }
    const entries = entriesInPeriod(days, true).filter((entry) => entry.id === body.sourceEntryId);
    if (entries.length !== 1) {
      return NextResponse.json({ message: "Relato sintético não encontrado no período." }, { status: 400, headers: noStore });
    }

    const result = await runOrchestratorCli(
      "process",
      {
        patient_key: "patient_clara",
        extract: true,
        entries,
      },
      120000,
    );
    return NextResponse.json(result, { headers: noStore });
  } catch (error) {
    console.error("Falha ao processar análises sintéticas:", error);
    return NextResponse.json(
      { message: "Não foi possível processar as análises. Verifique a API de privacidade, o modelo local e os artefatos de classificação." },
      { status: 503, headers: noStore },
    );
  }
}
