"use client";

import { useState, type FormEvent } from "react";
import type { PortalPatient } from "./types";
import styles from "./patient-management.module.css";

type Action = "create" | "link" | "revoke";

export default function HostedPatientAccess({
  patient,
  onChange,
}: {
  patient: PortalPatient | null;
  onChange: (patientId?: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>, action: Action) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const email = String(fields.get("email") ?? "").trim();
    const body = action === "create"
      ? { action, name: String(fields.get("name") ?? "").trim(), synthetic: true }
      : { action, patientId: patient?.id, ...(action === "link" ? { email } : {}) };

    setBusy(true);
    setMessage("");
    setError("");
    try {
      const response = await fetch("/api/psicologa/pacientes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.message || "Não foi possível salvar o acesso.");
      if (action === "create") form.reset();
      setMessage(action === "create" ? "Paciente cadastrado."
        : action === "revoke" ? "Acesso ao portal revogado."
        : "E-mail vinculado. A conta também precisa estar autorizada no Cloudflare Access.");
      onChange(data.patient?.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível salvar o acesso.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={`${styles.card} ${styles.hostedPatientAccess}`} aria-label="Cadastro e acesso ao portal">
      <details>
        <summary>Novo paciente</summary>
        <form onSubmit={(event) => void submit(event, "create")}>
          <label>Nome <input name="name" maxLength={120} required /></label>
          <button type="submit" className={styles.secondaryButton} disabled={busy}>Cadastrar paciente</button>
        </form>
      </details>

      {patient && !patient.id.startsWith("patient_") && (
        <details>
          <summary>Acesso ao portal de {patient.fullName}</summary>
          <form key={patient.id} onSubmit={(event) => void submit(event, "link")}>
            <label>E-mail do portal <input name="email" type="email" maxLength={254} defaultValue={patient.email} required /></label>
            <button type="submit" className={styles.secondaryButton} disabled={busy}>Vincular acesso</button>
          </form>
          {patient.email && (
            <form onSubmit={(event) => void submit(event, "revoke")}>
              <button type="submit" className={styles.secondaryButton} disabled={busy}>Revogar acesso</button>
            </form>
          )}
        </details>
      )}
      {message && <p role="status">{message}</p>}
      {error && <p className={styles.formError} role="alert">{error}</p>}
    </section>
  );
}
