"use client";

import { useEffect, useState } from "react";
import styles from "./impactbench.module.css";

const dateTime = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });

export default function SavedAnswers({ mode, patientId, latestResult, renderAnswer }) {
  const [open, setOpen] = useState(false);
  const [before, setBefore] = useState(null);
  const [pages, setPages] = useState([]);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(false);
  const [selectedId, setSelectedId] = useState(null);

  const items = pages.flatMap(({ items: pageItems }) => pageItems);
  const selected = items.find(({ id }) => id === selectedId) || items[0] || null;

  function titleFor(result) {
    const quote = result?.sources?.[0]?.quote_text || result?.sources?.[0]?.quote
      || result?.evidence?.[0]?.quote_text || result?.evidence?.[0]?.quote;
    const raw = typeof quote === "string" && quote.trim()
      ? quote
      : typeof result?.answer === "string" ? result.answer : "";
    const answer = raw.replace(/\s+/g, " ").replace(/^Trechos recuperados\s*\([^)]*\):\s*/i, "")
      .replace(/^\[[^\]]+\]\s*/, "").trim();
    if (!answer) return "Resposta salva";
    const sentence = answer.split(/(?<=[.!?])\s/)[0] || answer;
    return sentence.length > 72 ? `${sentence.slice(0, 69).trimEnd()}…` : sentence;
  }

  useEffect(() => {
    if (!open) return;
    const request = new AbortController();
    const params = new URLSearchParams({ mode, patientId });
    if (before) params.set("before", String(before));
    setLoading(true);
    setError(false);
    fetch(`/api/psicologa/rag/history?${params}`, { signal: request.signal, cache: "no-store" })
      .then((response) => {
        if (!response.ok) throw new Error("Histórico indisponível");
        return response.json();
      })
      .then((data) => {
        if (!request.signal.aborted) {
          setPages((current) => before ? [...current.filter((page) => page.before !== before), { ...data, before }] : [{ ...data, before }]);
        }
      })
      .catch(() => { if (!request.signal.aborted) setError(true); })
      .finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [open, mode, patientId, before, latestResult]);

  return (
    <details className={styles.copilotArchive} onToggle={(event) => {
      setOpen(event.currentTarget.open);
      setBefore(null);
      setPages([]);
    }}>
      <summary>Respostas salvas</summary>
      {loading && <p role="status">Carregando respostas…</p>}
      {error && <p role="alert">Histórico indisponível. Reabra para tentar novamente.</p>}
      {!loading && !error && pages.length > 0 && !pages[0].items.length && <p>Nenhuma resposta salva.</p>}
      {items.length > 0 && (
        <div className={styles.savedAnswerLayout}>
          <nav className={styles.savedAnswerList} aria-label="Respostas salvas">
            {items.map(({ id, createdAt, days, result }) => (
              <button key={id} type="button" className={styles.savedAnswerItem}
                aria-current={(selected?.id ?? selectedId) === id ? "true" : undefined}
                onClick={() => setSelectedId(id)}>
                <strong>{titleFor(result)}</strong>
                <span>{dateTime.format(createdAt)}{mode === "extractive" && ` · ${days === "all" ? "Todo o histórico" : `Últimos ${days} dias`}`}</span>
              </button>
            ))}
          </nav>
          <article className={styles.savedAnswerReading} aria-label="Resposta selecionada">
            {selected && renderAnswer(selected.result)}
          </article>
        </div>
      )}
      {!loading && !error && pages.at(-1)?.nextBefore && (
        <div className={styles.copilotResponseBar}>
          <button type="button" onClick={() => setBefore(pages.at(-1).nextBefore)}>Ver respostas mais antigas</button>
        </div>
      )}
    </details>
  );
}
