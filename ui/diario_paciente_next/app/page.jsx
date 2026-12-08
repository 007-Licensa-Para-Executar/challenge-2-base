import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { getHostedAccess, hostedModeEnabled } from "./lib/hostedAccess.js";
import { integrationPatient } from "./lib/integrationDemo.js";
import Link from "next/link";
import AuthForm from "./AuthForm";
import AuthShell from "./AuthShell";

export const dynamic = "force-dynamic";

// Login: desktop usa dois painéis; no iPhone e Android o cabeçalho fica acima do formulário rolável.
export default async function LoginPage() {
  if (hostedModeEnabled()) {
    const access = await getHostedAccess({ headers: await headers() });
    if (access?.role === "professional") redirect("/psicologa");
    if (access?.role === "patient" && access.patientIds.length === 1 && integrationPatient(access.patientIds[0])) redirect("/diario");
    return <p>Convite sem um paciente vinculado. Entre em contato com a equipe.</p>;
  }
  return (
    <AuthShell
      eyebrow="BOM TER VOCÊ POR AQUI"
      title="Acesse seu diário"
      description="Entre para continuar seu momento de cuidado e reflexão."
      footer={
        <>
          <p>
            Ainda não tem acesso? <Link href="/cadastro">Cadastre-se</Link>
          </p>
          <p style={{ marginTop: "6px", fontSize: "12px" }}>
            <Link href="/psicologa">Área Profissional · Painel da Psicóloga</Link>
          </p>
        </>
      }
    >
      <AuthForm mode="login" />
    </AuthShell>
  );
}
