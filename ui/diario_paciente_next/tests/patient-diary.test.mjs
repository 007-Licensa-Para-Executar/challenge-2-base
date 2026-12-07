import assert from "node:assert/strict";
import test from "node:test";
import { legacyDiaryEntry, protectedDiaryEntry } from "../app/lib/patientDiary.js";

test("o diário protegido devolve apenas texto tratado, data, registro e modalidade", () => {
  const entry = {
    id: "entry-1",
    patient_id: "bare-database-alias",
    text: "Meu e-mail é [EMAIL].",
    created_at: 1700000000000,
    input_type: "audio",
    original_text: "Meu e-mail é pessoa@example.test.",
    audio_data: "audio-bruto",
    theme_macro: "vinculos",
    representation_id: "internal-representation",
    is_risk_emotion: true,
    agent1: { subtemas: ["avós"] },
  };

  assert.deepEqual(protectedDiaryEntry(entry, "authenticated-patient"), {
    id: "entry-1",
    patient_id: "authenticated-patient",
    text: "Meu e-mail é [EMAIL].",
    created_at: 1700000000000,
    input_type: "audio",
  });
});

test("o histórico legado mantém a experiência emocional sem serializar os temas profissionais", () => {
  const entry = legacyDiaryEntry({
    id: "entry-2",
    patient_id: "legacy-patient",
    text: "Hoje falei com meus avós.",
    primary_emotion: "alegria",
    created_at: 1700000000000,
    theme_macro: "vinculos",
    theme_scores_json: "{}",
    agent1_json: '{"subtemas":["avós"]}',
    analysis_source: "theme_mlp_primary_v1",
  });

  assert.equal(entry.primary_emotion, "alegria");
  assert.equal(entry.created_at, 1700000000000);
  for (const field of ["theme_macro", "theme_scores_json", "agent1_json", "analysis_source"]) {
    assert.equal(Object.hasOwn(entry, field), false);
  }
});
