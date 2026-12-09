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
  searchParams: Promise<{ secao?: string | string[] }>;
}) {
  const section = (await searchParams).secao;
  const initialSection = Array.isArray(section) ? section[0] : section;
  return <PatientManagement initialSection={initialSection} integrated={integrationEnabled()} hosted={hostedModeEnabled()} />;
}
