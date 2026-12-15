"use client";

import { useEffect, useId, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import SavedAnswers from "./SavedAnswers.jsx";
import styles from "./impactbench.module.css";
import {
  PATIENT_RECORDS_MESSAGE,
  TECHNICAL_MODE_LABEL,
  asksSelectedPatientRecords,
  responseStatusLabel,
  technicalRequestBody,
  visibleCopilotAnswer,
} from "./technicalSupport.js";
import {
  PORTAL_EXTRACTIVE_SHORTCUTS,
  classifyDiaryEvidenceKind,
  evidenceKindLabel,
} from "./copilotContextSeed.js";
import {
  literatureRequestBody,
  mergeCombinedCopilotResult,
} from "./copilotCombinedEvidence.js";

function formatDate(value) {
  const date = new Date(Number(value) || value);
  if (Number.isNaN(date.getTime())) return "Data indisponível";
  return new Intl.DateTimeFormat("pt-BR", { dateStyle: "medium" }).format(date);
}

function literatureHref(source) {
  if (source?.doi) return `https://doi.org/${source.doi}`;
  if (!source?.source_url) return null;
  try {
    const { protocol } = new URL(source.source_url);
    return protocol === "https:" || protocol === "http:" ? source.source_url : null;
  } catch {
    return null;
  }
}

function modeLabel(result) {
  if (result.support_type === "technical_psychology" || result.generation_mode === "ollama") {
    return TECHNICAL_MODE_LABEL;
  }
  if (result.generation_mode === "literature") return "Literatura";
  if (result.generation_mode === "combined") return "Diário + Literatura";
  return "Diário";
}

const RESPONSE_MODES = [
  { id: "extractive", label: "Diário", description: "Trechos citados dos diários e relatórios do paciente." },
  { id: "literature", label: "Literatura", description: "Trechos de documentos científicos autorizados (sem dados do paciente)." },
  { id: "combined", label: "Diário + Literatura", description: "Consulta ambos e mantém as fontes separadas." },
  { id: "ollama", label: TECHNICAL_MODE_LABEL, description: "Responde dúvidas gerais de psicologia sem consultar dados do paciente." },
];

const LITERATURE_SHORTCUTS = [
  { label: "Agentes conversacionais", prompt: "O que o texto diz sobre agentes conversacionais e bem-estar?" },
  { label: "Privacidade e saúde mental", prompt: "O que a demonstração registra sobre privacidade e saúde mental?" },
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
  resultsTarget, showShortcuts, onOpenHistory, onReprocessed, promptSeed, onPromptSeedConsumed,
}) {
  const [question, setQuestion] = useState("");
  const [selectedEvidence, setSelectedEvidence] = useState(null);
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState([]);
  const [expanded, setExpanded] = useState(true);
  const [showJump, setShowJump] = useState(false);
  const [tools, setTools] = useState([]);
  const [activeSuggestion, setActiveSuggestion] = useState(-1);
  const [suggestionsDismissed, setSuggestionsDismissed] = useState(false);
  const suggestionsId = useId();
  const requestRef = useRef(null);
  const inputRef = useRef(null);
  const responseId = useId();
  const composerId = useId();
  const messageSequence = useRef(0);
  const followLatest = useRef(false);
  const focusComposer = useRef(false);
  const scrollPanel = resultsTarget?.parentElement;

  function jumpToLatest() {
    followLatest.current = true;
    if (scrollPanel) scrollPanel.scrollTop = scrollPanel.scrollHeight;
    setShowJump(false);
  }

  useEffect(() => {
    if (!scrollPanel || !expanded) return;
    function trackScroll() {
      followLatest.current = scrollPanel.scrollHeight - scrollPanel.clientHeight - scrollPanel.scrollTop <= 32;
      setShowJump(!followLatest.current);
    }
    scrollPanel.addEventListener("scroll", trackScroll);
    return () => scrollPanel.removeEventListener("scroll", trackScroll);
  }, [scrollPanel, expanded]);

  useLayoutEffect(() => {
    if (!expanded) return;
    if (focusComposer.current) {
      focusComposer.current = false;
      inputRef.current?.focus({ preventScroll: true });
    }
    if (messages.length && followLatest.current && scrollPanel) {
      scrollPanel.scrollTop = scrollPanel.scrollHeight;
    }
  }, [expanded, messages, scrollPanel]);

  useEffect(() => {
    if (!promptSeed) return;
    const questionText = String(promptSeed.question || "").trim();
    const seededEvidence = promptSeed.evidence || null;
    const shouldAutoSubmit = promptSeed.autoSubmit !== false;
    const seedId = promptSeed.id;
    setExpanded(true);
    setQuestion(questionText);
    setSelectedEvidence(seededEvidence);
    const seedMode = ["extractive", "literature", "combined", "ollama"].includes(promptSeed.mode)
      ? promptSeed.mode
      : "extractive";
    if (!questionText || !shouldAutoSubmit) {
      onPromptSeedConsumed?.(seedId);
      return undefined;
    }
    const timer = setTimeout(() => {
      onPromptSeedConsumed?.(seedId);
      void submit(questionText, {
        generationMode: seedMode,
        evidence: seededEvidence ? { selectedEvidence: seededEvidence } : {},
      });
    }, 0);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [promptSeed, onPromptSeedConsumed]);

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
      requestRef.current?.controller.abort();
    };
  }, []);

  function cancelRequest() {
    if (requestRef.current) {
      requestRef.current.controller.abort();
      finishMessage(requestRef.current.id, { status: "cancelled", answer: "Consulta cancelada." });
    }
    requestRef.current = null;
    setLoading(false);
  }

  function finishMessage(id, result) {
    setMessages((current) => current.map((message) => message.id === id ? { ...message, result } : message));
  }

  async function submit(text, { confirmed = false, evidence, generationMode = mode } = {}) {
    const prompt = text.trim();
    const needsPatient = generationMode === "extractive" || generationMode === "combined";
    if (!prompt || (needsPatient && !patient?.id)) return;
    cancelRequest();
    const id = ++messageSequence.current;
    followLatest.current = true;
    setShowJump(false);
    setExpanded(true);
    setMessages((current) => [...current, { id, prompt, result: null }]);
    if (
      (generationMode === "ollama" || generationMode === "literature") &&
      asksSelectedPatientRecords(prompt, patient?.name)
    ) {
      setQuestion(prompt);
      setSelectedEvidence(null);
      finishMessage(id, {
        status: "records_not_consulted",
        answer: PATIENT_RECORDS_MESSAGE,
        suggested_mode: generationMode === "ollama" ? "extractive" : undefined,
        generation_mode: generationMode,
        support_type: generationMode === "literature" ? "literature_rag" : "technical_psychology",
        evidence: [],
        sources: [],
      });
      return;
    }
    const requestEvidence = generationMode === "ollama" || generationMode === "literature"
      ? {}
      : evidence ?? (selectedEvidence ? { selectedEvidence } : {});
    setSelectedEvidence(null);
    const request = new AbortController();
    requestRef.current = { controller: request, id };
    setQuestion("");
    setActiveSuggestion(-1);
    setSuggestionsDismissed(false);
    setLoading(true);
    try {
      if (generationMode === "literature" || generationMode === "combined") {
        const litPromise = fetch("/api/psicologa/literatura", {
          method: "POST",
          signal: request.signal,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(literatureRequestBody(prompt)),
        }).then(async (response) => {
          const data = await response.json();
          if (!response.ok) throw new Error(data.message || "Falha ao consultar a literatura.");
          return data;
        });

        if (generationMode === "literature") {
          const lit = await litPromise;
          if (request.signal.aborted) return;
          finishMessage(id, { ...lit, generation_mode: "literature", support_type: "literature_rag" });
          return;
        }

        const diaryBody = technicalRequestBody({
          prompt, generationMode: "extractive", patient, days, confirmed, evidence: requestEvidence,
        });
        const [diaryResponse, lit] = await Promise.all([
          fetch("/api/psicologa/rag", {
            method: "POST",
            signal: request.signal,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(diaryBody),
          }).then(async (response) => {
            const data = await response.json();
            if (!response.ok) throw new Error(data.message || "Falha ao consultar o copiloto.");
            return data;
          }),
          litPromise.catch((err) => ({
            status: "error",
            evidence_sufficient: false,
            sources: [],
            answer_extractive: err.message,
            error_code: "literature_request_failed",
          })),
        ]);
        if (request.signal.aborted) return;
        finishMessage(id, mergeCombinedCopilotResult(diaryResponse, lit));
        return;
      }

      const requestBody = technicalRequestBody({
        prompt, generationMode, patient, days, confirmed, evidence: requestEvidence,
      });
      const response = await fetch("/api/psicologa/rag", {
        method: "POST",
        signal: request.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
      });
      const data = await response.json();
      if (request.signal.aborted) return;
      if (!response.ok) throw new Error(data.message || "Falha ao consultar o copiloto.");
      if (data.action === "limpar") {
        setMessages([]);
      } else if (data.action === "historico") {
        setMessages((current) => current.filter((message) => message.id !== id));
        onOpenHistory();
      } else {
        if (data.suggested_mode === "ollama") setQuestion((current) => current || prompt);
        finishMessage(id, data);
        if (confirmed && data.status === "ok") onReprocessed();
      }
    } catch (err) {
      if (!request.signal.aborted) finishMessage(id, { status: "error", answer: err.message });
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
      changeResponseMode("extractive");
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
    cancelRequest();
    setSelectedEvidence(null);
    onModeChange(nextMode);
  }

  const canSubmit = mode === "ollama" || mode === "literature" || Boolean(patient);
  const commandPrefix = mode === "extractive" && Boolean(patient?.id) && question.startsWith("/") && !/\s/.test(question);
  const suggestions = commandPrefix
    ? tools.filter(({ command }) => command.startsWith(question.toLowerCase()))
    : [];
  const slashMenu = !suggestionsDismissed && suggestions.length > 0;
  const exactCommand = suggestions.some(({ command }) => command === question);
  const incompleteCommand = question === "/" || (suggestions.length > 0 && !exactCommand);

  function completeCommand(command) {
    if (mode === "ollama" || mode === "literature") changeResponseMode("extractive");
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

  function renderAnswer(result, onSuggestedMode) {
    return (
      <div className={styles.ragFullResult}>
        <div className={styles.ragResultMeta}>
          <span className={styles.macroPill}>
            {responseStatusLabel(result.status)}
          </span>
          {Number.isInteger(result.eligible_records) && <span>Registros elegíveis: {result.eligible_records}</span>}
          {Number.isInteger(result.analyzed_records) && (
            <span>Analisados: {result.analyzed_records} de {result.eligible_records}</span>
          )}
          {result.generation_mode && <span>{modeLabel(result)}</span>}
        </div>
        {result.warnings?.map((warning) => (
          <p key={warning} className={styles.ragWarning} role="note">{warning}</p>
        ))}
        <div className={styles.ragAnswerBanner}>
          <strong>{result.support_type === "technical_psychology"
            ? "Resposta de apoio técnico"
            : "Resposta do copiloto"}</strong>
          <p>{visibleCopilotAnswer(result)}</p>
          {onSuggestedMode && result.suggested_mode && result.suggested_mode !== mode && (
            <div className={styles.ragQuickChips}>
              <button type="button" onClick={() => onSuggestedMode(result.suggested_mode)}>
                {result.suggested_mode === "extractive"
                  ? "Usar Diário"
                  : "Usar Apoio técnico com IA"}
              </button>
            </div>
          )}
        </div>
        {result.tools && (
          <ul>{result.tools.map(({ command, description }) => (
            <li key={command}><code>{command}</code> · {description}</li>
          ))}</ul>
        )}
        {result.generation_mode === "combined" ? (
          <>
            <h3 className={styles.ragEvidenceHeading}>Evidências dos relatos</h3>
            {result.diary?.sufficient ? (
              <div className={styles.ragEvidenceCards}>
                {result.diary.evidence.map((ev) => (
                  <article key={ev.source_id} className={styles.ragEvCard}>
                    <span className={styles.provenanceTag}>
                      {evidenceKindLabel(ev.evidence_kind)}
                    </span>
                    <blockquote>“{ev.quote}”</blockquote>
                    <footer>
                      <span>{ev.source_title}</span>
                      {ev.recorded_at != null && <time>{formatDate(ev.recorded_at)}</time>}
                      {ev.location && <span>{ev.location}</span>}
                    </footer>
                  </article>
                ))}
              </div>
            ) : (
              <p className={styles.ragWarning} role="status">
                {evidenceKindLabel("insufficient_evidence")} nos relatos.
              </p>
            )}
            <h3 className={styles.ragEvidenceHeading}>Evidências científicas</h3>
            {result.literature?.sufficient ? (
              <div className={styles.ragEvidenceCards}>
                {result.literature.evidence.map((source) => {
                  const href = literatureHref(source);
                  return (
                    <article key={source.source_id} className={styles.ragEvCard}>
                      <span className={styles.provenanceTag}>
                        {evidenceKindLabel("literature")}
                      </span>
                      <blockquote>“{source.quote}”</blockquote>
                      <footer>
                        {href
                          ? <a href={href} target="_blank" rel="noreferrer">{source.source_title}</a>
                          : <span>{source.source_title}</span>}
                        {source.bibliographic && <span>{source.bibliographic}</span>}
                        {source.location && <span>{source.location}</span>}
                      </footer>
                    </article>
                  );
                })}
              </div>
            ) : (
              <p className={styles.ragWarning} role="status">
                {evidenceKindLabel("insufficient_evidence")} na literatura.
              </p>
            )}
            {result.literature?.limitations?.length > 0 && (
              <ul className={styles.ragEvidenceList}>
                {result.literature.limitations.map((item) => <li key={item}>{item}</li>)}
              </ul>
            )}
          </>
        ) : (
          <>
            {result.generation_mode === "literature" && result.sources?.length > 0 && (
              <div className={styles.ragEvidenceCards}>
                {result.sources.map((source) => {
                  const href = literatureHref(source);
                  return (
                    <article key={source.chunk_id} className={styles.ragEvCard}>
                      <span className={styles.provenanceTag}>
                        {evidenceKindLabel("literature")}
                      </span>
                      <blockquote>“{source.quote_text}”</blockquote>
                      <footer>
                        {href
                          ? <a href={href} target="_blank" rel="noreferrer">{source.title}</a>
                          : <span>{source.title}</span>}
                        {Array.isArray(source.authors) && source.authors.length > 0 && (
                          <span>{source.authors.join(", ")}</span>
                        )}
                        {source.year != null && <span>{source.year}</span>}
                        {Number.isInteger(source.start_char) && (
                          <span>caracteres {source.start_char}–{source.end_char}</span>
                        )}
                      </footer>
                    </article>
                  );
                })}
              </div>
            )}
            {result.generation_mode !== "literature" && result.sources?.length > 0 && (
              result.sources.map((source) => (
                <article key={source.chunk_id} className={styles.ragEvCard}>
                  <blockquote>{source.quote_text}</blockquote>
                  <a href={source.source_url} target="_blank" rel="noreferrer">{source.title}</a>
                </article>
              ))
            )}
            {result.generation_mode !== "ollama" && result.generation_mode !== "literature"
              && result.status === "insufficient_evidence" && (
              <p className={styles.ragWarning} role="status">
                {evidenceKindLabel("insufficient_evidence")}: não há trechos recuperados suficientes
                para fundamentar uma resposta factual.
              </p>
            )}
            {result.generation_mode === "literature" && result.status === "insufficient_evidence" && (
              <p className={styles.ragWarning} role="status">
                {evidenceKindLabel("insufficient_evidence")} na literatura autorizada.
              </p>
            )}
            {result.generation_mode !== "ollama" && result.generation_mode !== "literature"
              && result.status === "ok" && !(result.evidence?.length > 0) && (
              <p className={styles.ragWarning} role="status">
                Resposta sem fontes verificáveis anexadas. O texto acima não deve ser tratado como citação
                de um relato específico.
              </p>
            )}
            {result.generation_mode !== "ollama" && result.generation_mode !== "literature"
              && result.evidence?.length > 0 && (
              <div className={styles.ragEvidenceCards}>
                {result.evidence.map((ev) => (
                  <article key={ev.chunk_id} className={styles.ragEvCard}>
                    <span className={styles.provenanceTag}>
                      {evidenceKindLabel(classifyDiaryEvidenceKind(ev))}
                    </span>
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
          </>
        )}
      </div>
    );
  }

  const responses = messages.map((message) => {
    const { id, prompt, result } = message;
    const latest = messages.at(-1) === message;
    return (
      <article className={styles.copilotMessage} key={id}>
        <p className={styles.copilotQuestion}>{prompt}</p>
        {!result ? <p role="status">Consultando…</p> : result.status === "confirmation" ? (
          <div role="group" aria-label="Confirmar reprocessamento">
            <p>{result.answer}</p>
            {latest && (
              <div className={styles.ragQuickChips}>
                <button type="button" onClick={() => {
                  finishMessage(id, { status: "confirmed", answer: "Reprocessamento confirmado." });
                  void submit(`/reprocessar ${result.record_id}`, { confirmed: true, generationMode: "extractive" });
                }}>Confirmar</button>
                <button type="button" onClick={() => finishMessage(id, {
                  status: "cancelled", answer: "Reprocessamento cancelado.",
                })}>Cancelar</button>
              </div>
            )}
          </div>
        ) : (
          renderAnswer(result, latest && ((nextMode) => {
            changeResponseMode(nextMode);
            setQuestion((current) => current || prompt);
            inputRef.current?.focus();
          }))
        )}
      </article>
    );
  });

  const shortcuts = integrated ? [
    ...(days === "all" && Object.hasOwn(DEMO_SHORTCUTS, patient?.id)
      ? DEMO_SHORTCUTS[patient.id] : []),
    { label: "Quais são os assuntos principais?", prompt: "/resumo" },
    { label: "Ver contagem por tema", prompt: "/temas" },
  ] : [
    ...PORTAL_EXTRACTIVE_SHORTCUTS,
    ...((days === "all" ? (LEGACY_SHORTCUTS[patient?.id] ?? []) : [])
      .map((label) => ({ label, prompt: label }))),
  ];
  const visibleShortcuts = mode === "ollama"
    ? TECHNICAL_SHORTCUTS
    : mode === "literature"
      ? LITERATURE_SHORTCUTS
      : mode === "combined"
        ? [...shortcuts.slice(0, 2), ...LITERATURE_SHORTCUTS]
        : shortcuts;

  const heading = mode === "ollama"
    ? "Apoio técnico em psicologia"
    : mode === "literature"
      ? "Consulta à literatura científica"
      : mode === "combined"
        ? `Diário + literatura · ${patient?.name || "paciente"}`
        : patient
          ? `Consulta assistida sobre relatos de ${patient.name}`
          : "Selecione um paciente para consultar os relatos";

  return (
    <section className={expanded ? `${styles.secCard} ${styles.copilotDock}` : styles.copilotDockClosed} aria-label="Copiloto">
      {resultsTarget && createPortal(
        <section id={responseId} className={`${styles.secCard} ${styles.copilotConversation}`}
          aria-label="Conversa do copiloto" hidden={!expanded || (!showShortcuts && !messages.length && !integrated)}>
          {showShortcuts && (
            <>
              <div className={styles.secCardHead}>
                <div>
                  <span className={styles.provenanceTag}>
                    {mode === "ollama" ? "APOIO TÉCNICO" : "COPILOTO RAG"}
                  </span>
                  <h2>{heading}</h2>
                  {(mode === "ollama" || mode === "literature") && (
                    <p>Perguntas temáticas; não inclua informações identificáveis de pacientes.</p>
                  )}
                  {mode === "combined" && (
                    <p>Relatos e literatura ficam em grupos separados; sem síntese clínica automática.</p>
                  )}
                </div>
              </div>
              {(mode === "ollama" || mode === "literature" || patient) && visibleShortcuts.length > 0 && (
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
          {integrated && (mode === "extractive" || mode === "ollama") && (
            <SavedAnswers
              key={`${mode}:${mode === "extractive" ? patient?.id || "" : ""}`}
              mode={mode}
              patientId={mode === "extractive" ? patient?.id || "" : ""}
              latestResult={messages.at(-1)?.result}
              renderAnswer={renderAnswer}
            />
          )}
          <div aria-live="polite">{responses}</div>
        </section>, resultsTarget,
      )}
      <button className={styles.copilotToggle} type="button"
        aria-label={expanded ? "Recolher Copiloto" : "Expandir Copiloto"}
        aria-expanded={expanded} aria-controls={`${composerId} ${responseId}`}
        title={expanded ? "Recolher Copiloto" : "Expandir Copiloto"}
        onClick={() => {
          focusComposer.current = !expanded;
          setExpanded(!expanded);
        }}>
        <span aria-hidden="true">{expanded ? "⌄" : "⌃"}</span>
      </button>
      <div id={composerId} hidden={!expanded}>
        <div className={styles.copilotControls}>
          {(mode === "extractive" || mode === "combined") && (
            <strong>{patient?.name ?? "Selecione um paciente"}</strong>
          )}
          {showPeriod && mode !== "ollama" && mode !== "literature" && <label>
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
          {showJump && messages.length > 0 && (
            <div className={styles.copilotResponseBar}>
              <button type="button" onClick={jumpToLatest}>Ir para a última mensagem</button>
            </div>
          )}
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
            aria-label={mode === "ollama"
              ? "Dúvida técnica sobre psicologia"
              : mode === "literature"
                ? "Pergunta sobre literatura científica"
                : "Mensagem ao copiloto"}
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
              : mode === "literature"
                ? "Pergunte sobre a literatura científica autorizada…"
                : mode === "combined"
                  ? "Pergunte sobre relatos e literatura (fontes separadas)…"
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
