import Link from "next/link";
import Image from "next/image";
import type { PortalPatient } from "./types";
import styles from "./patient-management.module.css";

interface PatientListProps {
  patients: PortalPatient[];
  selectedPatientId: string;
  collapsed: boolean;
  searchTerm: string;
  isLoading: boolean;
  loadError: string;
  onRetry: () => void;
  onSearchChange: (value: string) => void;
  onSelectPatient: (patientId: string) => void;
  onToggleCollapsed: () => void;
  hosted?: boolean;
}

// A lista usa o conjunto completo recebido do portal, inclusive vínculos pendentes.
export default function PatientList({
  patients,
  selectedPatientId,
  collapsed,
  searchTerm,
  isLoading,
  loadError,
  onRetry,
  onSearchChange,
  onSelectPatient,
  onToggleCollapsed,
  hosted = false,
}: PatientListProps) {
  const visiblePatients = patients.filter((patient) => {
    const search = searchTerm.trim().toLocaleLowerCase("pt-BR");
    return (
      patient.fullName.toLocaleLowerCase("pt-BR").includes(search) ||
      patient.email.toLocaleLowerCase("pt-BR").includes(search)
    );
  });

  return (
    <aside
      className={[styles.sidebar, collapsed ? styles.sidebarCollapsed : ""].filter(Boolean).join(" ")}
      aria-label="Pacientes cadastrados no portal"
    >
      <div className={styles.sidebarTop}>
        <Link className={styles.brand} href="/" aria-label="Logo 007, tela de acesso">
          <span className={styles.brandMark} aria-hidden="true">
            <Image className={styles.brandLogo} src="/007-logo.png" alt="" width={40} height={40} />
          </span>
        </Link>
        <button
          className={styles.sidebarToggle}
          type="button"
          aria-label={collapsed ? "Expandir lista de pacientes" : "Recolher lista de pacientes"}
          aria-controls="patient-list-items"
          aria-expanded={!collapsed}
          title={collapsed ? "Expandir lista" : "Recolher lista"}
          onClick={onToggleCollapsed}
        >
          <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d={collapsed ? "m9 5 7 7-7 7" : "m15 5-7 7 7 7"} />
            <path d="M20 4v16" />
          </svg>
        </button>
      </div>

      <div className={styles.sidebarHeading}>
        <div>
          <p className={styles.eyebrow}>ESPAÇO PROFISSIONAL</p>
          <h2>Pacientes</h2>
        </div>
        <span className={styles.patientCount} aria-label={`${patients.length} cadastros`}>
          {patients.length}
        </span>
      </div>

      <label className={styles.searchBox}>
        <span className={styles.screenReaderOnly}>Buscar por nome ou e-mail</span>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="10.8" cy="10.8" r="6.3" />
          <path d="m16 16 4.2 4.2" />
        </svg>
        <input
          type="search"
          value={searchTerm}
          onChange={(event) => onSearchChange(event.currentTarget.value)}
          placeholder="Buscar paciente"
          autoComplete="off"
        />
      </label>

      <ul className={styles.patientList} id="patient-list-items">
        {visiblePatients.map((patient) => {
          const isSelected = patient.id === selectedPatientId;
          const isLinked = patient.linkStatus === "vinculado";
          const hasHostedPortal = hosted && !patient.id.startsWith("patient_") && Boolean(patient.email);
          const status = hosted
            ? patient.id.startsWith("patient_") ? "Cadastro inicial" : hasHostedPortal ? "E-mail vinculado" : "Aguardando e-mail"
            : patient.isDemo ? "Caso fictício · demonstração" : isLinked ? "Vinculado" : "Aguardando vínculo";
          const showStatus = hosted || patient.isDemo || isLinked;

          return (
            <li key={patient.id}>
              <button
                type="button"
                className={[styles.patientButton, isSelected ? styles.patientSelected : ""].filter(Boolean).join(" ")}
                onClick={() => onSelectPatient(patient.id)}
                aria-pressed={isSelected}
                aria-label={collapsed ? patient.fullName : undefined}
                title={collapsed ? patient.fullName : undefined}
              >
                {patient.photoUrl ? (
                  <img
                    className={`${styles.patientAvatar} ${styles.patientAvatarImage}`}
                    src={patient.photoUrl}
                    alt=""
                    aria-hidden="true"
                    loading="lazy"
                    decoding="async"
                  />
                ) : (
                  <span className={styles.patientAvatar} aria-hidden="true">
                    {patient.initials}
                  </span>
                )}
                <span className={styles.patientSummary}>
                  <span className={styles.patientName}>{patient.fullName}</span>
                  {showStatus && (
                    <span className={`${styles.linkStatus} ${!hosted && patient.isDemo ? styles.demoCaseStatus : isLinked || hasHostedPortal ? styles.linked : styles.pending}`}>
                      <span className={styles.statusDot} aria-hidden="true" />
                      {status}
                    </span>
                  )}
                </span>
              </button>
            </li>
          );
        })}
      </ul>

      {isLoading && patients.length === 0 && (
        <p className={styles.emptySearch} role="status">Carregando cadastros do portal…</p>
      )}

      {loadError && (
        <div className={styles.listError} role="alert">
          <p>{loadError}</p>
          <button className={styles.retryButton} type="button" onClick={onRetry}>Tentar novamente</button>
        </div>
      )}

      {!isLoading && !loadError && patients.length === 0 && (
        <p className={styles.emptySearch}>Ainda não há pacientes cadastrados no portal.</p>
      )}

      {patients.length > 0 && visiblePatients.length === 0 && (
        <p className={styles.emptySearch}>Nenhum paciente encontrado com esse nome.</p>
      )}

      {!hosted && (
        <p className={styles.sidebarNote}>
          A lista inclui cadastros do portal e casos de demonstração identificados como fictícios.
        </p>
      )}
    </aside>
  );
}
