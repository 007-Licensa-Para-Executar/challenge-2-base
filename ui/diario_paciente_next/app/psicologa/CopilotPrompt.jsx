"use client";

import { useEffect, useId, useImperativeHandle, useRef, useState } from "react";
import { createPortal } from "react-dom";
import styles from "./impactbench.module.css";

function formatDate(value) {
  const date = new Date(Number(value) || value);
  if (Number.isNaN(date.getTime())) return "Data indisponível";
  return new Intl.DateTimeFormat("pt-BR", { dateStyle: "medium" }).format(date);
}

const SERVICE_ERRORS = {
  service_unavailable: "O apoio técnico está indisponível neste momento. Você pode continuar usando Trechos citados.",
  model_unavailable: "O recurso de apoio técnico não está disponível.",
  generation_timeout: "O serviço de apoio técnico não respondeu no tempo disponível.",
  generation_service_error: "Não foi possível gerar a resposta técnica.",
  invalid_response: "O recurso de apoio técnico não retornou uma resposta utilizável.",
  invalid_question: "Informe uma dúvida técnica de psicologia com até 2.000 caracteres.",
  retrieval_unavailable: "Não foi possível recuperar trechos dos diários ou relatórios.",
};

const RESPONSE_MODES = [
  { id: "extractive", label: "Trechos citados", description: "Exibe trechos dos diários e relatórios." },
  { id: "ollama", label: "Apoio técnico com IA", description: "Responde dúvidas gerais de psicologia sem consultar dados do paciente." },
];

const TECHNICAL_SHORTCUTS = [
  { label: "Abordagens psicológicas", prompt: "Quais são os princípios centrais da terapia cognitivo-comportamental?" },
  { label: "Avaliação psicológica", prompt: "Qual é a diferença entre avaliação psicológica e testagem psicológica?" },
];

const DEMO_SHORTCUTS = {
  patient_ana: [
    { label: "O que Ana relatou sobre os avós?", prompt: "/diarios avós" },
    { label: "O que Ana escreveu sobre trabalho?", prompt: "/diarios trabalho" },
  ],
  patient_bruno: [
    { label: "O que Bruno relatou sobre os avós?", prompt: "/diarios avós" },
    { label: "O que Bruno escreveu sobre Python?", prompt: "/diarios Python" },
  ],
};

const LEGACY_SHORTCUTS = {
  "demo-bruno-henrique-almeida-lima": ["Em quais relatos Bruno descreve uma pausa entre reuniões?"],
  "demo-clara-mendes": [
    "Quais relatos de Clara mencionam cobrança de metas ou cansaço no trabalho?",
    "Que relato de Clara descreve acolhimento em uma conversa familiar?",
  ],
};

export default function CopilotPrompt({
  ref, integrated, patient, days, onDaysChange, showPeriod, mode, onModeChange,
  resultsTarget, onOpenHistory, onReprocessed, promptSeed, onPromptSeedConsumed,
}) {
  const [question, setQuestion] = useState("");
  const [selectedEvidence, setSelectedEvidence] = useState(null);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [responseExpanded, setResponseExpanded] = useState(true);
  const [panelExpanded, setPanelExpanded] = useState(false);
  const [proposal, setProposal] = useState(null);
  const [error, setError] = useState("");
  const [tools, setTools] = useState([]);
  const [activeSuggestion, setActiveSuggestion] = useState(-1);
  const [suggestionsDismissed, setSuggestionsDismissed] = useState(false);
  const suggestionsId = useId();
  const requestRef = useRef(null);
  const inputRef = useRef(null);
  const responseId = useId();
  const panelId = useId();
  const panelResultsId = useId();

  useEffect(() => {
    if (!promptSeed) return;
    setQuestion(promptSeed.question);
    setSelectedEvidence(promptSeed.evidence);
    setPanelExpanded(true);
    onPromptSeedConsumed?.(promptSeed.id);
  }, [promptSeed, onPromptSeedConsumed]);

  useEffect(() => {
    if (resultsTarget) setPanelExpanded(true);
  }, [resultsTarget]);

  useEffect(() => {
    const catalogueRequest = new AbortController();
    fetch("/api/psicologa/rag", { signal: catalogueRequest.signal })
      .then((response) => response.ok ? response.json() : { tools: [] })
      .then((data) => {
        if (!catalogueRequest.signal.aborted) setTools(data.tools || []);
      })
      .catch(() => {});
    return () => {
      catalogueRequest.abort();
      requestRef.current?.abort();
    };
  }, []);

  function cancelRequest() {
    requestRef.current?.abort();
    requestRef.current = null;
    setLoading(false);
  }

  async function submit(text, { confirmed = false, evidence, generationMode = mode } = {}) {
    const prompt = text.trim();
    if (!prompt || (generationMode !== "ollama" && !patient?.id)) return;
    const requestEvidence = generationMode === "ollama"
      ? {}
      : evidence ?? (selectedEvidence ? { selectedEvidence } : {});
    setSelectedEvidence(null);
    requestRef.current?.abort();
    const request = new AbortController();
    requestRef.current = request;
    setQuestion("");
    setActiveSuggestion(-1);
    setSuggestionsDismissed(false);
    setResult(null);
    setProposal(null);
    setError("");
    setLoading(true);
    try {
      const requestBody = generationMode === "ollama"
        ? { question: prompt, generationMode }
        : {
            patientId: patient.id, question: prompt, days, generationMode, confirmed,
            ...requestEvidence,
          };
      const response = await fetch("/api/psicologa/rag", {
        method: "POST",
        signal: request.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
      });
      const data = await response.json();
      if (request.signal.aborted) return;
      if (!response.ok) throw new Error(data.message || "Falha ao consultar o copiloto.");
      if (data.status === "confirmation") {
        setProposal(data);
      } else if (data.action === "historico") {
        onOpenHistory();
      } else if (data.action !== "limpar") {
        setResponseExpanded(true);
        setResult(data);
        if (confirmed && data.status === "ok") onReprocessed();
      }
    } catch (err) {
      if (!request.signal.aborted) setError(err.message);
    } finally {
      if (!request.signal.aborted) {
        requestRef.current = null;
        setLoading(false);
      }
    }
  }

  useImperativeHandle(ref, () => ({
    showEvidence(occurrence) {
      const { entry, primarySpan, originalSubtopicName } = occurrence;
      if (!entry.representation_id || !entry.agent1?.entry_id || !primarySpan) return;
      if (
        entry.protected &&
        (!entry.record_id ||
          typeof primarySpan.quote_text !== "string" ||
          !Number.isInteger(primarySpan.start_char) ||
          !Number.isInteger(primarySpan.end_char))
      ) return;
      inputRef.current?.focus();
      const evidence = entry.protected
        ? {
            selectedEvidence: {
              record_id: entry.record_id,
              entry_id: entry.agent1.entry_id,
              representation_id: entry.representation_id,
              quote: primarySpan.quote_text,
              start_char: primarySpan.start_char,
              end_char: primarySpan.end_char,
            },
          }
        : {
            topic: originalSubtopicName, entryId: entry.agent1.entry_id, recordId: entry.id,
            representationId: entry.representation_id,
            startChar: primarySpan.start_char, endChar: primarySpan.end_char,
          };
      void submit("/diarios Mostre o trecho selecionado", {
        generationMode: "extractive",
        evidence,
      });
    },
  }));

  function changeResponseMode(nextMode) {
    if (nextMode === mode) return;
    requestRef.current?.abort();
    requestRef.current = null;
    setLoading(false);
    setSelectedEvidence(null);
    setResult(null);
    setProposal(null);
    setError("");
    onModeChange(nextMode);
  }

  const canSubmit = mode === "ollama" || Boolean(patient);
  const commandPrefix = mode !== "ollama" && question.startsWith("/") && !/\s/.test(question);
  const suggestions = commandPrefix
    ? tools.filter(({ command }) => command.startsWith(question.toLowerCase()))
    : [];
  const slashMenu = !suggestionsDismissed && suggestions.length > 0;
  const exactCommand = suggestions.some(({ command }) => command === question);
  const incompleteCommand = question === "/" || (suggestions.length > 0 && !exactCommand);

  function completeCommand(command) {
    setQuestion(command + " ");
    setActiveSuggestion(-1);
    setSuggestionsDismissed(false);
    inputRef.current?.focus();
  }

  function handlePromptKey(event) {
    if (!slashMenu || event.nativeEvent.isComposing) return;
    const { key, shiftKey } = event;
    if (key === "Escape") {
      event.preventDefault();
      setSuggestionsDismissed(true);
    } else if (key === "ArrowDown" || key === "ArrowUp") {
      event.preventDefault();
      const step = key === "ArrowDown" ? 1 : -1;
      setActiveSuggestion((index) => index < 0
        ? (step === 1 ? 0 : suggestions.length - 1)
        : (index + step + suggestions.length) % suggestions.length);
    } else if (
      (key === "Tab" && !shiftKey) || (key === "Enter" && (activeSuggestion >= 0 || !exactCommand))
    ) {
      event.preventDefault();
      completeCommand(suggestions[activeSuggestion < 0 ? 0 : activeSuggestion].command);
    }
  }
  const responses = (
      <div className={resultsTarget ? undefined : styles.copilotResponses} aria-live="polite">
        {loading && <p role="status">Consultando…</p>}
        {error && <p role="alert" className={styles.ragErr}>{error}</p>}
        {proposal && (
          <div role="group" aria-label="Confirmar reprocessamento">
            <p>{proposal.answer}</p>
            <div className={styles.ragQuickChips}>
              <button type="button" onClick={() => submit(`/reprocessar ${proposal.record_id}`, { confirmed: true })}>
                Confirmar
              </button>
              <button type="button" onClick={() => {
                setProposal(null);
                setResponseExpanded(true);
                setResult({ status: "cancelled", answer: "Reprocessamento cancelado." });
              }}>
                Cancelar
              </button>
            </div>
          </div>
        )}
        {result && (
          <>
            <div className={styles.copilotResponseBar}>
              <button type="button" aria-expanded={responseExpanded} aria-controls={responseId}
                onClick={() => setResponseExpanded((expanded) => !expanded)}>
                {responseExpanded ? "Recolher resposta" : "Mostrar última resposta"}
              </button>
            </div>
            <div id={responseId} hidden={!responseExpanded}>
              <div className={styles.ragFullResult}>
                <div className={styles.ragResultMeta}>
                  <span className={styles.macroPill}>
                    {result.status === "ok" ? "Concluído" : result.status === "insufficient_evidence" ? "Evidência insuficiente" : result.status}
                  </span>
                  {Number.isInteger(result.eligible_records) && <span>Registros elegíveis: {result.eligible_records}</span>}
                  {Number.isInteger(result.analyzed_records) && (
                    <span>Analisados: {result.analyzed_records} de {result.eligible_records}</span>
                  )}
                  {result.generation_mode && <span>
                    {result.support_type === "technical_psychology" || result.generation_mode === "ollama"
                      ? "Apoio técnico com IA"
                      : "Trechos citados"}
                  </span>}
                </div>
                {result.warnings?.map((warning) => (
                  <p key={warning} className={styles.ragWarning} role="note">{warning}</p>
                ))}
                <div className={styles.ragAnswerBanner}>
                  <strong>{result.support_type === "technical_psychology"
                    ? "Resposta de apoio técnico"
                    : "Resposta do copiloto"}</strong>
                  <p>{result.generation_mode === "extractive" && result.evidence?.length
                    ? `${result.evidence.length} ${result.evidence.length === 1 ? "trecho encontrado" : "trechos encontrados"}.`
                    : SERVICE_ERRORS[result.error_code] || result.answer}</p>
                </div>
                {result.tools && (
                  <ul>{result.tools.map(({ command, description }) => (
                    <li key={command}><code>{command}</code> · {description}</li>
                  ))}</ul>
                )}
                {result.sources?.map((source) => (
                  <article key={source.chunk_id} className={styles.ragEvCard}>
                    <blockquote>{source.quote_text}</blockquote>
                    <a href={source.source_url} target="_blank" rel="noreferrer">{source.title}</a>
                  </article>
                ))}
                {mode !== "ollama" && result.evidence?.length > 0 && (
                  <div className={styles.ragEvidenceCards}>
                    {result.evidence.map((ev) => (
                      <article key={ev.chunk_id} className={styles.ragEvCard}>
                        <blockquote>“{ev.quote}”</blockquote>
                        <footer>
                          <span>{ev.source_title}</span>
                          <time>{formatDate(ev.recorded_at)}</time>
                          {ev.representation_id && <span>Diário {ev.record_id} · trecho {ev.start_char}–{ev.end_char}</span>}
                          {!ev.entry_id && <span>Relevância {Number(ev.score).toFixed(2)}</span>}
                        </footer>
                      </article>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </>
        )}
      </div>
  );
  const shortcuts = integrated ? [
    ...(days === "all" && Object.hasOwn(DEMO_SHORTCUTS, patient?.id)
      ? DEMO_SHORTCUTS[patient.id] : []),
    { label: "Quais são os assuntos principais?", prompt: "/resumo" },
    { label: "Ver contagem por tema", prompt: "/temas" },
  ] : (days === "all" ? (LEGACY_SHORTCUTS[patient?.id] ?? [])
    .map((label) => ({ label, prompt: label })) : []);
  const visibleShortcuts = mode === "ollama" ? TECHNICAL_SHORTCUTS : shortcuts;

  return (
    <section className={`${styles.secCard} ${styles.copilotDock}`} aria-label="Copiloto">
      <button
        className={[styles.copilotLauncher, panelExpanded ? styles.copilotLauncherExpanded : ""].filter(Boolean).join(" ")}
        type="button"
        aria-label={panelExpanded ? "Recolher painel do copiloto" : "Expandir painel do copiloto"}
        title={panelExpanded ? "Recolher copiloto" : "Abrir copiloto"}
        aria-expanded={panelExpanded}
        aria-controls={resultsTarget ? `${panelId} ${panelResultsId}` : panelId}
        onClick={() => setPanelExpanded((expanded) => !expanded)}
      >
        <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H5l1.7-3.3A7.5 7.5 0 1 1 20 11.5Z" />
          <path d="M9 11.5h.01M12.5 11.5h.01M16 11.5h.01" />
        </svg>
        <span>Copiloto</span>
        <svg className={styles.copilotLauncherChevron} viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d={panelExpanded ? "m6 14 6-6 6 6" : "m6 9 6 6 6-6"} />
        </svg>
      </button>

      <div id={panelId} className={styles.copilotPanelBody} hidden={!panelExpanded}>
        {resultsTarget ? createPortal(
          <section id={panelResultsId} className={styles.secCard} hidden={!panelExpanded} aria-label="Respostas do copiloto">
            <div className={styles.secCardHead}>
              <div>
                <span className={styles.provenanceTag}>
                  {mode === "ollama" ? "APOIO TÉCNICO" : "COPILOTO RAG"}
                </span>
                <h2>{mode === "ollama"
                  ? "Apoio técnico em psicologia"
                  : `Consulta assistida sobre relatos de ${patient?.name}`}</h2>
                {mode === "ollama" && <p>Dúvidas gerais; não inclua informações identificáveis de pacientes.</p>}
              </div>
            </div>
            <div className={styles.ragQuickChips}>
              {visibleShortcuts.map(({ label, prompt }) => (
                <button key={prompt} type="button" disabled={loading} onClick={() => submit(prompt)}>
                  {label}
                </button>
              ))}
            </div>
            {responses}
          </section>, resultsTarget,
        ) : (
          <>
            {responses}
            {!integrated && visibleShortcuts.length > 0 && (
              <div className={styles.ragQuickChips}>
                {visibleShortcuts.map(({ label, prompt }) => (
                  <button key={prompt} type="button" disabled={loading} onClick={() => submit(prompt)}>
                    {label}
                  </button>
                ))}
              </div>
            )}
          </>
        )}
        <div className={styles.copilotControls}>
          {showPeriod && mode !== "ollama" && <label>
            Período{" "}
            <select value={days} onChange={(event) => onDaysChange(event.target.value)}>
              <option value="all">Todo o histórico</option>
              <option value="7">Últimos 7 dias</option>
              <option value="14">Últimos 14 dias</option>
              <option value="30">Últimos 30 dias</option>
            </select>
          </label>}
          <fieldset className={styles.copilotModeField}>
            <legend>Modo de resposta</legend>
            <div className={styles.copilotModes}>
              {RESPONSE_MODES.map(({ id, label, description }) => (
                <label key={id} title={description} className={styles.copilotModeOption}>
                  <input type="radio" name={`generation-${responseId}`} value={id}
                    checked={mode === id} onChange={() => changeResponseMode(id)} />
                  <span><span aria-hidden="true">✓</span>{label}</span>
                </label>
              ))}
            </div>
          </fieldset>
        </div>
        {slashMenu && (
          <div className={styles.ragQuickChips} id={suggestionsId} role="listbox"
            aria-label="Ferramentas do copiloto">
            {suggestions.map(({ command, description }, index) => (
              <button key={command} id={`${suggestionsId}-${index}`} type="button" title={description}
                role="option" tabIndex={-1} aria-selected={activeSuggestion === index}
                onClick={() => completeCommand(command)}>
                {command}
              </button>
            ))}
          </div>
        )}
        <form className={styles.ragFormLarge} onSubmit={(event) => {
          event.preventDefault();
          if (incompleteCommand) return;
          void submit(question);
        }}>
          <input
            ref={inputRef}
            role="combobox"
            aria-label={mode === "ollama" ? "Dúvida técnica sobre psicologia" : "Mensagem ao copiloto"}
            aria-autocomplete="list"
            aria-expanded={slashMenu}
            aria-controls={slashMenu ? suggestionsId : undefined}
            aria-activedescendant={slashMenu && activeSuggestion >= 0
              ? `${suggestionsId}-${activeSuggestion}` : undefined}
            value={question}
            onKeyDown={handlePromptKey}
            onChange={(event) => {
              setQuestion(event.target.value);
              setActiveSuggestion(-1);
              setSuggestionsDismissed(false);
            }}
            placeholder={mode === "ollama"
              ? "Faça uma pergunta técnica geral sobre psicologia…"
              : integrated
                ? "Escreva uma pergunta ou digite / para ver as ferramentas"
                : "Pergunte sobre diários e relatórios pós-consulta…"}
            disabled={!canSubmit}
          />
          <button type="submit"
            disabled={!canSubmit || loading || !question.trim() || incompleteCommand}>
            {loading ? "Consultando…" : "Enviar"}
          </button>
          {loading && (
            <button type="button" className={styles.ragCancelButton} onClick={cancelRequest}>
              Cancelar
            </button>
          )}
        </form>
      </div>
    </section>
  );
}
