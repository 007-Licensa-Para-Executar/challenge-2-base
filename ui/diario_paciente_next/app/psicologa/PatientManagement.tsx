"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import HostedPatientAccess from "./HostedPatientAccess";
import PatientHistory from "./PatientHistory";
import PatientList from "./PatientList";
import ProtectedAnalysisPanel from "./ProtectedAnalysisPanel";
import ExternalSupervisors from "./ExternalSupervisors";
import ReportUpload from "./ReportUpload";
import CopilotPrompt from "./CopilotPrompt";
import PsychologistWorkspace from "./PsychologistWorkspace";
import PsychologistProfileEditor, {
  getPsychologistInitials,
  type PsychologistProfile,
} from "./PsychologistProfileEditor";
import { getMacroMeta } from "./wheelMath";
import { DEMO_PATIENT_ID } from "../lib/demoPatientConstants.js";
import type {
  PatientHistoryItem,
  PortalPatient,
  PortalPatientRecord,
  ThemeDistribution,
  UploadedReport,
} from "./types";
import type { AnalysisPeriod, SelectedEvidence } from "./patientChatService";
import { buildMacroLiteratureAskSeed, buildOccurrenceAskSeed } from "./copilotContextSeed.js";
import { DASHBOARD_THEMES } from "./types";
import styles from "./patient-management.module.css";

const patientUpdateKey = "meu-diario:cadastro-atualizado";
const sections = [
  { id: "gestao", label: "Gestão de pacientes" },
  { id: "insight", label: "Insight" },
  { id: "timeline", label: "Linha do Tempo & Relatórios" },
  { id: "rag", label: "Copiloto" },
] as const;
type SectionId = (typeof sections)[number]["id"];
const sectionIds = new Set<string>([...sections.map((section) => section.id), "explorar", "palavras"]);

function normalizeSection(section?: string): SectionId {
  if (section === "explorar" || section === "palavras") return "insight";
  return section && sectionIds.has(section) ? (section as SectionId) : "gestao";
}

const defaultPsychologistProfile: PsychologistProfile = {
  name: "Dra. Marina",
  age: null,
  profession: "Psicóloga",
  specialty: "",
  insurancePlans: "",
  resume: "",
  professionalExperiences: "",
  experienceYears: null,
  photoUrl: null,
  updatedAt: 0,
};

function isPortalPatientRecord(value: unknown): value is PortalPatientRecord {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;

  return (
    typeof record.id === "string" &&
    typeof record.name === "string" &&
    typeof record.email === "string" &&
    typeof record.createdAt === "string" &&
    !Number.isNaN(Date.parse(record.createdAt)) &&
    typeof record.address === "string" &&
    (record.photoUrl === undefined || record.photoUrl === null || typeof record.photoUrl === "string") &&
    (record.isDemo === undefined || typeof record.isDemo === "boolean") &&
    (record.age === null ||
      (typeof record.age === "number" && Number.isSafeInteger(record.age) && record.age >= 0)) &&
    (record.treatmentDurationMonths === null ||
      (typeof record.treatmentDurationMonths === "number" &&
        Number.isSafeInteger(record.treatmentDurationMonths) && record.treatmentDurationMonths >= 0)) &&
    typeof record.psychiatricTreatment === "boolean"
  );
}

function toPortalPatient(record: PortalPatientRecord): PortalPatient {
  const nameParts = record.name.trim().split(/\s+/).filter(Boolean);
  const initials = nameParts.length > 1
    ? `${nameParts[0][0]}${nameParts[nameParts.length - 1][0]}`
    : nameParts[0]?.slice(0, 2) || "P";
  const themeDistribution = Object.fromEntries(
    DASHBOARD_THEMES.map((theme) => [theme, 0]),
  ) as ThemeDistribution;

  return {
    id: record.id,
    portalUserId: record.id,
    fullName: record.name,
    email: record.email,
    photoUrl: record.photoUrl || null,
    address: record.address,
    age: record.age,
    treatmentDurationMonths: record.treatmentDurationMonths,
    psychiatricTreatment: record.psychiatricTreatment,
    initials: initials.toLocaleUpperCase("pt-BR"),
    registeredAt: record.createdAt,
    source: record.isDemo ? "sintetico_demo" : "portal_cadastro",
    linkStatus: "aguardando_vinculo",
    psychologistId: null,
    reports: [],
    history: [],
    weeklyDiaryCounts: [],
    themeDistribution,
    isDemo: record.isDemo === true,
  };
}

interface ApiPatientReport {
  id: string;
  patientId?: string;
  fileName: string;
  fileSize?: number;
  mimeType?: string;
  hasFile?: boolean;
  notes?: string;
  uploadedAt: string;
  status?: string;
  progress?: number;
}

interface ApiPatientDiaryEntry {
  id: string;
  text?: string;
  primary_emotion?: string;
  character?: string;
  sub_emotion_name?: string;
  is_risk_emotion?: boolean;
  created_at?: number;
  theme_macro?: string | null;
  polarity_score?: number | null;
  agent1?: {
    macro_tema_validado?: string | null;
    sentimento_predominante?: string | null;
  } | null;
}

function toSafeIsoDate(value: unknown): string {
  if (typeof value === "number" && Number.isFinite(value)) {
    const parsed = new Date(value);
    if (!Number.isNaN(parsed.getTime())) return parsed.toISOString();
  }
  if (typeof value === "string" && value.trim()) {
    const parsed = Date.parse(value);
    if (!Number.isNaN(parsed)) return new Date(parsed).toISOString();
  }
  return new Date().toISOString();
}

function isApiPatientReport(value: unknown): value is ApiPatientReport {
  if (typeof value !== "object" || value === null) return false;
  const report = value as Record<string, unknown>;
  return (
    typeof report.id === "string" &&
    typeof report.fileName === "string" &&
    typeof report.uploadedAt === "string"
  );
}

function isApiPatientDiaryEntry(value: unknown): value is ApiPatientDiaryEntry {
  if (typeof value !== "object" || value === null) return false;
  const entry = value as Record<string, unknown>;
  return typeof entry.id === "string";
}

function mapApiReport(report: ApiPatientReport): UploadedReport {
  return {
    id: report.id,
    fileName: report.fileName,
    uploadedAt: toSafeIsoDate(report.uploadedAt),
    status: report.status === "enviando" ? "enviando" : "concluido",
    progress: typeof report.progress === "number" ? report.progress : 100,
  };
}

function buildReportHistoryItem(report: ApiPatientReport): PatientHistoryItem {
  return {
    id: `evento-${report.id}`,
    type: "relatorio",
    title: report.fileName,
    description: report.notes?.trim()
      ? report.notes.trim()
      : "Relatório pós-consulta enviado.",
    date: toSafeIsoDate(report.uploadedAt),
    reportId: report.id,
    canOpen: report.hasFile === true,
  };
}

function buildDiaryHistoryItem(entry: ApiPatientDiaryEntry): PatientHistoryItem {
  const emotion = entry.character || entry.primary_emotion || "Registro";
  const subEmotion = entry.sub_emotion_name ? ` (${entry.sub_emotion_name})` : "";
  const macroKey = entry.theme_macro || entry.agent1?.macro_tema_validado || null;
  const macroLabel = macroKey ? getMacroMeta(macroKey).label : "";
  const title = macroLabel
    ? `${emotion}${subEmotion} · ${macroLabel}`
    : `${emotion}${subEmotion}`;
  const cleanText = String(entry.text || "").trim();
  const description = cleanText.length > 180
    ? `${cleanText.slice(0, 180).trimEnd()}…`
    : cleanText || "Relato registrado no diário.";

  return {
    id: `diario-${entry.id}`,
    type: "diario",
    title,
    description,
    date: toSafeIsoDate(entry.created_at),
  };
}

// A lista vem do mesmo banco que recebe os cadastros do portal.
function buildPsicologaHref(section: SectionId, patientId = "") {
  const params = new URLSearchParams();
  if (section && section !== "gestao") params.set("secao", section);
  if (patientId) params.set("paciente", patientId);
  const query = params.toString();
  return query ? `/psicologa?${query}` : "/psicologa";
}

export default function PatientManagement({
  initialSection,
  initialPatientId,
  integrated,
  hosted = false,
}: {
  initialSection?: string;
  initialPatientId?: string;
  integrated: boolean;
  hosted?: boolean;
}) {
  const [patients, setPatients] = useState<PortalPatient[]>([]);
  const [psychologistProfile, setPsychologistProfile] = useState(defaultPsychologistProfile);
  const [isProfileEditorOpen, setIsProfileEditorOpen] = useState(false);
  const [isAccountMenuOpen, setIsAccountMenuOpen] = useState(false);
  const accountMenuRef = useRef<HTMLDivElement>(null);
  const accountMenuTriggerRef = useRef<HTMLButtonElement>(null);
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const router = useRouter();
  const [generationMode, setGenerationMode] = useState("extractive");
  const [days, setDays] = useState("all");
  const [analysisRevision, setAnalysisRevision] = useState(0);
  const copilot = useRef<{ showEvidence(occurrence: unknown): void } | null>(null);
  const [chatResults, setChatResults] = useState<HTMLElement | null>(null);
  const contentScroll = useRef<HTMLDivElement>(null);
  const preferredPatientFromUrl = String(initialPatientId || "").trim();
  const [selectedPatientId, setSelectedPatientId] = useState(preferredPatientFromUrl);
  const [searchTerm, setSearchTerm] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [retryCount, setRetryCount] = useState(0);
  const [analysisPeriod, setAnalysisPeriod] = useState<AnalysisPeriod>("all");
  const [chatPromptSeed, setChatPromptSeed] = useState<{
    id: number;
    question: string;
    evidence?: SelectedEvidence | null;
    autoSubmit?: boolean;
    mode?: string;
  } | null>(null);
  const chatPromptSequence = useRef(0);
  const clearChatPromptSeed = useCallback((seedId: number) => {
    setChatPromptSeed((current) => current?.id === seedId ? null : current);
  }, []);
  const [detailLoadingPatientId, setDetailLoadingPatientId] = useState("");
  const [detailError, setDetailError] = useState("");
  const [reportError, setReportError] = useState("");
  const [uploadingPatientId, setUploadingPatientId] = useState("");
  const [removingReportIds, setRemovingReportIds] = useState<string[]>([]);
  const [activeSection, setActiveSection] = useState<SectionId>(normalizeSection(initialSection));
  const activePatientIdRef = useRef("");
  const preferredPatientRef = useRef(preferredPatientFromUrl);
  const detailRequestIdRef = useRef(0);
  const addedReportsDuringLoadRef = useRef<Map<string, ApiPatientReport[]>>(new Map());
  const removedReportIdsDuringLoadRef = useRef<Map<string, Set<string>>>(new Map());
  const selectedPatient = patients.find((patient) => patient.id === selectedPatientId) ?? null;
  const selectedIsDemo = selectedPatient?.isDemo === true;
  activePatientIdRef.current = selectedPatientId;

  useEffect(() => {
    preferredPatientRef.current = String(initialPatientId || "").trim();
  }, [initialPatientId]);

  useEffect(() => {
    if (!isAccountMenuOpen) return;
    const handlePointerDown = (event: PointerEvent) => {
      if (event.target instanceof Node && !accountMenuRef.current?.contains(event.target)) {
        setIsAccountMenuOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setIsAccountMenuOpen(false);
        accountMenuTriggerRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [isAccountMenuOpen]);

  useEffect(() => {
    setActiveSection(normalizeSection(initialSection));
  }, [initialSection]);

  useEffect(() => {
    const fromUrl = String(initialPatientId || "").trim();
    if (!fromUrl || patients.length === 0) return;
    if (patients.some((patient) => patient.id === fromUrl)) {
      setSelectedPatientId((current) => (current === fromUrl ? current : fromUrl));
    }
  }, [initialPatientId, patients]);

  useEffect(() => {
    if (contentScroll.current) contentScroll.current.scrollTop = 0;
  }, [activeSection, selectedPatientId]);

  useEffect(() => {
    let isMounted = true;

    async function refreshPsychologistProfile() {
      try {
        const response = await fetch("/api/psicologa/perfil", { cache: "no-store" });
        if (!response.ok) throw new Error("Não foi possível carregar o perfil profissional.");
        const payload = await response.json();
        if (isMounted && payload?.profile) setPsychologistProfile(payload.profile);
      } catch (error) {
        console.error("Falha ao carregar o perfil profissional:", error);
      }
    }

    void refreshPsychologistProfile();
    return () => {
      isMounted = false;
    };
  }, []);

  useEffect(() => {
    setDetailError("");
    setReportError("");

    if (activeSection !== "gestao" || !selectedPatientId || selectedIsDemo) {
      setDetailLoadingPatientId("");
      return;
    }

    const targetPatientId = selectedPatientId;
    const requestId = ++detailRequestIdRef.current;
    const controller = new AbortController();
    addedReportsDuringLoadRef.current.set(targetPatientId, []);
    removedReportIdsDuringLoadRef.current.set(targetPatientId, new Set());

    async function loadPatientRecords() {
      setDetailLoadingPatientId(targetPatientId);
      try {
        const response = await fetch(
          `/api/psicologa/paciente/${encodeURIComponent(targetPatientId)}`,
          { cache: "no-store", signal: controller.signal },
        );
        const payload: unknown = await response.json().catch(() => ({}));

        if (!response.ok) {
          const message =
            typeof payload === "object" &&
            payload !== null &&
            "message" in payload &&
            typeof (payload as { message?: unknown }).message === "string"
              ? (payload as { message: string }).message
              : "Não foi possível carregar os registros do paciente.";
          throw new Error(message);
        }

        if (
          controller.signal.aborted ||
          detailRequestIdRef.current !== requestId ||
          activePatientIdRef.current !== targetPatientId
        ) {
          return;
        }

        const record =
          typeof payload === "object" && payload !== null
            ? (payload as { reports?: unknown; entries?: unknown })
            : {};
        const validReports = Array.isArray(record.reports)
          ? record.reports.filter(isApiPatientReport)
          : [];
        const validEntries = Array.isArray(record.entries)
          ? record.entries.filter(isApiPatientDiaryEntry)
          : [];

        const addedDuringLoad = addedReportsDuringLoadRef.current.get(targetPatientId) || [];
        const removedDuringLoad = removedReportIdsDuringLoadRef.current.get(targetPatientId) || new Set<string>();
        const mergedApiReports = [
          ...addedDuringLoad.filter((added) => !removedDuringLoad.has(added.id)),
          ...validReports.filter(
            (report) =>
              !removedDuringLoad.has(report.id) &&
              !addedDuringLoad.some((added) => added.id === report.id),
          ),
        ];

        const mappedReports = mergedApiReports.map(mapApiReport);
        const mappedHistory: PatientHistoryItem[] = [
          ...mergedApiReports.map(buildReportHistoryItem),
          ...validEntries.map(buildDiaryHistoryItem),
        ];

        setPatients((currentPatients) =>
          currentPatients.map((patient) => {
            if (patient.id !== targetPatientId) return patient;
            const pendingTempReports = patient.reports.filter((report) =>
              report.id.startsWith("temp-relatorio-"),
            );
            return {
              ...patient,
              reports: [...pendingTempReports, ...mappedReports],
              history: mappedHistory,
            };
          }),
        );
        setDetailError("");
      } catch (error) {
        if (
          controller.signal.aborted ||
          (error instanceof DOMException && error.name === "AbortError") ||
          detailRequestIdRef.current !== requestId ||
          activePatientIdRef.current !== targetPatientId
        ) {
          return;
        }
        setDetailError(
          error instanceof Error
            ? error.message
            : "Não foi possível carregar os registros do paciente.",
        );
      } finally {
        if (
          !controller.signal.aborted &&
          detailRequestIdRef.current === requestId &&
          activePatientIdRef.current === targetPatientId
        ) {
          setDetailLoadingPatientId("");
        }
      }
    }

    void loadPatientRecords();

    return () => {
      controller.abort();
    };
  }, [activeSection, selectedPatientId, selectedIsDemo]);

  useEffect(() => {
    let isMounted = true;
    let requestInProgress = false;

    async function refreshPatients(showLoading = false) {
      if (requestInProgress) return;
      requestInProgress = true;
      if (showLoading) setIsLoading(true);

      try {
        const response = await fetch("/api/psicologa/pacientes?includeDemo=true", { cache: "no-store" });
        if (!response.ok) throw new Error("Não foi possível carregar os pacientes do portal.");

        const payload: unknown = await response.json();
        if (
          typeof payload !== "object" ||
          payload === null ||
          !("patients" in payload) ||
          !Array.isArray(payload.patients) ||
          !payload.patients.every(isPortalPatientRecord)
        ) {
          throw new Error("A resposta da lista de pacientes está inválida.");
        }

        const portalPatients = payload.patients.map(toPortalPatient);
        if (!isMounted) return;

        // Mantém os relatórios locais já enviados enquanto atualiza os cadastros do portal.
        setPatients((currentPatients) =>
          portalPatients.map((newPatient) => {
            const previousPatient = currentPatients.find((patient) => patient.id === newPatient.id);
            return previousPatient
              ? {
                  ...newPatient,
                  linkStatus: previousPatient.linkStatus,
                  psychologistId: previousPatient.psychologistId,
                  reports: previousPatient.reports,
                  history: previousPatient.history,
                  weeklyDiaryCounts: previousPatient.weeklyDiaryCounts,
                  themeDistribution: previousPatient.themeDistribution,
                }
              : newPatient;
          }),
        );
        setSelectedPatientId((currentId) => {
          if (currentId && portalPatients.some((patient) => patient.id === currentId)) {
            return currentId;
          }
          const preferred = preferredPatientRef.current;
          if (preferred && portalPatients.some((patient) => patient.id === preferred)) {
            return preferred;
          }
          // ID inválido/ausente: cai no primeiro disponível sem expor dados de outro via URL.
          return portalPatients[0]?.id ?? "";
        });
        setLoadError("");
      } catch (error) {
        if (isMounted) {
          setLoadError(error instanceof Error ? error.message : "Não foi possível atualizar a lista.");
        }
      } finally {
        requestInProgress = false;
        if (isMounted) setIsLoading(false);
      }
    }

    const refreshNow = () => void refreshPatients();
    const handleStorage = (event: StorageEvent) => {
      if (event.key === patientUpdateKey) refreshNow();
    };

    void refreshPatients(true);
    window.addEventListener("storage", handleStorage);

    return () => {
      isMounted = false;
      window.removeEventListener("storage", handleStorage);
    };
  }, [retryCount]);

  async function handleReportUpload(file: File) {
    if (!selectedPatient || selectedPatient.isDemo) return;

    const patientId = selectedPatient.id;
    const tempId = `temp-relatorio-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const uploadedAt = new Date().toISOString();

    setReportError("");
    setUploadingPatientId(patientId);

    const optimisticReport: UploadedReport = {
      id: tempId,
      fileName: file.name,
      uploadedAt,
      status: "enviando",
      progress: 50,
    };

    setPatients((currentPatients) =>
      currentPatients.map((patient) =>
        patient.id === patientId
          ? { ...patient, reports: [optimisticReport, ...patient.reports] }
          : patient,
      ),
    );

    try {
      const formData = new FormData();
      formData.append("action", "add_report");
      formData.append("file", file);
      const response = await fetch(
        `/api/psicologa/paciente/${encodeURIComponent(patientId)}`,
        {
          method: "POST",
          body: formData,
        },
      );

      const payload: unknown = await response.json().catch(() => ({}));
      const savedReport =
        typeof payload === "object" &&
        payload !== null &&
        "report" in payload &&
        isApiPatientReport((payload as { report?: unknown }).report)
          ? (payload as { report: ApiPatientReport }).report
          : null;

      if (!response.ok || !savedReport) {
        const message =
          typeof payload === "object" &&
          payload !== null &&
          "message" in payload &&
          typeof (payload as { message?: unknown }).message === "string"
            ? (payload as { message: string }).message
            : "Não foi possível salvar o relatório.";
        throw new Error(message);
      }

      const addedList = addedReportsDuringLoadRef.current.get(patientId) || [];
      addedReportsDuringLoadRef.current.set(patientId, [savedReport, ...addedList]);
      const removedSet = removedReportIdsDuringLoadRef.current.get(patientId);
      removedSet?.delete(savedReport.id);

      const persistedReport = mapApiReport(savedReport);
      const historyItem = buildReportHistoryItem(savedReport);

      setPatients((currentPatients) =>
        currentPatients.map((patient) => {
          if (patient.id !== patientId) return patient;
          const remainingReports = patient.reports.filter(
            (report) => report.id !== tempId && report.id !== persistedReport.id,
          );
          const remainingHistory = patient.history.filter(
            (item) => item.id !== historyItem.id && item.reportId !== persistedReport.id,
          );
          return {
            ...patient,
            reports: [persistedReport, ...remainingReports],
            history: [historyItem, ...remainingHistory],
          };
        }),
      );
      const uploadWarning =
        typeof payload === "object" &&
        payload !== null &&
        "warning" in payload &&
        typeof (payload as { warning?: unknown }).warning === "string"
          ? (payload as { warning: string }).warning
          : "";
      if (uploadWarning && activePatientIdRef.current === patientId) setReportError(uploadWarning);
    } catch (error) {
      setPatients((currentPatients) =>
        currentPatients.map((patient) =>
          patient.id === patientId
            ? {
                ...patient,
                reports: patient.reports.filter((report) => report.id !== tempId),
              }
            : patient,
        ),
      );
      if (activePatientIdRef.current === patientId) {
        setReportError(
          error instanceof Error ? error.message : "Não foi possível salvar o relatório.",
        );
      }
    } finally {
      setUploadingPatientId((current) => (current === patientId ? "" : current));
    }
  }

  async function handleReportRemove(reportId: string) {
    if (!selectedPatient || selectedPatient.isDemo) return;

    const patientId = selectedPatient.id;
    setReportError("");
    setRemovingReportIds((current) => (current.includes(reportId) ? current : [...current, reportId]));

    try {
      const response = await fetch(
        `/api/psicologa/paciente/${encodeURIComponent(patientId)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            action: "remove_report",
            reportId,
          }),
        },
      );

      const payload: unknown = await response.json().catch(() => ({}));
      if (!response.ok) {
        const message =
          typeof payload === "object" &&
          payload !== null &&
          "message" in payload &&
          typeof (payload as { message?: unknown }).message === "string"
            ? (payload as { message: string }).message
            : "Não foi possível remover o relatório.";
        throw new Error(message);
      }

      const removedSet = removedReportIdsDuringLoadRef.current.get(patientId) || new Set<string>();
      removedSet.add(reportId);
      removedReportIdsDuringLoadRef.current.set(patientId, removedSet);
      const addedList = addedReportsDuringLoadRef.current.get(patientId);
      if (addedList) {
        addedReportsDuringLoadRef.current.set(
          patientId,
          addedList.filter((report) => report.id !== reportId),
        );
      }

      setPatients((currentPatients) =>
        currentPatients.map((patient) =>
          patient.id === patientId
            ? {
                ...patient,
                reports: patient.reports.filter((report) => report.id !== reportId),
                history: patient.history.filter((item) => item.reportId !== reportId),
              }
            : patient,
        ),
      );
    } catch (error) {
      if (activePatientIdRef.current === patientId) {
        setReportError(
          error instanceof Error ? error.message : "Não foi possível remover o relatório.",
        );
      }
    } finally {
      setRemovingReportIds((current) => current.filter((id) => id !== reportId));
    }
  }

  function navigateSection(section: SectionId, patientId = selectedPatientId) {
    setActiveSection(section);
    router.replace(buildPsicologaHref(section, patientId), { scroll: false });
  }

  function handlePatientSelect(patientId: string) {
    setSelectedPatientId(patientId);
    preferredPatientRef.current = patientId;
    setAnalysisPeriod("all");
    setChatPromptSeed(null);
    router.replace(buildPsicologaHref(activeSection, patientId), { scroll: false });
  }

  function handleAnalysisPeriodChange(period: AnalysisPeriod) {
    setAnalysisPeriod(period);
    setDays(String(period));
    setChatPromptSeed(null);
  }

  function handleAskAboutEvidence(
    question: string,
    evidence?: SelectedEvidence | null,
    options?: { preserveDays?: boolean; autoSubmit?: boolean; mode?: string },
  ) {
    chatPromptSequence.current += 1;
    const mode = options?.mode || "extractive";
    setGenerationMode(mode);
    setChatPromptSeed({
      id: chatPromptSequence.current,
      question,
      evidence: evidence ?? null,
      autoSubmit: options?.autoSubmit !== false,
      mode,
    });
    if (!options?.preserveDays) {
      setDays(String(analysisPeriod));
    }
    navigateSection("rag");
  }

  function handleAskCopilotFromInsight(occurrence: unknown, meta?: { days?: string; macroLabel?: string }) {
    const period = meta?.days ?? days;
    const seed = buildOccurrenceAskSeed(occurrence as object, {
      days: period,
      macroLabel: meta?.macroLabel,
    });
    if (!seed.question) return;
    if (period != null) setDays(String(period));
    handleAskAboutEvidence(seed.question, seed.evidence, { preserveDays: true, autoSubmit: true, mode: "extractive" });
  }

  function handleAskLiteratureFromMacro(macroKey: string, meta?: { label?: string }) {
    const seed = buildMacroLiteratureAskSeed(macroKey, { label: meta?.label });
    if (!seed.question) return;
    handleAskAboutEvidence(seed.question, seed.evidence, {
      preserveDays: true,
      autoSubmit: seed.autoSubmit,
      mode: "literature",
    });
  }

  return (
    <div className={[styles.workspace, isSidebarCollapsed ? styles.workspaceSidebarCollapsed : ""].filter(Boolean).join(" ")}>
      <PatientList
        patients={patients}
        selectedPatientId={selectedPatientId}
        collapsed={isSidebarCollapsed}
        searchTerm={searchTerm}
        isLoading={isLoading}
        loadError={loadError}
        onRetry={() => setRetryCount((count) => count + 1)}
        onSearchChange={setSearchTerm}
        onSelectPatient={handlePatientSelect}
        onToggleCollapsed={() => setIsSidebarCollapsed((collapsed) => !collapsed)}
        hosted={hosted}
      />

      <main className={styles.mainContent}>
        <header className={styles.pageHeader}>
          <div className={styles.pageHeaderTop}>
            <div>
              <p className={styles.eyebrow}>007 | Psicologia </p>
              <h1>Painel profissional</h1>
              <p>Acompanhe pacientes, temas e relatórios em um só lugar.</p>
            </div>
            <div className={styles.pageHeaderActions}>
              <div ref={accountMenuRef} className={`${styles.professionalBadge} ${isAccountMenuOpen ? styles.professionalBadgeActive : ""}`}>
                <button
                  ref={accountMenuTriggerRef}
                  className={styles.professionalProfileButton}
                  type="button"
                  aria-expanded={isAccountMenuOpen}
                  aria-controls="professional-account-menu"
                  aria-label={`Abrir menu de ${psychologistProfile.name}`}
                  onClick={() => setIsAccountMenuOpen((open) => !open)}
                >
                  {psychologistProfile.photoUrl ? (
                    <img className={styles.professionalAvatar} src={psychologistProfile.photoUrl} alt="" />
                  ) : (
                    <span className={styles.professionalAvatar} aria-hidden="true">
                      {getPsychologistInitials(psychologistProfile.name)}
                    </span>
                  )}
                  <span>
                    <strong>{psychologistProfile.name}</strong>
                    <small>{psychologistProfile.profession || "Profissional"}</small>
                  </span>
                </button>
                {isAccountMenuOpen && (
                  <div className={styles.professionalMenu} id="professional-account-menu" aria-label="Menu do perfil profissional">
                    <button className={styles.professionalMenuItem} type="button" onClick={() => { setIsAccountMenuOpen(false); setIsProfileEditorOpen(true); }}>
                      Editar perfil
                    </button>
                    {selectedPatient ? (
                      <ExternalSupervisors key={selectedPatient.id} patientId={selectedPatient.id} patientName={selectedPatient.fullName} />
                    ) : null}
                  </div>
                )}
              </div>
            </div>
          </div>
          <nav className={styles.sectionNav} aria-label="Seções do painel profissional">
            {sections.map((section) => (
              <Link
                key={section.id}
                className={activeSection === section.id ? styles.sectionNavLinkActive : styles.sectionNavLink}
                href={buildPsicologaHref(section.id, selectedPatientId)}
                aria-current={activeSection === section.id ? "page" : undefined}
                onClick={(event) => {
                  // Atualiza estado imediatamente; evita flash/perda de contexto em soft nav.
                  event.preventDefault();
                  navigateSection(section.id);
                }}
              >
                <span>{section.label}</span>
              </Link>
            ))}
          </nav>
        </header>

        <PsychologistProfileEditor
          open={isProfileEditorOpen}
          profile={psychologistProfile}
          onClose={() => setIsProfileEditorOpen(false)}
          onAfterClose={() => accountMenuTriggerRef.current?.focus()}
          onSave={setPsychologistProfile}
        />

        <div className={styles.contentScroll} ref={contentScroll} role="region" aria-label="Área do painel" tabIndex={0}>
          {hosted && activeSection === "gestao" && (
            <HostedPatientAccess
              patient={selectedPatient}
              onChange={(patientId) => {
                if (patientId) handlePatientSelect(patientId);
                setRetryCount((count) => count + 1);
              }}
            />
          )}

          {activeSection === "gestao" &&
          selectedPatient?.isDemo &&
          selectedPatient.id === DEMO_PATIENT_ID ? (
            <ProtectedAnalysisPanel
              key={`${selectedPatient.id}-${analysisPeriod}`}
              patientId={selectedPatient.id}
              days={analysisPeriod}
              onDaysChange={handleAnalysisPeriodChange}
              onAskAboutEvidence={handleAskAboutEvidence}
            />
          ) : activeSection === "gestao" && hosted && selectedPatient ? (
            <section className={`${styles.card} ${styles.noPatient}`}>
              <h2>Diários de {selectedPatient.fullName}</h2>
              <p>Veja os diários recebidos e acompanhe o andamento da análise na linha do tempo.</p>
              <Link href={buildPsicologaHref("timeline", selectedPatientId)}>Abrir linha do tempo</Link>
            </section>
          ) : activeSection === "gestao" && selectedPatient?.isDemo ? (
            <section className={`${styles.card} ${styles.noPatient}`}>
              <h2>Caso fictício de demonstração</h2>
              <p>
                Os diários sintéticos estão disponíveis em Insight e Linha do Tempo &amp; Relatórios.
                Eles ficam separados do cadastro e dos registros reais do paciente.
              </p>
            </section>
          ) : activeSection === "gestao" && selectedPatient ? (
            <>
              <div className={styles.recordsGrid}>
                <ReportUpload
                  key={selectedPatient.id}
                  reports={selectedPatient.reports}
                  isLoading={detailLoadingPatientId === selectedPatient.id}
                  isUploading={uploadingPatientId === selectedPatient.id}
                  removingReportIds={removingReportIds}
                  serverError={reportError || detailError}
                  onUpload={handleReportUpload}
                  onRemove={handleReportRemove}
                />
                <PatientHistory patientId={selectedPatient.id} history={selectedPatient.history} />
              </div>
            </>
          ) : activeSection === "gestao" ? (
            <section className={`${styles.card} ${styles.noPatient}`} aria-live="polite">
              <h2>{isLoading ? "Carregando pacientes" : "Nenhum paciente cadastrado"}</h2>
              <p>
                {isLoading
                  ? "Buscando os cadastros criados pelo portal."
                  : hosted ? "Use Novo paciente para criar o primeiro cadastro." : "Quando alguém criar um acesso em /cadastro, o cadastro aparecerá nesta lista."}
              </p>
            </section>
          ) : activeSection === "rag" ? null : selectedPatient ? (
            <PsychologistWorkspace
              key={`workspace:${selectedPatient.id}:${days}`}
              activeNav={activeSection === "timeline" ? "timeline" : "insight"}
              selectedPatientId={selectedPatient.id}
              days={days}
              onDaysChange={setDays}
              analysisRevision={analysisRevision}
              hosted={hosted}
              onShowEvidence={(occurrence: unknown) => copilot.current?.showEvidence(occurrence)}
              onAskCopilot={handleAskCopilotFromInsight}
              onAskLiteratureAboutTheme={handleAskLiteratureFromMacro}
              onRequestInsight={() => navigateSection("insight")}
            />
          ) : (
            <section className={`${styles.card} ${styles.noPatient}`} aria-live="polite">
              <h2>{isLoading ? "Carregando pacientes" : "Selecione um paciente"}</h2>
              <p>
                {isLoading
                  ? "Buscando os cadastros criados pelo portal."
                  : "Cadastre um paciente para explorar o Insight, a linha do tempo e os relatórios."}
              </p>
            </section>
          )}
          <div ref={setChatResults} />
        </div>

        <CopilotPrompt
          key={`copilot:${selectedPatientId}:${days}`}
          ref={copilot}
          integrated={integrated}
          patient={selectedPatient ? { id: selectedPatient.id, name: selectedPatient.fullName } : null}
          days={days}
          onDaysChange={setDays}
          showPeriod={activeSection === "gestao" || activeSection === "rag"}
          mode={generationMode}
          onModeChange={setGenerationMode}
          resultsTarget={chatResults}
          showShortcuts={activeSection === "rag"}
          promptSeed={chatPromptSeed}
          onPromptSeedConsumed={clearChatPromptSeed}
          onOpenHistory={() => navigateSection("timeline")}
          onReprocessed={() => setAnalysisRevision((revision) => revision + 1)}
        />
      </main>
    </div>
  );
}
