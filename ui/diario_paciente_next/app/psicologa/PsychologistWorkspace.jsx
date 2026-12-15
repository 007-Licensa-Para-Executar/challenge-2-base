"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import DrillDownPanel from "./DrillDownPanel";
import ImpactBenchSunburst from "./ImpactBenchSunburst";
import { TimelineAndReportsView, WordCloudView } from "./SecondaryViews";
import { DEMO_PATIENT_ID } from "../lib/demoPatientConstants.js";
import { protectedAnalysisToDashboard } from "./protectedWheelData.js";
import { findOccurrenceForEntry } from "./temporalEntryFocus";
import { buildSunburstGeometry } from "./wheelMath";
import styles from "./impactbench.module.css";

const CADASTRO_SYNC_KEY = "meu-diario:cadastro-atualizado";

export default function PsychologistWorkspace({
  activeNav,
  selectedPatientId,
  days,
  onDaysChange,
  analysisRevision,
  onShowEvidence,
  onAskCopilot,
  onAskLiteratureAboutTheme,
  onRequestInsight,
  hosted = false,
}) {
  const [patients, setPatients] = useState([]);
  const [valenceFilter, setValenceFilter] = useState("all"); // all | negative | positive
  const [activeInsightSection, setActiveInsightSection] = useState("dashboard");

  const [loadedPatientData, setPatientData] = useState(null);
  const patientData = loadedPatientData?.patient?.id === selectedPatientId &&
    loadedPatientData.filters?.days === days &&
    loadedPatientData.filters?.valence === valenceFilter ? loadedPatientData : null;
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [reprocessing, setReprocessing] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  // Seleção hierárquica ImpactBench (Anel 1 -> Anel 2 -> Ocorrência 4ª coluna)
  const [selectedThemeId, setSelectedThemeId] = useState(null);
  const [selectedSubtopicKey, setSelectedSubtopicKey] = useState(null);
  const [selectedOccurrence, setSelectedOccurrence] = useState(null);
  const detailRequestIdRef = useRef(0);
  const detailAbortRef = useRef(null);

  const loadPatients = useCallback(async () => {
    try {
      const res = await fetch("/api/psicologa/pacientes?includeDemo=true", { cache: "no-store" });
      if (!res.ok) throw new Error("Não foi possível carregar os pacientes.");
      const data = await res.json();
      const list = Array.isArray(data.patients) ? data.patients : [];
      setPatients(list);
      setErrorMsg("");
    } catch (err) {
      setErrorMsg(err.message);
    }
  }, []);

  const loadPatientDetail = useCallback(
    async (pid, daysVal, valenceVal, { background = false } = {}) => {
      if (!pid || (background && detailAbortRef.current)) return;
      const requestId = ++detailRequestIdRef.current;
      detailAbortRef.current?.abort();
      const controller = new AbortController();
      detailAbortRef.current = controller;
      if (!background) setLoadingDetail(true);
      try {
        const isProtectedDemo = pid === DEMO_PATIENT_ID;
        const params = isProtectedDemo
          ? new URLSearchParams({ patientId: pid, days: daysVal })
          : new URLSearchParams({ days: daysVal, valence: valenceVal });
        const url = isProtectedDemo
          ? `/api/psicologa/protected-analysis?${params}`
          : `/api/psicologa/paciente/${encodeURIComponent(pid)}?${params}`;
        const res = await fetch(url, { cache: "no-store", signal: controller.signal });
        const data = await res.json();
        if (!res.ok) {
          const error = new Error(data.message || "Falha ao carregar dados do paciente.");
          error.status = res.status;
          throw error;
        }
        if (controller.signal.aborted || detailRequestIdRef.current !== requestId) return;
        setErrorMsg("");
        setPatientData(
          isProtectedDemo
            ? protectedAnalysisToDashboard(data, {
                patientId: pid,
                days: daysVal,
                valence: valenceVal,
              })
            : data,
        );
      } catch (err) {
        if (
          controller.signal.aborted ||
          err?.name === "AbortError" ||
          detailRequestIdRef.current !== requestId
        ) {
          return;
        }
        if (!background) setErrorMsg(err.message);
        if (!background || err.status === 401 || err.status === 403) setPatientData(null);
      } finally {
        if (detailRequestIdRef.current === requestId) {
          detailAbortRef.current = null;
          if (!background) setLoadingDetail(false);
        }
      }
    },
    [],
  );

  useEffect(() => {
    void loadPatients();
    const onStorage = (e) => {
      if (e.key === CADASTRO_SYNC_KEY) void loadPatients();
    };
    const interval = window.setInterval(() => void loadPatients(), 15000);
    window.addEventListener("storage", onStorage);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener("storage", onStorage);
    };
  }, [loadPatients]);

  useEffect(() => {
    if (!selectedPatientId) return;
    // Marca loading de imediato para evitar flash de "0 relatos" / vazio falso.
    setLoadingDetail(true);
    setErrorMsg("");
    setPatientData(null);
    setSelectedThemeId(null);
    setSelectedSubtopicKey(null);
    setSelectedOccurrence(null);
    void loadPatientDetail(selectedPatientId, days, valenceFilter);
    const interval = hosted ? window.setInterval(() => {
      if (!document.hidden) void loadPatientDetail(selectedPatientId, days, valenceFilter, { background: true });
    }, 5000) : null;
    return () => {
      if (interval !== null) window.clearInterval(interval);
      detailAbortRef.current?.abort();
    };
  }, [selectedPatientId, days, valenceFilter, loadPatientDetail, analysisRevision, hosted]);

  const detailPending = Boolean(selectedPatientId) && (loadingDetail || (!patientData && !errorMsg));

  const geometry = useMemo(() => {
    return buildSunburstGeometry(patientData?.wheel, patientData?.entries || []);
  }, [patientData]);

  const selectedPatientSummary =
    patients.find((p) => p.id === selectedPatientId) || patientData?.patient || null;

  async function handleSaveAnnotation({ macroTema, originalName, displayName, clinicalNote }) {
    if (!selectedPatientId) return;
    const res = await fetch(`/api/psicologa/paciente/${encodeURIComponent(selectedPatientId)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action: "annotate_subtopic",
        macroTema,
        originalName,
        displayName,
        clinicalNote,
        days,
        valence: valenceFilter,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.message || "Erro ao salvar anotação.");
    setPatientData(data);
  }

  async function handleUploadReport(file) {
    if (!selectedPatientId) return;
    const formData = new FormData();
    formData.append("action", "add_report");
    formData.append("file", file);
    const res = await fetch(`/api/psicologa/paciente/${encodeURIComponent(selectedPatientId)}`, {
      method: "POST",
      body: formData,
    });
    const data = await res.json();
    if (!res.ok) {
      setErrorMsg(data.message || "Não foi possível atualizar o relatório.");
      return;
    }
    await loadPatientDetail(selectedPatientId, days, valenceFilter);
    if (typeof data.warning === "string") setErrorMsg(data.warning);
  }

  async function handleRemoveReport(reportId) {
    if (!selectedPatientId) return;
    const res = await fetch(`/api/psicologa/paciente/${encodeURIComponent(selectedPatientId)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "remove_report", reportId }),
    });
    const data = await res.json();
    if (!res.ok) {
      setErrorMsg(data.message || "Não foi possível atualizar o relatório.");
      return;
    }
    await loadPatientDetail(selectedPatientId, days, valenceFilter);
  }

  async function retryDiaryAnalysis(recordId) {
    if (reprocessing || !selectedPatientId) return;
    setReprocessing(true);
    setErrorMsg("");
    try {
      const response = await fetch("/api/psicologa/rag", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          patientId: selectedPatientId,
          question: `/reprocessar ${recordId}`,
          recordId,
          generationMode: "extractive",
          days,
          confirmed: true,
        }),
      });
      const data = await response.json();
      if (!response.ok || data.status !== "ok") {
        throw new Error(data.answer || data.message || "Não foi possível concluir a análise.");
      }
      await loadPatientDetail(selectedPatientId, days, valenceFilter);
    } catch (error) {
      setErrorMsg(error.message);
    } finally {
      setReprocessing(false);
    }
  }

  function handleOpenEntryInInsight(entry) {
    if (!entry) return;
    const hit = findOccurrenceForEntry(geometry, entry);
    setSelectedThemeId(hit.themeId || entry.theme_macro || null);
    setSelectedSubtopicKey(hit.subtopicKey);
    setSelectedOccurrence(hit.occurrence);
    setActiveInsightSection("dashboard");
    if (typeof onRequestInsight === "function") onRequestInsight();
  }

  function handleSelectTheme(macroId) {
    setSelectedThemeId(macroId);
    setSelectedSubtopicKey(null);
    setSelectedOccurrence(null);
  }

  function handleSelectSubtopic(macroId, subKey) {
    setSelectedThemeId(macroId);
    setSelectedSubtopicKey(subKey);
    setSelectedOccurrence(null);
  }

  function handleResetWheelSelection() {
    setSelectedThemeId(null);
    setSelectedSubtopicKey(null);
    setSelectedOccurrence(null);
  }

  return (
    <div className={`${styles.appShell} ${styles.embeddedShell}`}>
      <div className={styles.embeddedToolbar}>
        <label className={styles.periodSelectLabel}>
          Período{" "}
          <select
            aria-label="Janela temporal dos dados"
            value={days}
            onChange={(event) => onDaysChange(event.currentTarget.value)}
          >
            <option value="all">Todo o histórico</option>
            <option value="7">Últimos 7 dias</option>
            <option value="14">Últimos 14 dias</option>
            <option value="30">Últimos 30 dias</option>
          </select>
        </label>
        {patientData?.pending > 0 && (
          <span role="status">{patientData.pending} diário(s) sem análise de subtemas</span>
        )}
        <span className={styles.prototypeBadge}>Protótipo · Não é diagnóstico</span>
      </div>

      {errorMsg && (
        <div className={styles.errorBanner} role="alert">
          <span>{errorMsg}</span>
          <button type="button" onClick={() => setErrorMsg("")}>Fechar</button>
        </div>
      )}

      <div className={`${styles.exploreLayout} ${styles.workspaceWithCopilot}`}>
        {activeNav === "insight" && (
          <div className={styles.insightCombinedView}>
            <nav className={styles.insightSectionNav} aria-label="Subseções do Insight">
              <button
                type="button"
                className={activeInsightSection === "dashboard" ? styles.insightSectionNavActive : styles.insightSectionNavButton}
                aria-pressed={activeInsightSection === "dashboard"}
                onClick={() => setActiveInsightSection("dashboard")}
              >
                Dashboard
              </button>
              <button
                type="button"
                className={activeInsightSection === "word-cloud" ? styles.insightSectionNavActive : styles.insightSectionNavButton}
                aria-pressed={activeInsightSection === "word-cloud"}
                onClick={() => setActiveInsightSection("word-cloud")}
              >
                Nuvem de palavras
              </button>
            </nav>

            {activeInsightSection === "dashboard" && (
              <div className={styles.insightWheelArea}>
                <div className={styles.exploreContentArea}>
                  <div className={styles.centerColumnWrap}>
                    {detailPending ? (
                      <div className={styles.loadingStage} role="status">
                        <div className={styles.spinner} />
                        <p>Carregando os relatos e as análises salvas…</p>
                      </div>
                    ) : errorMsg && !patientData ? (
                      <div className={styles.loadingStage} role="alert">
                        <p>Não foi possível carregar os dados deste paciente.</p>
                      </div>
                    ) : (
                      <ImpactBenchSunburst
                        geometry={geometry}
                        selectedThemeId={selectedThemeId}
                        selectedSubtopicKey={selectedSubtopicKey}
                        valenceFilter={valenceFilter}
                        totalSubtemas={patientData?.wheel?.total_subtemas_ativos || 0}
                        maxSubtemas={24}
                        isDemo={Boolean(selectedPatientSummary?.isDemo && !selectedPatientSummary?.canEditPresentation)}
                        onSelectTheme={handleSelectTheme}
                        onSelectSubtopic={handleSelectSubtopic}
                        onResetSelection={handleResetWheelSelection}
                        onChangeValenceFilter={setValenceFilter}
                      />
                    )}
                  </div>

                  <div className={styles.rightColumnWrap}>
                    {detailPending ? (
                      <div className={styles.loadingStage} role="status">
                        <div className={styles.spinner} />
                        <p>Carregando detalhe do paciente…</p>
                      </div>
                    ) : (
                      <DrillDownPanel
                        key={`${selectedPatientId}:${days}:${valenceFilter}`}
                        patient={selectedPatientSummary}
                        geometry={geometry}
                        wheel={patientData?.wheel}
                        longitudinal={patientData?.longitudinal}
                        selectedThemeId={selectedThemeId}
                        selectedSubtopicKey={selectedSubtopicKey}
                        selectedOccurrence={selectedOccurrence}
                        isDemo={Boolean(selectedPatientSummary?.isDemo && !selectedPatientSummary?.canEditPresentation)}
                        days={days}
                        onShowEvidence={onShowEvidence}
                        onAskCopilot={onAskCopilot}
                        onAskLiteratureAboutTheme={onAskLiteratureAboutTheme}
                        onSelectTheme={handleSelectTheme}
                        onSelectSubtopic={handleSelectSubtopic}
                        onSelectOccurrence={setSelectedOccurrence}
                        onResetSelection={handleResetWheelSelection}
                        onSaveAnnotation={handleSaveAnnotation}
                      />
                    )}
                  </div>
                </div>
              </div>
            )}

            {activeInsightSection === "word-cloud" && (
              <section className={styles.insightCloudSection} aria-labelledby="insight-cloud-heading">
                <header className={styles.insightSectionHeading}>
                  <span>Análise dos relatos</span>
                  <h2 id="insight-cloud-heading">Nuvem de palavras</h2>
                  <p>Os termos mais frequentes nos relatos deste período.</p>
                </header>
                <WordCloudView patient={selectedPatientSummary} days={days} analysisRevision={analysisRevision} />
              </section>
            )}
          </div>
        )}

        {activeNav === "timeline" && (
          <section className={styles.secondaryMain} aria-label="Linha do tempo e relatórios">
            <TimelineAndReportsView
              key={`${selectedPatientId}:${days}`}
              patient={selectedPatientSummary}
              entries={patientData?.entries || []}
              reports={patientData?.reports || []}
              longitudinal={patientData?.longitudinal}
              days={days}
              isLoading={detailPending}
              loadError={errorMsg && !patientData ? errorMsg : ""}
              onUploadReport={handleUploadReport}
              onRemoveReport={handleRemoveReport}
              onRetryAnalysis={hosted ? retryDiaryAnalysis : undefined}
              onOpenEntryInInsight={handleOpenEntryInInsight}
              reprocessing={reprocessing}
            />
          </section>
        )}

      </div>
    </div>
  );
}
