"use client";

import { useEffect, useState } from "react";
import {
  entryHasRiskUncertainty,
  entryHasTextualRisk,
  getValenceStatus,
  lexicalDivergenceNote,
} from "./wheelMath";
import styles from "./impactbench.module.css";

function formatDateTime(ts) {
  if (!ts) return "Sem data";
  const d = new Date(Number(ts) || ts);
  if (Number.isNaN(d.getTime())) return "Sem data";
  return new Intl.DateTimeFormat("pt-BR", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(d);
}

function formatSentiment(value) {
  const labels = {
    alegria: "Alegria",
    tristeza: "Tristeza",
    raiva: "Raiva",
    medo: "Medo",
    preocupacao: "Preocupação",
    frustracao: "Frustração",
    calma: "Calma",
    nao_identificado: "Não identificado",
  };
  return labels[value] || "Não identificado";
}

const EMOTION_LABELS_PT = {
  alegria: "Alegria",
  tristeza: "Tristeza",
  raiva: "Raiva",
  medo: "Medo",
  nojo: "Nojo",
  nojinho: "Nojinho",
  surpresa: "Surpresa",
  neutro: "Neutro",
};

const MODEL_SOURCE_LABELS = {
  baseline_tfidf: "TF-IDF treinado",
  contingency: "Contingência (14 frases)",
  legacy_dist: "Modelo legado",
  injected: "Pipeline injetado",
  heuristic_fallback: "Fallback local",
  unknown: "Origem desconhecida",
};

const RULE_LABELS = {
  R1_hostility: "R1 — hostilidade",
  R2_positive_polarity_veto: "R2 — veto de polaridade positiva",
  R3_grief: "R3 — luto/perda",
  R4_disgust: "R4 — aversão/nojo",
  R5_assessment_anxiety: "R5 — ansiedade avaliativa",
  R6_dejection: "R6 — desânimo",
  R7_negative_polarity_veto: "R7 — veto de polaridade negativa",
};

function formatEmotionLabel(value) {
  const key = String(value || "").toLowerCase();
  return EMOTION_LABELS_PT[key] || (key ? key : "—");
}

function formatConfidencePct(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  return `${Math.round(Math.max(0, Math.min(1, n)) * 100)}%`;
}

function EmotionProvenanceBlock({ provenance }) {
  if (!provenance || Number(provenance.schema_version) !== 1) {
    return (
      <div className={styles.emotionProvenanceBox}>
        <span className={styles.provenanceTag}>CLASSIFICAÇÃO EMOCIONAL</span>
        <p className={styles.emotionProvenanceLegacy}>
          Origem detalhada da classificação não registrada.
        </p>
      </div>
    );
  }

  const modelLabel =
    MODEL_SOURCE_LABELS[provenance.model_source] ||
    provenance.model_source ||
    "Origem desconhecida";
  const heuristics = provenance.heuristics || {};
  const applied = Boolean(heuristics.applied);
  const confChanged = Boolean(heuristics.confidence_changed);
  const finalNote = confChanged
    ? "confiança ajustada pela regra (não é certeza estatística da rede)"
    : "confiança da rede";

  return (
    <div className={styles.emotionProvenanceBox}>
      <span className={styles.provenanceTag}>CLASSIFICAÇÃO EMOCIONAL</span>
      <dl className={styles.emotionProvenanceList}>
        <div>
          <dt>Modelo</dt>
          <dd>{modelLabel}</dd>
        </div>
        {provenance.heuristic_profile ? (
          <div>
            <dt>Perfil heurístico</dt>
            <dd>{String(provenance.heuristic_profile)}</dd>
          </div>
        ) : null}
        <div>
          <dt>Previsão da rede</dt>
          <dd>
            {formatEmotionLabel(provenance.raw?.emotion)} — confiança{" "}
            {formatConfidencePct(provenance.raw?.confidence)}
          </dd>
        </div>
        {applied ? (
          <>
            <div>
              <dt>Classificação final</dt>
              <dd>
                {formatEmotionLabel(provenance.final?.emotion)} — {finalNote}{" "}
                ({formatConfidencePct(provenance.final?.confidence)})
              </dd>
            </div>
            <div>
              <dt>Intervenção</dt>
              <dd>
                {RULE_LABELS[heuristics.rule_id] || heuristics.rule_id || "Regra heurística"}
                {heuristics.rule_variant ? ` · ${heuristics.rule_variant}` : ""}
                {heuristics.label_changed ? " · rótulo alterado" : " · rótulo preservado"}
              </dd>
            </div>
          </>
        ) : (
          <div>
            <dt>Classificação do modelo</dt>
            <dd>
              {formatEmotionLabel(provenance.final?.emotion || provenance.raw?.emotion)} — confiança{" "}
              {formatConfidencePct(provenance.final?.confidence ?? provenance.raw?.confidence)}
              {" "}(sem intervenção heurística)
            </dd>
          </div>
        )}
        {provenance.sub_emotion?.source && (
          <div>
            <dt>Sub-sentimento</dt>
            <dd>
              origem:{" "}
              {provenance.sub_emotion.source === "ollama"
                ? "refinado pelo Ollama"
                : provenance.sub_emotion.source === "keyword_match"
                  ? "correspondência lexical"
                  : "padrão da emoção"}
            </dd>
          </div>
        )}
      </dl>
      <p className={styles.emotionProvenanceDisclaimer}>
        Estimativa experimental. Heurística não é diagnóstico. Polaridade e indício textual de risco
        são canais separados.
      </p>
    </div>
  );
}

function renderHighlightedText(text, span) {
  const full = String(text || "");
  if (!span) return full;

  const characters = Array.from(full);
  const literal = characters.slice(span.start_char, span.end_char).join("");
  if (literal === span.quote_text) {
    return <>
      {characters.slice(0, span.start_char).join("")}
      <mark className={styles.literalHighlight}>{literal}</mark>
      {characters.slice(span.end_char).join("")}
    </>;
  }

  let start = Number(span.start_char);
  let end = Number(span.end_char);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start || end > full.length) {
    const idx = span.quote_text ? full.indexOf(span.quote_text) : -1;
    if (idx < 0) return full;
    start = idx;
    end = idx + span.quote_text.length;
  }

  return (
    <>
      {full.slice(0, start)}
      <mark className={styles.literalHighlight}>{full.slice(start, end)}</mark>
      {full.slice(end)}
    </>
  );
}

export default function DrillDownPanel({
  geometry,
  wheel,
  longitudinal,
  selectedThemeId,
  selectedSubtopicKey,
  selectedOccurrence,
  isDemo,
  days,
  onShowEvidence,
  onAskCopilot,
  onAskLiteratureAboutTheme,
  onSelectTheme,
  onSelectSubtopic,
  onSelectOccurrence,
  onResetSelection,
  onSaveAnnotation,
}) {
  const { ring1, ring2, isEmpty } = geometry;
  const activeMacro = ring1.find((m) => m.id === selectedThemeId) || null;
  const activeSub = ring2.find((s) => s.key === selectedSubtopicKey) || null;

  // Edição clínica de subtema pela psicóloga (mantém proveniência do Agente 1)
  const [editingSub, setEditingSub] = useState(false);
  const [editName, setEditName] = useState("");
  const [editNote, setEditNote] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

  useEffect(() => {
    setEditingSub(false);
    setEditName(activeSub?.label || "");
    setEditNote(activeSub?.clinicalNote || "");
  }, [activeSub]);

  async function handleSaveEdit(e) {
    e.preventDefault();
    if (!activeSub || !editName.trim() || !onSaveAnnotation) return;
    setSavingEdit(true);
    try {
      await onSaveAnnotation({
        macroTema: activeSub.parentId,
        originalName: activeSub.originalName,
        displayName: editName.trim(),
        clinicalNote: editNote.trim(),
      });
      setEditingSub(false);
    } finally {
      setSavingEdit(false);
    }
  }

  const showFourthColumn = Boolean(selectedOccurrence && activeSub);
  const totalEntriesCount = ring1.reduce((acc, m) => acc + (m.mencoes || 0), 0);

  return (
    <aside
      className={`${styles.detailsShell} ${showFourthColumn ? styles.detailsShellExpanded : ""}`}
      aria-label="Detalhamento hierárquico de temas, subtemas e evidências"
    >
      {/* COLUNA 3: VISÃO GERAL -> MACRO-TEMA (ANEL 1) -> SUBTEMA (ANEL 2) -> OCORRÊNCIAS */}
      <div className={styles.detailsPrimaryCol}>
        <div className={styles.detailsHeader}>
          <nav className={styles.breadcrumb} aria-label="Navegação na roda">
            <button
              type="button"
              className={!activeMacro ? styles.crumbActive : styles.crumbLink}
              onClick={onResetSelection}
            >
              Todos
            </button>
            <span className={styles.crumbSep} aria-hidden="true">›</span>
            {!activeMacro ? (
              <span className={styles.crumbActive}>Temas</span>
            ) : !activeSub ? (
              <span className={styles.crumbActive}>{activeMacro.label}</span>
            ) : (
              <>
                <button
                  type="button"
                  className={styles.crumbLink}
                  onClick={() => onSelectTheme(activeMacro.id)}
                >
                  {activeMacro.label}
                </button>
                <span className={styles.crumbSep} aria-hidden="true">›</span>
                <span className={styles.crumbActive}>{activeSub.label}</span>
              </>
            )}
          </nav>

          {(activeMacro || activeSub || selectedOccurrence) && (
            <button
              type="button"
              className={styles.closeIconBtn}
              title="Limpar seleção"
              aria-label="Voltar para visão geral de temas"
              onClick={onResetSelection}
            >
              ✕
            </button>
          )}
        </div>

        <div className={styles.detailsScroll}>
          {/* NÍVEL 0: VISÃO GERAL DOS MACRO-TEMAS (ANEL 1) */}
          {!activeMacro && (
            <>
              <div className={styles.panelIntro}>
                <h2>Temas identificados ({isEmpty ? 0 : ring1.length})</h2>
                <p>
                  O círculo interno mostra os temas. Clique em qualquer tema na lista ou na roda
                  para inspecionar seus sub-temas.
                </p>
              </div>

              {longitudinal &&
                (longitudinal.subtemas_emergentes?.length > 0 ||
                  longitudinal.subtemas_persistentes?.length > 0) && (
                  <div className={styles.longitudinalMini}>
                    <span>Rotação longitudinal ({wheel?.periodo || "Período"})</span>
                    <div className={styles.deltaBadges}>
                      {longitudinal.subtemas_emergentes?.length > 0 && (
                        <span className={styles.deltaNew}>
                          +{longitudinal.subtemas_emergentes.length} emergentes
                        </span>
                      )}
                      {longitudinal.subtemas_persistentes?.length > 0 && (
                        <span className={styles.deltaKeep}>
                          {longitudinal.subtemas_persistentes.length} persistentes
                        </span>
                      )}
                    </div>
                  </div>
                )}

              <div className={styles.drillCardList}>
                {ring1.map((macro) => {
                  const status = getValenceStatus(macro.polarity, false);
                  const total = Math.max(1, macro.counts.positive + macro.counts.neutral + macro.counts.negative);
                  const posPct = Math.round((macro.counts.positive / total) * 100);
                  const negPct = Math.round((macro.counts.negative / total) * 100);
                  const neuPct = Math.max(0, 100 - posPct - negPct);

                  return (
                    <button
                      key={macro.id}
                      type="button"
                      className={styles.drillCard}
                      disabled={isEmpty}
                      onClick={() => onSelectTheme(macro.id)}
                    >
                      <div className={styles.drillCardTop}>
                        <strong>{macro.label}</strong>
                        <span className={styles.countPill}>
                          {macro.mencoes}/{Math.max(totalEntriesCount, macro.mencoes)} relatos
                        </span>
                      </div>
                      <p className={styles.drillCardDesc}>{macro.description}</p>
                      {!isEmpty && (
                        <>
                          <div className={styles.miniSegmentedBar} aria-hidden="true">
                            <span style={{ width: `${negPct}%`, background: "#ef4444" }} />
                            <span style={{ width: `${neuPct}%`, background: "#cbd5e1" }} />
                            <span style={{ width: `${posPct}%`, background: "#22c55e" }} />
                          </div>
                          <div className={styles.drillCardFooter}>
                            <span className={styles.valenceDotLabel} title={status.description}>
                              <i style={{ background: status.dotColor }} aria-hidden="true" />
                              {status.label}
                            </span>
                            <span className={styles.subCountHint}>
                              {macro.subtemas.length} subtema(s) ›
                            </span>
                          </div>
                        </>
                      )}
                    </button>
                  );
                })}
              </div>
            </>
          )}

          {/* NÍVEL 1: TEMA SELECIONADO -> LISTA DE SUBTEMAS DO AGENTE 1 (ANEL 2) */}
          {activeMacro && !activeSub && (
            <>
              <div className={styles.selectedHeaderBox}>
                <span className={styles.provenanceTag}>ANEL 1 · REDE NEURAL (MLP)</span>
                <h2>{activeMacro.label}</h2>
                <p>{activeMacro.description}</p>
                <div className={styles.statsInline}>
                  <span>{activeMacro.mencoes} relato(s)</span>
                  <span>·</span>
                  <span>{activeMacro.counts.positive} polaridade positiva</span>
                  <span>·</span>
                  <span>{activeMacro.counts.negative} polaridade negativa</span>
                  {activeMacro.counts.review > 0 && (
                    <>
                      <span>·</span>
                      <span>{activeMacro.counts.review} indício textual</span>
                    </>
                  )}
                </div>
                {typeof onAskLiteratureAboutTheme === "function" && (
                  <div className={styles.ragQuickChips}>
                    <button
                      type="button"
                      onClick={() =>
                        onAskLiteratureAboutTheme(activeMacro.id, { label: activeMacro.label })
                      }
                    >
                      Pesquisar literatura sobre este tema
                    </button>
                  </div>
                )}
              </div>

              <p className={styles.groupHeading}>Sub-temas ({activeMacro.subtemas.length})</p>

              <div className={styles.drillCardList}>
                {activeMacro.subtemas.map((sub) => {
                  const hasRiskOcc = sub.occurrences.some((o) => entryHasTextualRisk(o.entry));
                  const status = getValenceStatus(sub.polarity, hasRiskOcc);
                  const divergence = sub.occurrences
                    .map((o) => lexicalDivergenceNote(o.entry.polarity_score, o.entry.agent1?.validation))
                    .find(Boolean);
                  return (
                    <button
                      key={sub.key}
                      type="button"
                      className={styles.drillCard}
                      onClick={() => onSelectSubtopic(activeMacro.id, sub.key)}
                    >
                      <div className={styles.drillCardTop}>
                        <strong>{sub.label}</strong>
                        <span className={styles.countPill}>{sub.occurrences.length || sub.mencoes} ocorr.</span>
                      </div>
                      <p className={styles.drillCardDesc}>
                        {sub.occurrences?.[0]?.description || "Subtema extraído literalmente dos trechos."}
                      </p>
                      <div className={styles.drillCardFooter}>
                        <span
                          className={`${styles.statusBadge} ${styles[status.badgeClass]}`}
                          title={status.description}
                        >
                          {status.label}
                        </span>
                        {divergence && <span className={styles.provenanceMini}>{divergence}</span>}
                        <span className={styles.provenanceMini}>
                          {sub.editedByPsychologist ? "Editado · ref. Agente 1" : "Agente 1"}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </>
          )}

          {/* NÍVEL 2: SUBTEMA SELECIONADO -> LISTA DE OCORRÊNCIAS LITERAIS */}
          {activeSub && (
            <>
              <div className={styles.selectedHeaderBox}>
                <div className={styles.subtopicTagRow}>
                  <span className={styles.provenanceTag}>
                    ANEL 2 · {activeSub.editedByPsychologist ? "EDITADO (ORIGEM AGENTE 1)" : "AGENTE 1"}
                  </span>
                  {!isDemo && (
                    <button
                      type="button"
                      className={styles.editSubBtn}
                      onClick={() => setEditingSub((prev) => !prev)}
                    >
                      {editingSub ? "Cancelar" : "Editar / nota"}
                    </button>
                  )}
                </div>
                <h2>{activeSub.label}</h2>
                {activeSub.editedByPsychologist && activeSub.originalName !== activeSub.label && (
                  <p className={styles.originalProvenanceNote}>
                    Rótulo original do Agente 1: <em>{activeSub.originalName}</em>
                  </p>
                )}
                {activeSub.clinicalNote && (
                  <p className={styles.clinicalNoteBox}>{activeSub.clinicalNote}</p>
                )}

                {editingSub && (
                  <form className={styles.annotationForm} onSubmit={handleSaveEdit}>
                    <label>
                      Nome clínico do subtema
                      <input
                        type="text"
                        value={editName}
                        onChange={(e) => setEditName(e.target.value)}
                        maxLength={80}
                        required
                      />
                    </label>
                    <label>
                      Anotação clínica da psicóloga
                      <textarea
                        rows={2}
                        value={editNote}
                        onChange={(e) => setEditNote(e.target.value)}
                        placeholder="Observação clínica (preserva citação original)..."
                        maxLength={600}
                      />
                    </label>
                    <button type="submit" className={styles.saveNoteBtn} disabled={savingEdit}>
                      {savingEdit ? "Salvando..." : "Salvar anotação"}
                    </button>
                  </form>
                )}
              </div>

              <p className={styles.groupHeading}>
                Evidências literais ({activeSub.occurrences.length}) — clique para abrir
              </p>

              <div className={styles.drillCardList}>
                {activeSub.occurrences.map((occ) => {
                  const isRisk = entryHasTextualRisk(occ.entry);
                  const status = getValenceStatus(occ.entry.polarity_score, isRisk);
                  const isOpen = selectedOccurrence?.occurrenceId === occ.occurrenceId;

                  return (
                    <button
                      key={occ.occurrenceId}
                      type="button"
                      className={`${styles.occurrenceRow} ${isOpen ? styles.occurrenceSelected : ""}`}
                      onClick={() => onSelectOccurrence(occ)}
                    >
                      <div className={styles.occurrenceTop}>
                        <span className={styles.occurrenceQuotePreview}>
                          “{occ.primarySpan?.quote_text || occ.entry.text.slice(0, 90)}”
                        </span>
                        <span
                          className={`${styles.statusBadge} ${styles[status.badgeClass]}`}
                          title={status.description}
                        >
                          {status.label}
                        </span>
                      </div>
                      <div className={styles.occurrenceMeta}>
                        <span>{formatDateTime(occ.entry.created_at)}</span>
                        <span>·</span>
                        <span>
                          {occ.entry.sub_emotion_symbol} {occ.entry.sub_emotion_name}
                        </span>
                        {occ.entry.input_type === "audio" && (
                          <span className={styles.audioChip}>Áudio</span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            </>
          )}
        </div>
      </div>

      {/* COLUNA 4 (DESLIZANTE): EVIDÊNCIA COMPLETA + ÁUDIO + COPILOTO RAG (PADRÃO IMPACTBENCH 4ª COLUNA) */}
      {showFourthColumn && selectedOccurrence && (
        <div className={styles.evidenceDetailCol} aria-label="Detalhes da evidência selecionada">
          <div className={styles.detailsHeader}>
            <span className={styles.evidenceDetailHeaderTitle}>Evidência literal</span>
            <button
              type="button"
              className={styles.closeIconBtn}
              aria-label="Fechar painel de evidência"
              onClick={() => onSelectOccurrence(null)}
            >
              ✕
            </button>
          </div>

          <div className={styles.detailsScroll}>
            {entryHasTextualRisk(selectedOccurrence.entry) && (
              <div className={styles.riskBanner} role="status">
                <strong>Indício textual para revisão</strong>
                <p>
                  O Agente 1 marcou um indício textual de risco neste relato. Leia o trecho citado.
                  Isto não é diagnóstico nem confirma gravidade.
                </p>
              </div>
            )}
            {!entryHasTextualRisk(selectedOccurrence.entry) &&
              entryHasRiskUncertainty(selectedOccurrence.entry) && (
              <div className={styles.riskBanner} role="status">
                <strong>Indício textual indeterminado</strong>
                <p>
                  O Agente 1 não confirmou nem descartou indício textual de risco neste relato.
                  Trate como incerteza — não como risco confirmado.
                </p>
              </div>
            )}

            <div className={styles.evidenceMetaGrid}>
              <div>
                <span>Registro</span>
                <strong>{formatDateTime(selectedOccurrence.entry.created_at)}</strong>
              </div>
              <div>
                <span>Tema experimental (rede neural)</span>
                <strong>
                  {activeSub.parentLabel} (
                  {Math.round(Number(selectedOccurrence.entry.theme_confidence || 0) * 100)}%)
                </strong>
              </div>
              <div>
                <span>Sentimento e emoção</span>
                <strong>
                  {formatSentiment(selectedOccurrence.entry.agent1?.sentimento_predominante)} ·{" "}
                  {selectedOccurrence.entry.sub_emotion_symbol}{" "}
                  {selectedOccurrence.entry.character} · {selectedOccurrence.entry.sub_emotion_name}
                </strong>
              </div>
            </div>

            <EmotionProvenanceBlock provenance={selectedOccurrence.entry.emotion_provenance} />

            <div className={styles.fullEntryBox}>
              <div className={styles.fullEntryTop}>
                <span>
                  {selectedOccurrence.entry.protected
                    ? "Citação literal do texto tratado"
                    : "Texto completo do paciente com trecho literal destacado"}
                </span>
                <span className={styles.sourceTag}>
                  {selectedOccurrence.entry.analysis_source || "mlp+agent1"}
                </span>
              </div>
              <p className={styles.fullEntryText}>
                {selectedOccurrence.entry.protected ? (
                  <mark className={styles.literalHighlight}>
                    {selectedOccurrence.primarySpan?.quote_text || ""}
                  </mark>
                ) : (
                  renderHighlightedText(
                    selectedOccurrence.entry.text,
                    selectedOccurrence.primarySpan,
                  )
                )}
              </p>
              {selectedOccurrence.primarySpan && (
                <p className={styles.spanCoords}>
                  {selectedOccurrence.entry.protected
                    ? `Trecho validado no texto tratado: caracteres [${selectedOccurrence.primarySpan.start_char}, ${selectedOccurrence.primarySpan.end_char}) · Diário ${selectedOccurrence.entry.record_id} · Análise ${selectedOccurrence.entry.entry_id} · Representação ${selectedOccurrence.entry.representation_id}`
                    : `Span literal verificado: caracteres ${selectedOccurrence.primarySpan.start_char}–${selectedOccurrence.primarySpan.end_char}`}
                </p>
              )}
            </div>

            {selectedOccurrence.entry.audio_data && (
              <div className={styles.audioBox}>
                <span>
                  Gravação de voz original{" "}
                  {selectedOccurrence.entry.audio_duration
                    ? `(${selectedOccurrence.entry.audio_duration})`
                    : ""}
                </span>
                <audio controls src={selectedOccurrence.entry.audio_data} className={styles.audioPlayer} />
              </div>
            )}

            {selectedOccurrence.primarySpan?.quote_text && (
              <div className={styles.ragQuickChips}>
                {selectedOccurrence.entry.representation_id &&
                  selectedOccurrence.entry.agent1?.entry_id &&
                  typeof onShowEvidence === "function" && (
                  <button type="button" onClick={() => onShowEvidence(selectedOccurrence)}>
                    Mostrar trecho selecionado
                  </button>
                )}
                {typeof onAskCopilot === "function" && (
                  <button
                    type="button"
                    onClick={() =>
                      onAskCopilot(selectedOccurrence, {
                        days,
                        macroLabel: activeMacro?.label || selectedOccurrence.entry.theme_macro,
                      })
                    }
                  >
                    Perguntar ao copiloto
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </aside>
  );
}
