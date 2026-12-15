import { mkdirSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import path from "node:path";
import {
  countPatientCareIndicators,
  entryFromDiaryRow,
} from "../../lib/domain/clinicalIndicators.js";

let database = null;
let databasePath = null;

function safeAlter(db, statement) {
  try {
    db.exec(statement);
  } catch {
    // A migração pode já ter sido aplicada em uma versão anterior.
  }
}

function getTableColumns(db, tableName) {
  return new Set(
    db.prepare(`PRAGMA table_info(${tableName})`).all().map((column) => column.name),
  );
}

export function resolveAuthDatabasePath() {
  const configured = process.env.AUTH_DATABASE_PATH?.trim();
  if (!configured) {
    return path.join(process.cwd(), "data", "auth.sqlite");
  }
  if (configured === ":memory:") {
    return ":memory:";
  }
  return path.isAbsolute(configured) ? configured : path.resolve(process.cwd(), configured);
}

export function closeAuthDatabase() {
  if (database) {
    try {
      database.close();
    } catch {}
    database = null;
    databasePath = null;
  }
}

// Compartilha o mesmo SQLite entre cadastro, diário e gestão profissional.
export function getAuthDatabase() {
  const file = resolveAuthDatabasePath();
  if (database && databasePath === file) {
    return database;
  }
  if (database) {
    closeAuthDatabase();
  }

  if (file !== ":memory:") {
    mkdirSync(path.dirname(file), { recursive: true });
  }

  database = new DatabaseSync(file);
  databasePath = file;

  database.exec(`
    PRAGMA foreign_keys = ON;
    PRAGMA busy_timeout = 5000;
  `);
  if (file !== ":memory:") {
    database.exec("PRAGMA journal_mode = WAL;");
  }

  database.exec(`
    CREATE TABLE IF NOT EXISTS patients (
      id TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      email TEXT NOT NULL COLLATE NOCASE UNIQUE,
      password_salt TEXT NOT NULL,
      password_hash TEXT NOT NULL,
      created_at INTEGER NOT NULL,
      address TEXT NOT NULL DEFAULT '',
      age INTEGER CHECK (age IS NULL OR age >= 0),
      insurance_plan TEXT NOT NULL DEFAULT '',
      photo BLOB,
      photo_mime TEXT,
      profile_photo_updated_at INTEGER,
      treatment_duration_months INTEGER CHECK (treatment_duration_months IS NULL OR treatment_duration_months >= 0),
      psychiatric_treatment INTEGER NOT NULL DEFAULT 0 CHECK (psychiatric_treatment IN (0, 1))
    );
    CREATE TABLE IF NOT EXISTS sessions (
      token_hash TEXT PRIMARY KEY,
      patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
      expires_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS copilot_answers (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      owner TEXT NOT NULL,
      patient_id TEXT NOT NULL,
      mode TEXT NOT NULL,
      created_at INTEGER NOT NULL,
      days TEXT NOT NULL,
      result_json TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS copilot_answers_scope ON copilot_answers(owner, patient_id, mode, id);
    CREATE TABLE IF NOT EXISTS hosted_patients (
      id TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      email TEXT COLLATE NOCASE UNIQUE,
      created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS clinician_patient_access (
      clinician_email TEXT NOT NULL COLLATE NOCASE,
      patient_id TEXT NOT NULL REFERENCES hosted_patients(id) ON DELETE CASCADE,
      created_at INTEGER NOT NULL,
      PRIMARY KEY (clinician_email, patient_id)
    );
    CREATE TABLE IF NOT EXISTS psychologist_profiles (
      id TEXT PRIMARY KEY CHECK (id = 'primary'),
      name TEXT NOT NULL,
      age INTEGER CHECK (age IS NULL OR age >= 0),
      photo BLOB,
      photo_mime TEXT,
      profession TEXT NOT NULL DEFAULT '',
      specialty TEXT NOT NULL DEFAULT '',
      insurance_plans TEXT NOT NULL DEFAULT '',
      resume TEXT NOT NULL DEFAULT '',
      professional_experiences TEXT NOT NULL DEFAULT '',
      experience_years REAL CHECK (experience_years IS NULL OR experience_years >= 0),
      updated_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS diary_entries (
      id TEXT PRIMARY KEY,
      patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
      text TEXT NOT NULL,
      primary_emotion TEXT NOT NULL,
      character TEXT NOT NULL,
      color_hex TEXT NOT NULL,
      color_secondary_hex TEXT,
      sub_emotion_name TEXT NOT NULL,
      sub_emotion_symbol TEXT NOT NULL,
      confidence REAL NOT NULL,
      is_risk_emotion INTEGER NOT NULL DEFAULT 0,
      input_type TEXT NOT NULL DEFAULT 'text',
      audio_name TEXT,
      audio_duration TEXT,
      audio_data TEXT,
      theme_macro TEXT,
      theme_confidence REAL,
      theme_scores_json TEXT,
      polarity_score REAL,
      agent1_json TEXT,
      analysis_source TEXT,
      analyzed_at INTEGER,
      created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS clinical_reports (
      id TEXT PRIMARY KEY,
      patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
      file_name TEXT NOT NULL,
      file_size INTEGER NOT NULL DEFAULT 0,
      mime_type TEXT,
      notes TEXT,
      extracted_text TEXT NOT NULL DEFAULT '',
      file_data BLOB,
      uploaded_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS subtopic_annotations (
      patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
      macro_tema TEXT NOT NULL,
      original_name TEXT NOT NULL,
      display_name TEXT NOT NULL,
      clinical_note TEXT,
      updated_at INTEGER NOT NULL,
      PRIMARY KEY (patient_id, macro_tema, original_name)
    );
    CREATE INDEX IF NOT EXISTS idx_sessions_patient_id ON sessions (patient_id);
    CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions (expires_at);
    CREATE INDEX IF NOT EXISTS idx_diary_entries_patient_created ON diary_entries (patient_id, created_at DESC);
    CREATE INDEX IF NOT EXISTS idx_clinical_reports_patient_uploaded ON clinical_reports (patient_id, uploaded_at DESC);
  `);

  const patientColumns = getTableColumns(database, "patients");
  for (const [name, definition] of [
    ["address", "TEXT NOT NULL DEFAULT ''"],
    ["age", "INTEGER CHECK (age IS NULL OR age >= 0)"],
    ["insurance_plan", "TEXT NOT NULL DEFAULT ''"],
    ["photo", "BLOB"],
    ["photo_mime", "TEXT"],
    ["profile_photo_updated_at", "INTEGER"],
    ["treatment_duration_months", "INTEGER CHECK (treatment_duration_months IS NULL OR treatment_duration_months >= 0)"],
    ["psychiatric_treatment", "INTEGER NOT NULL DEFAULT 0 CHECK (psychiatric_treatment IN (0, 1))"],
  ]) {
    if (!patientColumns.has(name)) {
      safeAlter(database, `ALTER TABLE patients ADD COLUMN ${name} ${definition}`);
    }
  }

  const profileColumns = getTableColumns(database, "psychologist_profiles");
  for (const [name, definition] of [
    ["age", "INTEGER CHECK (age IS NULL OR age >= 0)"],
    ["photo", "BLOB"],
    ["photo_mime", "TEXT"],
    ["profession", "TEXT NOT NULL DEFAULT ''"],
    ["specialty", "TEXT NOT NULL DEFAULT ''"],
    ["insurance_plans", "TEXT NOT NULL DEFAULT ''"],
    ["resume", "TEXT NOT NULL DEFAULT ''"],
    ["professional_experiences", "TEXT NOT NULL DEFAULT ''"],
    ["experience_years", "REAL CHECK (experience_years IS NULL OR experience_years >= 0)"],
    ["updated_at", "INTEGER NOT NULL DEFAULT 0"],
  ]) {
    if (!profileColumns.has(name)) {
      safeAlter(database, `ALTER TABLE psychologist_profiles ADD COLUMN ${name} ${definition}`);
    }
  }

  database.exec(`
    INSERT OR IGNORE INTO psychologist_profiles (id, name, profession, updated_at)
      VALUES ('primary', 'Dra. Marina', 'Psicóloga', 0);
  `);

  const diaryColumns = getTableColumns(database, "diary_entries");
  for (const [name, definition] of [
    ["color_secondary_hex", "TEXT"],
    ["input_type", "TEXT NOT NULL DEFAULT 'text'"],
    ["audio_name", "TEXT"],
    ["audio_duration", "TEXT"],
    ["audio_data", "TEXT"],
    ["theme_macro", "TEXT"],
    ["theme_confidence", "REAL"],
    ["theme_scores_json", "TEXT"],
    ["polarity_score", "REAL"],
    ["agent1_json", "TEXT"],
    ["analysis_source", "TEXT"],
    ["analyzed_at", "INTEGER"],
    ["emotion_provenance_json", "TEXT"],
  ]) {
    if (!diaryColumns.has(name)) {
      safeAlter(database, `ALTER TABLE diary_entries ADD COLUMN ${name} ${definition}`);
    }
  }

  const reportColumns = getTableColumns(database, "clinical_reports");
  if (!reportColumns.has("extracted_text")) {
    safeAlter(database, "ALTER TABLE clinical_reports ADD COLUMN extracted_text TEXT NOT NULL DEFAULT ''");
  }
  if (!reportColumns.has("file_data")) {
    safeAlter(database, "ALTER TABLE clinical_reports ADD COLUMN file_data BLOB");
  }

  return database;
}

// Retorna apenas dados de exibição; hashes e salts de autenticação não saem do módulo.
export function listarPacientesDoPortal() {
  const db = getAuthDatabase();
  const patients = db.prepare(
    `SELECT id, name, email, created_at, address, age, treatment_duration_months, psychiatric_treatment,
            photo IS NOT NULL AS has_photo, profile_photo_updated_at
     FROM patients ORDER BY created_at DESC`,
  ).all();
  const stats = db.prepare(`
    SELECT patient_id,
      COUNT(*) AS total_entries,
      SUM(CASE WHEN is_risk_emotion = 1 THEN 1 ELSE 0 END) AS risk_entries,
      SUM(CASE
        WHEN polarity_score IS NOT NULL AND polarity_score >= 0.15 THEN 1
        WHEN polarity_score IS NULL AND primary_emotion IN ('alegria', 'calma', 'afeto', 'esperanca') THEN 1
        ELSE 0 END) AS positive_entries,
      SUM(CASE
        WHEN polarity_score IS NOT NULL AND polarity_score <= -0.15 THEN 1
        WHEN polarity_score IS NULL AND (is_risk_emotion = 1 OR primary_emotion IN ('tristeza', 'raiva', 'medo', 'ansiedade', 'nojinho', 'vergonha', 'inveja', 'tedio')) THEN 1
        ELSE 0 END) AS negative_entries,
      MAX(created_at) AS last_entry_at
    FROM diary_entries GROUP BY patient_id
  `);
  const statsByPatient = new Map(stats.all().map((row) => [row.patient_id, row]));

  // Contagens aditivas: textualRiskCount exige o mesmo critério JS do painel (não SUM SQL).
  const careByPatient = new Map();
  const diaryRows = db
    .prepare(
      `SELECT patient_id, text, polarity_score, is_risk_emotion, agent1_json FROM diary_entries`,
    )
    .all();
  for (const diaryRow of diaryRows) {
    const list = careByPatient.get(diaryRow.patient_id) || [];
    list.push(entryFromDiaryRow(diaryRow));
    careByPatient.set(diaryRow.patient_id, list);
  }

  return patients.map((patient) => {
    const row = statsByPatient.get(patient.id);
    const total = Number(row?.total_entries || 0);
    const positive = Number(row?.positive_entries || 0);
    const negative = Number(row?.negative_entries || 0);
    const care = countPatientCareIndicators(careByPatient.get(patient.id) || []);
    return {
      ...toPortalPatientRecord(patient),
      entryCount: total,
      // LEGADO (lista): SUM(is_risk_emotion). Semântica ≠ summary.riskCount do detalhe.
      riskCount: Number(row?.risk_entries || 0),
      emotionCareCount: care.emotionCareCount,
      textualRiskCount: care.textualRiskCount,
      negativePolarityCount: care.negativePolarityCount,
      valenceBreakdown: { positive, neutral: Math.max(0, total - positive - negative), negative },
      lastEntryAt: row?.last_entry_at ? new Date(row.last_entry_at).toISOString() : null,
    };
  });
}

export function getHostedIntegrationPatient(id) {
  const patient = getAuthDatabase().prepare(
    "SELECT id, name, email, created_at FROM hosted_patients WHERE id = ?",
  ).get(String(id));
  return patient ? toHostedPatientRecord(patient) : null;
}

export function getHostedPatientByEmail(email) {
  const patient = getAuthDatabase().prepare(
    "SELECT id, name, email, created_at FROM hosted_patients WHERE email = ? COLLATE NOCASE",
  ).get(String(email).trim().toLowerCase());
  return patient ? toHostedPatientRecord(patient) : null;
}

export function listHostedPatientIdsForClinician(email) {
  return getAuthDatabase().prepare(
    `SELECT patient_id FROM clinician_patient_access WHERE clinician_email = ? COLLATE NOCASE`,
  ).all(String(email).trim().toLowerCase()).map(({ patient_id }) => patient_id);
}

export function createHostedPatient({ id, name }, clinicianEmail) {
  const db = getAuthDatabase();
  const now = Date.now();
  db.exec("BEGIN IMMEDIATE");
  try {
    db.prepare("INSERT INTO hosted_patients (id, name, created_at) VALUES (?, ?, ?)")
      .run(id, name, now);
    db.prepare("INSERT INTO clinician_patient_access (clinician_email, patient_id, created_at) VALUES (?, ?, ?)")
      .run(clinicianEmail.trim().toLowerCase(), id, now);
    db.exec("COMMIT");
  } catch (error) {
    db.exec("ROLLBACK");
    throw error;
  }
  return getHostedIntegrationPatient(id);
}

export function linkHostedPatientPortalAccess(id, email, clinicianEmail) {
  const db = getAuthDatabase();
  const patient = getHostedIntegrationPatient(id);
  if (!patient) return null;
  const result = db.prepare(
    `UPDATE hosted_patients SET email = ?
      WHERE id = ? AND EXISTS (
        SELECT 1 FROM clinician_patient_access
         WHERE clinician_email = ? COLLATE NOCASE AND patient_id = hosted_patients.id
      )`,
  ).run(email.trim().toLowerCase(), id, clinicianEmail.trim().toLowerCase());
  return result.changes ? getHostedIntegrationPatient(id) : null;
}

export function revokeHostedPatientPortalAccess(id, clinicianEmail) {
  return getAuthDatabase().prepare(
    `UPDATE hosted_patients SET email = NULL WHERE id = ? AND email IS NOT NULL AND EXISTS (
       SELECT 1 FROM clinician_patient_access
        WHERE clinician_email = ? COLLATE NOCASE AND patient_id = hosted_patients.id
     )`,
  ).run(String(id), clinicianEmail.trim().toLowerCase()).changes > 0;
}

function toHostedPatientRecord(patient) {
  return {
    id: patient.id,
    name: patient.name,
    email: patient.email || "",
    isDemo: true,
    canEditPresentation: true,
    createdAt: new Date(patient.created_at).toISOString(),
    address: "",
    age: null,
    treatmentDurationMonths: null,
    psychiatricTreatment: false,
  };
}

function toPortalPatientRecord(patient) {
  return {
    id: patient.id,
    name: patient.name,
    email: patient.email,
    createdAt: new Date(patient.created_at).toISOString(),
    address: patient.address,
    age: patient.age,
    treatmentDurationMonths: patient.treatment_duration_months,
    psychiatricTreatment: Boolean(patient.psychiatric_treatment),
    photoUrl: patient.has_photo
      ? `/api/psicologa/paciente/${encodeURIComponent(patient.id)}/foto?v=${patient.profile_photo_updated_at || 0}`
      : null,
  };
}

export function getPatientProfile(id) {
  const patient = getAuthDatabase().prepare(
    `SELECT id, name, email, created_at, address, age, insurance_plan,
            photo IS NOT NULL AS has_photo, profile_photo_updated_at
     FROM patients WHERE id = ?`,
  ).get(id);
  if (!patient) return null;

  return {
    id: patient.id,
    name: patient.name,
    email: patient.email,
    createdAt: new Date(patient.created_at).toISOString(),
    address: patient.address,
    age: patient.age,
    insurancePlan: patient.insurance_plan,
    photoUrl: patient.has_photo
      ? `/api/auth/perfil/foto?v=${patient.profile_photo_updated_at || 0}`
      : null,
  };
}

export function getPatientProfilePhoto(id) {
  const photo = getAuthDatabase().prepare(
    "SELECT photo, photo_mime FROM patients WHERE id = ?",
  ).get(id);
  if (!photo?.photo) return null;
  return { data: new Uint8Array(photo.photo), mimeType: photo.photo_mime };
}

export function updatePatientProfile(id, profile) {
  const db = getAuthDatabase();
  const result = db.prepare(
    `UPDATE patients
     SET name = ?, address = ?, age = ?, treatment_duration_months = ?, psychiatric_treatment = ?
     WHERE id = ?`,
  ).run(
    profile.name,
    profile.address,
    profile.age,
    profile.treatmentDurationMonths,
    profile.psychiatricTreatment ? 1 : 0,
    id,
  );

  if (!result.changes) return null;
  return toPortalPatientRecord(db.prepare(
    `SELECT id, name, email, created_at, address, age, treatment_duration_months, psychiatric_treatment
     FROM patients WHERE id = ?`,
  ).get(id));
}

export function getPsychologistProfile() {
  const profile = getAuthDatabase().prepare(
    `SELECT name, age, profession, specialty, insurance_plans, resume, professional_experiences,
            experience_years, photo IS NOT NULL AS has_photo, updated_at
     FROM psychologist_profiles WHERE id = 'primary'`,
  ).get();

  if (!profile) throw new Error("Perfil da psicóloga não encontrado.");
  return {
    name: profile.name,
    age: profile.age,
    profession: profile.profession,
    specialty: profile.specialty,
    insurancePlans: profile.insurance_plans,
    resume: profile.resume,
    professionalExperiences: profile.professional_experiences,
    experienceYears: profile.experience_years,
    photoUrl: profile.has_photo ? `/api/psicologa/perfil/foto?v=${profile.updated_at}` : null,
    updatedAt: profile.updated_at,
  };
}

export function getPsychologistProfilePhoto() {
  const profile = getAuthDatabase().prepare(
    "SELECT photo, photo_mime FROM psychologist_profiles WHERE id = 'primary'",
  ).get();
  if (!profile?.photo) return null;
  return { data: new Uint8Array(profile.photo), mimeType: profile.photo_mime };
}

export function updatePsychologistProfile(profile) {
  getAuthDatabase().prepare(
    `UPDATE psychologist_profiles
     SET name = ?, age = ?, profession = ?, specialty = ?, insurance_plans = ?, resume = ?,
         professional_experiences = ?, experience_years = ?,
         photo = COALESCE(?, photo), photo_mime = COALESCE(?, photo_mime), updated_at = ?
     WHERE id = 'primary'`,
  ).run(
    profile.name,
    profile.age,
    profile.profession,
    profile.specialty,
    profile.insurancePlans,
    profile.resume,
    profile.professionalExperiences,
    profile.experienceYears,
    profile.photo,
    profile.photoMime,
    Date.now(),
  );
  return getPsychologistProfile();
}
