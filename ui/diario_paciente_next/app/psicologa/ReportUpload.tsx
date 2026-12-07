"use client";

import { useId, useState } from "react";
import type { ChangeEvent } from "react";
import type { UploadedReport } from "./types";
import styles from "./patient-management.module.css";

interface ReportUploadProps {
  reports: UploadedReport[];
  onUpload: (file: File) => void | Promise<void>;
  onRemove: (reportId: string) => void | Promise<void>;
  isLoading?: boolean;
  isUploading?: boolean;
  removingReportIds?: string[];
  serverError?: string;
}

const allowedExtensions = ["pdf", "doc", "docx", "txt"];
const maxUploadBytes = 50 * 1024 * 1024;

function formatDate(date: string) {
  const parsed = new Date(date);
  if (Number.isNaN(parsed.getTime())) return "Data indisponível";
  return new Intl.DateTimeFormat("pt-BR", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(parsed);
}

export default function ReportUpload({
  reports,
  onUpload,
  onRemove,
  isLoading = false,
  isUploading = false,
  removingReportIds = [],
  serverError = "",
}: ReportUploadProps) {
  const inputId = useId();
  const [error, setError] = useState("");
  const displayedError = error || serverError;

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file || isUploading) return;

    const extension = file.name.split(".").pop()?.toLocaleLowerCase("pt-BR");
    if (!extension || !allowedExtensions.includes(extension)) {
      setError("Escolha um arquivo PDF, DOC, DOCX ou TXT.");
      return;
    }
    if (file.size > maxUploadBytes) {
      setError("O arquivo deve ter no máximo 50 MB.");
      return;
    }

    setError("");
    void onUpload(file);
  }

  return (
    <section className={styles.card} aria-labelledby="reports-heading">
      <div className={styles.cardHeading}>
        <div>
          <p className={styles.eyebrow}>ARQUIVOS DO PACIENTE</p>
          <h2 id="reports-heading">Relatórios pós-consulta</h2>
        </div>
        <span className={styles.cardCount}>{reports.length}</span>
      </div>

      <div className={styles.uploadBox}>
        <span className={styles.uploadIcon} aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none">
            <path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M5 15.5v3h14v-3" />
          </svg>
        </span>
        <div className={styles.uploadCopy}>
          <strong>Adicione um relatório</strong>
          <span>PDF, DOC, DOCX ou TXT</span>
        </div>
        <input
          className={styles.fileInput}
          id={inputId}
          type="file"
          disabled={isUploading}
          accept=".pdf,.doc,.docx,.txt,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain"
          onChange={handleFileChange}
        />
        <label className={styles.secondaryButton} htmlFor={inputId}>
          {isUploading ? "Enviando…" : "Selecionar arquivo"}
        </label>
      </div>

      {displayedError && <p className={styles.formError} role="alert">{displayedError}</p>}
      <p className={styles.uploadDisclaimer}>
        O texto de PDFs com conteúdo selecionável pode ser buscado pelo Copiloto. O limite é 50 MB por arquivo.
      </p>

      {isLoading && reports.length === 0 ? (
        <p className={styles.emptyCard} role="status">Carregando relatórios do paciente…</p>
      ) : reports.length > 0 ? (
        <ul className={styles.reportList} aria-live="polite">
          {reports.map((report) => {
            const isRemoving = removingReportIds.includes(report.id);
            const isPending = report.status === "enviando";
            return (
              <li className={styles.reportItem} key={report.id}>
                <span className={styles.fileBadge} aria-hidden="true">
                  {report.fileName.split(".").pop()?.toUpperCase() ?? "DOC"}
                </span>
                <div className={styles.reportDetails}>
                  <strong title={report.fileName}>{report.fileName}</strong>
                  <time dateTime={report.uploadedAt}>Enviado em {formatDate(report.uploadedAt)}</time>
                  <div className={styles.progressLine}>
                    <progress
                      value={report.progress}
                      max={100}
                      aria-label={`Progresso do envio de ${report.fileName}: ${report.progress}%`}
                    />
                    <span>
                      {isRemoving
                        ? "Removendo…"
                        : report.status === "concluido"
                          ? `Concluído · ${report.progress}%`
                          : `Salvando… · ${report.progress}%`}
                    </span>
                  </div>
                </div>
                <button
                  className={styles.removeButton}
                  type="button"
                  disabled={isRemoving || isPending}
                  onClick={() => void onRemove(report.id)}
                  aria-label={`Remover o relatório ${report.fileName}`}
                >
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M5 7h14M10 11v6m4-6v6M7.5 7l.7 13h7.6l.7-13M9 7V4h6v3" />
                  </svg>
                </button>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className={styles.emptyCard}>Nenhum relatório enviado para este paciente.</p>
      )}
    </section>
  );
}
