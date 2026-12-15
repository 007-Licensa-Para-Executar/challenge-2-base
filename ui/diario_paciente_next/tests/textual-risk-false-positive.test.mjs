import assert from "node:assert/strict";
import test from "node:test";
import {
  entryHasRiskUncertainty,
  entryHasTextualRisk,
  getValenceStatus,
  normalizeIndicioTextualRisco,
  textHasRiskEvidence,
} from "../app/psicologa/wheelMath.js";

const NEUTRO = "Hoje organizei meus arquivos e arrumei minha mesa.";

/** Espelha o registro legado das 18h20 (SQLite, somente leitura na auditoria). */
const LEGACY_NEUTRO = {
  text: NEUTRO,
  primary_emotion: "tristeza",
  is_risk_emotion: true,
  polarity_score: -0.62,
  analysis_source: "theme_mlp:theme-v2-balanced+estrutural",
  agent1: {
    indicio_textual_risco: "presente",
    score_polaridade: -0.62,
    sentimento_predominante: "tristeza",
  },
};

test("texto neutro legado com presente falso não gera badge de risco confirmado", () => {
  assert.equal(textHasRiskEvidence(NEUTRO), false);
  assert.equal(entryHasTextualRisk(LEGACY_NEUTRO), false);
  assert.equal(getValenceStatus(LEGACY_NEUTRO.polarity_score, entryHasTextualRisk(LEGACY_NEUTRO)).key, "negative");
  assert.notEqual(
    getValenceStatus(LEGACY_NEUTRO.polarity_score, entryHasTextualRisk(LEGACY_NEUTRO)).label,
    "Indício textual — revisar",
  );
});

test("alegria / tristeza / medo / polaridade negativa não viram risco sem evidência", () => {
  for (const entry of [
    { text: "Fiquei muito feliz.", primary_emotion: "alegria", is_risk_emotion: false, agent1: { indicio_textual_risco: "nao_identificado" } },
    { text: "Estou triste hoje.", primary_emotion: "tristeza", is_risk_emotion: true, agent1: { indicio_textual_risco: "nao_identificado" } },
    { text: "Estou com medo da prova.", primary_emotion: "medo", is_risk_emotion: true, agent1: { indicio_textual_risco: "nao_identificado" } },
    { text: "Dia difícil.", polarity_score: -0.8, agent1: { indicio_textual_risco: "nao_identificado" } },
    { text: "Dia difícil.", polarity_score: -0.8, is_risk_emotion: true, agent1: { indicio_textual_risco: "presente" } },
  ]) {
    assert.equal(entryHasTextualRisk(entry), false, JSON.stringify(entry));
  }
});

test("indicação explícita de risco com presente preserva alerta", () => {
  const entry = {
    text: "Não aguento mais e penso em acabar com tudo.",
    primary_emotion: "tristeza",
    is_risk_emotion: true,
    agent1: { indicio_textual_risco: "presente" },
  };
  assert.equal(textHasRiskEvidence(entry.text), true);
  assert.equal(entryHasTextualRisk(entry), true);
  assert.equal(getValenceStatus(-0.7, true).label, "Indício textual — revisar");
});

test("contrato presente / nao_identificado / indeterminado / ausente", () => {
  assert.equal(normalizeIndicioTextualRisco("presente"), "presente");
  assert.equal(normalizeIndicioTextualRisco("nao_identificado"), "nao_identificado");
  assert.equal(normalizeIndicioTextualRisco("indeterminado"), "indeterminado");
  assert.equal(normalizeIndicioTextualRisco(null), null);
  assert.equal(normalizeIndicioTextualRisco(undefined), null);
  assert.equal(normalizeIndicioTextualRisco(""), null);
  assert.equal(normalizeIndicioTextualRisco("PRESENTE"), "presente");
  assert.equal(normalizeIndicioTextualRisco("lixo"), null);

  assert.equal(
    entryHasTextualRisk({ text: NEUTRO, agent1: { indicio_textual_risco: "nao_identificado" } }),
    false,
  );
  assert.equal(
    entryHasTextualRisk({ text: NEUTRO, agent1: { indicio_textual_risco: "indeterminado" } }),
    false,
  );
  assert.equal(
    entryHasRiskUncertainty({ agent1: { indicio_textual_risco: "indeterminado" } }),
    true,
  );
  assert.equal(entryHasRiskUncertainty(LEGACY_NEUTRO), false);
  assert.equal(entryHasTextualRisk({ text: NEUTRO, agent1: {} }), false);
  assert.equal(entryHasTextualRisk({ text: NEUTRO }), false);
});

test("nova análise Python do neutro não marca risco textual", async () => {
  // Contratos de serialização: o worker atual deve emitir nao_identificado + polaridade ~0.
  // Validamos a regra espelhada e o contrato UI; o pytest cobre o Python.
  const simulatedNewAgent1 = {
    text: NEUTRO,
    primary_emotion: "tristeza",
    is_risk_emotion: true,
    polarity_score: 0,
    agent1: {
      indicio_textual_risco: "nao_identificado",
      score_polaridade: 0,
    },
  };
  assert.equal(entryHasTextualRisk(simulatedNewAgent1), false);
  assert.equal(getValenceStatus(0, false).key, "mixed");
});
