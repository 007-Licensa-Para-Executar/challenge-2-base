import assert from "node:assert/strict";
import test from "node:test";
import * as domainIndicators from "../app/lib/domain/clinicalIndicators.js";
import * as domainProtected from "../app/lib/domain/protectedWheelData.js";
import * as legacyWheelMath from "../app/psicologa/wheelMath.js";
import * as legacyProtected from "../app/psicologa/protectedWheelData.js";
import {
  DIARY_POLARITY_SCOPE,
  EXPERIMENTAL_DISCLAIMER,
  NEGATIVE_POLARITY_MAX,
  POSITIVE_POLARITY_MIN,
  countValences,
  entryHasTextualRisk,
  isNegativePolarity,
  isPositivePolarity,
  lexicalDivergenceNote,
  polarityBand,
  polarityToHealthRatio,
} from "../app/psicologa/wheelMath.js";
import { protectedAnalysisToDashboard } from "../app/psicologa/protectedWheelData.js";

test("fachadas em app/psicologa preservam reexports exatos de app/lib/domain", () => {
  for (const name of [
    "NEGATIVE_POLARITY_MAX",
    "POSITIVE_POLARITY_MIN",
    "DIARY_POLARITY_SCOPE",
    "EXPERIMENTAL_DISCLAIMER",
    "polarityToHealthRatio",
    "isNegativePolarity",
    "isPositivePolarity",
    "polarityBand",
    "entryHasTextualRisk",
    "lexicalDivergenceNote",
    "countValences",
  ]) {
    assert.strictEqual(legacyWheelMath[name], domainIndicators[name], name);
  }
  assert.strictEqual(
    legacyProtected.protectedAnalysisToDashboard,
    domainProtected.protectedAnalysisToDashboard,
  );
});

test("limiares de polaridade negativa e positiva caracterizam bordas e valores ausentes", () => {
  assert.equal(NEGATIVE_POLARITY_MAX, -0.3);
  assert.equal(POSITIVE_POLARITY_MIN, 0.2);

  assert.equal(isNegativePolarity(null), false);
  assert.equal(isNegativePolarity(undefined), false);
  assert.equal(isNegativePolarity(0), false);
  assert.equal(isNegativePolarity(-0.29), false);
  assert.equal(isNegativePolarity(-0.3), true);
  assert.equal(isNegativePolarity(-0.31), true);
  assert.equal(isNegativePolarity(-1), true);
  assert.equal(isNegativePolarity("-0.3"), true);
  assert.equal(isNegativePolarity(Number.NaN), false);

  assert.equal(isPositivePolarity(null), false);
  assert.equal(isPositivePolarity(undefined), false);
  assert.equal(isPositivePolarity(0), false);
  assert.equal(isPositivePolarity(0.19), false);
  assert.equal(isPositivePolarity(0.2), true);
  assert.equal(isPositivePolarity(0.21), true);
  assert.equal(isPositivePolarity(1), true);
  assert.equal(isPositivePolarity("0.2"), true);
  assert.equal(isPositivePolarity(Number.NaN), false);
});

test("polarityBand e polarityToHealthRatio preservam classificação e clamps", () => {
  assert.equal(polarityBand(null), "neutral");
  assert.equal(polarityBand(undefined), "neutral");
  assert.equal(polarityBand(0), "neutral");
  assert.equal(polarityBand(-0.29), "neutral");
  assert.equal(polarityBand(-0.3), "negative");
  assert.equal(polarityBand(-0.8), "negative");
  assert.equal(polarityBand(0.19), "neutral");
  assert.equal(polarityBand(0.2), "positive");
  assert.equal(polarityBand(0.9), "positive");

  assert.equal(polarityToHealthRatio(null), 0.5);
  assert.equal(polarityToHealthRatio(undefined), 0.5);
  assert.equal(polarityToHealthRatio(0), 0.5);
  assert.equal(polarityToHealthRatio(-1), 0);
  assert.equal(polarityToHealthRatio(1), 1);
  assert.equal(polarityToHealthRatio(-2), 0);
  assert.equal(polarityToHealthRatio(2), 1);
  assert.ok(Math.abs(polarityToHealthRatio(-0.3) - 0.35) < 1e-9);
  assert.ok(Math.abs(polarityToHealthRatio(0.2) - 0.6) < 1e-9);
});

test("entryHasTextualRisk e countValences caracterizam risco textual e entradas incompletas", () => {
  assert.equal(entryHasTextualRisk(null), false);
  assert.equal(entryHasTextualRisk(undefined), false);
  assert.equal(entryHasTextualRisk({}), false);
  assert.equal(entryHasTextualRisk({ is_risk_emotion: false }), false);
  // Categoria emocional sozinha NÃO é indício textual confirmado
  assert.equal(entryHasTextualRisk({ is_risk_emotion: true }), false);
  // presente sem evidência no texto (legado) → não confirma
  assert.equal(
    entryHasTextualRisk({ agent1: { indicio_textual_risco: "presente" } }),
    false,
  );
  assert.equal(
    entryHasTextualRisk({ agent1: { indicio_textual_risco: "nao_identificado" } }),
    false,
  );
  assert.equal(
    entryHasTextualRisk({
      text: "Não aguento mais e quero acabar com tudo.",
      is_risk_emotion: false,
      agent1: { indicio_textual_risco: "presente" },
    }),
    true,
  );

  const counts = countValences([
    null,
    { polarity_score: -0.3, is_risk_emotion: false },
    {
      polarity_score: -0.29,
      text: "Não aguento mais.",
      agent1: { indicio_textual_risco: "presente" },
    },
    { polarity_score: 0.2, is_risk_emotion: false },
    {},
  ]);
  assert.deepEqual(counts, { positive: 1, neutral: 2, negative: 1, review: 1 });
  assert.equal(typeof DIARY_POLARITY_SCOPE, "string");
  assert.equal(typeof EXPERIMENTAL_DISCLAIMER, "string");
  assert.equal(lexicalDivergenceNote(0, null), "");
});

test("protectedAnalysisToDashboard preserva risco textual, offsets Unicode, filtros e rejeita ausência de evidência", () => {
  const patientUuid = "patient-uuid-char";
  const makePayload = (subtemas) => ({
    status: "ok",
    patient_id: patientUuid,
    pending: 0,
    records: [
      {
        status: "ready",
        record_id: "rec-1",
        source_entry_id: "src-1",
        entry_id: "ent-1",
        representation_id: "rep-1",
        recorded_at: "2026-11-10T12:00:00Z",
        classification: { status: "ok", primary_theme: "fisico", candidate_score: 0.85 },
        analysis: {
          entry_id: "ent-1",
          source_entry_id: "src-1",
          patient_id: patientUuid,
          representation_id: "rep-1",
          macro_tema_validado: "fisico",
          sentimento_predominante: "tristeza",
          score_polaridade: -0.3,
          indicio_textual_risco: "presente",
          modalidade: "texto",
          subtemas,
        },
      },
    ],
  });

  const valid = protectedAnalysisToDashboard(
    makePayload([
      {
        nome: "Insônia e coração acelerado",
        evidencias: [{ quote_text: "coração não parava 🌙", start_char: 4, end_char: 25 }],
      },
    ]),
    { patientId: "demo-clara-mendes", days: "30", valence: "negative" },
  );

  assert.equal(valid.entries.length, 1);
  assert.equal(valid.entries[0].is_risk_emotion, true);
  assert.equal(valid.entries[0].agent1.subtemas[0].evidencias[0].quote_text, "coração não parava 🌙");
  assert.equal(valid.entries[0].agent1.subtemas[0].evidencias[0].start_char, 4);
  assert.equal(valid.entries[0].agent1.subtemas[0].evidencias[0].end_char, 25);
  assert.equal(valid.wheel.total_subtemas_ativos, 1);

  const filteredOut = protectedAnalysisToDashboard(
    makePayload([
      {
        nome: "Insônia",
        evidencias: [{ quote_text: "acordei às 3h", start_char: 0, end_char: 13 }],
      },
    ]),
    { patientId: "demo-clara-mendes", days: "30", valence: "positive" },
  );
  assert.equal(filteredOut.entries.length, 0);

  assert.throws(
    () =>
      protectedAnalysisToDashboard(
        makePayload([{ nome: "Sem evidência", evidencias: [] }]),
        { patientId: "demo-clara-mendes", days: "all", valence: "all" },
      ),
    /subtema inválido/i,
  );
});
