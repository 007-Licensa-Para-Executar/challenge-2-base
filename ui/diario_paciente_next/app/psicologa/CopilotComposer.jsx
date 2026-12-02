"use client";

import { useEffect, useRef, useState } from "react";
import styles from "./impactbench.module.css";

function formatDate(raw) {
  const date = new Date(Number(raw) || raw);
  if (Number.isNaN(date.getTime())) return "Data indisponível";
  return new Intl.DateTimeFormat("pt-BR", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export default function CopilotComposer({ patient, days, compact = false, promptSeed }) {
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState("extractive");
  const [selectedEvidence, setSelectedEvidence] = useState(null);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const requestRef = useRef(null);
  const sequenceRef = useRef(0);
  const contextKey = `${patient?.id || ""}:${days}`;
  const suggestions = patient?.id === "demo-bruno-henrique-almeida-lima"
    ? ["Em quais relatos Bruno descreve uma pausa entre reuniões?"]
    : patient?.id === "demo-clara-mendes"
      ? [
          "Quais relatos de Clara mencionam cobrança de metas ou cansaço no trabalho?",
          "Que relato de Clara descreve acolhimento em uma conversa familiar?",
        ]
      : [];

  useEffect(() => {
    sequenceRef.current += 1;
    requestRef.current?.abort();
    requestRef.current = null;
    setLoading(false);
    setResult(null);
    setError("");
    setQuestion("");
    setSelectedEvidence(null);
    setMode("extractive");
    return () => {
      sequenceRef.current += 1;
      requestRef.current?.abort();
    };
  }, [contextKey]);

  useEffect(() => {
    if (!promptSeed) return;
    setQuestion(promptSeed.question);
    setSelectedEvidence(promptSeed.evidence);
    setMode("extractive");
    setResult(null);
    setError("");
  }, [promptSeed]);

  function cancelRequest() {
    sequenceRef.current += 1;
    requestRef.current?.abort();
    requestRef.current = null;
    setLoading(false);
  }

  async function submitRag(value = question) {
    const q = value.trim();
    if (!q || !patient?.id || loading) return;
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    const sequence = ++sequenceRef.current;
    setQuestion(q);
    setLoading(true);
    setError("");
    setResult(null);

    try {
      const response = await fetch("/api/psicologa/rag", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          patientId: patient.id,
          question: q,
          days,
          generationMode: mode,
          ...(selectedEvidence ? { selectedEvidence } : {}),
        }),
        signal: controller.signal,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.message || "Falha ao consultar o Copiloto RAG.");
      if (sequence === sequenceRef.current && !controller.signal.aborted) setResult(data);
    } catch (err) {
      if (err.name !== "AbortError" && sequence === sequenceRef.current) {
        setError(err.message || "Falha ao consultar o Copiloto RAG.");
      }
    } finally {
      if (sequence === sequenceRef.current) {
        requestRef.current = null;
        setLoading(false);
      }
    }
  }

  return (
    <section className={`${styles.secCard} ${styles.copilotComposer} ${compact ? styles.copilotComposerCompact : ""}`} aria-label="Copiloto clínico somente leitura">
      <div className={styles.secCardHead}>
        <div>
          <span className={styles.provenanceTag}>COPILOTO RAG CLÍNICO · CITAÇÕES LITERAIS</span>
          <h2>Consulte os relatos de {patient?.name || "paciente"}</h2>
        </div>
        <label className={styles.modeSelectWrap}>
          Modo:
          <select
            value={mode}
            onChange={(event) => setMode(event.target.value)}
            disabled={loading || Boolean(selectedEvidence)}
          >
            <option value="extractive">Extrativo (BM25)</option>
            <option value="ollama">Síntese LLM local (Ollama)</option>
          </select>
        </label>
      </div>

      <p className={styles.mutedText}>
        Respostas fundamentadas em registros do paciente no período ativo, com trechos de origem. Apoio à consulta; não emite diagnóstico.
      </p>

      {suggestions.length > 0 && (
        <div className={styles.ragQuickChips}>
          {suggestions.map((suggestion) => (
            <button key={suggestion} type="button" disabled={loading || !patient?.id} onClick={() => void submitRag(suggestion)}>
              {suggestion}
            </button>
          ))}
        </div>
      )}

      <form className={styles.ragFormLarge} onSubmit={(event) => { event.preventDefault(); void submitRag(); }}>
        <input
          type="text"
          aria-label="Pergunta sobre os relatos do paciente"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="Pergunte sobre a trajetória do paciente..."
          disabled={!patient?.id}
        />
        <button type="submit" disabled={loading || !question.trim() || !patient?.id}>
          {loading ? "Consultando…" : "Consultar histórico"}
        </button>
        {loading && <button type="button" className={styles.ragCancelButton} onClick={cancelRequest}>Cancelar</button>}
      </form>

      {error && <p className={styles.ragErr} role="alert">{error}</p>}
      {result && (
        <div className={styles.ragFullResult} aria-live="polite">
          <div className={styles.ragResultMeta}>
            <span className={styles.macroPill}>
              Status: {result.status === "ok" ? "Fundamentado" : result.status === "insufficient_evidence" ? "Evidência insuficiente" : result.status || "Indisponível"}
            </span>
            <span>Registros elegíveis: {result.eligible_records ?? 0}</span>
            <span>Modo: {result.generation_mode}</span>
            <span>Período: {days === "all" ? "Todo o histórico" : `Últimos ${days} dias`}</span>
          </div>
          <div className={styles.ragAnswerBanner}>
            <strong>Síntese fundamentada</strong>
            <p>{result.answer}</p>
          </div>
          {result.evidence?.length > 0 && (
            <div className={styles.ragEvidenceCards}>
              {result.evidence.map((evidence, index) => (
                <article key={evidence.chunk_id || `${evidence.recorded_at}-${index}`} className={styles.ragEvCard}>
                  <blockquote>“{evidence.quote}”</blockquote>
                  <footer>
                    <span>{evidence.source_title || "Relato do diário"}</span>
                    <time>{formatDate(evidence.recorded_at)}</time>
                    {Number.isFinite(Number(evidence.score)) && <span>Relevância {Number(evidence.score).toFixed(2)}</span>}
                  </footer>
                </article>
              ))}
            </div>
          )}
          {result.status !== "ok" && !result.evidence?.length && <p className={styles.mutedText}>Nenhuma citação disponível para este resultado.</p>}
        </div>
      )}
    </section>
  );
}
