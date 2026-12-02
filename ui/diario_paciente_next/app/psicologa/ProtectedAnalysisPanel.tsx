"use client";

import { useEffect, useState } from "react";
import type { AnalysisPeriod, SelectedEvidence } from "./patientChatService";
import styles from "./patient-management.module.css";

interface AnalysisEvidence {
  quote_text: string;
  start_char: number;
  end_char: number;
  audio_start_sec?: number | null;
  audio_end_sec?: number | null;
}

interface AnalysisSubtopic {
  nome: string;
  descricao: string;
  evidencias: AnalysisEvidence[];
}

interface AnalysisOutput {
  entry_id: string;
  macro_tema_validado: string;
  subtemas: AnalysisSubtopic[];
}

interface ProtectedRecord {
  source_entry_id: string;
  record_id?: string;
  recorded_at?: string;
  representation_id?: string;
  status: "ready" | "pending" | "blocked";
  code: string;
  analysis?: AnalysisOutput;
}

interface PanelPayload {
  status: "ok";
  records: ProtectedRecord[];
  pending: number;
}

interface ProtectedAnalysisPanelProps {
  patientId: string;
  days: AnalysisPeriod;
  onDaysChange: (days: AnalysisPeriod) => void;
  onAskAboutEvidence: (question: string, evidence: SelectedEvidence) => void;
}

function isAnalysisOutput(value: unknown): value is AnalysisOutput {
  if (typeof value !== "object" || value === null) return false;
  const analysis = value as Record<string, unknown>;
  return (
    typeof analysis.entry_id === "string" &&
    typeof analysis.macro_tema_validado === "string" &&
    Array.isArray(analysis.subtemas) &&
    analysis.subtemas.every((item) => {
      if (typeof item !== "object" || item === null) return false;
      const subtopic = item as Record<string, unknown>;
      return (
        typeof subtopic.nome === "string" &&
        typeof subtopic.descricao === "string" &&
        Array.isArray(subtopic.evidencias) &&
        subtopic.evidencias.every((evidence) => {
          if (typeof evidence !== "object" || evidence === null) return false;
          const span = evidence as Record<string, unknown>;
          return (
            typeof span.quote_text === "string" &&
            typeof span.start_char === "number" &&
            typeof span.end_char === "number"
          );
        })
      );
    })
  );
}

function isPanelPayload(value: unknown): value is PanelPayload {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  return (
    record.status === "ok" &&
    Array.isArray(record.records) &&
    typeof record.pending === "number" &&
    record.records.every((item) => {
      if (typeof item !== "object" || item === null) return false;
      const entry = item as Record<string, unknown>;
      return (
        typeof entry.source_entry_id === "string" &&
        ["ready", "pending", "blocked"].includes(String(entry.status)) &&
        typeof entry.code === "string" &&
        (entry.record_id === undefined || typeof entry.record_id === "string") &&
        (entry.representation_id === undefined ||
          typeof entry.representation_id === "string") &&
        (entry.analysis === undefined || isAnalysisOutput(entry.analysis))
      );
    })
  );
}

export default function ProtectedAnalysisPanel({
  patientId,
  days,
  onDaysChange,
  onAskAboutEvidence,
}: ProtectedAnalysisPanelProps) {
  const [data, setData] = useState<PanelPayload | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [processingId, setProcessingId] = useState("");
  const [error, setError] = useState("");

  async function load(signal?: AbortSignal) {
    setIsLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({
        patientId,
        days: String(days),
      });
      const response = await fetch(`/api/psicologa/protected-analysis?${params}`, {
        cache: "no-store",
        signal,
      });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(
          typeof payload === "object" && payload !== null && "message" in payload
            ? String(payload.message)
            : "Não foi possível carregar as análises protegidas.",
        );
      }
      if (!isPanelPayload(payload)) throw new Error("A resposta das análises está inválida.");
      setData(payload);
    } catch (caughtError) {
      if (caughtError instanceof DOMException && caughtError.name === "AbortError") return;
      setData(null);
      setError(
        caughtError instanceof Error
          ? caughtError.message
          : "Não foi possível carregar as análises protegidas.",
      );
    } finally {
      setIsLoading(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [patientId, days]);

  async function processEntry(sourceEntryId: string) {
    setProcessingId(sourceEntryId);
    setError("");
    try {
      const response = await fetch("/api/psicologa/protected-analysis", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({
          patientId,
          days,
          sourceEntryId,
          extract: true,
        }),
      });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(
          typeof payload === "object" && payload !== null && "message" in payload
            ? String(payload.message)
            : "Não foi possível processar este relato.",
        );
      }
      if (!isPanelPayload(payload)) throw new Error("A resposta do processamento está inválida.");
      await load();
    } catch (caughtError) {
      setError(
        caughtError instanceof Error
          ? caughtError.message
          : "Não foi possível processar este relato.",
      );
    } finally {
      setProcessingId("");
    }
  }

  return (
    <section className={`${styles.card} ${styles.protectedAnalysis}`} aria-labelledby="protected-analysis-title">
      <div className={styles.protectedAnalysisHeader}>
        <div>
          <p className={styles.eyebrow}>DEMONSTRAÇÃO SINTÉTICA · BASE PROTEGIDA</p>
          <h2 id="protected-analysis-title">Registros e evidências do diário</h2>
          <p>Somente representações tratadas e análises validadas aparecem aqui.</p>
        </div>
        <label className={styles.protectedPeriod}>
          Período
          <select
            value={days}
            onChange={(event) => {
              const value = event.currentTarget.value;
              onDaysChange(value === "all" ? "all" : Number(value) as 7 | 14 | 30);
            }}
          >
            <option value="all">Todo o histórico</option>
            <option value="7">Últimos 7 dias</option>
            <option value="14">Últimos 14 dias</option>
            <option value="30">Últimos 30 dias</option>
          </select>
        </label>
      </div>

      {data ? (
        <p className={styles.protectedPending} role="status">
          {data.pending} {data.pending === 1 ? "relato pendente" : "relatos pendentes"} no período.
        </p>
      ) : null}
      {error ? <p className={styles.patientChatError} role="alert">{error}</p> : null}
      {isLoading ? <p role="status">Carregando análises protegidas…</p> : null}

      {!isLoading && data?.records.length === 0 ? (
        <p>Nenhum relato sintético no período selecionado.</p>
      ) : null}

      <div className={styles.protectedRecordList}>
        {data?.records.map((record) => (
          <article className={styles.protectedRecord} key={record.source_entry_id}>
            <header>
              <div>
                <h3>{record.analysis?.macro_tema_validado ?? "Relato ainda sem classificação"}</h3>
                <p>
                  {record.recorded_at
                    ? new Intl.DateTimeFormat("pt-BR", {
                        dateStyle: "medium",
                        timeStyle: "short",
                      }).format(new Date(record.recorded_at))
                    : `Entrada ${record.source_entry_id.slice(-4)}`}
                </p>
              </div>
              {record.status === "pending" ? (
                <button
                  type="button"
                  className={styles.secondaryButton}
                  disabled={Boolean(processingId)}
                  onClick={() => void processEntry(record.source_entry_id)}
                >
                  {processingId === record.source_entry_id ? "Processando…" : "Processar relato"}
                </button>
              ) : null}
            </header>

            {record.status === "blocked" ? (
              <p role="status">Relato fora do catálogo sintético permitido.</p>
            ) : null}
            {record.analysis?.subtemas.map((subtopic) => (
              <div className={styles.protectedSubtopic} key={`${record.source_entry_id}-${subtopic.nome}`}>
                <strong>{subtopic.nome}</strong>
                {subtopic.descricao ? <p>{subtopic.descricao}</p> : null}
                <ul>
                  {subtopic.evidencias.map((evidence) => (
                    <li key={`${evidence.start_char}-${evidence.end_char}-${evidence.quote_text}`}>
                      <blockquote>{evidence.quote_text}</blockquote>
                      <button
                        type="button"
                        className={styles.protectedEvidenceButton}
                        onClick={() =>
                          onAskAboutEvidence(
                            `O que este trecho registra? "${evidence.quote_text}"`,
                            {
                              record_id: record.record_id ?? "",
                              entry_id: record.analysis?.entry_id ?? "",
                              representation_id: record.representation_id ?? "",
                              quote: evidence.quote_text,
                              start_char: evidence.start_char,
                              end_char: evidence.end_char,
                            },
                          )
                        }
                        disabled={!record.record_id || !record.representation_id || !record.analysis?.entry_id}
                      >
                        Perguntar sobre este trecho
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </article>
        ))}
      </div>
    </section>
  );
}
