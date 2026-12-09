"use client";

import { useRef, useState } from "react";
import Image from "next/image";
import {
  BookOpen,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  LoaderCircle,
  LogOut,
  Send,
  Sprout,
} from "lucide-react";
import DiaryEntryCard from "./DiaryEntryCard";
import VoiceMicButton from "./VoiceMicButton";
import PatientSelfProfileEditor from "./PatientSelfProfileEditor";
import {
  EMOTIONS_DIVERTIDAMENTE,
  getEmotionProfile,
} from "../lib/emotionTaxonomy";
import styles from "./diary.module.css";

const CALENDAR_CHARACTERS = {
  alegria: { id: "alegria", label: "Alegria", image: "/emotion-characters/alegria.webp", color: "#F3B900", softColor: "#FFF6D8" },
  tristeza: { id: "tristeza", label: "Tristeza", image: "/emotion-characters/tristeza.webp", color: "#4A9FE8", softColor: "#EAF5FF" },
  raiva: { id: "raiva", label: "Raiva", image: "/emotion-characters/raiva.webp", color: "#E95420", softColor: "#FFF0E8" },
  medo: { id: "medo", label: "Medo", image: "/emotion-characters/medo.webp", color: "#8971D1", softColor: "#F1EDFF" },
  nojo: { id: "nojo", label: "Nojo", image: "/emotion-characters/nojo.webp", color: "#65A92E", softColor: "#F0F8E7" },
  surpresa: { id: "surpresa", label: "Surpresa", image: "/emotion-characters/surpresa.webp", color: "#D94DC4", softColor: "#FFF0FB" },
  confianca: { id: "confianca", label: "Confiança", image: "/emotion-characters/confianca.webp", color: "#438D62", softColor: "#EDF7F0" },
  antecipacao: { id: "antecipacao", label: "Antecipação", image: "/emotion-characters/antecipacao.webp", color: "#E99B18", softColor: "#FFF5E1" },
  neutro: { id: "neutro", label: "Neutro / Indeterminado", image: "/emotion-characters/neutro.webp", color: "#9B9080", softColor: "#F5F1EA" },
};

const CALENDAR_EMOTION_ALIASES = {
  alegria: "alegria", joy: "alegria",
  tristeza: "tristeza", sadness: "tristeza",
  raiva: "raiva", anger: "raiva",
  medo: "medo", fear: "medo",
  nojo: "nojo", nojinho: "nojo", disgust: "nojo",
  surpresa: "surpresa", surprise: "surpresa",
  confianca: "confianca", trust: "confianca",
  antecipacao: "antecipacao", anticipation: "antecipacao", curiosity: "antecipacao",
  neutro: "neutro", neutral: "neutro", indeterminado: "neutro",
};
const CALENDAR_SUB_EMOTION_ALIASES = {
  curiosidade: "antecipacao", curiosity: "antecipacao", expectativa: "antecipacao", preparacao: "antecipacao",
  confianca: "confianca", trust: "confianca", equilibrio: "confianca", serenidade: "confianca",
};

function normalizeEmotion(value) {
  return String(value || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .trim()
    .toLowerCase();
}

function getCalendarCharacter(primaryEmotion, subEmotion) {
  const subKey = normalizeEmotion(subEmotion);
  const key = CALENDAR_SUB_EMOTION_ALIASES[subKey]
    || CALENDAR_EMOTION_ALIASES[normalizeEmotion(primaryEmotion)]
    || "neutro";
  return CALENDAR_CHARACTERS[key] || CALENDAR_CHARACTERS.neutro;
}

function dateKey(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function groupDominantEmotions(entries, protectedDemo) {
  const days = new Map();

  entries.forEach((entry) => {
    const date = new Date(Number(entry.created_at));
    if (!Number.isFinite(date.getTime())) return;

    const character = protectedDemo
      ? null
      : getCalendarCharacter(entry.primary_emotion, entry.sub_emotion_name);
    const emotionKey = protectedDemo ? "relato" : character.id;
    const key = dateKey(date);
    const candidates = days.get(key) || new Map();
    const candidate = candidates.get(emotionKey) || {
      label: protectedDemo ? "Dia com registro" : character.label,
      image: character?.image || null,
      color: character?.color || "#789084",
      softColor: character?.softColor || "#EDF3EF",
      count: 0,
      confidenceTotal: 0,
      latestAt: 0,
    };

    candidate.count += 1;
    candidate.confidenceTotal += Number(entry.confidence) || 0;
    candidate.latestAt = Math.max(candidate.latestAt, date.getTime());
    candidates.set(emotionKey, candidate);
    days.set(key, candidates);
  });

  return new Map(Array.from(days, ([key, candidates]) => {
    const dominant = Array.from(candidates.values()).sort((a, b) =>
      b.count - a.count ||
      (b.confidenceTotal / b.count) - (a.confidenceTotal / a.count) ||
      b.latestAt - a.latestAt,
    )[0];

    return [key, {
      ...dominant,
      totalEntries: Array.from(candidates.values()).reduce((sum, item) => sum + item.count, 0),
    }];
  }));
}

export default function DiaryWorkspace({ initialPaciente, initialRelatos, protectedDemo, diaryLimit, historyUnavailable, hosted = false }) {
  const [paciente, setPaciente] = useState(initialPaciente);
  const [relatos, setRelatos] = useState(() =>
    (initialRelatos || []).filter((entry) => String(entry.patient_id) === String(initialPaciente.id)),
  );
  const [texto, setTexto] = useState("");
  const [transcricao, setTranscricao] = useState("");
  const [monthOffset, setMonthOffset] = useState(0);
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [salvando, setSalvando] = useState(false);
  const [aviso, setAviso] = useState(null);
  const [audioAttachment, setAudioAttachment] = useState(null);
  const [audioBusy, setAudioBusy] = useState(false);
  const [emotionFilter, setEmotionFilter] = useState("todos");
  const pendingSaveRef = useRef(null);

  const cleanText = [texto.trim(), transcricao.trim()].filter(Boolean).join("\n\n");
  const totalCharacters = protectedDemo ? [...cleanText].length : cleanText.length;

  async function handleSalvar(event) {
    event.preventDefault();
    if (!cleanText) {
      setAviso({ tipo: "erro", texto: "Escreva algo no seu relato antes de salvar." });
      return;
    }
    if (totalCharacters > diaryLimit) {
      setAviso({ tipo: "erro", texto: `O relato deve ter no máximo ${diaryLimit.toLocaleString("pt-BR")} caracteres.` });
      return;
    }
    if (audioBusy || (audioAttachment && !transcricao.trim())) {
      setAviso({ tipo: "erro", texto: "Aguarde a transcrição ou refaça o áudio antes de salvar." });
      return;
    }

    setSalvando(true);
    setAviso(null);
    try {
      const signature = `${audioAttachment ? "audio" : "text"}\u0000${cleanText}`;
      if (!pendingSaveRef.current || pendingSaveRef.current.signature !== signature) {
        pendingSaveRef.current = { signature, id: crypto.randomUUID() };
      }
      const res = await fetch("/api/diario", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: cleanText,
          inputType: audioAttachment ? "audio" : "text",
          ...(protectedDemo && { idempotencyKey: pendingSaveRef.current.id }),
          ...(!protectedDemo && {
            audioName: audioAttachment?.audioName || null,
            audioDuration: audioAttachment?.audioDuration || null,
            audioData: audioAttachment?.audioData || null,
          }),
        }),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setAviso({ tipo: "erro", texto: data.message || "Não foi possível classificar e salvar o relato." });
        return;
      }

      if (data?.entry) {
        setRelatos((previous) => [data.entry, ...previous]);
      }
      pendingSaveRef.current = null;
      setEmotionFilter("todos");
      setTexto("");
      setTranscricao("");
      setAudioAttachment(null);
      setAviso(data.entry?.classification_warning
        ? { tipo: "aviso", texto: "Relato salvo. " + data.entry.classification_warning }
        : { tipo: "sucesso", texto: "Relato salvo." });
    } catch {
      setAviso({ tipo: "erro", texto: "Não foi possível conectar ao servidor. Tente novamente." });
    } finally {
      setSalvando(false);
    }
  }

  const emotionCounts = new Map();
  if (!protectedDemo) relatos.forEach((entry) => {
    const profile = getEmotionProfile(entry.primary_emotion);
    emotionCounts.set(profile.id, (emotionCounts.get(profile.id) || 0) + 1);
  });
  const emotionFilters = Object.values(EMOTIONS_DIVERTIDAMENTE).filter(
    (profile) => (emotionCounts.get(profile.id) || 0) > 0,
  );
  const activeFilter = emotionFilter === "todos" || emotionCounts.has(emotionFilter)
    ? emotionFilter
    : "todos";
  const filteredRelatos = activeFilter === "todos"
    ? relatos
    : relatos.filter((entry) => getEmotionProfile(entry.primary_emotion).id === activeFilter);

  const now = new Date();
  const monthDate = new Date(now.getFullYear(), now.getMonth() + monthOffset, 1);
  const monthYear = monthDate.getFullYear();
  const monthIndex = monthDate.getMonth();
  const firstWeekday = new Date(monthYear, monthIndex, 1).getDay();
  const daysInMonth = new Date(monthYear, monthIndex + 1, 0).getDate();
  const calendarCellCount = Math.ceil((firstWeekday + daysInMonth) / 7) * 7;
  const dominantByDay = groupDominantEmotions(relatos, protectedDemo);
  const calendarDays = Array.from({ length: calendarCellCount }, (_, index) => {
    const date = new Date(monthYear, monthIndex, index - firstWeekday + 1);
    const isCurrentMonth = date.getMonth() === monthIndex;
    return {
      date,
      isCurrentMonth,
      emotion: isCurrentMonth ? dominantByDay.get(dateKey(date)) || null : null,
    };
  });
  const recordedDays = calendarDays.filter((day) =>
    day.isCurrentMonth && dominantByDay.has(dateKey(day.date)),
  ).length;
  const monthLabel = new Intl.DateTimeFormat("pt-BR", { month: "long", year: "numeric" }).format(monthDate);
  const todayKey = dateKey(now);
  const weekdays = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"];

  return (
    <div className={styles.appShell}>
      <header className={styles.topBar}>
        <div className={styles.topContent}>
          <a className={styles.brand} href="/" aria-label="Meu Diário, início">
            <span className={styles.brandMark}><Sprout size={20} aria-hidden="true" /></span>
            <span>meu diário</span>
          </a>
          <div className={styles.userActions}>
            {hosted ? (
              <span>{paciente.name}</span>
            ) : (
              <PatientSelfProfileEditor
                patient={paciente}
                onSave={(profile) => setPaciente((current) => ({ ...current, ...profile }))}
              />
            )}
            <button
              type="button"
              className={styles.logoutButton}
              onClick={async () => {
                if (hosted) {
                  window.location.assign("/cdn-cgi/access/logout");
                  return;
                }
                try {
                  await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
                } catch {}
                window.location.href = "/";
              }}
            >
              <LogOut size={16} aria-hidden="true" />
              <span>Sair</span>
            </button>
          </div>
        </div>
      </header>

      <main className={styles.mainContainer}>
        <section className={styles.hero}>
          <div>
            <p className={styles.eyebrow}>SEU ESPAÇO DE CUIDADO</p>
            <h1>Como foi o seu dia?</h1>
            <p className={styles.heroDescription}>
              {protectedDemo ? "Escreva ou dite um relato fictício." : "Escreva ou dite o que está passando por você. O diário identifica as emoções automaticamente."}
            </p>
          </div>
        </section>

        <div className={[styles.flowGrid, calendarOpen && styles.flowGridExpanded].filter(Boolean).join(" ")}>
          <section className={styles.card} aria-labelledby="entry-title">
            <div className={styles.sectionHeader}>
              <span className={styles.stepNumber}>01</span>
              <div>
                <h2 id="entry-title">Escreva seu relato</h2>
                <p>{protectedDemo ? "Você pode editar a transcrição antes de salvar." : "A classificação acontece automaticamente ao salvar."}</p>
              </div>
            </div>

            <form onSubmit={handleSalvar} className={styles.editorForm}>
              <div className={styles.textareaShell}>
                <label className={styles.visuallyHidden} htmlFor="diario-texto">Seu relato</label>
                <textarea
                  id="diario-texto"
                  className={styles.diaryTextarea}
                  rows={7}
                  placeholder="O que aconteceu hoje? Como isso fez você se sentir?"
                  value={texto}
                  onChange={(event) => setTexto(event.target.value)}
                  maxLength={Math.max(0, diaryLimit - transcricao.length - (transcricao ? 2 : 0))}
                />
              </div>
              <VoiceMicButton
                onTranscript={setTranscricao}
                transcript={transcricao}
                onTranscriptChange={setTranscricao}
                maxTranscriptLength={Math.max(0, diaryLimit - texto.length - (texto ? 2 : 0))}
                onAudioReady={setAudioAttachment}
                audioAttachment={audioAttachment}
                onDiscardAudio={() => {
                  setAudioAttachment(null);
                  setTranscricao("");
                }}
                onBusyChange={setAudioBusy}
              />

              <div className={styles.editorMeta}>
                <span>{totalCharacters.toLocaleString("pt-BR")} / {diaryLimit.toLocaleString("pt-BR")} caracteres</span>
                {salvando && (
                  <span className={styles.analyzingStatus} role="status">
                    <LoaderCircle size={14} className={styles.spinner} aria-hidden="true" />
                    Salvando o relato…
                  </span>
                )}
              </div>

              {aviso && (
                <div
                  className={
                    aviso.tipo === "sucesso"
                      ? styles.feedbackSuccess
                      : aviso.tipo === "aviso"
                        ? styles.feedbackWarning
                        : styles.feedbackError
                  }
                  role={aviso.tipo === "erro" ? "alert" : "status"}
                >
                  {aviso.texto}
                </div>
              )}

              <div className={styles.editorActions}>
                <span className={styles.privateNote}>Seu diário é um espaço pessoal e protegido.</span>
                <button
                  type="submit"
                  className={styles.submitButton}
                  disabled={salvando || audioBusy || totalCharacters > diaryLimit || (!texto.trim() && !transcricao.trim()) || (Boolean(audioAttachment) && !transcricao.trim())}
                >
                  {salvando ? <LoaderCircle size={17} className={styles.spinner} aria-hidden="true" /> : <Send size={16} aria-hidden="true" />}
                  {salvando ? "Salvando…" : "Salvar relato"}
                </button>
              </div>
            </form>
          </section>

          <section className={[styles.card, styles.calendarCard].join(" ")} aria-labelledby="calendar-title">
            <div className={styles.calendarHeading}>
              <div className={styles.sectionHeader}>
                <span className={styles.stepNumber}>02</span>
                <div>
                  <h2 id="calendar-title">
                    <button
                      type="button"
                      className={styles.calendarTitleToggle}
                      aria-expanded={calendarOpen}
                      aria-controls="diary-calendar-panel"
                      onClick={() => setCalendarOpen((open) => !open)}
                    >
                      Seu mês
                      <ChevronDown
                        size={17}
                        className={styles.calendarToggleIcon}
                        aria-hidden="true"
                      />
                    </button>
                  </h2>
                  <p>{protectedDemo ? "Veja os dias em que você enviou relatos." : "Um personagem mostra a emoção predominante de cada dia."}</p>
                </div>
              </div>
              <div className={styles.calendarActions}>
                <span className={styles.entryCount}>{recordedDays} {recordedDays === 1 ? "dia" : "dias"} com relatos</span>
              </div>
            </div>

            <div id="diary-calendar-panel" className={styles.calendarContent} hidden={!calendarOpen}>
              <div className={styles.calendarToolbar}>
                <button
                  type="button"
                  className={styles.monthNavButton}
                  aria-label="Mês anterior"
                  onClick={() => setMonthOffset((offset) => offset - 1)}
                >
                  <ChevronLeft size={18} aria-hidden="true" />
                </button>
                <h3 className={styles.monthLabel}>{monthLabel}</h3>
                <button
                  type="button"
                  className={styles.monthNavButton}
                  aria-label="Próximo mês"
                  onClick={() => setMonthOffset((offset) => Math.min(offset + 1, 0))}
                  disabled={monthOffset === 0}
                >
                  <ChevronRight size={18} aria-hidden="true" />
                </button>
              </div>

              <div className={styles.calendarGrid} role="group" aria-label={`${protectedDemo ? "Calendário de relatos" : "Calendário de emoções"} de ${monthLabel}`}>
                {weekdays.map((day) => (
                  <span key={day} className={styles.calendarWeekday} aria-hidden="true">{day}</span>
                ))}
                {calendarDays.map(({ date, isCurrentMonth, emotion }) => {
                  const key = dateKey(date);
                  const isToday = key === todayKey;
                  const label = new Intl.DateTimeFormat("pt-BR", { day: "numeric", month: "long" }).format(date);
                  const ariaLabel = emotion
                    ? `${label}: ${emotion.label}, ${emotion.totalEntries} ${emotion.totalEntries === 1 ? "relato" : "relatos"}`
                    : `${label}: sem relatos`;

                  return (
                    <div
                      key={key}
                      className={[
                        styles.calendarDay,
                        !isCurrentMonth && styles.calendarDayOutside,
                        isToday && styles.calendarDayToday,
                        emotion && styles.calendarDayRecorded,
                      ].filter(Boolean).join(" ")}
                      style={emotion ? { "--emotion-color": emotion.color, "--emotion-soft": emotion.softColor } : undefined}
                      role="group"
                      aria-label={ariaLabel}
                      title={emotion ? `${emotion.label} · ${emotion.totalEntries} ${emotion.totalEntries === 1 ? "relato" : "relatos"}` : undefined}
                    >
                      <span className={styles.calendarDayNumber}>{date.getDate()}</span>
                      {emotion?.image && !protectedDemo && (
                        <Image
                          src={emotion.image}
                          alt=""
                          width={384}
                          height={384}
                          sizes="30px"
                          className={styles.calendarCharacter}
                        />
                      )}
                    </div>
                  );
                })}
              </div>

              <p className={styles.calendarLegend}>
                {protectedDemo
                  ? "Os dias destacados têm relatos salvos."
                  : relatos.length
                  ? "Os personagens ajudam a perceber como suas emoções variam ao longo do tempo."
                    : "Os símbolos dos seus relatos aparecerão aqui quando você salvar o primeiro."}
              </p>
            </div>
          </section>
        </div>

        <section
          className={[styles.card, styles.historyCard].join(" ")}
          aria-labelledby="history-title"
          style={{ marginTop: 20 }}
        >
          <div className={styles.historyHeading}>
            <div className={styles.sectionHeader}>
              <span className={styles.stepNumber}>03</span>
              <div>
                <h2 id="history-title">Seus relatos</h2>
                {!protectedDemo && <p>Acompanhe seus registros com emoção e sub-emoção.</p>}
              </div>
            </div>
            <span className={styles.entryCount}>
              {filteredRelatos.length} {filteredRelatos.length === 1 ? "relato" : "relatos"}
            </span>
          </div>

          {historyUnavailable && (
            <p role="alert">Histórico indisponível. Atualize a página para tentar novamente.</p>
          )}
          {!protectedDemo && (
            <div className={styles.filterRow} role="group" aria-label="Filtrar relatos por emoção">
              <button
                type="button"
                className={styles.filterChip}
                data-active={activeFilter === "todos"}
                aria-pressed={activeFilter === "todos"}
                onClick={() => setEmotionFilter("todos")}
              >
                <span>Todas</span>
                <span>{relatos.length}</span>
              </button>
              {emotionFilters.map((profile) => {
                const count = emotionCounts.get(profile.id) || 0;
                const isSelected = activeFilter === profile.id;
                return (
                  <button
                    key={profile.id}
                    type="button"
                    className={styles.filterChip}
                    data-active={isSelected}
                    aria-pressed={isSelected}
                    onClick={() => setEmotionFilter(profile.id)}
                  >
                    <span
                      className={styles.filterDot}
                      style={{ "--emotion-color": profile.corHex }}
                      aria-hidden="true"
                    />
                    <span>{profile.personagem}</span>
                    <span>{count}</span>
                  </button>
                );
              })}
            </div>
          )}

          {filteredRelatos.length > 0 ? (
            <div className={styles.entryList} aria-live="polite">
              {filteredRelatos.map((entry) => (
                <DiaryEntryCard key={entry.id} entry={entry} protectedDemo={protectedDemo} />
              ))}
            </div>
          ) : !historyUnavailable && (
            <div className={styles.emptyState}>
              <span className={styles.emptySymbol} aria-hidden="true">
                <BookOpen size={22} />
              </span>
              <strong>
                {relatos.length === 0
                  ? "Nenhum relato salvo ainda"
                  : "Nenhum relato com essa emoção"}
              </strong>
              <p>
                {relatos.length === 0
                  ? "Escreva ou grave seu primeiro relato acima."
                  : "Escolha outro filtro para visualizar seus registros anteriores."}
              </p>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
