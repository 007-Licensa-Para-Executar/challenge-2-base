import assert from "node:assert/strict";
import fs from "node:fs";
import { register } from "node:module";
import os from "node:os";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { after, before, describe, it } from "node:test";

// Permite que Node ESM importe rotas do Next.js que omitem `.js` e usam `next/server`.
const esmResolveHook = `
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

export async function resolve(specifier, context, nextResolve) {
  if (specifier === "next/server") {
    return nextResolve("next/server.js", context);
  }
  if (specifier.startsWith(".") && !/\\.(m?js|cjs|json)$/.test(specifier) && context.parentURL?.startsWith("file:")) {
    const parentDir = path.dirname(fileURLToPath(context.parentURL));
    const candidateJs = path.resolve(parentDir, specifier + ".js");
    if (fs.existsSync(candidateJs)) {
      return nextResolve(pathToFileURL(candidateJs).href, context);
    }
    const candidateIndex = path.resolve(parentDir, specifier, "index.js");
    if (fs.existsSync(candidateIndex)) {
      return nextResolve(pathToFileURL(candidateIndex).href, context);
    }
  }
  return nextResolve(specifier, context);
}
`;

register(`data:text/javascript,${encodeURIComponent(esmResolveHook)}`);

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "diario-contracts-"));
const dbPath = path.join(tmpDir, "auth-contracts.sqlite");
const legacyDbPath = path.join(tmpDir, "legacy-migration.sqlite");

const originalEnv = {
  AUTH_DATABASE_PATH: process.env.AUTH_DATABASE_PATH,
  NODE_ENV: process.env.NODE_ENV,
  ENABLE_OLLAMA_EMOTION: process.env.ENABLE_OLLAMA_EMOTION,
  REQUIRE_PSICOLOGA_AUTH: process.env.REQUIRE_PSICOLOGA_AUTH,
  PSICOLOGA_ACCESS_TOKEN: process.env.PSICOLOGA_ACCESS_TOKEN,
  COOKIE_SECURE: process.env.COOKIE_SECURE,
};

process.env.AUTH_DATABASE_PATH = dbPath;
process.env.NODE_ENV = "production";
process.env.ENABLE_OLLAMA_EMOTION = "false";
delete process.env.REQUIRE_PSICOLOGA_AUTH;
delete process.env.PSICOLOGA_ACCESS_TOKEN;
delete process.env.COOKIE_SECURE;

const dbMod = await import("../app/api/auth/_database.js");
const backendMod = await import("../app/api/auth/_backend.js");
const cadastroRoute = await import("../app/api/auth/cadastro/route.js");
const loginRoute = await import("../app/api/auth/login/route.js");
const logoutRoute = await import("../app/api/auth/logout/route.js");
const perfilAuthRoute = await import("../app/api/auth/perfil/route.js");
const diarioRoute = await import("../app/api/diario/route.js");
const diarioAnalisarRoute = await import("../app/api/diario/analisar/route.js");
const diarioTranscreverRoute = await import("../app/api/diario/transcrever/route.js");
const psicologaPacientesRoute = await import("../app/api/psicologa/pacientes/route.js");
const psicologaPacienteRoute = await import("../app/api/psicologa/paciente/[id]/route.js");
const psicologaPacientePatchRoute = await import("../app/api/psicologa/pacientes/[id]/route.js");
const psicologaPerfilRoute = await import("../app/api/psicologa/perfil/route.js");
const psicologaFotoRoute = await import("../app/api/psicologa/perfil/foto/route.js");
const psicologaRagRoute = await import("../app/api/psicologa/rag/route.js");
const healthRoute = await import("../app/api/health/route.js");

function extractCookiePair(setCookieHeader) {
  assert.ok(setCookieHeader, "Set-Cookie header ausente");
  return setCookieHeader.split(";")[0];
}

function jsonRequest(url, method, body, headers = {}) {
  return new Request(url, {
    method,
    headers: { "content-type": "application/json", ...headers },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

after(async () => {
  try {
    dbMod.closeAuthDatabase?.();
  } catch {}
  try {
    const runtimeMod = await import("../app/lib/pythonRuntime.js").catch(() => null);
    await runtimeMod?.resetPythonWorker?.();
  } catch {}
  for (const [key, val] of Object.entries(originalEnv)) {
    if (val === undefined) delete process.env[key];
    else process.env[key] = val;
  }
  try {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  } catch {}
});

describe("SQLite schema, migrations, FK integrity, and restart persistence", () => {
  before(() => {
    dbMod.closeAuthDatabase?.();
    process.env.AUTH_DATABASE_PATH = dbPath;
  });

  it("initializes all 6 tables, indexes, pragmas, and primary psychologist seed", () => {
    const db = dbMod.getAuthDatabase();
    const tables = new Set(
      db.prepare("SELECT name FROM sqlite_master WHERE type = 'table'").all().map((r) => r.name),
    );
    for (const expected of [
      "patients",
      "sessions",
      "psychologist_profiles",
      "diary_entries",
      "clinical_reports",
      "subtopic_annotations",
    ]) {
      assert.ok(tables.has(expected), `Tabela ausente: ${expected}`);
    }

    const fkRow = db.prepare("PRAGMA foreign_keys").get();
    assert.equal(fkRow.foreign_keys, 1);

    const journalRow = db.prepare("PRAGMA journal_mode").get();
    assert.equal(String(journalRow.journal_mode).toLowerCase(), "wal");

    const indexes = new Set(
      db.prepare("SELECT name FROM sqlite_master WHERE type = 'index'").all().map((r) => r.name),
    );
    for (const idx of [
      "idx_sessions_patient_id",
      "idx_sessions_expires_at",
      "idx_diary_entries_patient_created",
      "idx_clinical_reports_patient_uploaded",
    ]) {
      assert.ok(indexes.has(idx), `Índice ausente: ${idx}`);
    }

    const seed = db.prepare("SELECT id, name, profession FROM psychologist_profiles WHERE id = 'primary'").get();
    assert.equal(seed?.id, "primary");
    assert.equal(seed?.name, "Dra. Marina");
  });

  it("enforces foreign key constraints and ON DELETE CASCADE", async () => {
    const db = dbMod.getAuthDatabase();

    assert.throws(
      () =>
        db
          .prepare(
            "INSERT INTO clinical_reports (id, patient_id, file_name, uploaded_at) VALUES (?, ?, ?, ?)",
          )
          .run("rep-orphan", "missing-patient-id", "laudo.pdf", Date.now()),
      /FOREIGN KEY/i,
    );

    assert.throws(
      () =>
        db
          .prepare(
            "INSERT INTO subtopic_annotations (patient_id, macro_tema, original_name, display_name, updated_at) VALUES (?, ?, ?, ?, ?)",
          )
          .run("missing-patient-id", "desempenho", "Sobrecarga", "Sobrecarga", Date.now()),
      /FOREIGN KEY/i,
    );

    const created = await backendMod.criarPaciente({
      nome: "Paciente Cascata",
      email: "cascata@example.com",
      senha: "SenhaForte123!",
    });
    assert.equal(created.ok, true);

    const saved = backendMod.salvarDiario({
      patientId: created.id,
      text: "Relato de teste de cascata.",
      emotion: { primary_emotion: "alegria", character: "Alegria", color_hex: "#FFD54F" },
    });
    const rep = backendMod.salvarRelatorioPaciente({
      patientId: created.id,
      fileName: "exame.pdf",
      fileSize: 120,
      mimeType: "application/pdf",
      notes: "ok",
    });
    backendMod.salvarAnotacaoSubtema({
      patientId: created.id,
      macroTema: "desempenho",
      originalName: "Sobrecarga e prazos",
      displayName: "Pressão no trabalho",
      clinicalNote: "Nota",
    });

    db.prepare("DELETE FROM patients WHERE id = ?").run(created.id);

    assert.equal(
      db.prepare("SELECT COUNT(*) AS c FROM diary_entries WHERE id = ?").get(saved.id).c,
      0,
    );
    assert.equal(
      db.prepare("SELECT COUNT(*) AS c FROM clinical_reports WHERE id = ?").get(rep.id).c,
      0,
    );
    assert.equal(
      db.prepare("SELECT COUNT(*) AS c FROM subtopic_annotations WHERE patient_id = ?").get(created.id).c,
      0,
    );
  });

  it("migrates legacy SQLite tables idempotently via PRAGMA table_info", () => {
    const legacy = new DatabaseSync(legacyDbPath);
    legacy.exec(`
      CREATE TABLE patients (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        email TEXT NOT NULL COLLATE NOCASE UNIQUE,
        password_salt TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        created_at INTEGER NOT NULL
      );
      CREATE TABLE psychologist_profiles (
        id TEXT PRIMARY KEY CHECK (id = 'primary'),
        name TEXT NOT NULL,
        age INTEGER,
        photo BLOB,
        photo_mime TEXT,
        profession TEXT NOT NULL DEFAULT '',
        specialty TEXT NOT NULL DEFAULT '',
        resume TEXT NOT NULL DEFAULT '',
        professional_experiences TEXT NOT NULL DEFAULT '',
        experience_years REAL,
        updated_at INTEGER NOT NULL
      );
      CREATE TABLE diary_entries (
        id TEXT PRIMARY KEY,
        patient_id TEXT NOT NULL,
        text TEXT NOT NULL,
        primary_emotion TEXT NOT NULL,
        character TEXT NOT NULL,
        color_hex TEXT NOT NULL,
        color_secondary_hex TEXT,
        sub_emotion_name TEXT NOT NULL,
        sub_emotion_symbol TEXT NOT NULL,
        confidence REAL NOT NULL,
        is_risk_emotion INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL
      );
      INSERT INTO patients (id, name, email, password_salt, password_hash, created_at)
      VALUES ('leg-1', 'Legado', 'legado@example.com', '00', '00', 1700000000000);
    `);
    legacy.close();

    dbMod.closeAuthDatabase();
    process.env.AUTH_DATABASE_PATH = legacyDbPath;
    const migrated = dbMod.getAuthDatabase();

    const patientCols = new Set(migrated.prepare("PRAGMA table_info(patients)").all().map((c) => c.name));
    for (const col of [
      "address",
      "age",
      "insurance_plan",
      "photo",
      "photo_mime",
      "profile_photo_updated_at",
      "treatment_duration_months",
      "psychiatric_treatment",
    ]) {
      assert.ok(patientCols.has(col), `Coluna migrada ausente em patients: ${col}`);
    }

    const psychCols = new Set(
      migrated.prepare("PRAGMA table_info(psychologist_profiles)").all().map((c) => c.name),
    );
    assert.ok(psychCols.has("insurance_plans"));

    const diaryCols = new Set(
      migrated.prepare("PRAGMA table_info(diary_entries)").all().map((c) => c.name),
    );
    for (const col of [
      "input_type",
      "audio_name",
      "audio_duration",
      "audio_data",
      "theme_macro",
      "theme_confidence",
      "theme_scores_json",
      "polarity_score",
      "agent1_json",
      "analysis_source",
      "analyzed_at",
      "emotion_provenance_json",
    ]) {
      assert.ok(diaryCols.has(col), `Coluna migrada ausente em diary_entries: ${col}`);
    }

    assert.equal(migrated.prepare("SELECT name FROM patients WHERE id = 'leg-1'").get()?.name, "Legado");

    // Reaponta de volta para o banco principal dos testes.
    dbMod.closeAuthDatabase();
    process.env.AUTH_DATABASE_PATH = dbPath;
    dbMod.getAuthDatabase();
  });

  it("persists data across closeAuthDatabase() + reopen", async () => {
    const created = await backendMod.criarPaciente({
      nome: "Paciente Persistencia",
      email: "persist@example.com",
      senha: "SenhaForte123!",
    });
    assert.equal(created.ok, true);

    const saved = backendMod.salvarDiario({
      patientId: created.id,
      text: "Hoje senti alívio após conversar com a família.",
      emotion: { primary_emotion: "alegria", character: "Alegria", color_hex: "#FFD54F" },
    });
    const report = backendMod.salvarRelatorioPaciente({
      patientId: created.id,
      fileName: "laudo-inicial.pdf",
      fileSize: 2048,
      mimeType: "application/pdf",
      notes: "Acompanhamento",
    });

    dbMod.closeAuthDatabase();
    const reopenedDb = dbMod.getAuthDatabase();
    assert.ok(reopenedDb);

    const diaries = backendMod.listarDiarios(created.id);
    assert.equal(diaries.length, 1);
    assert.equal(diaries[0].id, saved.id);
    assert.equal(diaries[0].emotion_provenance, null);

    const reports = backendMod.listarRelatoriosPaciente(created.id);
    assert.equal(reports.length, 1);
    assert.equal(reports[0].id, report.id);
  });

  it("persists and reads emotion_provenance_json without inventing legacy data", async () => {
    const created = await backendMod.criarPaciente({
      nome: "Paciente Provenance",
      email: "provenance@example.com",
      senha: "SenhaForte123!",
    });
    assert.equal(created.ok, true);

    const provenance = {
      schema_version: 1,
      model_source: "baseline_tfidf",
      model_profile: "baseline-tfidf",
      raw: { emotion: "alegria", confidence: 0.45 },
      final: { emotion: "tristeza", confidence: 0.35 },
      heuristics: {
        applied: true,
        label_changed: true,
        confidence_changed: true,
        rule_id: "R7_negative_polarity_veto",
        triggers_matched: [],
        polarity_score_used: -0.42,
      },
      sub_emotion: { id: "desanimo", source: "keyword_match" },
    };

    const withProv = backendMod.salvarDiario({
      patientId: created.id,
      text: "Estou preocupado com as cobranças no trabalho.",
      emotion: {
        primary_emotion: "tristeza",
        character: "Tristeza",
        color_hex: "#64B5F6",
        emotion_provenance: provenance,
      },
    });
    const legacy = backendMod.salvarDiario({
      patientId: created.id,
      text: "Relato legado sem provenance.",
      emotion: { primary_emotion: "neutro", character: "Equilíbrio", color_hex: "#9E9E9E" },
    });

    const rows = backendMod.listarDiarios(created.id);
    const savedProv = rows.find((r) => r.id === withProv.id);
    const savedLegacy = rows.find((r) => r.id === legacy.id);
    assert.ok(savedProv);
    assert.equal(savedProv.emotion_provenance.schema_version, 1);
    assert.equal(savedProv.emotion_provenance.heuristics.rule_id, "R7_negative_polarity_veto");
    assert.equal(savedProv.emotion_provenance.raw.emotion, "alegria");
    assert.equal(savedLegacy.emotion_provenance, null);

    const raw = dbMod
      .getAuthDatabase()
      .prepare("SELECT emotion_provenance_json FROM diary_entries WHERE id = ?")
      .get(withProv.id);
    assert.ok(raw.emotion_provenance_json.includes("R7_negative_polarity_veto"));
    assert.ok(!raw.emotion_provenance_json.includes("probabilities"));
  });
});

describe("API route contracts under NODE_ENV=production", () => {
  let patientEmail;
  let patientId;
  let sessionCookie;

  before(async () => {
    process.env.NODE_ENV = "production";
    process.env.ENABLE_OLLAMA_EMOTION = "false";
    delete process.env.REQUIRE_PSICOLOGA_AUTH;
    delete process.env.PSICOLOGA_ACCESS_TOKEN;

    patientEmail = `api_${Date.now()}@example.com`;
    const signupRes = await cadastroRoute.POST(
      jsonRequest("http://localhost:3000/api/auth/cadastro", "POST", {
        nome: "Paciente API",
        email: patientEmail,
        senha: "SenhaSegura123!",
      }),
    );
    assert.equal(signupRes.status, 201);

    const dupRes = await cadastroRoute.POST(
      jsonRequest("http://localhost:3000/api/auth/cadastro", "POST", {
        nome: "Paciente API Dup",
        email: patientEmail.toUpperCase(),
        senha: "SenhaSegura123!",
      }),
    );
    assert.equal(dupRes.status, 409);

    const badSignup = await cadastroRoute.POST(
      jsonRequest("http://localhost:3000/api/auth/cadastro", "POST", {
        nome: "A",
        email: "invalido",
        senha: "123",
      }),
    );
    assert.equal(badSignup.status, 400);

    const patientRow = dbMod
      .getAuthDatabase()
      .prepare("SELECT id FROM patients WHERE email = ?")
      .get(patientEmail);
    patientId = patientRow.id;
  });

  it("handles login cookie Secure flag correctly for HTTP vs x-forwarded-proto: https", async () => {
    const badLogin = await loginRoute.POST(
      jsonRequest("http://localhost:3000/api/auth/login", "POST", {
        email: patientEmail,
        senha: "SenhaErrada123!",
      }),
    );
    assert.equal(badLogin.status, 401);

    const httpLogin = await loginRoute.POST(
      jsonRequest("http://localhost:3000/api/auth/login", "POST", {
        email: patientEmail,
        senha: "SenhaSegura123!",
      }),
    );
    assert.equal(httpLogin.status, 200);
    const httpSetCookie = httpLogin.headers.get("set-cookie");
    assert.ok(httpSetCookie.includes("diario_sessao="));
    assert.ok(httpSetCookie.includes("HttpOnly"));
    assert.ok(!/;\s*Secure\b/i.test(httpSetCookie), `HTTP login não deve definir Secure: ${httpSetCookie}`);
    sessionCookie = extractCookiePair(httpSetCookie);

    const httpsProxyLogin = await loginRoute.POST(
      jsonRequest(
        "http://localhost:3000/api/auth/login",
        "POST",
        { email: patientEmail, senha: "SenhaSegura123!" },
        { "x-forwarded-proto": "https, http" },
      ),
    );
    assert.equal(httpsProxyLogin.status, 200);
    const httpsSetCookie = httpsProxyLogin.headers.get("set-cookie");
    assert.ok(/;\s*Secure\b/i.test(httpsSetCookie), `x-forwarded-proto: https deve definir Secure: ${httpsSetCookie}`);

    const directHttpsLogin = await loginRoute.POST(
      jsonRequest("https://diario.example/api/auth/login", "POST", {
        email: patientEmail,
        senha: "SenhaSegura123!",
      }),
    );
    assert.equal(directHttpsLogin.status, 200);
    assert.ok(/;\s*Secure\b/i.test(directHttpsLogin.headers.get("set-cookie")));
  });

  it("supports /api/auth/perfil GET/PATCH and /api/auth/logout session invalidation", async () => {
    const unauthPerfil = await perfilAuthRoute.GET(new Request("http://localhost:3000/api/auth/perfil"));
    assert.equal(unauthPerfil.status, 401);

    const authPerfil = await perfilAuthRoute.GET(
      new Request("http://localhost:3000/api/auth/perfil", { headers: { cookie: sessionCookie } }),
    );
    assert.equal(authPerfil.status, 200);
    const perfilJson = await authPerfil.json();
    assert.equal(perfilJson.profile.email, patientEmail);

    const form = new FormData();
    form.set("name", "Paciente API Atualizado");
    form.set("email", patientEmail);
    form.set("address", "Rua das Flores, 100");
    form.set("insurancePlan", "Unimed");
    form.set("age", "29");
    const patchRes = await perfilAuthRoute.PATCH(
      new Request("http://localhost:3000/api/auth/perfil", {
        method: "PATCH",
        headers: { cookie: sessionCookie },
        body: form,
      }),
    );
    assert.equal(patchRes.status, 200);
    const patched = await patchRes.json();
    assert.equal(patched.profile.name, "Paciente API Atualizado");

    // Cria uma segunda sessão apenas para validar logout sem invalidar `sessionCookie`.
    const tempLogin = await loginRoute.POST(
      jsonRequest("http://localhost:3000/api/auth/login", "POST", {
        email: patientEmail,
        senha: "SenhaSegura123!",
      }),
    );
    const tempCookie = extractCookiePair(tempLogin.headers.get("set-cookie"));
    const logoutRes = await logoutRoute.POST(
      new Request("http://localhost:3000/api/auth/logout", {
        method: "POST",
        headers: { cookie: tempCookie },
      }),
    );
    assert.equal(logoutRes.status, 200);
    const clearedCookie = logoutRes.headers.get("set-cookie");
    assert.ok(clearedCookie.includes("Max-Age=0"));
    assert.ok(!/;\s*Secure\b/i.test(clearedCookie));

    const afterLogout = await perfilAuthRoute.GET(
      new Request("http://localhost:3000/api/auth/perfil", { headers: { cookie: tempCookie } }),
    );
    assert.equal(afterLogout.status, 401);
  });

  it("validates /api/diario GET normalized payload and POST 400/200 contracts", async () => {
    const unauthGet = await diarioRoute.GET(new Request("http://localhost:3000/api/diario"));
    assert.equal(unauthGet.status, 401);

    const unauthPost = await diarioRoute.POST(
      jsonRequest("http://localhost:3000/api/diario", "POST", { text: "Oi" }),
    );
    assert.equal(unauthPost.status, 401);

    for (const badBody of ["[]", '"string"', "null", "{invalid", { text: "   " }, { text: "a".repeat(20001) }]) {
      const res = await diarioRoute.POST(
        jsonRequest("http://localhost:3000/api/diario", "POST", badBody, { cookie: sessionCookie }),
      );
      assert.equal(res.status, 400, `Esperava 400 para payload ${JSON.stringify(badBody).slice(0, 40)}`);
    }

    const badInputType = await diarioRoute.POST(
      jsonRequest(
        "http://localhost:3000/api/diario",
        "POST",
        { text: "Relato válido", inputType: "video" },
        { cookie: sessionCookie },
      ),
    );
    assert.equal(badInputType.status, 400);

    const badAudioData = await diarioRoute.POST(
      jsonRequest(
        "http://localhost:3000/api/diario",
        "POST",
        { text: "Relato válido", audioData: 12345 },
        { cookie: sessionCookie },
      ),
    );
    assert.equal(badAudioData.status, 400);

    const validPost = await diarioRoute.POST(
      jsonRequest(
        "http://localhost:3000/api/diario",
        "POST",
        { text: "Tive sobrecarga de prazo no trabalho e muita ansiedade na reunião.", inputType: "text" },
        { cookie: sessionCookie },
      ),
    );
    assert.equal(validPost.status, 200);
    const postPayload = await validPost.json();
    assert.equal(postPayload.ok, true);
    assert.ok(postPayload.entry.primary_emotion);
    assert.ok(postPayload.entry.sub_emotion_name);
    const professionalFields = ["theme_macro", "theme_scores", "polarity_score", "agent1"];
    for (const field of professionalFields) {
      assert.equal(Object.hasOwn(postPayload.entry, field), false);
    }
    const [stored] = backendMod.listarDiarios(patientId);
    assert.ok(stored.theme_macro);
    assert.equal(typeof stored.theme_scores, "object");
    assert.equal(typeof stored.polarity_score, "number");
    assert.ok(Array.isArray(stored.agent1?.subtemas));

    const getRes = await diarioRoute.GET(
      new Request("http://localhost:3000/api/diario", { headers: { cookie: sessionCookie } }),
    );
    assert.equal(getRes.status, 200);
    const getPayload = await getRes.json();
    assert.equal(getPayload.paciente.id, patientId);
    assert.equal(getPayload.relatos.length, 1);
    const row = getPayload.relatos[0];
    assert.equal(typeof row.is_risk_emotion, "boolean");
    for (const field of professionalFields) {
      assert.equal(Object.hasOwn(row, field), false);
    }

    // `/api/diario/analisar` e `/api/diario/transcrever` validam JSON objeto.
    assert.equal(
      (await diarioAnalisarRoute.POST(
        jsonRequest("http://localhost:3000/api/diario/analisar", "POST", "[]", { cookie: sessionCookie }),
      )).status,
      400,
    );
    assert.equal(
      (await diarioTranscreverRoute.POST(
        jsonRequest("http://localhost:3000/api/diario/transcrever", "POST", "[]", { cookie: sessionCookie }),
      )).status,
      400,
    );

    const opusDataUrlEmptyAudio = await diarioTranscreverRoute.POST(
      jsonRequest(
        "http://localhost:3000/api/diario/transcrever",
        "POST",
        {
          fileName: "gravacao-sem-extensao",
          audioBase64: "data:audio/webm;codecs=opus;base64,",
        },
        { cookie: sessionCookie },
      ),
    );
    assert.equal(
      opusDataUrlEmptyAudio.status,
      400,
      "data:audio/webm;codecs=opus;base64,... deve ser reconhecido como audio/webm (400 áudio vazio, não 415)",
    );
  });

  it("allows /api/psicologa/* in NODE_ENV=production by default, validates 404/400, and enforces opt-in REQUIRE_PSICOLOGA_AUTH", async () => {
    const listRes = await psicologaPacientesRoute.GET(
      new Request("http://localhost:3000/api/psicologa/pacientes"),
    );
    assert.equal(listRes.status, 200);
    const listJson = await listRes.json();
    assert.ok(listJson.patients.some((p) => p.id === patientId));

    const detailRes = await psicologaPacienteRoute.GET(
      new Request(`http://localhost:3000/api/psicologa/paciente/${patientId}`),
      { params: Promise.resolve({ id: patientId }) },
    );
    assert.equal(detailRes.status, 200);
    const detailJson = await detailRes.json();
    assert.equal(detailJson.patient.id, patientId);
    assert.equal(detailJson.entries.length, 1);

    const missingPatientGet = await psicologaPacienteRoute.GET(
      new Request("http://localhost:3000/api/psicologa/paciente/nao-existe"),
      { params: Promise.resolve({ id: "nao-existe" }) },
    );
    assert.equal(missingPatientGet.status, 404);

    const missingPatientReport = await psicologaPacienteRoute.POST(
      jsonRequest("http://localhost:3000/api/psicologa/paciente/nao-existe", "POST", {
        action: "add_report",
        fileName: "laudo.pdf",
      }),
      { params: Promise.resolve({ id: "nao-existe" }) },
    );
    assert.equal(missingPatientReport.status, 404);

    const missingPatientAnnot = await psicologaPacienteRoute.POST(
      jsonRequest("http://localhost:3000/api/psicologa/paciente/nao-existe", "POST", {
        action: "annotate_subtopic",
        macroTema: "desempenho",
        originalName: "Sobrecarga e prazos",
        displayName: "Novo",
      }),
      { params: Promise.resolve({ id: "nao-existe" }) },
    );
    assert.equal(missingPatientAnnot.status, 404);

    const badDisplayName = await psicologaPacienteRoute.POST(
      jsonRequest(`http://localhost:3000/api/psicologa/paciente/${patientId}`, "POST", {
        action: "annotate_subtopic",
        macroTema: "desempenho",
        originalName: "Sobrecarga e prazos",
        displayName: 12345,
      }),
      { params: Promise.resolve({ id: patientId }) },
    );
    assert.equal(badDisplayName.status, 400);

    for (const badFileSize of [-1, "invalido"]) {
      const badReportSize = await psicologaPacienteRoute.POST(
        jsonRequest(`http://localhost:3000/api/psicologa/paciente/${patientId}`, "POST", {
          action: "add_report",
          fileName: "laudo.pdf",
          fileSize: badFileSize,
        }),
        { params: Promise.resolve({ id: patientId }) },
      );
      assert.equal(badReportSize.status, 400, `Esperava 400 para fileSize=${JSON.stringify(badFileSize)}`);
    }

    const ragTooLong = await psicologaRagRoute.POST(
      jsonRequest("http://localhost:3000/api/psicologa/rag", "POST", {
        patientId,
        question: "q".repeat(2001),
      }),
    );
    assert.equal(ragTooLong.status, 400);

    const ragBadJson = await psicologaRagRoute.POST(
      jsonRequest("http://localhost:3000/api/psicologa/rag", "POST", "[]"),
    );
    assert.equal(ragBadJson.status, 400);

    const ragOk = await psicologaRagRoute.POST(
      jsonRequest("http://localhost:3000/api/psicologa/rag", "POST", {
        patientId,
        question: "Houve menção a sobrecarga de prazo no trabalho?",
        generationMode: "extractive",
      }),
    );
    assert.equal(ragOk.status, 200);
    const ragPayload = await ragOk.json();
    assert.equal(ragPayload.status, "ok");
    assert.ok(ragPayload.evidence.length >= 1);

    // Opt-in REQUIRE_PSICOLOGA_AUTH=true: fail-closed se token vazio, 403 em token errado, 200 com Bearer/header.
    try {
      process.env.REQUIRE_PSICOLOGA_AUTH = "true";
      process.env.PSICOLOGA_ACCESS_TOKEN = "";

      const failClosed = await psicologaPacientesRoute.GET(
        new Request("http://localhost:3000/api/psicologa/pacientes", {
          headers: { authorization: "Bearer " },
        }),
      );
      assert.equal(failClosed.status, 403);

      process.env.PSICOLOGA_ACCESS_TOKEN = "token-clinico-seguro";

      const noAuth = await psicologaPacientesRoute.GET(
        new Request("http://localhost:3000/api/psicologa/pacientes"),
      );
      assert.equal(noAuth.status, 401);

      const badToken = await psicologaPerfilRoute.GET(
        new Request("http://localhost:3000/api/psicologa/perfil", {
          headers: { authorization: "Bearer token-errado" },
        }),
      );
      assert.equal(badToken.status, 403);

      const badHeaderToken = await psicologaRagRoute.POST(
        jsonRequest(
          "http://localhost:3000/api/psicologa/rag",
          "POST",
          { patientId, question: "Teste" },
          { "x-psicologa-token": "errado" },
        ),
      );
      assert.equal(badHeaderToken.status, 403);

      const bearerOk = await psicologaPacientesRoute.GET(
        new Request("http://localhost:3000/api/psicologa/pacientes", {
          headers: { authorization: "Bearer token-clinico-seguro" },
        }),
      );
      assert.equal(bearerOk.status, 200);

      const headerOk = await psicologaPerfilRoute.GET(
        new Request("http://localhost:3000/api/psicologa/perfil", {
          headers: { "x-psicologa-token": "token-clinico-seguro" },
        }),
      );
      assert.equal(headerOk.status, 200);

      const fotoBlocked = await psicologaFotoRoute.GET(
        new Request("http://localhost:3000/api/psicologa/perfil/foto"),
      );
      assert.equal(fotoBlocked.status, 401);

      const fotoAuth = await psicologaFotoRoute.GET(
        new Request("http://localhost:3000/api/psicologa/perfil/foto", {
          headers: { "x-psicologa-token": "token-clinico-seguro" },
        }),
      );
      assert.equal(fotoAuth.status, 404);

      const patchAuthBlocked = await psicologaPacientePatchRoute.PATCH(
        jsonRequest(`http://localhost:3000/api/psicologa/pacientes/${patientId}`, "PATCH", {
          name: "Nome Novo",
          address: "Rua B",
          age: 30,
          treatmentDurationMonths: 6,
          psychiatricTreatment: false,
        }),
        { params: Promise.resolve({ id: patientId }) },
      );
      assert.equal(patchAuthBlocked.status, 401);

      const patchAuthOk = await psicologaPacientePatchRoute.PATCH(
        jsonRequest(
          `http://localhost:3000/api/psicologa/pacientes/${patientId}`,
          "PATCH",
          {
            name: "Nome Novo",
            address: "Rua B",
            age: 30,
            treatmentDurationMonths: 6,
            psychiatricTreatment: false,
          },
          { authorization: "Bearer token-clinico-seguro" },
        ),
        { params: Promise.resolve({ id: patientId }) },
      );
      assert.equal(patchAuthOk.status, 200);
    } finally {
      delete process.env.REQUIRE_PSICOLOGA_AUTH;
      delete process.env.PSICOLOGA_ACCESS_TOKEN;
    }
  });

  it("exposes GET /api/health with db status and model artifact checks", async () => {
    const res = await healthRoute.GET(new Request("http://localhost:3000/api/health"));
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.ok, true);
    assert.equal(body.db, "ok");
    assert.equal(typeof body.artifacts, "object");
    assert.ok("emotionModel" in body.artifacts);
    assert.ok("themeModel" in body.artifacts);
    assert.ok("themeEmbedder" in body.artifacts);
  });
});
