"use client";

import { useEffect, useId, useRef, useState, type FormEvent, type MouseEvent } from "react";
import { requestPatientChatReply } from "./patientChatService";
import type {
  AnalysisPeriod,
  ChatEvidence,
  PatientChatReply,
  SelectedEvidence,
} from "./patientChatService";
import styles from "./patient-management.module.css";

type Message = {
  id: string;
  role: "psychologist" | "assistant";
  text: string;
  status?: PatientChatReply["status"];
  evidence?: ChatEvidence[];
};

type PatientChatbotProps = {
  patientId: string;
  patientName: string;
  isDemo: boolean;
  days: AnalysisPeriod;
  promptSeed: { id: number; question: string; evidence: SelectedEvidence } | null;
};

export default function PatientChatbot({
  patientId,
  patientName,
  isDemo,
  days,
  promptSeed,
}: PatientChatbotProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");
  const [draftEvidence, setDraftEvidence] = useState<SelectedEvidence | undefined>();
  const dialogId = useId();
  const inputId = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const messagesRef = useRef<HTMLDivElement>(null);
  const messageSequence = useRef(0);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (isOpen && !dialog.open) {
      dialog.showModal();
      inputRef.current?.focus();
    } else if (!isOpen && dialog.open) {
      dialog.close();
    }
  }, [isOpen]);

  useEffect(() => {
    if (isOpen && messagesRef.current) {
      messagesRef.current.scrollTop = messagesRef.current.scrollHeight;
    }
  }, [isOpen, isLoading, messages]);

  useEffect(() => {
    if (!promptSeed) return;
    setDraft(promptSeed.question);
    setDraftEvidence(promptSeed.evidence);
    setError("");
    setIsOpen(true);
  }, [promptSeed]);

  function createMessage(
    role: Message["role"],
    text: string,
    extras: Pick<Message, "status" | "evidence"> = {},
  ): Message {
    messageSequence.current += 1;
    return { id: `${patientId}-${messageSequence.current}`, role, text, ...extras };
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const question = draft.trim();
    if (!question || isLoading) return;
    if (!isDemo) {
      setError("O copiloto está habilitado somente para a demonstração sintética autorizada.");
      return;
    }

    setError("");
    setDraft("");
    const selectedEvidence = draftEvidence;
    setDraftEvidence(undefined);
    setMessages((current) => [...current, createMessage("psychologist", question)]);
    setIsLoading(true);

    try {
      const reply = await requestPatientChatReply({
        patientId,
        question,
        days,
        selectedEvidence,
      });
      setMessages((current) => [
        ...current,
        createMessage("assistant", reply.answer, {
          status: reply.status,
          evidence: reply.evidence,
        }),
      ]);
    } catch (caughtError) {
      setError(
        caughtError instanceof Error
          ? caughtError.message
          : "Não foi possível responder agora. Tente novamente.",
      );
    } finally {
      setIsLoading(false);
    }
  }

  function handleDialogClick(event: MouseEvent<HTMLDialogElement>) {
    if (event.target === event.currentTarget) setIsOpen(false);
  }

  if (!isDemo) {
    return (
      <section className={styles.patientChatLauncher} aria-label="Copiloto desabilitado">
        <div className={styles.patientChatLauncherCopy}>
          <h2>Copiloto indisponível</h2>
          <p>O fluxo de IA está limitado à demonstração sintética. Dados reais não são enviados.</p>
        </div>
      </section>
    );
  }

  return (
    <>
      <section className={styles.patientChatLauncher} aria-labelledby={`${dialogId}-launcher-title`}>
        <div className={styles.patientChatLauncherCopy}>
          <h2 id={`${dialogId}-launcher-title`}>Converse sobre este paciente</h2>
          <p>Consulte trechos da base protegida do paciente sintético selecionado.</p>
        </div>
        <button
          className={`${styles.secondaryButton} ${styles.patientChatLauncherButton}`}
          type="button"
          aria-haspopup="dialog"
          aria-expanded={isOpen}
          aria-controls={dialogId}
          onClick={() => setIsOpen(true)}
        >
          Abrir chatbot
        </button>
      </section>

      <dialog
        ref={dialogRef}
        id={dialogId}
        className={styles.patientChatDialog}
        aria-labelledby={`${dialogId}-title`}
        onClose={() => setIsOpen(false)}
        onClick={handleDialogClick}
      >
        <header className={styles.patientChatHeader}>
          <div>
            <p className={styles.patientChatEyebrow}>CHAT DO PACIENTE</p>
            <h2 id={`${dialogId}-title`}>Conversa sobre {patientName}</h2>
            <p className={styles.patientChatContext}>Contexto associado ao paciente selecionado.</p>
          </div>
          <button
            className={styles.patientChatCloseButton}
            type="button"
            aria-label="Fechar chatbot"
            onClick={() => setIsOpen(false)}
          >
            Fechar
          </button>
        </header>

        <div
          ref={messagesRef}
          className={styles.patientChatMessages}
          role="log"
          aria-label="Histórico da conversa"
          aria-live="polite"
          aria-relevant="additions text"
        >
          {messages.length === 0 ? (
            <div className={styles.patientChatEmpty}>
              <strong>Inicie uma conversa</strong>
              <p>Digite uma pergunta sobre {patientName} para começar.</p>
              <span>As perguntas passam pela API local de privacidade antes da consulta.</span>
            </div>
          ) : (
            messages.map((message) => (
              <article
                className={`${styles.patientChatBubble} ${
                  message.role === "psychologist"
                    ? styles.patientChatBubbleUser
                    : styles.patientChatBubbleAssistant
                }`}
                key={message.id}
              >
                <span className={styles.patientChatMessageAuthor}>
                  {message.role === "psychologist" ? "Você" : "Assistente"}
                </span>
                <p>{message.text}</p>
                {message.status && message.status !== "ok" ? (
                  <small className={styles.patientChatStatus}>
                    {message.status === "insufficient_evidence"
                      ? "Evidência insuficiente"
                      : "Falha operacional"}
                  </small>
                ) : null}
                {message.evidence?.length ? (
                  <ul className={styles.patientChatCitations}>
                    {message.evidence.map((source) => (
                      <li key={source.chunk_id}>
                        <blockquote>{source.quote}</blockquote>
                        <small>
                          Diário {source.record_id} · análise {source.entry_id} ·
                          representação {source.representation_id} · caracteres [
                          {source.start_char}, {source.end_char})
                        </small>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </article>
            ))
          )}
          {isLoading ? (
            <p className={styles.patientChatLoading} role="status">
              <span className={styles.patientChatSpinner} aria-hidden="true" />
              Aguardando resposta…
            </p>
          ) : null}
        </div>

        <form className={styles.patientChatComposer} onSubmit={handleSubmit}>
          {error ? (
            <p className={styles.patientChatError} role="alert">{error}</p>
          ) : null}
          <label className={styles.screenReaderOnly} htmlFor={inputId}>
            Escreva uma pergunta sobre {patientName}
          </label>
          <div className={styles.patientChatInputRow}>
            <textarea
              ref={inputRef}
              id={inputId}
              className={styles.patientChatInput}
              value={draft}
              onChange={(event) => {
                setDraft(event.currentTarget.value);
                if (event.currentTarget.value !== promptSeed?.question) {
                  setDraftEvidence(undefined);
                }
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              placeholder="Escreva sua pergunta…"
              rows={2}
              maxLength={2000}
              disabled={isLoading}
            />
            <button
              className={styles.patientChatSendButton}
              type="submit"
              disabled={isLoading || !draft.trim()}
            >
              {isLoading ? "Aguarde" : "Enviar"}
            </button>
          </div>
          <p className={styles.patientChatHint}>Enter envia · Shift + Enter quebra a linha</p>
        </form>
      </dialog>
    </>
  );
}
