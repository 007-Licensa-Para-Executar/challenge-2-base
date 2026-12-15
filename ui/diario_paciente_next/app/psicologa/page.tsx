import { integrationEnabled } from "../lib/integrationDemo.js";
import { hostedModeEnabled } from "../lib/hostedAccess.js";
import PatientManagement from "./PatientManagement";

export const metadata = {
  title: "Painel profissional | Meu Diário",
  description: "Gestão de pacientes, exploração da Roda, relatórios e nuvem de palavras.",
};

// A página fica no servidor; a interação da lista e dos painéis roda no cliente.
export default async function PsychologistPage({
  searchParams,
}: {
  searchParams: Promise<{ secao?: string | string[]; paciente?: string | string[] }>;
}) {
  const params = await searchParams;
  const section = params.secao;
  const patient = params.paciente;
  const initialSection = Array.isArray(section) ? section[0] : section;
  const initialPatientId = Array.isArray(patient) ? patient[0] : patient;
  return (
    <PatientManagement
      initialSection={initialSection}
      initialPatientId={initialPatientId}
      integrated={integrationEnabled()}
      hosted={hostedModeEnabled()}
    />
  );
}
