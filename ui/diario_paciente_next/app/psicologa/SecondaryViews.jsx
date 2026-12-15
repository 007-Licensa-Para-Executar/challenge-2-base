"use client";

import { useEffect, useRef, useState } from "react";
import cloud from "d3-cloud";
import TemporalEvolutionPanel from "./TemporalEvolutionPanel";
import { entryHasTextualRisk, getMacroMeta, getValenceStatus } from "./wheelMath";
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
  isLoading = false,
  loadError = "",
  onUploadReport,
  onRemoveReport,
  onRetryAnalysis,
  onOpenEntryInInsight,
  reprocessing = false,
}) {
  const [filterType, setFilterType] = useState("todos");
  const [reportError, setReportError] = useState("");
  const canEditReports = Boolean(patient && (!patient.isDemo || patient.canEditPresentation));

  const visibleEntries = (entries || []).filter((e) => {
    if (filterType === "audio") return e.input_type === "audio";
    if (filterType === "alerta") {
      return entryHasTextualRisk(e);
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

  if (isLoading) {
    return (
      <div className={styles.secondaryContainer}>
        <section className={styles.secCard} role="status" aria-live="polite">
          <p className={styles.mutedText}>Carregando a linha do tempo do paciente…</p>
        </section>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className={styles.secondaryContainer}>
        <section className={styles.secCard} role="alert">
          <p className={styles.mutedText}>{loadError}</p>
        </section>
      </div>
    );
  }

  return (
    <div className={styles.secondaryContainer}>
      <TemporalEvolutionPanel
        entries={entries}
        days={days}
        onOpenEntryInInsight={onOpenEntryInInsight}
      />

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
            {canEditReports && (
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
          {!canEditReports && (
            <p className={styles.mutedText}>Anexos indisponíveis para este caso de exemplo.</p>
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
                  {canEditReports && (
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
                { key: "alerta", label: "Indício textual" },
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
                const status = getValenceStatus(
                  entry.polarity_score,
                  entryHasTextualRisk(entry),
                );
                const subs = entry.agent1?.subtemas || [];
                return (
                  <li key={entry.id} className={styles.timelineItem}>
                    <div className={styles.timelineTop}>
                      <div className={styles.timelineTags}>
                        <span className={styles.macroPill}>{macroLabel}</span>
                        <span
                          className={`${styles.statusBadge} ${styles[status.badgeClass]}`}
                          title={status.description}
                        >
                          {status.label}
                        </span>
                        <span>
                          {entry.sub_emotion_symbol} {entry.character} · {entry.sub_emotion_name}
                        </span>
                        {entry.input_type === "audio" && (
                          <span className={styles.audioChip}>Áudio {entry.audio_duration || ""}</span>
                        )}
                      </div>
                      <time>{formatDate(entry.created_at)}</time>
                    </div>
                    <p className={styles.timelineText}>
                      {entry.protected
                        ? `Trechos citados no texto tratado: ${entry.text || "Sem citação disponível."}`
                        : entry.text}
                    </p>
                    {entry.audio_data && (
                      <audio controls src={entry.audio_data} className={styles.audioPlayer} />
                    )}
                    {onRetryAnalysis && ["pending", "failed"].includes(entry.analysis_status) && (
                      <div className={styles.timelineSubs}>
                        <span>{entry.analysis_status === "failed" ? "Análise não concluída" : "Análise pendente"}</span>
                        <button type="button" disabled={reprocessing} onClick={() => void onRetryAnalysis(entry.id)}>
                          Tentar análise
                        </button>
                      </div>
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

const EMPTY_WORDS = [];
const WORD_CLOUD_COLORS = [
  "#e11d48", // rosa/vermelho vibrante
  "#ea580c", // laranja
  "#d97706", // âmbar
  "#16a34a", // verde
  "#0284c7", // azul
  "#db2777", // magenta
  "#7c3aed", // roxo
  "#dc2626", // vermelho
  "#0d9488", // teal
];

function isInsideHeadSilhouette(nx, ny) {
  // Crânio principal (elipse superior)
  const cranium = ((nx + 0.05) / 0.86) ** 2 + ((ny + 0.14) / 0.72) ** 2 <= 1;
  // Rosto / mandíbula voltada para a direita
  const face = nx >= 0.05 && nx <= 0.88 && ny >= -0.22 && ny <= 0.44 && (nx - 0.05) * 0.65 + (ny + 0.1) * 0.35 <= 0.68;
  // Pescoço na base
  const neck = nx >= -0.34 && nx <= 0.16 && ny > 0.42 && ny <= 0.88;
  return cranium || face || neck;
}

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

export function WordCloudView({ patient, days, analysisRevision }) {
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
  }, [patient?.id, days, analysisRevision]);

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
    const targetWordCount = Math.min(sourceWords.length * 6, 150);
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
      const halfSize = size / 2 - 4;

      layout?.stop();
      layout = cloud()
        .size([size, size])
        .words(layoutWords)
        .font("Arial")
        .fontWeight("bold")
        .fontSize((word) => word.size)
        .padding(0.5)
        .rotate((word, index) => (index % 5 === 2 && word.text.length <= 18 ? 90 : 0))
        .spiral("archimedean")
        .random(createSeededRandom(layoutWords))
        .timeInterval(24)
        .on("end", (placed) => {
          if (active) {
            setPlacedWords(placed.filter((word) => {
              const nx = word.x / halfSize;
              const ny = word.y / halfSize;
              return isInsideHeadSilhouette(nx, ny);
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
