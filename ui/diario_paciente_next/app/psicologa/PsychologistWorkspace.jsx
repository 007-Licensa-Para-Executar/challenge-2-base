"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import DrillDownPanel from "./DrillDownPanel";
import ImpactBenchSunburst from "./ImpactBenchSunburst";
import CopilotComposer from "./CopilotComposer";
import { TimelineAndReportsView, WordCloudView } from "./SecondaryViews";
import { DEMO_PATIENT_ID } from "../lib/demoPatientConstants.js";
import { protectedAnalysisToDashboard } from "./protectedWheelData.js";
import { buildSunburstGeometry } from "./wheelMath";
import styles from "./impactbench.module.css";

const CADASTRO_SYNC_KEY = "meu-diario:cadastro-atualizado";

export default function PsychologistWorkspace({
  activeNav,
  selectedPatientId,
  initialDays = "all",
  onDaysChange,
  promptSeed,
}) {
  const [patients, setPatients] = useState([]);
  const [days, setDays] = useState(initialDays); // all | 7 | 14 | 30
  const [valenceFilter, setValenceFilter] = useState("all"); // all | negative | positive

  const [patientData, setPatientData] = useState(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [reprocessing, setReprocessing] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const shouldLoadDashboard = activeNav !== "words";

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
    async (pid, daysVal, valenceVal) => {
      if (!pid) return;
      const requestId = ++detailRequestIdRef.current;
      detailAbortRef.current?.abort();
      const controller = new AbortController();
      detailAbortRef.current = controller;
      setLoadingDetail(true);
      setErrorMsg("");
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
        if (!res.ok) throw new Error(data.message || "Falha ao carregar dados do paciente.");
        if (controller.signal.aborted || detailRequestIdRef.current !== requestId) return;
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
        setPatientData(null);
        setErrorMsg(err.message);
      } finally {
        if (!controller.signal.aborted && detailRequestIdRef.current === requestId) {
          setLoadingDetail(false);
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
    const nextDays = initialDays === "all" ? "all" : Number(initialDays);
    setDays((currentDays) =>
      String(currentDays) === String(nextDays) ? currentDays : nextDays,
    );
  }, [initialDays]);

  useEffect(() => {
    if (!selectedPatientId || !shouldLoadDashboard) return;
    setPatientData(null);
    setSelectedThemeId(null);
    setSelectedSubtopicKey(null);
    setSelectedOccurrence(null);
    void loadPatientDetail(selectedPatientId, days, valenceFilter);
    return () => {
      detailAbortRef.current?.abort();
    };
  }, [selectedPatientId, days, valenceFilter, shouldLoadDashboard, loadPatientDetail]);

  const geometry = useMemo(() => {
    return buildSunburstGeometry(patientData?.wheel, patientData?.entries || []);
  }, [patientData]);

  const selectedPatientSummary =
    patients.find((p) => p.id === selectedPatientId) || patientData?.patient || null;

  async function handleReprocess(useOllama) {
    if (!selectedPatientId || selectedPatientSummary?.isDemo) return;
    setReprocessing(true);
    setErrorMsg("");
    try {
      const res = await fetch(
        `/api/psicologa/paciente/${encodeURIComponent(selectedPatientId)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            action: "reprocess",
            useOllama,
            days,
            valence: valenceFilter,
          }),
        },
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.message || "Falha ao reprocessar relatos.");
      setPatientData(data);
      void loadPatients();
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setReprocessing(false);
    }
  }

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
    const res = await fetch(`/api/psicologa/paciente/${encodeURIComponent(selectedPatientId)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action: "add_report",
        fileName: file.name,
        fileSize: file.size,
        mimeType: file.type,
      }),
    });
    if (res.ok) {
      await loadPatientDetail(selectedPatientId, days, valenceFilter);
    }
  }

  async function handleRemoveReport(reportId) {
    if (!selectedPatientId) return;
    const res = await fetch(`/api/psicologa/paciente/${encodeURIComponent(selectedPatientId)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "remove_report", reportId }),
    });
    if (res.ok) {
      await loadPatientDetail(selectedPatientId, days, valenceFilter);
    }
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
          Período:
          <select
            aria-label="Janela temporal dos dados"
            value={days}
            onChange={(event) => {
              const value = event.currentTarget.value;
              const nextDays = value === "all" ? "all" : Number(value);
              setDays(nextDays);
              onDaysChange?.(nextDays);
            }}
          >
            <option value="all">Todo o histórico</option>
            <option value="7">Últimos 7 dias</option>
            <option value="14">Últimos 14 dias</option>
            <option value="30">Últimos 30 dias</option>
          </select>
        </label>

        {selectedPatientSummary && !selectedPatientSummary.isDemo && (
          <button
            type="button"
            className={styles.reprocessBtn}
            disabled={reprocessing || (patientData?.totalEntriesAllPeriods || 0) === 0}
            onClick={() => handleReprocess(true)}
            title="Executa Rede Neural + Agente 1 via Ollama nos relatos do paciente"
          >
            {reprocessing ? "Analisando IA..." : "Reprocessar Agente 1"}
          </button>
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
        <div className={styles.copilotDock}>
          <CopilotComposer
            key={`${selectedPatientSummary?.id || ""}:${days}`}
            patient={selectedPatientSummary}
            days={days}
            compact
            promptSeed={promptSeed}
          />
        </div>
        {activeNav === "explore" && (
          <div className={styles.exploreContentArea}>
            <div className={styles.centerColumnWrap}>
              {loadingDetail && !patientData ? (
                <div className={styles.loadingStage} role="status">
                  <div className={styles.spinner} />
                  <p>Executando Rede Neural e Agente 1 sobre os relatos…</p>
                </div>
              ) : (
                <ImpactBenchSunburst
                  geometry={geometry}
                  selectedThemeId={selectedThemeId}
                  selectedSubtopicKey={selectedSubtopicKey}
                  valenceFilter={valenceFilter}
                  totalSubtemas={patientData?.wheel?.total_subtemas_ativos || 0}
                  maxSubtemas={24}
                  isDemo={Boolean(selectedPatientSummary?.isDemo)}
                  onSelectTheme={handleSelectTheme}
                  onSelectSubtopic={handleSelectSubtopic}
                  onResetSelection={handleResetWheelSelection}
                  onChangeValenceFilter={setValenceFilter}
                />
              )}
            </div>

            <div className={styles.rightColumnWrap}>
              <DrillDownPanel
                key={`${selectedPatientId}:${days}:${valenceFilter}`}
                patient={selectedPatientSummary}
                geometry={geometry}
                wheel={patientData?.wheel}
                longitudinal={patientData?.longitudinal}
                selectedThemeId={selectedThemeId}
                selectedSubtopicKey={selectedSubtopicKey}
                selectedOccurrence={selectedOccurrence}
                isDemo={Boolean(selectedPatientSummary?.isDemo)}
                days={days}
                onSelectTheme={handleSelectTheme}
                onSelectSubtopic={handleSelectSubtopic}
                onSelectOccurrence={setSelectedOccurrence}
                onResetSelection={handleResetWheelSelection}
                onSaveAnnotation={handleSaveAnnotation}
              />
            </div>
          </div>
        )}

        {activeNav === "timeline" && (
          <main className={styles.secondaryMain}>
            <TimelineAndReportsView
              key={`${selectedPatientId}:${days}`}
              patient={selectedPatientSummary}
              entries={patientData?.entries || []}
              reports={patientData?.reports || []}
              longitudinal={patientData?.longitudinal}
              days={days}
              onUploadReport={handleUploadReport}
              onRemoveReport={handleRemoveReport}
            />
          </main>
        )}

        {activeNav === "words" && (
          <main className={styles.secondaryMain}>
            <WordCloudView patient={selectedPatientSummary} days={days} />
          </main>
        )}
      </div>
    </div>
  );
}
