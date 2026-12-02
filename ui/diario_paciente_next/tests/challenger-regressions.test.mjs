import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { DatabaseSync } from "node:sqlite";

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "challenger-regressions-"));

const { closeAuthDatabase, getAuthDatabase } = await import("../app/api/auth/_database.js");
const ragRoute = await import("../app/api/psicologa/rag/route.js");

after(() => {
  closeAuthDatabase();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});

test("regression: legacy psychologist_profiles missing profession/updated_at migrates cleanly", () => {
  closeAuthDatabase();
  const legacyDbPath = path.join(tmpDir, "legacy-min-profile.sqlite");
  const raw = new DatabaseSync(legacyDbPath);
  raw.exec(`
    CREATE TABLE psychologist_profiles (
      id TEXT PRIMARY KEY CHECK (id = 'primary'),
      name TEXT NOT NULL
    );
    INSERT INTO psychologist_profiles (id, name) VALUES ('primary', 'Dra. Legado');
  `);
  raw.close();

  process.env.AUTH_DATABASE_PATH = legacyDbPath;
  try {
    const db = getAuthDatabase();
    const cols = new Set(db.prepare("PRAGMA table_info(psychologist_profiles)").all().map((c) => c.name));
    assert.ok(cols.has("profession"), "Expected profession column after migration");
    assert.ok(cols.has("updated_at"), "Expected updated_at column after migration");
    const row = db.prepare("SELECT id, name, profession FROM psychologist_profiles WHERE id = 'primary'").get();
    assert.equal(row?.name, "Dra. Legado");
  } finally {
    closeAuthDatabase();
  }
});

test("regression: POST /api/psicologa/rag returns 404 for nonexistent patientId", async () => {
  closeAuthDatabase();
  process.env.AUTH_DATABASE_PATH = path.join(tmpDir, "rag-nonexistent.sqlite");
  delete process.env.REQUIRE_PSICOLOGA_AUTH;
  delete process.env.PSICOLOGA_ACCESS_TOKEN;

  try {
    getAuthDatabase();
    const req = new Request("http://127.0.0.1:34567/api/psicologa/rag", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        patientId: "nonexistent-patient-id-999",
        question: "Como está o paciente?",
      }),
    });
    const res = await ragRoute.POST(req);
    assert.equal(res.status, 404, `Expected 404 for nonexistent patientId, got ${res.status}`);
  } finally {
    closeAuthDatabase();
  }
});
