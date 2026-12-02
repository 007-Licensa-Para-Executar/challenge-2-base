"use client";

import { useEffect, useRef, useState } from "react";
import cloud from "d3-cloud";
import { getMacroMeta, getValenceStatus } from "./wheelMath";
import styles from "./impactbench.module.css";

function formatDate(raw) {
  const d = new Date(Number(raw) || raw);
  if (Number.isNaN(d.getTime())) return "Data indisponível";
  return new Intl.DateTimeFormat("pt-BR", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(d);
}

export function TimelineAndReportsView({
  patient,
  entries,
  reports,
  longitudinal,
  days,
  onUploadReport,
  onRemoveReport,
}) {
  const [filterType, setFilterType] = useState("todos");
  const [reportError, setReportError] = useState("");
  const isDemo = Boolean(patient?.isDemo);

  const visibleEntries = (entries || []).filter((e) => {
    if (filterType === "audio") return e.input_type === "audio";
    if (filterType === "alerta") {
      return e.is_risk_emotion || e.agent1?.indicio_textual_risco === "presente";
    }
    return true;
  });

  async function handleFileSelect(event) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    const ext = file.name.split(".").pop()?.toLowerCase();
    if (!ext || !["pdf", "doc", "docx", "txt"].includes(ext)) {
      setReportError("Use arquivos PDF, DOC, DOCX ou TXT.");
      return;
    }
    setReportError("");
    await onUploadReport(file);
  }

  return (
    <div className={styles.secondaryContainer}>
      <div className={styles.secondaryGrid}>
        {/* COLUNA ESQUERDA: EVOLUÇÃO LONGITUDINAL & RELATÓRIOS */}
        <section className={styles.secCard}>
          <div className={styles.secCardHead}>
            <div>
              <span className={styles.provenanceTag}>COMPARAÇÃO LONGITUDINAL</span>
              <h2>Rotatividade de Subtemas (Agente 1)</h2>
            </div>
            <span className={styles.countPill}>{days === "all" ? "Histórico total" : `${days}d`}</span>
          </div>

          {longitudinal ? (
            <div className={styles.longitudinalGrid}>
              <p className={styles.longitudinalSummary}>{longitudinal.resumo_clinico_rotacao}</p>
              <div className={styles.deltaRow}>
                <div>
                  <strong>Emergentes ({longitudinal.subtemas_emergentes?.length || 0})</strong>
                  <p>{longitudinal.subtemas_emergentes?.join(", ") || "Nenhum novo subtema"}</p>
                </div>
                <div>
                  <strong>Persistentes ({longitudinal.subtemas_persistentes?.length || 0})</strong>
                  <p>{longitudinal.subtemas_persistentes?.join(", ") || "Nenhum persistente"}</p>
                </div>
                <div>
                  <strong>Rotacionados ({longitudinal.subtemas_rotacionados?.length || 0})</strong>
                  <p>{longitudinal.subtemas_rotacionados?.join(", ") || "Nenhum reduzido"}</p>
                </div>
              </div>
            </div>
          ) : (
            <p className={styles.mutedText}>
              Selecione uma janela temporal (7, 14 ou 30 dias) para comparar com o período imediatamente anterior.
            </p>
          )}

          <hr className={styles.secDivider} />

          <div className={styles.secCardHead}>
            <div>
              <span className={styles.provenanceTag}>ARQUIVOS CLÍNICOS</span>
              <h2>Relatórios pós-consulta ({reports.length})</h2>
            </div>
            {!isDemo && (
              <label className={styles.uploadLabelBtn}>
                Selecionar arquivo
                <input
                  type="file"
                  accept=".pdf,.doc,.docx,.txt"
                  onChange={handleFileSelect}
                  hidden
                />
              </label>
            )}
          </div>
          {isDemo && (
            <p className={styles.mutedText}>Anexos ficam habilitados apenas para pacientes reais cadastrados.</p>
          )}
          {reportError && <p className={styles.ragErr}>{reportError}</p>}

          {reports.length > 0 ? (
            <ul className={styles.reportListCompact}>
              {reports.map((rep) => (
                <li key={rep.id}>
                  <div>
                    <strong>{rep.fileName}</strong>
                    <small>{formatDate(rep.uploadedAt)}</small>
                  </div>
                  {!isDemo && (
                    <button type="button" onClick={() => onRemoveReport(rep.id)}>
                      Remover
                    </button>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p className={styles.mutedText}>Nenhum relatório pós-consulta anexado ainda.</p>
          )}
        </section>

        {/* COLUNA DIREITA: LINHA DO TEMPO COMPLETA DE RELATOS E ÁUDIOS */}
        <section className={styles.secCard}>
          <div className={styles.secCardHead}>
            <div>
              <span className={styles.provenanceTag}>REGISTROS CRONOLÓGICOS</span>
              <h2>Linha do Tempo do Paciente ({visibleEntries.length})</h2>
            </div>
            <div className={styles.inlineFilterTabs}>
              {[
                { key: "todos", label: "Tudo" },
                { key: "audio", label: "Áudios" },
                { key: "alerta", label: "Com alerta" },
              ].map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  className={filterType === tab.key ? styles.tabActiveSmall : styles.tabSmall}
                  onClick={() => setFilterType(tab.key)}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          {visibleEntries.length === 0 ? (
            <p className={styles.mutedText}>Nenhum registro encontrado neste filtro.</p>
          ) : (
            <ol className={styles.timelineList}>
              {visibleEntries.map((entry) => {
                const macroLabel = getMacroMeta(entry.theme_macro).label;
                const status = getValenceStatus(entry.polarity_score, entry.is_risk_emotion);
                const subs = entry.agent1?.subtemas || [];
                return (
                  <li key={entry.id} className={styles.timelineItem}>
                    <div className={styles.timelineTop}>
                      <div className={styles.timelineTags}>
                        <span className={styles.macroPill}>{macroLabel}</span>
                        <span className={`${styles.statusBadge} ${styles[status.badgeClass]}`}>
                          {entry.sub_emotion_symbol} {entry.character} · {entry.sub_emotion_name}
                        </span>
                        {entry.input_type === "audio" && (
                          <span className={styles.audioChip}>Áudio {entry.audio_duration || ""}</span>
                        )}
                      </div>
                      <time>{formatDate(entry.created_at)}</time>
                    </div>
                    <p className={styles.timelineText}>{entry.text}</p>
                    {entry.audio_data && (
                      <audio controls src={entry.audio_data} className={styles.audioPlayer} />
                    )}
                    {subs.length > 0 && (
                      <div className={styles.timelineSubs}>
                        <span>Agente 1:</span>
                        {subs.map((s, idx) => (
                          <span key={idx} className={styles.subChip}>{s.nome}</span>
                        ))}
                      </div>
                    )}
                  </li>
                );
              })}
            </ol>
          )}
        </section>
      </div>
    </div>
  );
}

export function CopilotRagView({ patient, days }) {
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState("extractive");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const activePatientIdRef = useRef(patient?.id || "");
  activePatientIdRef.current = patient?.id || "";
  const ragRequestIdRef = useRef(0);
  const ragAbortRef = useRef(null);

  useEffect(() => {
    ragRequestIdRef.current += 1;
    ragAbortRef.current?.abort();
    ragAbortRef.current = null;
    setQuestion("");
    setResult(null);
    setError("");
    setLoading(false);
  }, [patient?.id]);

  useEffect(() => {
    return () => {
      ragAbortRef.current?.abort();
    };
  }, []);

  const suggestions = [
    "Quais relatos mencionam estresse ou sobrecarga no trabalho?",
    "Em quais momentos houve dificuldade de sono ou sinais físicos?",
    "Que episódios positivos ou de acolhimento apareceram no período?",
    "Existem indícios de risco emocional que merecem atenção prioritária?",
  ];

  async function submitRag(qText) {
    const targetPatientId = patient?.id;
    const q = (qText || question).trim();
    if (!q || !targetPatientId) return;

    const requestId = ++ragRequestIdRef.current;
    ragAbortRef.current?.abort();
    const controller = new AbortController();
    ragAbortRef.current = controller;

    setQuestion(q);
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/psicologa/rag", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: controller.signal,
        body: JSON.stringify({
          patientId: targetPatientId,
          question: q,
          days,
          generationMode: mode,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.message || "Falha ao executar consulta RAG.");
      if (
        controller.signal.aborted ||
        ragRequestIdRef.current !== requestId ||
        activePatientIdRef.current !== targetPatientId
      ) {
        return;
      }
      setResult(data);
    } catch (err) {
      if (
        controller.signal.aborted ||
        err?.name === "AbortError" ||
        ragRequestIdRef.current !== requestId ||
        activePatientIdRef.current !== targetPatientId
      ) {
        return;
      }
      setError(err.message);
    } finally {
      if (
        !controller.signal.aborted &&
        ragRequestIdRef.current === requestId &&
        activePatientIdRef.current === targetPatientId
      ) {
        setLoading(false);
      }
    }
  }

  return (
    <div className={styles.secondaryContainer}>
      <section className={styles.secCard}>
        <div className={styles.secCardHead}>
          <div>
            <span className={styles.provenanceTag}>COPILOTO RAG CLÍNICO · BM25 + CITAÇÃO LITERAL</span>
            <h2>Consulta assistida sobre relatos de {patient?.name}</h2>
          </div>
          <label className={styles.modeSelectWrap}>
            Modo:
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="extractive">Extrativo (BM25 instantâneo)</option>
              <option value="ollama">Síntese LLM local (Ollama)</option>
            </select>
          </label>
        </div>

        <p className={styles.mutedText}>
          Todas as respostas citam trechos literais preservados do diário no recorte de tempo ativo.
          Protótipo de apoio — não emite diagnóstico nem substitui avaliação clínica.
        </p>

        <div className={styles.ragQuickChips}>
          {suggestions.map((s) => (
            <button key={s} type="button" onClick={() => submitRag(s)}>
              {s}
            </button>
          ))}
        </div>

        <form
          className={styles.ragFormLarge}
          onSubmit={(e) => {
            e.preventDefault();
            submitRag(question);
          }}
        >
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Faça uma pergunta clínica sobre a trajetória do paciente..."
          />
          <button type="submit" disabled={loading || !question.trim()}>
            {loading ? "Consultando..." : "Consultar histórico"}
          </button>
        </form>

        {error && <p className={styles.ragErr}>{error}</p>}

        {result && (
          <div className={styles.ragFullResult}>
            <div className={styles.ragResultMeta}>
              <span className={styles.macroPill}>
                Status: {result.status === "ok" ? "Fundamentado" : result.status}
              </span>
              <span>Registros elegíveis: {result.eligible_records}</span>
              <span>Modo: {result.generation_mode}</span>
            </div>
            <div className={styles.ragAnswerBanner}>
              <strong>Síntese fundamentada</strong>
              <p>{result.answer}</p>
            </div>
            {result.evidence?.length > 0 && (
              <div className={styles.ragEvidenceCards}>
                {result.evidence.map((ev) => (
                  <article key={ev.chunk_id} className={styles.ragEvCard}>
                    <blockquote>“{ev.quote}”</blockquote>
                    <footer>
                      <span>{ev.source_title}</span>
                      <time>{formatDate(ev.recorded_at)}</time>
                      <span>Relevância {Number(ev.score).toFixed(2)}</span>
                    </footer>
                  </article>
                ))}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

const EMPTY_WORDS = [];
const WORD_CLOUD_COLORS = ["#111111", "#292929", "#424242", "#5b5b5b", "#747474"];

function createSeededRandom(words) {
  let seed = 2166136261;
  const source = words.map((word) => word.text + word.count).join("|");
  for (let index = 0; index < source.length; index += 1) {
    seed = Math.imul(seed ^ source.charCodeAt(index), 16777619) >>> 0;
  }
  return () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return 0.35 + (seed / 4294967296) * 0.3;
  };
}

export function WordCloudView({ patient, days }) {
  const [wordCloud, setWordCloud] = useState(null);
  const [placedWords, setPlacedWords] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const cloudRef = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    if (!patient?.id) {
      setWordCloud(null);
      setLoading(false);
      setError("");
      return () => controller.abort();
    }

    async function loadWordCloud() {
      setLoading(true);
      setWordCloud(null);
      setError("");
      try {
        const params = new URLSearchParams({ days });
        const response = await fetch(
          "/api/psicologa/paciente/" + encodeURIComponent(patient.id) + "/palavras?" + params,
          { cache: "no-store", signal: controller.signal },
        );
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.message || "Não foi possível carregar a nuvem.");
        setWordCloud(payload.wordCloud);
      } catch (requestError) {
        if (!controller.signal.aborted) {
          setError(requestError instanceof Error ? requestError.message : "Não foi possível carregar a nuvem.");
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }

    void loadWordCloud();
    return () => controller.abort();
  }, [patient?.id, days]);

  const words = wordCloud?.words || EMPTY_WORDS;
  const entryCount = wordCloud?.entryCount || 0;
  const counts = words.map((item) => item.count);
  const minCount = counts.length ? Math.min(...counts) : 0;
  const maxCount = counts.length ? Math.max(...counts) : 0;

  useEffect(() => {
    setPlacedWords([]);
    if (!words.length || !cloudRef.current) return undefined;

    let active = true;
    let layout = null;
    const container = cloudRef.current;
    const sourceWords = words.map((item) => {
      const frequency = maxCount > minCount
        ? Math.sqrt((item.count - minCount) / (maxCount - minCount))
        : 0.45;
      return {
        text: item.word,
        original: item.word,
        count: item.count,
        size: Math.round(16 + frequency * 14),
      };
    });
    const targetWordCount = Math.min(sourceWords.length * 4, 96);
    const layoutWords = sourceWords.map((word, index) => ({ ...word, key: `${index}-0` }));
    for (let copy = 1; layoutWords.length < targetWordCount; copy += 1) {
      sourceWords.forEach((word, index) => {
        if (layoutWords.length < targetWordCount) {
          layoutWords.push({
            ...word,
            key: `${index}-${copy}`,
            size: Math.max(12, Math.round(word.size * (0.82 ** copy))),
          });
        }
      });
    }

    function placeWords() {
      const bounds = container.getBoundingClientRect();
      const size = Math.floor(bounds.width);
      if (!size) return;
      container.style.height = `${size}px`;
      const circleRadius = size / 2 - 4;

      layout?.stop();
      layout = cloud()
        .size([size, size])
        .words(layoutWords)
        .font("Arial")
        .fontWeight("bold")
        .fontSize((word) => word.size)
        .padding(1)
        .rotate((word, index) => (index % 5 === 2 && word.text.length <= 18 ? 90 : 0))
        .spiral("archimedean")
        .random(createSeededRandom(layoutWords))
        .timeInterval(24)
        .on("end", (placed) => {
          if (active) {
            setPlacedWords(placed.filter((word) => {
              const farthestX = Math.abs(word.x) + Math.max(Math.abs(word.x0), Math.abs(word.x1));
              const farthestY = Math.abs(word.y) + Math.max(Math.abs(word.y0), Math.abs(word.y1));
              return Math.hypot(farthestX, farthestY) <= circleRadius;
            }));
          }
        });
      layout.start();
    }

    placeWords();
    const resizeObserver = new ResizeObserver(placeWords);
    resizeObserver.observe(container);

    return () => {
      active = false;
      resizeObserver.disconnect();
      layout?.stop();
    };
  }, [words, minCount, maxCount]);

  return (
    <div className={styles.secondaryContainer}>
      <section
        className={`${styles.secCard} ${styles.wordCloudCard}`}
        aria-label="Nuvem de palavras dos relatos"
        aria-busy={loading || (!wordCloud && !error)}
      >
        {loading || (!wordCloud && !error) ? (
          <p className={styles.mutedText} role="status">Carregando nuvem de palavras…</p>
        ) : error ? (
          <p className={styles.ragErr} role="alert">{error}</p>
        ) : words.length > 0 ? (
          <figure className={styles.wordCloudFigure} aria-label="Nuvem de palavras">
            <div ref={cloudRef} className={styles.wordCloud} role="list" aria-label="Termos ordenados pelo número de relatos">
              {placedWords.map((word, index) => (
                <span
                  key={word.key}
                  className={styles.wordCloudWord}
                  style={{
                    left: `calc(50% + ${word.x}px)`,
                    top: `calc(50% + ${word.y}px)`,
                    color: WORD_CLOUD_COLORS[index % WORD_CLOUD_COLORS.length],
                    fontSize: word.size,
                    transform: `translate(-50%, -50%) rotate(${word.rotate}deg)`,
                  }}
                  role="listitem"
                  aria-label={word.original + ", " + word.count + " " + (word.count === 1 ? "relato" : "relatos")}
                  title={word.count + " " + (word.count === 1 ? "relato" : "relatos")}
                >
                  {word.text}
                </span>
              ))}
            </div>
          </figure>
        ) : (
          <p className={styles.mutedText} role="status">
            {entryCount === 0
              ? "Nenhum relato encontrado neste período."
              : "Não há palavras para exibir após a remoção das stopwords."}
          </p>
        )}
      </section>
    </div>
  );
}
