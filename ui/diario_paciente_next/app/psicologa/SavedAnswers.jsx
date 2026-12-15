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
      {pages.flatMap(({ items }) => items).map(({ id, createdAt, days, result }) => (
        <details key={id}>
          <summary>
            {dateTime.format(createdAt)}
            {mode === "extractive" && ` · ${days === "all" ? "Todo o histórico" : `Últimos ${days} dias`}`}
            {" · "}{result.answer.trim().replace(/\s+/g, " ").slice(0, 90)}
            {result.answer.length > 90 ? "…" : ""}
          </summary>
          {renderAnswer(result)}
        </details>
      ))}
      {!loading && !error && pages.at(-1)?.nextBefore && (
        <div className={styles.copilotResponseBar}>
          <button type="button" onClick={() => setBefore(pages.at(-1).nextBefore)}>Ver respostas mais antigas</button>
        </div>
      )}
    </details>
  );
}
