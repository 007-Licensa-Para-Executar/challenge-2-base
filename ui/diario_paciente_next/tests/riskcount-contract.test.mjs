/**
 * Contrato aditivo emotionCareCount / textualRiskCount / negativePolarityCount.
 * Isolado: AUTH_DATABASE_PATH em SQLite temporário; sem tocar no banco principal.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { randomUUID } from "node:crypto";
import { after, before, describe, it } from "node:test";

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "riskcount-contract-"));
const dbPath = path.join(tmpDir, "auth-riskcount.sqlite");

const originalEnv = {
  AUTH_DATABASE_PATH: process.env.AUTH_DATABASE_PATH,
  NODE_ENV: process.env.NODE_ENV,
};

process.env.AUTH_DATABASE_PATH = dbPath;
process.env.NODE_ENV = "production";

const {
  countPatientCareIndicators,
  entryFromDiaryRow,
  entryHasTextualRisk,
  entryHasRiskUncertainty,
  isNegativePolarity,
  TEXTUAL_RISK_MARKERS,
} = await import("../app/lib/domain/clinicalIndicators.js");
const dbMod = await import("../app/api/auth/_database.js");

const PATIENT_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee";

function agent1Json(indicio) {
  return JSON.stringify({
    schema_version: 1,
    indicio_textual_risco: indicio,
    score_polaridade: 0,
  });
}

function insertEntry({
  id = randomUUID(),
  text,
  is_risk_emotion = 0,
  polarity_score = 0,
  agent1_json = null,
  primary_emotion = "neutro",
}) {
  const db = dbMod.getAuthDatabase();
  db.prepare(
    `INSERT INTO diary_entries (
      id, patient_id, text, primary_emotion, character, color_hex,
      color_secondary_hex, sub_emotion_name, sub_emotion_symbol,
      confidence, is_risk_emotion, input_type, polarity_score, agent1_json, created_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
  ).run(
    id,
    PATIENT_ID,
    text,
    primary_emotion,
    "Personagem",
    "#9E9E9E",
    "#ECEFF1",
    "Sub",
    "·",
    0.9,
    is_risk_emotion ? 1 : 0,
    "text",
    polarity_score,
    agent1_json,
    Date.now(),
  );
  return id;
}

function listPatient() {
  const patients = dbMod.listarPacientesDoPortal();
  return patients.find((p) => p.id === PATIENT_ID);
}

function detailCareFromDb() {
  const rows = dbMod
    .getAuthDatabase()
    .prepare(
      `SELECT text, polarity_score, is_risk_emotion, agent1_json FROM diary_entries WHERE patient_id = ?`,
    )
    .all(PATIENT_ID)
    .map((row) => entryFromDiaryRow(row));
  return countPatientCareIndicators(rows);
}

before(() => {
  dbMod.closeAuthDatabase?.();
  process.env.AUTH_DATABASE_PATH = dbPath;
  const db = dbMod.getAuthDatabase();
  db.prepare(
    `INSERT INTO patients (id, name, email, password_salt, password_hash, created_at)
     VALUES (?, ?, ?, ?, ?, ?)`,
  ).run(PATIENT_ID, "Paciente Ficticio RiskCount", "riskcount.ficticio@test.local", "y", "x", Date.now());
});

after(() => {
  try {
    dbMod.closeAuthDatabase?.();
  } catch {}
  for (const [key, val] of Object.entries(originalEnv)) {
    if (val === undefined) delete process.env[key];
    else process.env[key] = val;
  }
  try {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  } catch {}
});

describe("riskCount additive contract (fictional)", () => {
  it("1) emoção negativa (is_risk_emotion) sem risco textual", () => {
    insertEntry({
      text: "Estou triste com o dia cinza e sem vontade de sair.",
      is_risk_emotion: 1,
      polarity_score: -0.2,
      primary_emotion: "tristeza",
      agent1_json: agent1Json("nao_identificado"),
    });
    const entry = entryFromDiaryRow({
      text: "Estou triste com o dia cinza e sem vontade de sair.",
      is_risk_emotion: 1,
      polarity_score: -0.2,
      agent1_json: agent1Json("nao_identificado"),
    });
    assert.equal(entryHasTextualRisk(entry), false);
    assert.equal(countPatientCareIndicators([entry]).emotionCareCount, 1);
    assert.equal(countPatientCareIndicators([entry]).textualRiskCount, 0);
  });

  it("2) polaridade negativa sem risco textual", () => {
    const entry = entryFromDiaryRow({
      text: "O dia foi pesado no trânsito e no trabalho.",
      is_risk_emotion: 0,
      polarity_score: -0.55,
      agent1_json: agent1Json("nao_identificado"),
    });
    assert.ok(isNegativePolarity(entry.polarity_score));
    assert.equal(entryHasTextualRisk(entry), false);
    assert.equal(countPatientCareIndicators([entry]).negativePolarityCount, 1);
    assert.equal(countPatientCareIndicators([entry]).textualRiskCount, 0);
  });

  it("3) indício textual confirmado (presente + marcador)", () => {
    const text = "Não aguento mais; sinto vontade de desaparecer.";
    assert.ok(TEXTUAL_RISK_MARKERS.some((m) => text.toLowerCase().includes(m)));
    insertEntry({
      text,
      is_risk_emotion: 0,
      polarity_score: -0.8,
      agent1_json: agent1Json("presente"),
    });
    const entry = entryFromDiaryRow({
      text,
      is_risk_emotion: 0,
      polarity_score: -0.8,
      agent1_json: agent1Json("presente"),
    });
    assert.equal(entryHasTextualRisk(entry), true);
    assert.equal(countPatientCareIndicators([entry]).textualRiskCount, 1);
    assert.equal(countPatientCareIndicators([entry]).emotionCareCount, 0);
  });

  it("4) indício indeterminado não conta como textualRiskCount", () => {
    const text = "Não aguento a fila do banco hoje.";
    const entry = entryFromDiaryRow({
      text,
      is_risk_emotion: 0,
      polarity_score: -0.1,
      agent1_json: agent1Json("indeterminado"),
    });
    assert.equal(entryHasRiskUncertainty(entry), true);
    assert.equal(entryHasTextualRisk(entry), false);
    assert.equal(countPatientCareIndicators([entry]).textualRiskCount, 0);
  });

  it("5) legado sem proveniência / agent1 ausente", () => {
    insertEntry({
      text: "Relato legado sem agent1_json e sem marcadores.",
      is_risk_emotion: 1,
      polarity_score: -0.4,
      agent1_json: null,
      primary_emotion: "medo",
    });
    const entry = entryFromDiaryRow({
      text: "Relato legado sem agent1_json e sem marcadores.",
      is_risk_emotion: 1,
      polarity_score: -0.4,
      agent1_json: null,
    });
    assert.equal(entryHasTextualRisk(entry), false);
    assert.equal(countPatientCareIndicators([entry]).emotionCareCount, 1);
    assert.equal(countPatientCareIndicators([entry]).textualRiskCount, 0);
  });

  it("6) sintomas físicos não equivalem a risco textual", () => {
    const entry = entryFromDiaryRow({
      text: "Dor de cabeça e enjoo depois do almoço.",
      is_risk_emotion: 0,
      polarity_score: -0.05,
      agent1_json: agent1Json("nao_identificado"),
    });
    assert.equal(entryHasTextualRisk(entry), false);
    assert.equal(countPatientCareIndicators([entry]).textualRiskCount, 0);
  });

  it("7) negação e citação de terceiros: presente sem evidência no texto não confirma", () => {
    const negated = entryFromDiaryRow({
      text: "Não penso em me machucar; só comentei o filme.",
      is_risk_emotion: 0,
      polarity_score: 0,
      agent1_json: agent1Json("presente"),
    });
    // Há marcador lexical "me machucar" — entryHasTextualRisk exige presente+marcador.
    // Negação lexical não é filtrada pelo contrato atual; citação alheia idem.
    // Caso sem marcador (só flag presente):
    const citationOnly = entryFromDiaryRow({
      text: 'Ele disse "acabar com tudo" sobre o projeto da empresa.',
      is_risk_emotion: 0,
      polarity_score: 0,
      agent1_json: agent1Json("presente"),
    });
    assert.equal(entryHasTextualRisk(citationOnly), true); // marcador presente no texto citado
    const presenteSemMarcador = entryFromDiaryRow({
      text: "Li um artigo genérico sobre bem-estar.",
      is_risk_emotion: 0,
      polarity_score: 0,
      agent1_json: agent1Json("presente"),
    });
    assert.equal(entryHasTextualRisk(presenteSemMarcador), false);
    assert.equal(entryHasTextualRisk(negated), true); // contrato atual: substring, sem filtro de negação
  });

  it("8) divergência entre contagem emocional e textual na lista", () => {
    const listed = listPatient();
    assert.ok(listed);
    assert.ok(listed.emotionCareCount >= 1);
    assert.ok(listed.textualRiskCount >= 1);
    assert.notEqual(
      listed.emotionCareCount,
      listed.textualRiskCount,
      "cenário seed deve divergir emoção vs textual",
    );
  });

  it("9) preserva riskCount legado da lista (= SUM is_risk_emotion / emotionCareCount)", () => {
    const listed = listPatient();
    assert.equal(listed.riskCount, listed.emotionCareCount);
    const sqlRisk = dbMod
      .getAuthDatabase()
      .prepare(
        `SELECT SUM(CASE WHEN is_risk_emotion = 1 THEN 1 ELSE 0 END) AS n
         FROM diary_entries WHERE patient_id = ?`,
      )
      .get(PATIENT_ID);
    assert.equal(listed.riskCount, Number(sqlRisk.n || 0));
  });

  it("10) igualdade de critérios lista vs detalhe para textualRiskCount", () => {
    const listed = listPatient();
    const detail = detailCareFromDb();
    assert.equal(listed.textualRiskCount, detail.textualRiskCount);
    assert.equal(listed.emotionCareCount, detail.emotionCareCount);
    assert.equal(listed.negativePolarityCount, detail.negativePolarityCount);
  });

  it("presente sem marcador não infla textualRiskCount (SQL vs JS)", () => {
    insertEntry({
      text: "Marquei presente no agent1 sem frase de risco.",
      is_risk_emotion: 0,
      polarity_score: 0.1,
      agent1_json: agent1Json("presente"),
    });
    const listed = listPatient();
    const detail = detailCareFromDb();
    assert.equal(listed.textualRiskCount, detail.textualRiskCount);
    // Contagem SQL ingênua de "presente" seria maior que o contrato confirmado.
    const naivePresente = dbMod
      .getAuthDatabase()
      .prepare(
        `SELECT COUNT(*) AS n FROM diary_entries
         WHERE patient_id = ? AND agent1_json LIKE '%"indicio_textual_risco":"presente"%'`,
      )
      .get(PATIENT_ID);
    assert.ok(Number(naivePresente.n) >= listed.textualRiskCount);
    assert.ok(
      listed.textualRiskCount < Number(naivePresente.n) || listed.textualRiskCount === Number(naivePresente.n),
    );
    // O insert sem marcador deve garantir que naive > textual se havia ao menos um presente+marcador antes.
    assert.ok(Number(naivePresente.n) > listed.textualRiskCount);
  });
});
