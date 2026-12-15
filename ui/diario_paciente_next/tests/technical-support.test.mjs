import assert from "node:assert/strict";
import test from "node:test";
import {
  PATIENT_RECORDS_MESSAGE,
  asksSelectedPatientRecords,
  responseStatusLabel,
  technicalRequestBody,
  TECHNICAL_MODE_LABEL,
  visibleCopilotAnswer,
} from "../app/psicologa/technicalSupport.js";

test("invalid_response is shown as the safe message, never the model text", () => {
  const shown = visibleCopilotAnswer({
    status: "invalid_response",
    error_code: "invalid_response",
    generation_mode: "ollama",
    answer: "Okay, the user is asking. <think>interno</think>",
  });
  assert.equal(shown, "O recurso de apoio técnico não retornou uma resposta utilizável.");
  assert.equal(shown.includes("Okay"), false);
  assert.equal(responseStatusLabel("invalid_response"), "Resposta indisponível");
});

test("a finished simulated answer is still shown", () => {
  const answer = "A avaliação psicológica integra entrevistas e testes.";
  assert.equal(visibleCopilotAnswer({
    status: "ok",
    generation_mode: "ollama",
    answer,
    evidence: [],
  }), answer);
});

test("the general mode sends only the question", () => {
  const body = technicalRequestBody({
    prompt: "O que é escuta ativa?",
    generationMode: "ollama",
    patient: { id: "patient_ana", name: "Ana de Exemplo" },
    days: "all",
    confirmed: false,
    evidence: { selectedEvidence: { quote: "relato fictício" } },
  });
  assert.deepEqual(body, { question: "O que é escuta ativa?", generationMode: "ollama" });
});

test("cited excerpts still send the selected patient", () => {
  const body = technicalRequestBody({
    prompt: "/diarios trabalho",
    generationMode: "extractive",
    patient: { id: "patient_ana", name: "Ana de Exemplo" },
    days: "all",
    confirmed: false,
    evidence: {},
  });
  assert.equal(body.patientId, "patient_ana");
  assert.equal(body.question, "/diarios trabalho");
});

test("the technical mode is labeled as general AI support", () => {
  assert.equal(TECHNICAL_MODE_LABEL, "Apoio técnico com IA");
  assert.equal(visibleCopilotAnswer({
    error_code: "model_unavailable",
    generation_mode: "ollama",
    answer: "texto interno",
  }), "O recurso de apoio técnico não está disponível.");
});

test("an explicit record question about the selected patient does not go to the model", () => {
  assert.equal(asksSelectedPatientRecords("quando ana falou sobre trabalho", "Ana de Exemplo"), true);
  assert.equal(asksSelectedPatientRecords("Quais são os pontos de dor recentes da Ana?", "Ana de Exemplo"), true);
  assert.equal(asksSelectedPatientRecords("/diarios trabalho", "Ana de Exemplo"), true);
  assert.equal(
    asksSelectedPatientRecords("Qual é a diferença entre avaliação psicológica e testagem psicológica?", "Ana de Exemplo"),
    false,
  );
  assert.equal(asksSelectedPatientRecords("O que é transferência no caso de Ana?", "Ana de Exemplo"), false);
  assert.equal(PATIENT_RECORDS_MESSAGE.includes("Trechos citados"), true);
});
