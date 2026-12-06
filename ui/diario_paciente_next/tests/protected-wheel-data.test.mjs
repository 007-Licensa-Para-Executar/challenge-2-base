import assert from "node:assert/strict";
import test from "node:test";
import { protectedAnalysisToDashboard } from "../app/psicologa/protectedWheelData.js";

const PATIENT_ID = "demo-clara-mendes";
const PATIENT_UUID = "patient-uuid";

function makePayload() {
  return {
    status: "ok",
    patient_id: PATIENT_UUID,
    pending: 1,
    records: [
      {
        status: "ready",
        record_id: "diary-1",
        source_entry_id: "source-1",
        entry_id: "analysis-1",
        representation_id: "representation-1",
        recorded_at: "2025-01-02T03:04:05Z",
        classification: {
          status: "ok",
          primary_theme: "familia",
          candidate_score: 0.91,
        },
        analysis: {
          entry_id: "analysis-1",
          source_entry_id: "source-1",
          patient_id: PATIENT_UUID,
          created_at: "2030-01-01T00:00:00Z",
          representation_id: "representation-1",
          macro_tema_validado: "familia",
          sentimento_predominante: "alegria",
          score_polaridade: 0.6,
          indicio_textual_risco: "nao_identificado",
          modalidade: "texto",
          subtemas: [
            {
              nome: "Cuidado com os avós",
              evidencias: [
                {
                  quote_text: "cuidei dos meus avós",
                  start_char: 12,
                  end_char: 32,
                },
              ],
            },
          ],
        },
      },
      { status: "pending", record_id: "diary-2" },
    ],
  };
}

test("adapta análises prontas sem perder proveniência ou citação", () => {
  const result = protectedAnalysisToDashboard(makePayload(), {
    patientId: PATIENT_ID,
    days: "all",
    valence: "all",
  });

  assert.equal(result.entries.length, 1);
  assert.equal(result.pending, 1);
  assert.equal(result.entries[0].record_id, "diary-1");
  assert.equal(result.entries[0].entry_id, "analysis-1");
  assert.equal(result.entries[0].representation_id, "representation-1");
  assert.equal(result.entries[0].created_at, Date.parse("2025-01-02T03:04:05Z"));
  assert.equal(result.entries[0].agent1.subtemas[0].evidencias[0].quote_text, "cuidei dos meus avós");
  assert.equal(result.entries[0].text, "cuidei dos meus avós");
  assert.equal(result.wheel.macrotemas[0].macro_tema, "familia");
  assert.equal(result.wheel.macrotemas[0].subtemas[0].nome, "Cuidado com os avós");
});

test("preserva offsets de caracteres Unicode vindos do servidor", () => {
  const payload = makePayload();
  payload.records[0].analysis.subtemas[0].evidencias[0] = {
    quote_text: "🙂x",
    start_char: 9,
    end_char: 11,
  };

  const result = protectedAnalysisToDashboard(payload, {
    patientId: PATIENT_ID,
    days: "all",
    valence: "all",
  });

  assert.deepEqual(result.entries[0].agent1.subtemas[0].evidencias[0], {
    quote_text: "🙂x",
    start_char: 9,
    end_char: 11,
  });
});

test("aplica o filtro de valência sem incluir entradas fora do recorte", () => {
  const result = protectedAnalysisToDashboard(makePayload(), {
    patientId: PATIENT_ID,
    days: "7",
    valence: "negative",
  });

  assert.deepEqual(result.entries, []);
  assert.deepEqual(result.wheel.macrotemas, []);
});

test("interrompe a adaptação quando a proveniência armazenada diverge", () => {
  const payload = makePayload();
  payload.records[0].analysis.representation_id = "representation-other";

  assert.throws(
    () =>
      protectedAnalysisToDashboard(payload, {
        patientId: PATIENT_ID,
        days: "all",
        valence: "all",
      }),
    /proveniência ou campos inválidos/,
  );
});

test("recusa subtema protegido sem evidência literal", () => {
  const payload = makePayload();
  payload.records[0].analysis.subtemas[0].evidencias = [];

  assert.throws(
    () =>
      protectedAnalysisToDashboard(payload, {
        patientId: PATIENT_ID,
        days: "all",
        valence: "all",
      }),
    /subtema inválido/,
  );
});
