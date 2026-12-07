import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { listarDiarios, obterPacienteLogado } from "../api/auth/_backend";
import { getPatientProfile } from "../api/auth/_database";
import { integrationEnabled, localDemo, patientAlias } from "../lib/integrationDemo.js";
import { INTEGRATION_DIARY_LIMIT, legacyDiaryEntry, listProtectedDiaries } from "../lib/patientDiary.js";
import DiaryWorkspace from "./DiaryWorkspace";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Meu Diário | Registro de Emoções Divertidamente",
  description: "Espaço de cuidado e reflexão emocional para pacientes.",
};

export default async function DiarioPage() {
  const request = { headers: await headers() };
  const patient = await obterPacienteLogado(request);
  if (!patient) redirect("/");

  const protectedDemo = integrationEnabled();
  const alias = protectedDemo ? patientAlias(patient.email) : null;
  if (protectedDemo && (!localDemo(request) || !alias)) redirect("/");

  const profile = getPatientProfile(patient.id);
  const plainPatient = {
    id: String(patient.id),
    name: String(patient.name),
    email: String(patient.email),
    photoUrl: profile?.photoUrl || null,
  };

  let entries = [];
  let historyUnavailable = false;
  if (protectedDemo) {
    try {
      entries = await listProtectedDiaries(alias, plainPatient.id);
    } catch {
      historyUnavailable = true;
    }
  } else {
    entries = listarDiarios(plainPatient.id).map(legacyDiaryEntry);
  }

  return (
    <DiaryWorkspace
      key={plainPatient.id}
      initialPaciente={plainPatient}
      initialRelatos={entries}
      protectedDemo={protectedDemo}
      diaryLimit={protectedDemo ? INTEGRATION_DIARY_LIMIT : 20000}
      historyUnavailable={historyUnavailable}
    />
  );
}
